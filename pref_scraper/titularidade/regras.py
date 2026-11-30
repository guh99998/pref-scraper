"""Regras puras da troca de titularidade: classificação de cada lote e validação de campos."""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from enum import Enum

SITUACOES_ATIVAS = {"confirmado", "quitado", "escriturado"}
MOTIVO_A_VENDA = "à venda na planilha"


class Situacao(Enum):
    NAO_VERIFICADO = "não verificado"
    CONCLUIDO = "concluído"
    REVISAO = "revisão"
    DISPONIVEL = "disponível"
    AGUARDANDO = "aguardando"
    VENCIDO = "vencido"
    APTO = "apto"
    RETORNO = "retorno"
    IGNORADO = "ignorado"


@dataclass(frozen=True)
class Titular:
    nome: str
    doc: str = ""


@dataclass(frozen=True)
class Cliente:
    nome: str
    doc: str
    rg: str
    endereco: str
    telefone: str | None

    @property
    def titular(self) -> Titular:
        return Titular(self.nome, self.doc)


@dataclass(frozen=True)
class Contrato:
    numero: str
    situacao: str
    cliente: Cliente


@dataclass(frozen=True)
class Consulta:
    """Última consulta válida ao portal."""

    proprietario: Titular
    divida_vencida: bool


@dataclass(frozen=True)
class Envio:
    data: date
    cliente: Titular | None  # cliente do contrato na data do envio (None: envio legado, desconhecido)
    tipo: str = "troca"  # "troca" (para o cliente do contrato) ou "retorno" (de volta para a empresa)


@dataclass(frozen=True)
class Classificacao:
    situacao: Situacao
    motivos: list[str] = field(default_factory=list)
    dias_desde_envio: int | None = None
    alerta_divida: bool = False


def normalizar_nome(nome: str | None) -> str:
    sem_acento = unicodedata.normalize("NFD", nome or "")
    sem_acento = "".join(c for c in sem_acento if unicodedata.category(c) != "Mn")
    return " ".join(sem_acento.lower().split())


def _digitos(texto: str | None) -> str:
    return re.sub(r"\D", "", texto or "")


_DOC_NO_FIM_DO_NOME = re.compile(
    r"\s+(\d{3}\.?\d{3}\.?\d{3}-?\d{2}|\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2})\s*$"
)


def _separar_doc_do_nome(titular: Titular) -> Titular:
    """O portal costuma gravar o CPF/CNPJ colado no fim do nome; separa os dois.

    O documento do nome vale mais que o campo de documento, que pode ficar com um valor antigo."""
    achado = _DOC_NO_FIM_DO_NOME.search(titular.nome or "")
    if not achado:
        return titular
    return Titular(titular.nome[: achado.start()], achado.group(1))


def mesmo_titular(a: Titular, b: Titular) -> bool:
    """CPF/CNPJ quando os dois têm (inclusive o colado no nome); senão, o nome normalizado."""
    a, b = _separar_doc_do_nome(a), _separar_doc_do_nome(b)
    doc_a, doc_b = _digitos(a.doc), _digitos(b.doc)
    if doc_a and doc_b:
        return doc_a == doc_b
    nome_a = normalizar_nome(a.nome)
    return bool(nome_a) and nome_a == normalizar_nome(b.nome)


def campos_faltando(cliente: Cliente) -> list[str]:
    """Nome, CPF/CNPJ e endereço são obrigatórios; RG e telefone são opcionais (spec 006)."""
    faltando = []
    if not normalizar_nome(cliente.nome):
        faltando.append("nome")
    if not _digitos(cliente.doc):
        faltando.append("CPF/CNPJ")
    if not (cliente.endereco or "").strip():
        faltando.append("endereço")
    return faltando


def classificar(
    *,
    consulta: Consulta | None,
    contratos: list[Contrato],
    envio: Envio | None,
    unidade_legivel: bool,
    empresa: Titular,
    hoje: date,
    a_venda: bool = False,
    ignorado: str = "",
    permutantes: frozenset[str] = frozenset(),
    cessao_de: str = "",
) -> Classificacao:
    def revisao(*motivos: str) -> Classificacao:
        return Classificacao(Situacao.REVISAO, list(motivos))

    ativos = [c for c in contratos if normalizar_nome(c.situacao) in SITUACOES_ATIVAS]

    # lote que o usuário mandou ignorar (ex.: unificado a outro lote)
    if ignorado:
        return Classificacao(Situacao.IGNORADO, [ignorado])

    # 0: o lote voltou para a venda, mas o sistema ainda tem contrato ativo (vale em qualquer situação)
    if a_venda and ativos:
        clientes = ", ".join(c.cliente.nome for c in ativos)
        return revisao(
            f"{MOTIVO_A_VENDA}, mas com contrato ativo de '{clientes}': tirar o IPTU do nome do cliente"
        )

    # 1
    if consulta is None:
        return Classificacao(Situacao.NAO_VERIFICADO)

    dono = consulta.proprietario

    # 2
    if any(mesmo_titular(dono, c.cliente.titular) for c in ativos):
        return Classificacao(Situacao.CONCLUIDO)

    # cessão confirmada pelo usuário: enquanto o portal seguir no cedente, o lote é uma troca comum
    cessao_confirmada = bool(ativos) and bool(cessao_de) and normalizar_nome(dono.nome) == cessao_de

    # 3
    if not mesmo_titular(dono, empresa) and not cessao_confirmada:
        if ativos:
            if all(normalizar_nome(c.cliente.nome) in permutantes for c in ativos):
                return Classificacao(Situacao.IGNORADO, ["permuta na compra do loteamento"])
            if all(normalizar_nome(c.situacao) == "escriturado" for c in ativos):
                return Classificacao(Situacao.IGNORADO, ["escriturado: IPTU fora da Portucale, nada a fazer"])
            clientes = ", ".join(c.cliente.nome for c in ativos)
            return revisao(f"possível cessão: portal '{dono.nome}', contrato '{clientes}'")
        if envio and envio.tipo == "retorno":
            return Classificacao(
                Situacao.AGUARDANDO,
                dias_desde_envio=max(0, (hoje - envio.data).days),
                alerta_divida=consulta.divida_vencida,
            )
        if consulta.divida_vencida:
            return revisao(f"distrato com dívida: IPTU em nome de '{dono.nome}'")
        return Classificacao(Situacao.RETORNO, [f"distrato: IPTU em nome de '{dono.nome}'"])

    if cessao_confirmada and envio and not (
        envio.cliente and mesmo_titular(envio.cliente, ativos[0].cliente.titular)
    ):
        envio = None  # na cessão, só vale o envio feito para o comprador atual do contrato

    if envio and envio.tipo == "retorno":
        envio = None  # o retorno já se cumpriu (portal na empresa); não é envio para o novo comprador

    # 4
    if not unidade_legivel:
        return revisao("unidade do contrato ilegível")
    if len(ativos) > 1:
        return revisao(f"{len(ativos)} contratos ativos no lote")
    if envio and envio.cliente and ativos and not mesmo_titular(envio.cliente, ativos[0].cliente.titular):
        return revisao(
            f"cliente mudou depois do envio: enviado para '{envio.cliente.nome}', "
            f"contrato atual '{ativos[0].cliente.nome}'"
        )

    # 5
    if not ativos:
        return Classificacao(Situacao.DISPONIVEL)
    contrato = ativos[0]

    # 6
    if normalizar_nome(contrato.situacao) == "escriturado":
        return revisao("contrato escriturado e o IPTU ainda está em nome da empresa")

    # 7
    if envio:
        return Classificacao(
            Situacao.AGUARDANDO,
            dias_desde_envio=max(0, (hoje - envio.data).days),
            alerta_divida=consulta.divida_vencida,
        )

    # 8
    if consulta.divida_vencida:
        return Classificacao(Situacao.VENCIDO)

    # 9
    faltando = campos_faltando(contrato.cliente)
    if faltando:
        return revisao("faltando: " + ", ".join(faltando))

    # 10
    return Classificacao(Situacao.APTO)
