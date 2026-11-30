"""Comandos `pref-scraper titularidade ...`: controle da troca de titularidade do IPTU."""

from datetime import datetime
from pathlib import Path

import typer

from pref_scraper import ui
from pref_scraper.cli_comum import iniciar, plural, uso_incorreto
from pref_scraper.planilha import PlanilhaError
from pref_scraper.titularidade.base import Base
from pref_scraper.titularidade.importacao import comparar, ler_planilha
from pref_scraper.titularidade.migracao import migrar as migrar_planilhas

app = typer.Typer(help="Troca de titularidade do IPTU dos lotes vendidos.", no_args_is_help=True)

EMPREENDIMENTO_PADRAO = "Jardim dos Lagos"


def base_padrao() -> Path:
    return Path.home() / "Documents" / "pref-scraper" / "titularidade.db"


OPCAO_BASE = typer.Option(
    None, "--base", help="Caminho do banco SQLite (padrão: Documentos\\pref-scraper\\titularidade.db)"
)


def _abrir(base: Path | None) -> Base:
    return Base.abrir(base or base_padrao())


def _listar_divergencias(divergencias) -> None:
    for d in divergencias:
        ui.resultado("-", d.lote, d.tipo, d.detalhe)


@app.command("migrar")
def migrar(
    cadastro: Path = typer.Option(..., "--cadastro", help="Planilha com a aba Dados (lote, inscrição)"),
    controle: Path = typer.Option(..., "--controle", help="Planilha de controle (Pendentes e Concluidos)"),
    empreendimento: str = typer.Option(EMPREENDIMENTO_PADRAO, "--empreendimento", help="Nome no sistema"),
    base: Path | None = OPCAO_BASE,
):
    """Carga inicial, uma única vez: lotes, envios, datas e observações das planilhas atuais."""
    iniciar("titularidade migrar", [("Cadastro", str(cadastro)), ("Controle", str(controle))])
    banco = _abrir(base)
    try:
        r = migrar_planilhas(banco, cadastro, controle, empreendimento, datetime.now())
    except PlanilhaError as e:
        uso_incorreto(str(e))
    finally:
        banco.fechar()
    _listar_divergencias(r.divergencias)
    ui.aviso(
        "*",
        f"{plural(r.lotes, 'lote', 'lotes')}, {plural(r.concluidos, 'concluído', 'concluídos')}, "
        f"{plural(r.envios_pendentes + r.envios_concluidos, 'envio', 'envios')} "
        f"({r.envios_pendentes} de pendentes, {r.envios_concluidos} de concluídos) "
        f"em {plural(r.remessas, 'remessa', 'remessas')}",
    )
    ui.aviso("*", f"{plural(len(r.divergencias), 'divergência', 'divergências')} para conferir")


@app.command("importar")
def importar(
    arquivo: Path = typer.Option(..., "--arquivo", "-a", help="Excel colado do sistema (Sheet1 e Parceiros)"),
    parceiros: Path | None = typer.Option(
        None, "--parceiros", help="Exportação de parceiros mais recente (substitui a aba Parceiros)"
    ),
    base: Path | None = OPCAO_BASE,
):
    """Importa contratos e parceiros; nunca mexe em envios nem em consultas ao portal."""
    iniciar("titularidade importar", [("Arquivo", str(arquivo))])
    try:
        planilha = ler_planilha(arquivo, parceiros)
    except PlanilhaError as e:
        uso_incorreto(str(e))

    banco = _abrir(base)
    try:
        if not banco.lotes():
            uso_incorreto("A base está vazia. Rode 'titularidade migrar' antes de importar.")
        divergencias = comparar(banco, planilha)
        agora = datetime.now()
        backup = banco.backup(agora)
        banco.substituir_contratos(planilha.parceiros, planilha.contratos, arquivo.name, agora)
    finally:
        banco.fechar()

    _listar_divergencias(divergencias)
    ui.aviso("*", f"Backup: {backup.name}")
    ui.aviso(
        "*",
        f"{plural(len(planilha.contratos), 'contrato', 'contratos')} e "
        f"{plural(len(planilha.parceiros), 'parceiro', 'parceiros')} importados; "
        f"{planilha.ignorados} fora das situações elegíveis; "
        f"{plural(len(divergencias), 'divergência', 'divergências')}",
    )
