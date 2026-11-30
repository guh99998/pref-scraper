"""Leitura da planilha colada do sistema da empresa (abas Sheet1 e Parceiros) e comparação com a base."""

import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import pandas as pd

from pref_scraper.planilha import PlanilhaError, ler_tabela
from pref_scraper.titularidade.base import Base, ContratoLinha, ParceiroLinha
from pref_scraper.titularidade.lotes import extrair_lotes
from pref_scraper.titularidade.regras import SITUACOES_ATIVAS, normalizar_nome

ABA_CONTRATOS = "Sheet1"
ABA_PARCEIROS = "Parceiros"

# nome canônico -> variações aceitas (já normalizadas por _chave)
_COLUNAS_CONTRATOS = {
    "Nº contrato": ["no contrato", "n contrato", "numero contrato"],
    "Situação": ["situacao"],
    "Parceiro/Resp. finan.": ["parceiro resp finan"],
    "Nome empreendimento": ["nome empreendimento"],
    "Unidades do Contrato": ["unidades do contrato"],
}
_COLUNAS_PARCEIROS = {
    "Código": ["codigo"],
    "Nome/Razão social do parceiro": ["nome razao social do parceiro"],
    "CPF/CNPJ": ["cpf cnpj"],
    "RG": ["rg ie"],
    "Telefone 1": ["telefone 1"],
    "Cidade": ["cidade"],
    "UF": ["uf"],
    "CEP": ["cep"],
    "Logradouro": ["logradouro"],
    "Número": ["numero"],
    "Bairro": ["bairro"],
    "Complemento": ["complemento"],
}


@dataclass
class PlanilhaContratos:
    parceiros: list[ParceiroLinha]
    contratos: list[ContratoLinha]
    ignorados: int = 0  # contratos fora das situações elegíveis (distrato, cancelado...)


@dataclass(frozen=True)
class Divergencia:
    tipo: str
    lote: str
    detalhe: str


def _chave(texto) -> str:
    sem = unicodedata.normalize("NFKD", str(texto))
    sem = "".join(c for c in sem if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sem.lower()).split())


def texto_celula(valor) -> str:
    if valor is None or (isinstance(valor, float) and pd.isna(valor)) or valor is pd.NA:
        return ""
    texto = str(valor).strip().replace("\xa0", " ").strip()
    return texto[:-2] if re.fullmatch(r"\d+\.0", texto) else texto


def _ler_aba(arquivo: Path, aba: str | int, colunas: dict[str, list[str]]) -> pd.DataFrame:
    df = ler_tabela(arquivo, aba, dtype=object)
    por_chave = {_chave(c): c for c in df.columns}
    renomear = {}
    for canonico, variacoes in colunas.items():
        achada = next((por_chave[v] for v in [_chave(canonico), *variacoes] if v in por_chave), None)
        if achada is None:
            disponiveis = ", ".join(str(c) for c in df.columns)
            raise PlanilhaError(
                f"Coluna '{canonico}' não encontrada na aba '{aba}'. Colunas disponíveis: {disponiveis}"
            )
        renomear[achada] = canonico
    return df.rename(columns=renomear)[list(colunas)]


def montar_endereco(logradouro, numero, bairro, cep, cidade, uf, complemento) -> str:
    """Mesmo formato da aba Dados da planilha atual; sem logradouro, o endereço é vazio."""
    if not texto_celula(logradouro):
        return ""
    numero_txt = f", nº {texto_celula(numero)}" if texto_celula(numero) else ""
    complemento_txt = f", {texto_celula(complemento)}" if texto_celula(complemento) else ""
    bairro_txt = f" - {texto_celula(bairro)}" if texto_celula(bairro) else ""
    return (
        f"{texto_celula(logradouro)}{numero_txt}{complemento_txt}{bairro_txt} | CEP:{texto_celula(cep)} "
        f"Cidade: {texto_celula(cidade)}/{texto_celula(uf)}"
    )


def _unidade_legivel(texto: str) -> tuple[list[str], bool]:
    """(lotes, legível). Cada trecho separado por '/' precisa conter um lote."""
    trechos = [t for t in texto.split("/") if t.strip()]
    lotes = extrair_lotes(texto)
    legivel = bool(lotes) and all(extrair_lotes(t) for t in trechos)
    return lotes, legivel


def _sem_repetidos(codigos: list[str], rotulo: str):
    vistos: set[str] = set()
    for c in codigos:
        if c and c in vistos:
            raise PlanilhaError(f"{rotulo.capitalize()} repetido na planilha: {rotulo} {c} aparece 2+ vezes")
        vistos.add(c)


def ler_planilha(arquivo, parceiros=None) -> PlanilhaContratos:
    """Contratos vêm da aba Sheet1 de `arquivo` (ou do próprio .csv/.txt). Parceiros vêm da aba Parceiros dele
    ou, se `parceiros` for dado, da primeira aba (ou do .csv/.txt) desse outro arquivo."""
    arquivo = Path(arquivo)
    if parceiros is None:
        if arquivo.suffix.lower() in (".csv", ".txt"):
            raise PlanilhaError("Um CSV de contratos não traz os parceiros: envie também o de parceiros.")
        df_parceiros = _ler_aba(arquivo, ABA_PARCEIROS, _COLUNAS_PARCEIROS)
    else:
        df_parceiros = _ler_aba(Path(parceiros), 0, _COLUNAS_PARCEIROS)
    df_contratos = _ler_aba(arquivo, ABA_CONTRATOS, _COLUNAS_CONTRATOS)

    _sem_repetidos([texto_celula(v) for v in df_contratos["Nº contrato"]], "contrato")
    _sem_repetidos([texto_celula(v) for v in df_parceiros["Código"]], "parceiro")

    parceiros = [
        ParceiroLinha(
            codigo=texto_celula(r["Código"]),
            nome=texto_celula(r["Nome/Razão social do parceiro"]),
            doc=texto_celula(r["CPF/CNPJ"]),
            rg=texto_celula(r["RG"]),
            endereco=montar_endereco(
                r["Logradouro"], r["Número"], r["Bairro"], r["CEP"], r["Cidade"], r["UF"], r["Complemento"]
            ),
            telefone=texto_celula(r["Telefone 1"]),
        )
        for _, r in df_parceiros.iterrows()
        if texto_celula(r["Código"])
    ]

    contratos, ignorados = [], 0
    for _, r in df_contratos.iterrows():
        numero = texto_celula(r["Nº contrato"])
        if not numero:
            continue
        if normalizar_nome(texto_celula(r["Situação"])) not in SITUACOES_ATIVAS:
            ignorados += 1
            continue
        unidades = texto_celula(r["Unidades do Contrato"])
        lotes, legivel = _unidade_legivel(unidades)
        contratos.append(
            ContratoLinha(
                numero=numero,
                situacao=texto_celula(r["Situação"]),
                parceiro=texto_celula(r["Parceiro/Resp. finan."]),
                empreendimento=texto_celula(r["Nome empreendimento"]),
                unidades=unidades,
                lotes=lotes,
                legivel=legivel,
            )
        )
    if not contratos:
        raise PlanilhaError("Nenhum contrato elegível encontrado na planilha")
    return PlanilhaContratos(parceiros, contratos, ignorados)


def comparar(base: Base, planilha: PlanilhaContratos) -> list[Divergencia]:
    """Lista o que a nova planilha tem de diferente do cadastro e da última importação. Não grava nada."""
    divergencias: list[Divergencia] = []
    nomes = {p.codigo: p.nome for p in planilha.parceiros}
    cadastro = {(item.empreendimento, item.lote) for item in base.lotes()}

    por_lote: dict[tuple[str, str], list[ContratoLinha]] = {}
    for c in planilha.contratos:
        if not c.legivel:
            divergencias.append(Divergencia("unidade ilegível", "", f"contrato {c.numero}: '{c.unidades}'"))
        for lote in c.lotes:
            por_lote.setdefault((c.empreendimento, lote), []).append(c)
            if (c.empreendimento, lote) not in cadastro:
                divergencias.append(
                    Divergencia("lote fora do cadastro", lote, f"contrato {c.numero} cita lote sem cadastro")
                )

    for c in planilha.contratos:
        if c.parceiro not in nomes:
            detalhe = f"contrato {c.numero}: parceiro {c.parceiro} não está na aba Parceiros (desatualizada?)"
            divergencias.extend(Divergencia("parceiro ausente", lote, detalhe) for lote in c.lotes)

    for chave, lista in por_lote.items():
        if len(lista) > 1:
            numeros = ", ".join(c.numero for c in lista)
            divergencias.append(Divergencia("mais de um contrato", chave[1], f"contratos {numeros}"))

    for item in base.lotes():
        chave = (item.empreendimento, item.lote)
        novos = por_lote.get(chave, [])
        if not novos:  # sem contrato = lote disponível para venda; só é novidade se antes tinha contrato
            if base.contratos_do_lote(item.empreendimento, item.lote):
                detalhe = "tinha contrato na importação anterior e agora nenhum ativo"
                divergencias.append(Divergencia("voltou a ficar disponível", item.lote, detalhe))
            continue
        antigos = base.contratos_do_lote(item.empreendimento, item.lote)
        if antigos and len(novos) == 1:
            antes = antigos[0].cliente.nome
            depois = nomes.get(novos[0].parceiro, "")
            if normalizar_nome(antes) != normalizar_nome(depois):
                detalhe = f"'{antes}' na importação anterior, '{depois}' agora"
                divergencias.append(Divergencia("cliente mudou", item.lote, detalhe))
    return sorted(divergencias, key=lambda d: (d.tipo, d.lote))


@dataclass(frozen=True)
class ResultadoImportacao:
    contratos: int
    parceiros: int
    ignorados: int
    outros_empreendimentos: int
    correcoes_aplicadas: int
    correcoes_aplicadas: int
    divergencias: list[Divergencia]
    backup: Path


def _aplicar_correcoes(base: Base, contratos: list[ContratoLinha], todos: list[ContratoLinha]):
    """Troca o lote dos contratos que o sistema exporta errado. Devolve (contratos, quantas, avisos)."""
    corrigidos, avisos, aplicadas = [], [], 0
    correcoes = {c.contrato: c for c in base.correcoes()}
    for c in contratos:
        corr = correcoes.pop(c.numero, None)
        if corr is None:
            corrigidos.append(c)
        elif c.lotes == [corr.lote]:
            corrigidos.append(c)
            avisos.append(
                Divergencia(
                    "correção desnecessária",
                    corr.lote,
                    f"o sistema já exporta o contrato {c.numero} no lote certo: pode remover a correção",
                )
            )
        else:
            corrigidos.append(replace(c, lotes=[corr.lote], legivel=True))
            aplicadas += 1
    for numero, corr in correcoes.items():
        existe = any(c.numero == numero for c in todos)
        motivo = "o contrato não está ativo nesta importação" if existe else "o contrato não veio no arquivo"
        avisos.append(Divergencia("correção sem contrato", corr.lote, f"contrato {numero}: {motivo}"))
    return corrigidos, aplicadas, avisos


def importar_contratos(
    base: Base, arquivo, parceiros, nome_exibido: str, agora: datetime
) -> ResultadoImportacao:
    """Lê a planilha, confere com a base, guarda um backup e troca contratos e parceiros.

    Não mexe em envios nem em consultas ao portal. Levanta PlanilhaError (mensagem pronta) sem gravar nada.
    """
    planilha = ler_planilha(arquivo, parceiros)
    lotes = base.lotes()
    if not lotes:
        raise PlanilhaError("A base está vazia. Faça a carga inicial (migrar) antes de importar.")
    # a exportação do sistema traz todos os empreendimentos da empresa: só entram os do cadastro
    nossos = {normalizar_nome(x.empreendimento) for x in lotes}
    do_loteamento = [c for c in planilha.contratos if normalizar_nome(c.empreendimento) in nossos]
    if not do_loteamento:
        nomes = ", ".join(sorted({x.empreendimento for x in lotes}))
        raise PlanilhaError(f"Nenhum contrato do empreendimento {nomes} encontrado na planilha.")
    fora = len(planilha.contratos) - len(do_loteamento)
    do_loteamento, aplicadas, avisos = _aplicar_correcoes(base, do_loteamento, planilha.contratos)
    planilha = PlanilhaContratos(planilha.parceiros, do_loteamento, planilha.ignorados)
    divergencias = sorted([*comparar(base, planilha), *avisos], key=lambda d: (d.tipo, d.lote))
    backup = base.backup(agora)
    base.substituir_contratos(planilha.parceiros, planilha.contratos, nome_exibido, agora)
    return ResultadoImportacao(
        contratos=len(planilha.contratos),
        parceiros=len(planilha.parceiros),
        ignorados=planilha.ignorados,
        outros_empreendimentos=fora,
        correcoes_aplicadas=aplicadas,
        divergencias=divergencias,
        backup=backup,
    )


__all__ = [
    "Divergencia",
    "PlanilhaContratos",
    "ResultadoImportacao",
    "comparar",
    "importar_contratos",
    "ler_planilha",
    "montar_endereco",
]
