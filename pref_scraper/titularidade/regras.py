"""Regras puras da troca de titularidade: classificação de cada lote e validação de campos."""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from enum import Enum

SITUACOES_ATIVAS = {"confirmado", "quitado", "escriturado"}


class Situacao(Enum):
    NAO_VERIFICADO = "não verificado"
    CONCLUIDO = "concluído"
    REVISAO = "revisão"
    DISPONIVEL = "disponível"
    AGUARDANDO = "aguardando"
    VENCIDO = "vencido"
    APTO = "apto"
    RETORNO = "retorno"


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


def mesmo_titular(a: Titular, b: Titular) -> bool:
    """CPF/CNPJ quando os dois têm; senão, o nome normalizado."""
    doc_a, doc_b = _digitos(a.doc), _digitos(b.doc)
    if doc_a and doc_b:
        return doc_a == doc_b
    nome_a = normalizar_nome(a.nome)
    return bool(nome_a) and nome_a == normalizar_nome(b.nome)


def campos_faltando(cliente: Cliente) -> list[str]:
    faltando = []
    if not normalizar_nome(cliente.nome):
        faltando.append("nome")
    if not _digitos(cliente.doc):
        faltando.append("CPF/CNPJ")
    if not (cliente.endereco or "").strip():
        faltando.append("endereço")
    if not _digitos(cliente.telefone):  # só a máscara "( )" conta como vazio
        faltando.append("telefone")
    return faltando


def classificar(
    *,
    consulta: Consulta | None,
    contratos: list[Contrato],
    envio: Envio | None,
    unidade_legivel: bool,
    empresa: Titular,
    hoje: date,
) -> Classificacao:
    def revisao(*motivos: str) -> Classificacao:
        return Classificacao(Situacao.REVISAO, list(motivos))

    # 1
    if consulta is None:
        return Classificacao(Situacao.NAO_VERIFICADO)

    ativos = [c for c in contratos if normalizar_nome(c.situacao) in SITUACOES_ATIVAS]
    dono = consulta.proprietario

    # 2
    if any(mesmo_titular(dono, c.cliente.titular) for c in ativos):
        return Classificacao(Situacao.CONCLUIDO)

    # 3
    if not mesmo_titular(dono, empresa):
        if ativos:
            clientes = ", ".join(c.cliente.nome for c in ativos)
            return revisao(f"possível cessão: portal '{dono.nome}', contrato '{clientes}'")
        if envio and envio.tipo == "retorno":
            return Classificacao(
                Situacao.AGUARDANDO,
                dias_desde_envio=(hoje - envio.data).days,
                alerta_divida=consulta.divida_vencida,
            )
        if consulta.divida_vencida:
            return revisao(f"distrato com dívida: IPTU em nome de '{dono.nome}'")
        return Classificacao(Situacao.RETORNO, [f"distrato: IPTU em nome de '{dono.nome}'"])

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
            dias_desde_envio=(hoje - envio.data).days,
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
