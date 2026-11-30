"""Relatório Excel só para consulta: um resumo e uma aba por situação."""

from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from pref_scraper.titularidade.regras import Situacao
from pref_scraper.titularidade.servico import Servico

CABECALHO = [
    "Lote", "Inscrição", "Cliente", "Situação", "Proprietário no portal", "Dívida vencida",
    "Enviado em", "Dias desde o envio", "Alerta", "Motivos", "Observação", "Consultado em",
    "Erro na última consulta",
]  # fmt: skip

ORDEM = [
    Situacao.APTO, Situacao.RETORNO, Situacao.VENCIDO, Situacao.AGUARDANDO, Situacao.REVISAO,
    Situacao.NAO_VERIFICADO, Situacao.DISPONIVEL, Situacao.CONCLUIDO, Situacao.IGNORADO,
]  # fmt: skip


@dataclass(frozen=True)
class LinhaRelatorio:
    lote: str
    inscricao: str
    cliente: str
    situacao: str
    proprietario: str
    divida_vencida: str
    enviado_em: date | None
    dias_desde_envio: int | None
    alerta: str
    motivos: str
    observacao: str
    consultado_em: date | None
    erro: str


def montar_linhas(servico: Servico, hoje: date) -> list[LinhaRelatorio]:
    base = servico.base
    linhas = []
    for lote in base.lotes():
        c = servico.classificar_lote(lote, hoje)
        contratos = base.contratos_do_lote(lote.empreendimento, lote.lote)
        consulta = base.ultima_consulta_valida(lote.inscricao)
        envio = base.envio_do_lote(lote.inscricao)
        consultado = base.consultado_em(lote.inscricao)
        linhas.append(
            LinhaRelatorio(
                lote=lote.lote,
                inscricao=lote.inscricao,
                cliente=" / ".join(x.cliente.nome for x in contratos),
                situacao=c.situacao.value,
                proprietario=consulta.proprietario.nome if consulta else "",
                divida_vencida="" if consulta is None else ("sim" if consulta.divida_vencida else "não"),
                enviado_em=envio.data if envio else None,
                dias_desde_envio=c.dias_desde_envio,
                alerta="dívida vencida após o envio" if c.alerta_divida else "",
                motivos="; ".join(c.motivos),
                observacao=lote.observacao,
                consultado_em=consultado.date() if consultado else None,
                erro=base.ultimo_erro(lote.inscricao) or "",
            )
        )
    return linhas


def _valores(x: LinhaRelatorio) -> list:
    return [
        x.lote, x.inscricao, x.cliente, x.situacao, x.proprietario, x.divida_vencida, x.enviado_em,
        x.dias_desde_envio, x.alerta, x.motivos, x.observacao, x.consultado_em, x.erro,
    ]  # fmt: skip


def gravar_relatorio(linhas: list[LinhaRelatorio], destino, hoje: date) -> Path:
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    resumo = wb.active
    resumo.title = "Resumo"
    resumo.append(["Situação", "Lotes"])
    contagem = Counter(x.situacao for x in linhas)
    for situacao in ORDEM:
        if contagem[situacao.value]:
            resumo.append([situacao.value, contagem[situacao.value]])
    resumo.append(["Total", len(linhas)])
    resumo.append([])
    resumo.append([f"Gerado em {hoje:%d/%m/%Y}. Somente consulta: o controle está na base."])
    _formatar(resumo, [18, 10])

    for situacao in ORDEM:
        da_situacao = [x for x in linhas if x.situacao == situacao.value]
        if not da_situacao:
            continue
        ws = wb.create_sheet(situacao.value.capitalize())
        ws.append(CABECALHO)
        for x in da_situacao:
            ws.append(_valores(x))
        for linha in ws.iter_rows(min_row=2):
            linha[1].number_format = "@"  # inscrição é texto: preserva os zeros
            for celula in (linha[6], linha[11]):
                celula.number_format = "DD/MM/YYYY"
        _formatar(ws, [7, 18, 32, 14, 32, 14, 12, 12, 28, 40, 30, 13, 30])
    wb.save(destino)
    return destino


def _formatar(ws, larguras: list[int]):
    for celula in ws[1]:
        celula.font = Font(bold=True)
    for i, largura in enumerate(larguras, 1):
        ws.column_dimensions[get_column_letter(i)].width = largura
    ws.freeze_panes = "A2"
