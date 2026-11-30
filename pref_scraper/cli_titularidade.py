"""Comandos `pref-scraper titularidade ...`: controle da troca de titularidade do IPTU."""

import collections
import webbrowser
from datetime import date, datetime
from pathlib import Path

import typer

from pref_scraper import ui
from pref_scraper.cli_comum import Contagem, iniciar, pasta_temporaria, plural, uso_incorreto
from pref_scraper.painel.servidor import Painel, criar_servidor, novo_token
from pref_scraper.planilha import PlanilhaError
from pref_scraper.scraper_service import ScraperService
from pref_scraper.titularidade.base import Base
from pref_scraper.titularidade.caminhos import base_padrao, config_padrao, pasta_dados, remessas_padrao
from pref_scraper.titularidade.configuracao import ConfiguracaoError, carregar, carregar_vendas
from pref_scraper.titularidade.importacao import importar_contratos
from pref_scraper.titularidade.lotes import normalizar_codigo_lote
from pref_scraper.titularidade.migracao import EMPREENDIMENTO_PADRAO
from pref_scraper.titularidade.migracao import migrar as migrar_planilhas
from pref_scraper.titularidade.relatorio import gravar_relatorio, montar_linhas
from pref_scraper.titularidade.servico import (
    DadosAntigosError,
    EnvioInvalidoError,
    ResultadoVendas,
    Servico,
    cancelar_remessa,
    registrar_envio,
)
from pref_scraper.titularidade.vendas import VendasError, buscar_csv

app = typer.Typer(help="Troca de titularidade do IPTU dos lotes vendidos.", no_args_is_help=True)

OPCAO_BASE = typer.Option(
    None, "--base", help="Caminho do banco SQLite (padrão: Documentos/pref-scraper/titularidade.db)"
)


OPCAO_CONFIG = typer.Option(None, "--config", help="Arquivo .toml com os dados da empresa")
OPCAO_VISIVEL = typer.Option(False, "--visivel", help="Abre o Chrome visível e o mantém aberto (debug)")


def criar_portal(visivel: bool, pasta: str) -> ScraperService:
    return ScraperService(pasta, headless=not visivel)


def _abrir(base: Path | None) -> Base:
    return Base.abrir(base or base_padrao())


def _listar_divergencias(divergencias) -> None:
    for d in divergencias:
        ui.resultado("-", d.lote, d.tipo, d.detalhe)


@app.command("migrar")
def migrar(
    cadastro: Path = typer.Option(..., "--cadastro", help="Planilha com a aba Dados (lote, inscrição)"),
    controle: Path = typer.Option(
        ..., "--controle", help="Planilha de controle (abas Pendentes e Concluidos) ou CSV dos pendentes"
    ),
    concluidos: Path | None = typer.Option(
        None, "--concluidos", help="CSV dos lotes concluídos (obrigatório se o controle for CSV)"
    ),
    empreendimento: str = typer.Option(EMPREENDIMENTO_PADRAO, "--empreendimento", help="Nome no sistema"),
    base: Path | None = OPCAO_BASE,
):
    """Carga inicial, uma única vez: lotes, envios, datas e observações (Excel ou CSV)."""
    iniciar("titularidade migrar", [("Cadastro", str(cadastro)), ("Controle", str(controle))])
    banco = _abrir(base)
    try:
        r = migrar_planilhas(banco, cadastro, controle, empreendimento, datetime.now(), concluidos)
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
    arquivo: Path = typer.Option(
        ..., "--arquivo", "-a", help="Excel do sistema (Sheet1 e Parceiros) ou CSV de contratos"
    ),
    parceiros: Path | None = typer.Option(
        None, "--parceiros", help="Exportação de parceiros (.xlsx/.csv); obrigatória com CSV de contratos"
    ),
    base: Path | None = OPCAO_BASE,
):
    """Importa contratos e parceiros; nunca mexe em envios nem em consultas ao portal."""
    iniciar("titularidade importar", [("Arquivo", str(arquivo))])
    banco = _abrir(base)
    try:
        r = importar_contratos(banco, arquivo, parceiros, arquivo.name, datetime.now())
    except PlanilhaError as e:
        uso_incorreto(str(e))
    finally:
        banco.fechar()

    _listar_divergencias(r.divergencias)
    ui.aviso("*", f"Backup: {r.backup.name}")
    ui.aviso(
        "*",
        f"{plural(r.contratos, 'contrato', 'contratos')} e "
        f"{plural(r.parceiros, 'parceiro', 'parceiros')} importados; "
        f"{r.ignorados} fora das situações elegíveis; "
        f"{r.outros_empreendimentos} de outros empreendimentos; "
        f"{plural(r.correcoes_aplicadas, 'correção de lote aplicada', 'correções de lote aplicadas')}; "
        f"{plural(len(r.divergencias), 'divergência', 'divergências')}",
    )


@app.command("corrigir-lote")
def corrigir_lote(
    contrato: str | None = typer.Option(None, "--contrato", "-c", help="Número do contrato"),
    lote: str | None = typer.Option(None, "--lote", "-l", help="Lote certo (ex.: J16)"),
    motivo: str = typer.Option("", "--motivo", help="Por que o sistema está errado (opcional)"),
    remover: bool = typer.Option(False, "--remover", help="Remove a correção do contrato"),
    listar: bool = typer.Option(False, "--listar", help="Mostra as correções cadastradas"),
    base: Path | None = OPCAO_BASE,
):
    """Corrige o lote de um contrato que o sistema da empresa exporta errado (vale em toda importação)."""
    iniciar("titularidade corrigir-lote", [])
    if not listar and not contrato:
        uso_incorreto("Informe --contrato (e --lote, ou --remover). Para ver as correções, use --listar.")
    banco = _abrir(base)
    try:
        if listar:
            for c in banco.correcoes():
                ui.resultado("+", c.contrato, c.lote, c.motivo or "sem motivo informado")
            ui.aviso("*", f"{plural(len(banco.correcoes()), 'correção', 'correções')}")
        elif remover:
            achou = banco.remover_correcao(contrato.strip())
            resultado = "correção removida" if achou else "não havia correção"
            ui.aviso("+" if achou else "!", f"Contrato {contrato}: {resultado}")
        else:
            if not lote:
                uso_incorreto("Informe o lote certo com --lote (ex.: --lote J16).")
            try:
                codigo = normalizar_codigo_lote(lote)
            except ValueError as e:
                uso_incorreto(str(e))
            banco.salvar_correcao(contrato.strip(), codigo, motivo.strip(), datetime.now())
            ui.aviso("+", f"Contrato {contrato.strip()} agora vale no lote {codigo} (em toda importação)")
    finally:
        banco.fechar()


@app.command("ignorar")
def ignorar(
    lote: str | None = typer.Option(None, "--lote", "-l", help="Lote a ignorar (ex.: B07)"),
    empreendimento: str = typer.Option("Jardim dos Lagos", "--empreendimento", "-e", help="Nome na base"),
    motivo: str = typer.Option("", "--motivo", help="Por que ignorar (ex.: unificado ao B12)"),
    remover: bool = typer.Option(False, "--remover", help="Volta a acompanhar o lote"),
    listar: bool = typer.Option(False, "--listar", help="Mostra os lotes ignorados"),
    base: Path | None = OPCAO_BASE,
):
    """Tira um lote do acompanhamento (ex.: lotes unificados): ele aparece como 'ignorado' e não gera nada."""
    iniciar("titularidade ignorar", [])
    if not listar and not lote:
        uso_incorreto("Informe --lote (e --motivo, ou --remover). Para ver os ignorados, use --listar.")
    banco = _abrir(base)
    try:
        if listar:
            itens = banco.lotes_ignorados()
            for emp, cod, mot in itens:
                ui.resultado("+", cod, emp, mot or "sem motivo informado")
            ui.aviso("*", plural(len(itens), "lote ignorado", "lotes ignorados"))
            return
        try:
            codigo = normalizar_codigo_lote(lote)
        except ValueError as e:
            uso_incorreto(str(e))
        if remover:
            achou = banco.deixar_de_ignorar_lote(empreendimento, codigo)
            resultado = "volta a ser acompanhado" if achou else "não estava ignorado"
            ui.aviso("+" if achou else "!", f"Lote {codigo}: {resultado}")
        else:
            if not motivo.strip():
                uso_incorreto("Informe o motivo com --motivo (ex.: --motivo 'unificado ao B12').")
            banco.ignorar_lote(empreendimento, codigo, motivo.strip())
            ui.aviso("+", f"Lote {codigo} ignorado: {motivo.strip()}")
    finally:
        banco.fechar()


@app.command("cessao")
def cessao(
    lote: str | None = typer.Option(None, "--lote", "-l", help="Lote com a cessão conferida (ex.: B33)"),
    empreendimento: str = typer.Option("Jardim dos Lagos", "--empreendimento", "-e", help="Nome na base"),
    cedente: str = typer.Option(
        "", "--cedente", help="Nome do cedente como está no portal (padrão: dono atual)"
    ),
    motivo: str = typer.Option("", "--motivo", help="Anotação (ex.: cessão para o novo comprador)"),
    remover: bool = typer.Option(False, "--remover", help="Volta a tratar como possível cessão"),
    listar: bool = typer.Option(False, "--listar", help="Mostra as cessões confirmadas"),
    base: Path | None = OPCAO_BASE,
):
    """Confirma uma cessão conferida: enquanto o portal seguir no cedente, o lote é uma troca comum."""
    iniciar("titularidade cessao", [])
    if not listar and not lote:
        uso_incorreto("Informe --lote (e --cedente, ou --remover). Para ver as cessões, use --listar.")
    banco = _abrir(base)
    try:
        if listar:
            itens = banco.cessoes_confirmadas()
            for emp, cod, ced, mot in itens:
                ui.resultado("+", cod, emp, f"cedente: {ced}" + (f" ({mot})" if mot else ""))
            ui.aviso("*", plural(len(itens), "cessão confirmada", "cessões confirmadas"))
            return
        try:
            codigo = normalizar_codigo_lote(lote)
        except ValueError as e:
            uso_incorreto(str(e))
        if remover:
            achou = banco.deixar_de_confirmar_cessao(empreendimento, codigo)
            resultado = "volta a ser possível cessão" if achou else "não tinha cessão confirmada"
            ui.aviso("+" if achou else "!", f"Lote {codigo}: {resultado}")
            return
        nome = cedente.strip()
        if not nome:
            chave = (empreendimento, codigo)
            consulta = banco.ultima_consulta_valida(
                next(
                    (x.inscricao for x in banco.lotes() if (x.empreendimento, x.lote) == chave),
                    "",
                )
            )
            nome = consulta.dono.nome if consulta and consulta.dono else ""
        if not nome:
            uso_incorreto("Sem consulta do lote: informe o cedente com --cedente.")
        banco.confirmar_cessao(empreendimento, codigo, nome, motivo.strip())
        ui.aviso("+", f"Lote {codigo}: cessão confirmada (cedente: {nome})")
    finally:
        banco.fechar()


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
        servico = Servico(banco, empresa)
        contagem = Contagem()

        def mostrar(lote, ok, detalhe):
            ui.resultado("+" if ok else "!", lote.inscricao, lote.lote, detalhe)

        with pasta_temporaria() as temporaria, criar_portal(visivel, temporaria) as portal:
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
        servico = Servico(banco, empresa)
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


def _atualizar_vendas(servico: Servico, config) -> ResultadoVendas | None:
    """Atualiza os lotes à venda quando [vendas] existe. Falha de leitura é uso incorreto (não segue)."""
    try:
        vendas = carregar_vendas(config or config_padrao())
        if vendas is None:
            return None
        return servico.atualizar_vendas(vendas, buscar_csv)
    except (ConfiguracaoError, VendasError) as e:
        uso_incorreto(str(e))


def _mostrar_vendas(r) -> None:
    ui.aviso("+", f"{plural(r.a_venda, 'lote à venda', 'lotes à venda')} na planilha")
    for codigo in r.com_contrato:
        ui.aviso("!", f"{codigo}: à venda, mas com contrato ativo: revisão (tirar o IPTU do nome do cliente)")


@app.command("vendas")
def vendas(
    base: Path | None = OPCAO_BASE,
    config: Path | None = OPCAO_CONFIG,
):
    """Lê a planilha de vendas e marca para revisão o lote à venda que ainda tem contrato ativo."""
    iniciar("titularidade vendas", [])
    try:
        empresa = carregar(config or config_padrao())
        if carregar_vendas(config or config_padrao()) is None:
            uso_incorreto("Falta a seção [vendas] (planilha_id, aba, empreendimento) no titularidade.toml.")
    except ConfiguracaoError as e:
        uso_incorreto(str(e))
    banco = _abrir(base)
    try:
        if not banco.lotes():
            uso_incorreto("A base está vazia. Rode 'titularidade migrar' antes.")
        _mostrar_vendas(_atualizar_vendas(Servico(banco, empresa), config))
    finally:
        banco.fechar()


@app.command("gerar")
def gerar(
    pasta: Path | None = typer.Option(
        None, "--pasta", "-p", help="Pasta do PDF (padrão: Documentos/pref-scraper/remessas)"
    ),
    aceitar_dados_antigos: bool = typer.Option(
        False, "--aceitar-dados-antigos", help="Gera mesmo com a importação de contratos com mais de 7 dias"
    ),
    visivel: bool = OPCAO_VISIVEL,
    base: Path | None = OPCAO_BASE,
    config: Path | None = OPCAO_CONFIG,
):
    """Reconsulta os lotes aptos no portal e cria a remessa com o PDF (uma página por lote)."""
    iniciar("titularidade gerar", [("Pasta", str(pasta or remessas_padrao()))])
    try:
        empresa = carregar(config or config_padrao())
    except ConfiguracaoError as e:
        uso_incorreto(str(e))

    banco = _abrir(base)
    try:
        if not banco.lotes():
            uso_incorreto("A base está vazia. Rode 'titularidade migrar' antes de gerar.")
        servico = Servico(banco, empresa)
        hoje = datetime.now().date()
        resultado_vendas = _atualizar_vendas(servico, config)  # lote que voltou para a venda não entra
        if resultado_vendas:
            _mostrar_vendas(resultado_vendas)

        def mostrar(lote, ok, detalhe):
            if not ok:
                ui.resultado("!", lote.inscricao, lote.lote, detalhe)

        try:
            with pasta_temporaria() as temporaria, criar_portal(visivel, temporaria) as portal:
                destino = pasta or remessas_padrao()
                r = servico.gerar(portal, destino, hoje, aceitar_dados_antigos, mostrar)
        except DadosAntigosError as e:
            uso_incorreto(str(e))
    finally:
        banco.fechar()

    for lote in r.incluidos:
        ui.resultado("+", lote.inscricao, lote.lote, "no PDF")
    for lote, numero in r.em_remessa:
        ui.resultado("-", lote.inscricao, lote.lote, f"já na remessa {numero}; falta registrar 'enviado'")
    for lote, c in r.excluidos:
        ui.resultado("-", lote.inscricao, lote.lote, f"{c.situacao.value} na reconsulta; fora do PDF")
    if r.remessa is None:
        ui.aviso("*", "Nenhum lote apto: nada foi gerado.")
        ui.aviso("*", "Rode 'titularidade verificar' antes, para atualizar as situações.")
    else:
        ui.aviso("*", f"Remessa {r.remessa} com {plural(len(r.incluidos), 'lote', 'lotes')}: {r.pdf}")
        ui.aviso("*", f"Ao entregar, rode: titularidade enviado --remessa {r.remessa} --data dd/mm/aaaa")
    contagem = Contagem()
    contagem.ok, contagem.falhas, contagem.ignoradas = len(r.incluidos), len(r.erros), len(r.excluidos)
    contagem.finalizar()


def _data(texto: str) -> date:
    try:
        return datetime.strptime(texto.strip(), "%d/%m/%Y").date()
    except ValueError:
        uso_incorreto(f"Data inválida: {texto!r} (esperado dd/mm/aaaa)")


@app.command("enviado")
def enviado(
    remessa: int = typer.Option(..., "--remessa", "-r", help="Número da remessa"),
    data: str = typer.Option(..., "--data", "-d", help="Data da entrega na prefeitura (dd/mm/aaaa)"),
    exceto: str = typer.Option("", "--exceto", help="Lotes da remessa que não foram entregues (A01,B12)"),
    base: Path | None = OPCAO_BASE,
):
    """Registra a data de entrega de uma remessa impressa."""
    entrega = _data(data)
    iniciar("titularidade enviado", [("Remessa", str(remessa)), ("Data", entrega.strftime("%d/%m/%Y"))])
    banco = _abrir(base)
    try:
        r = registrar_envio(banco, remessa, entrega, exceto.split(","))
    except EnvioInvalidoError as e:
        uso_incorreto(str(e))
    finally:
        banco.fechar()
    for aviso in r.avisos:
        ui.aviso("!", aviso)
    if r.exceto:
        ui.aviso("*", f"Fora da entrega: {', '.join(r.exceto)}")
    registrados = plural(r.enviados, "lote registrado", "lotes registrados")
    ui.aviso("+", f"{registrados} como enviados na remessa {remessa}")


@app.command("cancelar")
def cancelar(
    remessa: int = typer.Option(..., "--remessa", "-r", help="Número da remessa a cancelar"),
    pasta: Path | None = typer.Option(
        None, "--pasta", "-p", help="Pasta dos PDFs (padrão: Documentos/pref-scraper/remessas)"
    ),
    sim: bool = typer.Option(False, "--sim", help="Não pede confirmação"),
    base: Path | None = OPCAO_BASE,
):
    """Cancela uma remessa que ainda não foi entregue: os lotes voltam a poder entrar em outra.

    O PDF não é apagado: é renomeado para remessa-N-cancelada-<data>.pdf.
    """
    iniciar("titularidade cancelar", [("Remessa", str(remessa))])
    pergunta = f"Cancelar a remessa {remessa}? Os lotes dela voltam a poder entrar em outra."
    if not sim and not typer.confirm(pergunta):
        raise typer.Exit(1)
    banco = _abrir(base)
    try:
        guardado = cancelar_remessa(banco, remessa, pasta or remessas_padrao(), datetime.now())
    except EnvioInvalidoError as e:
        uso_incorreto(str(e))
    finally:
        banco.fechar()
    ui.aviso("+", f"Remessa {remessa} cancelada; os lotes dela voltaram a poder entrar em outra remessa")
    if guardado:
        ui.aviso("*", f"PDF guardado como {guardado.name}")


def painel(
    porta: int = typer.Option(8765, "--porta", min=1024, max=65535, help="Porta local do painel"),
    sem_abrir: bool = typer.Option(False, "--sem-abrir", help="Não abre o navegador sozinho"),
    pasta: Path | None = typer.Option(None, "--pasta", "-p", help="Pasta dos PDFs (padrão: a das remessas)"),
    visivel: bool = OPCAO_VISIVEL,
    base: Path | None = OPCAO_BASE,
    config: Path | None = OPCAO_CONFIG,
    admin: bool = typer.Option(
        False, "--admin", help="Modo administrador: libera a aba Dados (carga, contratos, correções)"
    ),
):
    """Abre o painel no navegador (só neste computador): consultas, documentos, planilhas e titularidade."""
    iniciar("painel", [("Porta", str(porta)), ("Modo", "administrador" if admin else "usuário")])
    empresa, config_erro, vendas_config = None, "", None
    try:
        empresa = carregar(config or config_padrao())
        vendas_config = carregar_vendas(config or config_padrao())
    except ConfiguracaoError as e:
        empresa = None  # [vendas] inválida também bloqueia: a regra do lote à venda não pode ficar desligada
        config_erro = str(e)
        ui.aviso("!", "Sem os dados da empresa, o painel não gera o requerimento da titularidade.")
        ui.aviso("*", config_erro)

    token = novo_token()
    servico = Painel(
        base or base_padrao(),
        empresa,
        criar_portal,
        pasta or remessas_padrao(),
        token,
        visivel,
        pasta_saida=pasta_dados(),
        config_erro=config_erro,
        admin=admin,
        vendas=vendas_config,
        buscar_vendas=buscar_csv,
    )
    try:
        servidor = criar_servidor(servico, porta)
    except OSError:
        servico.fechar()
        uso_incorreto(f"Não foi possível usar a porta {porta} (já em uso?). Tente outra com --porta.")

    url = f"http://127.0.0.1:{servidor.server_address[1]}/?t={token}"
    ui.aviso("+", f"Painel em {url}")
    ui.aviso("*", "Só este computador acessa. Para encerrar, pressione Ctrl+C.")
    if not sem_abrir:
        webbrowser.open(url)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        if servico.tarefas.estado()["situacao"] == "rodando":
            ui.aviso("!", "Havia uma tarefa em andamento: ela foi interrompida. Rode de novo para retomar.")
    finally:
        servidor.server_close()
        servico.fechar()


app.command("painel")(painel)  # também é o comando principal `pref-scraper painel` (ver cli.py)
