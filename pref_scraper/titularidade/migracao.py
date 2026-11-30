"""Carga inicial: cadastro (lote, inscrição, matrícula) e planilha de controle (envios, observações)."""

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from pref_scraper.planilha import PlanilhaError, ler_tabela
from pref_scraper.titularidade.base import Base, LoteCadastro
from pref_scraper.titularidade.importacao import Divergencia, texto_celula
from pref_scraper.titularidade.lotes import completar_inscricao

EMPREENDIMENTO_PADRAO = "Jardim dos Lagos"


@dataclass
class ResultadoMigracao:
    lotes: int = 0
    concluidos: int = 0
    envios_pendentes: int = 0
    envios_concluidos: int = 0
    remessas: int = 0
    divergencias: list[Divergencia] = field(default_factory=list)


def _aba(arquivo: Path, aba: str, colunas: list[str]) -> pd.DataFrame:
    df = ler_tabela(arquivo, aba, dtype=object)
    df.columns = [str(c).strip() for c in df.columns]
    # o nome da coluna pode vir com acento estragado; compara só o começo ("Obs:", "Enviado Prefeitura")
    achadas = {}
    for alvo in colunas:
        achada = next((c for c in df.columns if c.lower().startswith(alvo.lower())), None)
        if achada is None:
            disponiveis = ", ".join(df.columns)
            raise PlanilhaError(f"Coluna '{alvo}' não encontrada na aba '{aba}'. Colunas: {disponiveis}")
        achadas[achada] = alvo
    return df.rename(columns=achadas)


def _data(valor) -> date | None:
    if texto_celula(valor) == "":
        return None
    if isinstance(valor, datetime | pd.Timestamp):
        return valor.date()
    if isinstance(valor, date):
        return valor
    try:
        texto = str(valor).strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}", texto):
            return datetime.fromisoformat(texto[:10]).date()
        return datetime.strptime(texto, "%d/%m/%Y").date()
    except ValueError as e:
        raise PlanilhaError(f"Data de envio inválida: {valor!r}") from e


_COMBINADO = re.compile(r"^([A-Z])(\d+)-(\d+)$")


def _expandir(codigo: str) -> list[str]:
    """'I25-26' -> ['I25', 'I26']. Código simples devolve []."""
    m = _COMBINADO.match(codigo)
    if not m:
        return []
    quadra, ini, fim = m.group(1), int(m.group(2)), int(m.group(3))
    if fim < ini:
        return []
    return [f"{quadra}{n:02d}" for n in range(ini, fim + 1)]


def _inscricao(valor, lote: str, onde: str) -> str:
    try:
        return completar_inscricao(texto_celula(valor))
    except ValueError as e:
        raise PlanilhaError(f"Inscrição inválida no lote {lote} ({onde}): {texto_celula(valor)!r}") from e


def migrar(
    base: Base, arquivo_cadastro, arquivo_controle, empreendimento: str, agora: datetime, concluidos=None
) -> ResultadoMigracao:
    """Cadastro e controle em Excel (abas Dados, Pendentes e Concluidos) ou em CSV/TXT, um arquivo por aba.

    Com o controle em CSV ele vale como a aba Pendentes e `concluidos` é o arquivo da aba Concluidos.
    """
    if base.tem_remessas() or base.lotes():
        raise PlanilhaError("A migração já foi feita nesta base (há lotes ou remessas); roda uma única vez.")

    controle = Path(arquivo_controle)
    if concluidos is None and controle.suffix.lower() in (".csv", ".txt"):
        raise PlanilhaError("Com o controle em CSV, envie também o arquivo dos lotes concluídos.")
    arquivo_concluidos = Path(concluidos) if concluidos is not None else controle

    cadastro = _aba(Path(arquivo_cadastro), "Dados", ["Lote", "Inscrição", "Matricula"])
    pendentes = _aba(controle, "Pendentes", ["Lote", "Numero", "Enviado Prefeitura", "Obs:"])
    concluidos = _aba(arquivo_concluidos, "Concluidos", ["Lote", "Numero", "Enviado Prefeitura"])

    resultado = ResultadoMigracao()
    lotes: dict[str, LoteCadastro] = {}
    for _, r in cadastro.iterrows():
        codigo = texto_celula(r["Lote"])
        if codigo:
            inscricao = _inscricao(r["Inscrição"], codigo, "cadastro")
            lotes[codigo] = LoteCadastro(inscricao, empreendimento, codigo, texto_celula(r["Matricula"]))

    envios: dict[date, list[str]] = {}  # data -> inscrições
    for df, concluido in ((pendentes, False), (concluidos, True)):
        for _, r in df.iterrows():
            codigo = texto_celula(r["Lote"])
            if not codigo:
                continue
            obs = texto_celula(r["Obs:"]) if "Obs:" in df.columns else ""
            data = _data(r["Enviado Prefeitura"])
            combinado = _expandir(codigo)
            codigos = combinado or [codigo]
            origem = "planilha de controle"
            inscricao_controle = None if combinado else _inscricao(r["Numero"], codigo, origem)

            if combinado:
                faltam = [c for c in codigos if c not in lotes]
                tipo = "lote combinado sem cadastro" if faltam else "lote combinado"
                detalhe = "na planilha de controle os lotes vêm juntos: " + ", ".join(codigos)
                resultado.divergencias.append(Divergencia(tipo, codigo, detalhe))
                codigos = [c for c in codigos if c in lotes]
            elif codigo not in lotes:
                lotes[codigo] = LoteCadastro(inscricao_controle, empreendimento, codigo)
                resultado.divergencias.append(
                    Divergencia("lote fora do cadastro", codigo, "só existe na planilha de controle")
                )
            elif lotes[codigo].inscricao != inscricao_controle:
                detalhe = "cadastro e planilha de controle diferem; vale o cadastro"
                resultado.divergencias.append(Divergencia("inscrição divergente", codigo, detalhe))

            for c in codigos:
                if obs:
                    lotes[c] = LoteCadastro(lotes[c].inscricao, empreendimento, c, lotes[c].matricula, obs)
                if data:
                    envios.setdefault(data, []).append(lotes[c].inscricao)
            if concluido:
                resultado.concluidos += 1
            if data:  # uma linha da planilha conta como um envio, como no total de origem
                if concluido:
                    resultado.envios_concluidos += 1
                else:
                    resultado.envios_pendentes += 1
            elif concluido:
                resultado.divergencias.append(Divergencia("concluído sem data de envio", codigo, ""))

    por_inscricao: dict[str, list[str]] = {}
    for item in lotes.values():
        por_inscricao.setdefault(item.inscricao, []).append(item.lote)
    repetidas = {i: c for i, c in por_inscricao.items() if len(c) > 1}
    if repetidas:  # gravar sobrescreveria um lote com outro em silêncio
        detalhe = "; ".join(f"{i} em {', '.join(c)}" for i, c in repetidas.items())
        raise PlanilhaError(f"Inscrição repetida em mais de um lote: {detalhe}")

    base.salvar_lotes(list(lotes.values()))
    for data in sorted(envios):
        remessa = base.criar_remessa(datetime.combine(data, datetime.min.time()))
        for inscricao in envios[data]:
            base.registrar_requerimento(remessa, inscricao, {"origem": "migração"})
        base.registrar_entrega(remessa, data)
        resultado.remessas += 1

    resultado.lotes = len(lotes)
    resultado.divergencias.sort(key=lambda d: (d.tipo, d.lote))
    return resultado
