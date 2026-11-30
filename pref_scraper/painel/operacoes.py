"""Consultas e documentos do portal que o painel dispara. O portal vem por parâmetro (testável sem Chrome)."""

from pathlib import Path

from pref_scraper.cli_comum import descrever
from pref_scraper.documentos import Documento
from pref_scraper.relatorio import linha_resultado
from pref_scraper.scraper_service import DocumentoIndisponivel


def consultar_imovel(portal, inscricao: str) -> dict:
    informacoes = portal.obter_informacoes(inscricao)
    dados = portal.dados
    return {
        "inscricao": inscricao,
        "proprietario": informacoes.nome_proprietario,
        "quadra": informacoes.quadra,
        "lote": informacoes.lote,
        "endereco": dados.endereco_completo if dados else "",
        "existe_debito": informacoes.existe_debito,
    }


def gerar_documentos(portal, inscricao: str, docs: list[Documento], ao_gerar) -> list[dict]:
    """Um item por documento (ok, ignorado ou erro). Uma falha não impede os demais.

    `ao_gerar(inscricao, estado, detalhe)` é chamado a cada item, para o andamento da tela.
    """

    def item(doc: Documento | None, estado: str, detalhe: str = "", arquivo: Path | None = None) -> dict:
        ao_gerar(inscricao, estado, detalhe)
        return {
            "inscricao": inscricao,
            "documento": doc.nome if doc else "",
            "estado": estado,
            "detalhe": detalhe,
            "arquivo": arquivo.name if arquivo else None,
        }

    try:
        portal.buscar_imovel(inscricao)
    except Exception as e:
        return [item(None, "erro", descrever(e))]
    linhas = []
    for doc in docs:
        try:
            arquivo = Path(portal.gerar(doc))
        except DocumentoIndisponivel as e:
            linhas.append(item(doc, "ignorado", str(e)))
        except Exception as e:
            linhas.append(item(doc, "erro", descrever(e)))
        else:
            linhas.append(item(doc, "ok", arquivo=arquivo))
    return linhas


def consultar_planilha(portal, inscricoes: list[str], ao_consultar) -> list[dict]:
    """Uma linha por inscrição, no formato do resultados.csv. `ao_consultar(inscricao, ok, detalhe)`."""
    linhas = []
    for inscricao in inscricoes:
        try:
            informacoes = portal.obter_informacoes(inscricao)
        except Exception as e:
            mensagem = descrever(e)
            linhas.append(linha_resultado(inscricao, None, mensagem))
            ao_consultar(inscricao, False, mensagem)
        else:
            linhas.append(linha_resultado(inscricao, informacoes))
            ao_consultar(inscricao, True, informacoes.nome_proprietario)
    return linhas
