"""Comandos `pref-scraper titularidade ...`: controle da troca de titularidade do IPTU."""

import collections
import tempfile
from datetime import datetime
from pathlib import Path

import typer

from pref_scraper import ui
from pref_scraper.cli_comum import Contagem, iniciar, plural, uso_incorreto
from pref_scraper.planilha import PlanilhaError
from pref_scraper.scraper_service import ScraperService
from pref_scraper.titularidade.base import Base
from pref_scraper.titularidade.configuracao import ConfiguracaoError, carregar
from pref_scraper.titularidade.importacao import comparar, ler_planilha
from pref_scraper.titularidade.migracao import migrar as migrar_planilhas
from pref_scraper.titularidade.relatorio import gravar_relatorio, montar_linhas
from pref_scraper.titularidade.servico import Servico

app = typer.Typer(help="Troca de titularidade do IPTU dos lotes vendidos.", no_args_is_help=True)

EMPREENDIMENTO_PADRAO = "Jardim dos Lagos"


def base_padrao() -> Path:
    return Path.home() / "Documents" / "pref-scraper" / "titularidade.db"


OPCAO_BASE = typer.Option(
    None, "--base", help="Caminho do banco SQLite (padrão: Documentos\\pref-scraper\\titularidade.db)"
)


def config_padrao() -> Path:
    return Path.home() / "Documents" / "pref-scraper" / "titularidade.toml"


OPCAO_CONFIG = typer.Option(None, "--config", help="Arquivo .toml com os dados da empresa")
OPCAO_VISIVEL = typer.Option(False, "--visivel", help="Abre o Chrome visível e o mantém aberto (debug)")


def criar_portal(visivel: bool) -> ScraperService:
    pasta = tempfile.mkdtemp(prefix="pref-scraper-")  # a verificação não baixa arquivos
    return ScraperService(pasta, headless=not visivel)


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


@app.command("verificar")
def verificar(
    limite: int | None = typer.Option(None, "--limite", min=1, help="Consulta no máximo N lotes"),
    visivel: bool = OPCAO_VISIVEL,
    base: Path | None = OPCAO_BASE,
    config: Path | None = OPCAO_CONFIG,
):
    """Consulta o portal lote a lote e grava o resultado. Retoma de onde parou no mesmo dia."""
    iniciar("titularidade verificar", [("Limite", str(limite or "todos"))])
    try:
        empresa = carregar(config or config_padrao())
    except ConfiguracaoError as e:
        uso_incorreto(str(e))

    banco = _abrir(base)
    try:
        if not banco.lotes():
            uso_incorreto("A base está vazia. Rode 'titularidade migrar' antes de verificar.")
        servico = Servico(banco, empresa.titular)
        contagem = Contagem()

        def mostrar(lote, ok, detalhe):
            ui.resultado("+" if ok else "!", lote.inscricao, lote.lote, detalhe)

        with criar_portal(visivel) as portal:
            resumo = servico.verificar(portal, limite, mostrar)
        contagem.ok, contagem.falhas, contagem.ignoradas = resumo.ok, resumo.erros, resumo.ja_feitos

        hoje = datetime.now().date()
        situacoes = collections.Counter(
            servico.classificar_lote(lote, hoje).situacao.value for lote in banco.lotes()
        )
        for nome, total in sorted(situacoes.items()):
            ui.aviso("*", f"{total:>4}  {nome}")
        if resumo.restantes:
            ui.aviso("*", f"{plural(resumo.restantes, 'restante', 'restantes')}: rode de novo para continuar")
        dias = servico.dias_desde_importacao(hoje)
        if dias is None:
            ui.aviso("!", "Nenhuma importação de contratos ainda: rode 'titularidade importar'.")
        elif dias > 0:
            ui.aviso("*", f"Última importação de contratos há {plural(dias, 'dia', 'dias')}")
    finally:
        banco.fechar()
    contagem.finalizar()


@app.command("relatorio")
def relatorio(
    saida: Path = typer.Option(..., "--saida", "-o", help="Excel de saída (.xlsx), só para consulta"),
    base: Path | None = OPCAO_BASE,
    config: Path | None = OPCAO_CONFIG,
):
    """Gera o Excel com o resumo e uma aba por situação."""
    if saida.suffix.lower() != ".xlsx":
        uso_incorreto(f"Saída deve ser um arquivo .xlsx (recebido: {saida.suffix or 'sem extensão'})")
    iniciar("titularidade relatorio", [("Saída", str(saida))])
    try:
        empresa = carregar(config or config_padrao())
    except ConfiguracaoError as e:
        uso_incorreto(str(e))

    banco = _abrir(base)
    try:
        if not banco.lotes():
            uso_incorreto("A base está vazia. Rode 'titularidade migrar' antes de gerar o relatório.")
        hoje = datetime.now().date()
        servico = Servico(banco, empresa.titular)
        linhas = montar_linhas(servico, hoje)
        try:
            gravar_relatorio(linhas, saida, hoje)
        except PermissionError:
            uso_incorreto(f"Não foi possível gravar {saida}: feche o arquivo se ele estiver aberto no Excel.")
        dias = servico.dias_desde_importacao(hoje)
    finally:
        banco.fechar()
    ui.aviso("+", f"{plural(len(linhas), 'lote', 'lotes')} em {saida}")
    if dias:
        ui.aviso("*", f"Contratos importados há {plural(dias, 'dia', 'dias')}")
