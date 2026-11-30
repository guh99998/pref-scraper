"""Lotes à venda (LIVRE/RESERVADO) lidos da planilha Google de vendas ('qualquer pessoa com o link')."""

import csv
import io
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

from pref_scraper.titularidade.lotes import normalizar_codigo_lote
from pref_scraper.titularidade.regras import normalizar_nome

A_VENDA = {"livre": "LIVRE", "reservado": "RESERVADO"}
NAO_A_VENDA = {"vendido"}
TIMEOUT_SEGUNDOS = 30
LIMITE_BYTES = 5_000_000
_ID = re.compile(r"[A-Za-z0-9_-]{20,}")
_COLUNAS = ("status", "quadra", "lote")


class VendasError(Exception):
    """Planilha de vendas ilegível ou inalcançável (mensagem pronta para o usuário). Nada é gravado."""


def url_csv(planilha_id: str, aba: str) -> str:
    if not _ID.fullmatch(planilha_id or ""):
        raise VendasError("Identificador da planilha de vendas inválido: confira 'planilha_id' em [vendas].")
    consulta = urllib.parse.urlencode({"tqx": "out:csv", "sheet": aba})
    return f"https://docs.google.com/spreadsheets/d/{planilha_id}/gviz/tq?{consulta}"


def buscar_csv(url: str, abrir: Callable = urllib.request.urlopen) -> str:
    if not url.startswith("https://"):
        raise VendasError("A planilha de vendas só pode ser lida por https.")
    try:
        with abrir(url, timeout=TIMEOUT_SEGUNDOS) as resposta:
            bruto = resposta.read(LIMITE_BYTES + 1)
    except (urllib.error.URLError, OSError) as e:
        raise VendasError(
            f"Não foi possível ler a planilha de vendas ({e}). Confira a internet e se ela continua "
            "compartilhada como 'qualquer pessoa com o link'."
        ) from e
    if len(bruto) > LIMITE_BYTES:
        raise VendasError("A planilha de vendas veio grande demais; confira a aba configurada.")
    return bruto.decode("utf-8-sig", errors="replace")


def ler_vendas(texto: str) -> dict[str, str]:
    """CSV da planilha -> {código do lote: LIVRE|RESERVADO}. Qualquer dúvida levanta VendasError."""
    if re.match(r"\s*<(!doctype|html)", texto, re.IGNORECASE):
        raise VendasError(
            "A resposta não é um CSV (provavelmente a página de login do Google): "
            "a planilha precisa estar compartilhada como 'qualquer pessoa com o link'."
        )
    linhas = list(csv.reader(io.StringIO(texto)))
    for i, linha in enumerate(linhas):
        nomes = [normalizar_nome(c) for c in linha]
        if nomes and nomes[0] == "status" and "quadra" in nomes:
            quadra = nomes.index("quadra")
            # o Google devolve em branco o título de algumas colunas: o lote é a coluna ao lado da quadra
            lote = nomes.index("lote") if "lote" in nomes else quadra + 1
            posicao = {"status": 0, "quadra": quadra, "lote": lote}
            topo, corpo = linhas[:i], linhas[i + 1 :]
            break
    else:
        raise VendasError("Cabeçalho (Status, Quadra, Lote) não encontrado na planilha de vendas.")

    def celula(linha, coluna):
        indice = posicao[coluna]
        return linha[indice].strip() if indice < len(linha) else ""

    vendas: dict[str, str] = {}
    vistos: set[str] = set()
    for linha in corpo:
        status, quadra, numero = celula(linha, "status"), celula(linha, "quadra"), celula(linha, "lote")
        if not (quadra or numero):
            continue
        chave = normalizar_nome(status)
        if chave not in A_VENDA and chave not in NAO_A_VENDA:
            raise VendasError(
                f"Status desconhecido na planilha de vendas: {status!r} (lote {quadra}{numero})."
            )
        try:
            codigo = normalizar_codigo_lote(f"{quadra}{numero}")
        except ValueError:
            raise VendasError(
                f"Linha com lote inválido na planilha de vendas: quadra {quadra!r}, lote {numero!r}."
            ) from None
        if codigo in vistos:
            raise VendasError(f"Lote {codigo} aparece mais de uma vez na planilha de vendas.")
        vistos.add(codigo)
        if chave in A_VENDA:
            vendas[codigo] = A_VENDA[chave]
    _conferir_totais(topo, vendas)
    return vendas


def _total_no_topo(topo: list[list[str]], rotulo: str) -> int | None:
    for linha in topo:
        if len(linha) > 1 and normalizar_nome(linha[0]) == rotulo and linha[1].strip().isdigit():
            return int(linha[1])
    return None


def _conferir_totais(topo: list[list[str]], vendas: dict[str, str]) -> None:
    """O topo da planilha diz quantos lotes estão livres e reservados.

    Se não bate com as linhas lidas, há linha escondida (filtro) ou o formato mudou: erro.
    """
    for rotulo, status in (("lotes sem reserva", "LIVRE"), ("lotes reservados", "RESERVADO")):
        esperado = _total_no_topo(topo, rotulo)
        lidos = sum(1 for v in vendas.values() if v == status)
        if esperado is not None and esperado != lidos:
            raise VendasError(
                f"O total '{rotulo}' da planilha ({esperado}) não bate com as linhas {status} "
                f"lidas ({lidos}): confira se há linhas escondidas por filtro na aba."
            )
