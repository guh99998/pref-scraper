from datetime import datetime, timedelta
from pathlib import Path

import openpyxl
import pytest
from typer.testing import CliRunner

from pref_scraper import cli
from pref_scraper.titularidade.base import Base

runner = CliRunner()
EMP = "Loteamento Teste"


def xlsx_contratos(caminho, contratos=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(
        ["Nº contrato", "Situação", "Parceiro/Resp. finan.", "Nome empreendimento", "Unidades do Contrato"]
    )
    for linha in contratos or [["10", "Confirmado", "1", EMP, "QUADRA A LOTE 01"]]:
        ws.append(linha)
    wp = wb.create_sheet("Parceiros")
    wp.append(
        ["Código", "Nome/Razão social do parceiro", "CPF/CNPJ", "RG", "Cidade", "UF", "Telefone 1", "CEP"]
        + ["Logradouro", "Número", "Bairro", "Complemento"]
    )
    wp.append(["1", "Ana Souza", "111.444.777-35", "", "Monte Sião", "MG", "(35)99999-0000", "37580-000",
               "Rua Um", "10", "Centro", ""])
    wb.save(caminho)


def xlsx_cadastro(caminho):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Dados"
    ws.append(["Q", "L", "Lote", "Inscrição", "Matricula"])
    ws.append(["A", "01", "A01", "0001000000000011", "m1"])
    ws.append(["A", "02", "A02", "0001000000000022", "m2"])
    wb.save(caminho)


def xlsx_controle(caminho):
    wb = openpyxl.Workbook()
    wp = wb.active
    wp.title = "Pendentes"
    wp.append(["Lote", "Numero", "Portucale", "Cliente", "Aberto Dívida", "Enviado Prefeitura", "Obs:"])
    wp.append(["A01", "1000000000011", "x", None, None, "2026-09-17", None])
    wc = wb.create_sheet("Concluidos")
    wc.append(["Lote", "Numero", "Cliente", "Enviado Prefeitura"])
    wc.append(["A02", "1000000000022", "x", None])
    wb.save(caminho)


@pytest.fixture
def base_arg(tmp_path):
    return ["--base", str(tmp_path / "pasta" / "t.db")]


def rodar(*args):
    return runner.invoke(cli.app, ["--sem-banner", "titularidade", *args])


def migrar_antes(tmp_path, base_arg):
    cad, ctl = tmp_path / "cad.xlsx", tmp_path / "ctl.xlsx"
    xlsx_cadastro(cad)
    xlsx_controle(ctl)
    return rodar("migrar", "--cadastro", str(cad), "--controle", str(ctl), "--empreendimento", EMP, *base_arg)


def test_migrar_mostra_totais_e_grava(tmp_path, base_arg):
    r = migrar_antes(tmp_path, base_arg)
    assert r.exit_code == 0, r.output
    assert "2 lotes" in r.output and "1 concluído" in r.output and "1 envio" in r.output
    base = Base.abrir(tmp_path / "pasta" / "t.db")
    assert len(base.lotes()) == 2
    base.fechar()


def test_migrar_duas_vezes_e_uso_incorreto(tmp_path, base_arg):
    migrar_antes(tmp_path, base_arg)
    r = migrar_antes(tmp_path, base_arg)
    assert r.exit_code == 2 and "já foi feita" in r.output


def test_importar_grava_contratos_e_lista_divergencias(tmp_path, base_arg):
    migrar_antes(tmp_path, base_arg)
    arq = tmp_path / "dados.xlsx"
    xlsx_contratos(arq)
    r = rodar("importar", "--arquivo", str(arq), *base_arg)
    assert r.exit_code == 0, r.output
    assert "1 contrato" in r.output
    assert "sem cliente" not in r.output and "A02" not in r.output  # A02 sem contrato: lote disponível
    base = Base.abrir(tmp_path / "pasta" / "t.db")
    assert base.ultima_importacao().total_contratos == 1
    assert list((tmp_path / "pasta").glob("*.bak"))  # backup antes de importar
    base.fechar()


def test_importar_preserva_envios(tmp_path, base_arg):
    migrar_antes(tmp_path, base_arg)
    arq = tmp_path / "dados.xlsx"
    xlsx_contratos(arq)
    rodar("importar", "--arquivo", str(arq), *base_arg)
    rodar("importar", "--arquivo", str(arq), *base_arg)
    base = Base.abrir(tmp_path / "pasta" / "t.db")
    assert base.envio_do_lote("0001000000000011") is not None
    base.fechar()


def test_importar_arquivo_inexistente_e_uso_incorreto(tmp_path, base_arg):
    r = rodar("importar", "--arquivo", str(tmp_path / "nao.xlsx"), *base_arg)
    assert r.exit_code == 2 and "não encontrado" in r.output


def test_importar_sem_migrar_avisa_que_nao_ha_cadastro(tmp_path, base_arg):
    arq = tmp_path / "dados.xlsx"
    xlsx_contratos(arq)
    r = rodar("importar", "--arquivo", str(arq), *base_arg)
    assert r.exit_code == 2 and "migrar" in r.output


def test_importar_nao_cria_backup_quando_a_base_e_nova(tmp_path, base_arg):
    arq = tmp_path / "dados.xlsx"
    xlsx_contratos(arq)
    rodar("importar", "--arquivo", str(arq), *base_arg)
    assert not list((tmp_path / "pasta").glob("*.bak"))


def test_comando_aparece_na_ajuda_principal():
    r = runner.invoke(cli.app, ["--help"])
    assert "titularidade" in r.output


def test_importar_com_arquivo_de_parceiros_separado(tmp_path, base_arg):
    migrar_antes(tmp_path, base_arg)
    principal = tmp_path / "dados.xlsx"
    xlsx_contratos(principal, [["10", "Confirmado", "7", EMP, "QUADRA A LOTE 01"]])  # parceiro 7 só no novo
    novo = tmp_path / "parceiros.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Código", "Nome/Razão social do parceiro", "CPF/CNPJ", "RG/IE", "Cidade", "UF", "Telefone 1",
               "CEP", "Logradouro", "Número", "Bairro", "Complemento"])
    ws.append(["7", "Caio Dias", "529.982.247-25", "", "Monte Sião", "MG", "(35)98888-0000", "37580-000",
               "Rua Dois", "5", "Centro", ""])
    wb.save(novo)
    r = rodar("importar", "--arquivo", str(principal), "--parceiros", str(novo), *base_arg)
    assert r.exit_code == 0, r.output
    assert "parceiro ausente" not in r.output
    base = Base.abrir(tmp_path / "pasta" / "t.db")
    assert base.contratos_do_lote(EMP, "A01")[0].cliente.nome == "Caio Dias"
    base.fechar()


# --- verificar -------------------------------------------------------------------------------------

from pref_scraper import cli_titularidade  # noqa: E402
from pref_scraper.models import InformacoesImovel  # noqa: E402

CONFIG = """[empresa]
razao_social = "Empresa Exemplo Ltda"
nome_curto = "Exemplo"
cnpj = "11.222.333/0001-81"
endereco = "Rua Exemplo, 100"
cidade = "Monte Sião"
representante = "Maria Exemplo"
"""


class PortalFalso:
    def __init__(self, falhas=()):
        self.falhas = set(falhas)
        self.fechado = False
        self.consultadas = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.fechado = True

    def obter_informacoes(self, inscricao):
        self.consultadas.append(inscricao)
        if inscricao in self.falhas:
            raise RuntimeError("portal fora do ar")
        return InformacoesImovel("1", "1", "EMPRESA EXEMPLO LTDA", False, "11.222.333/0001-81")


@pytest.fixture
def portal(monkeypatch):
    criado = {}

    def fabrica(visivel, pasta):
        criado["portal"] = PortalFalso(criado.get("falhas", ()))
        criado["pasta"] = Path(pasta)
        assert criado["pasta"].is_dir()  # existe enquanto o portal é usado
        return criado["portal"]

    monkeypatch.setattr(cli_titularidade, "criar_portal", fabrica)
    return criado


@pytest.fixture
def config_arg(tmp_path):
    f = tmp_path / "titularidade.toml"
    f.write_text(CONFIG, encoding="utf-8")
    return ["--config", str(f)]


def test_verificar_consulta_registra_e_fecha_o_portal(tmp_path, base_arg, config_arg, portal):
    migrar_antes(tmp_path, base_arg)
    r = rodar("verificar", *base_arg, *config_arg)
    assert r.exit_code == 0, r.output
    assert len(portal["portal"].consultadas) == 2 and portal["portal"].fechado
    assert "2 ok" in r.output


def test_verificar_com_erro_em_um_lote_sai_com_1_e_continua(tmp_path, base_arg, config_arg, portal):
    portal["falhas"] = {"0001000000000011"}
    migrar_antes(tmp_path, base_arg)
    r = rodar("verificar", *base_arg, *config_arg)
    assert r.exit_code == 1
    assert "portal fora do ar" in r.output and "1 falha" in r.output


def test_verificar_limite(tmp_path, base_arg, config_arg, portal):
    migrar_antes(tmp_path, base_arg)
    r = rodar("verificar", "--limite", "1", *base_arg, *config_arg)
    assert r.exit_code == 0 and len(portal["portal"].consultadas) == 1
    assert "1 restante" in r.output


def test_verificar_sem_base_migrada_e_uso_incorreto(tmp_path, base_arg, config_arg, portal):
    r = rodar("verificar", *base_arg, *config_arg)
    assert r.exit_code == 2 and "migrar" in r.output


def test_verificar_sem_configuracao_e_uso_incorreto(tmp_path, base_arg, portal):
    migrar_antes(tmp_path, base_arg)
    r = rodar("verificar", *base_arg, "--config", str(tmp_path / "nao.toml"))
    assert r.exit_code == 2 and "exemplo" in r.output


def test_verificar_mostra_resumo_por_situacao(tmp_path, base_arg, config_arg, portal):
    migrar_antes(tmp_path, base_arg)
    r = rodar("verificar", *base_arg, *config_arg)
    assert "disponível" in r.output  # lotes da empresa, sem contrato importado


# --- relatorio -------------------------------------------------------------------------------------


def test_relatorio_grava_o_excel_e_mostra_o_resumo(tmp_path, base_arg, config_arg):
    migrar_antes(tmp_path, base_arg)
    destino = tmp_path / "saida" / "controle.xlsx"
    r = rodar("relatorio", "--saida", str(destino), *base_arg, *config_arg)
    assert r.exit_code == 0, r.output
    assert destino.exists() and "2 lotes" in r.output
    assert openpyxl.load_workbook(destino).sheetnames[0] == "Resumo"


def test_relatorio_exige_extensao_xlsx(tmp_path, base_arg, config_arg):
    migrar_antes(tmp_path, base_arg)
    r = rodar("relatorio", "--saida", str(tmp_path / "controle.csv"), *base_arg, *config_arg)
    assert r.exit_code == 2 and "xlsx" in r.output


def test_relatorio_com_arquivo_aberto_no_excel_e_uso_incorreto(tmp_path, base_arg, config_arg, monkeypatch):
    migrar_antes(tmp_path, base_arg)

    def recusa(*a, **k):
        raise PermissionError("em uso")

    monkeypatch.setattr(cli_titularidade, "gravar_relatorio", recusa)
    r = rodar("relatorio", "--saida", str(tmp_path / "c.xlsx"), *base_arg, *config_arg)
    assert r.exit_code == 2 and "aberto" in r.output


def test_relatorio_sem_base_migrada(tmp_path, base_arg, config_arg):
    r = rodar("relatorio", "--saida", str(tmp_path / "c.xlsx"), *base_arg, *config_arg)
    assert r.exit_code == 2 and "migrar" in r.output


# --- gerar e enviado ---------------------------------------------------------------------------------


def preparar_apto(tmp_path, base_arg, config_arg):
    """Base migrada (A01 sem envio, A02 sem contrato), contratos importados hoje e portal já verificado."""
    wb = openpyxl.Workbook()
    wp = wb.active
    wp.title = "Pendentes"
    wp.append(["Lote", "Numero", "Portucale", "Cliente", "Aberto Dívida", "Enviado Prefeitura", "Obs:"])
    wp.append(["A01", "1000000000011", "x", None, None, None, None])
    wc = wb.create_sheet("Concluidos")
    wc.append(["Lote", "Numero", "Cliente", "Enviado Prefeitura"])
    ctl = tmp_path / "ctl.xlsx"
    wb.save(ctl)
    cad = tmp_path / "cad.xlsx"
    xlsx_cadastro(cad)
    rodar("migrar", "--cadastro", str(cad), "--controle", str(ctl), "--empreendimento", EMP, *base_arg)
    arq = tmp_path / "dados.xlsx"
    xlsx_contratos(arq)
    rodar("importar", "--arquivo", str(arq), *base_arg)
    rodar("verificar", *base_arg, *config_arg)


def test_gerar_cria_remessa_e_pdf_e_reconsulta(tmp_path, base_arg, config_arg, portal):
    preparar_apto(tmp_path, base_arg, config_arg)
    pasta = tmp_path / "remessas"
    r = rodar("gerar", "--pasta", str(pasta), *base_arg, *config_arg)
    assert r.exit_code == 0, r.output
    assert (pasta / "remessa-1.pdf").exists() and "remessa 1" in r.output
    assert portal["portal"].consultadas == ["0001000000000011"]  # só o apto foi reconsultado
    assert portal["portal"].fechado


def test_gerar_sem_aptos_nao_cria_pdf_e_sai_com_0(tmp_path, base_arg, config_arg, portal):
    migrar_antes(tmp_path, base_arg)  # sem importar contratos: ninguém é apto... e sem importação
    arq = tmp_path / "dados.xlsx"
    xlsx_contratos(arq)
    rodar("importar", "--arquivo", str(arq), *base_arg)  # A01 já enviado (aguardando) e A02 sem cliente
    pasta = tmp_path / "remessas"
    r = rodar("gerar", "--pasta", str(pasta), *base_arg, *config_arg)
    assert r.exit_code == 0 and "nenhum lote apto" in r.output.lower()
    assert not pasta.exists() or not list(pasta.glob("*.pdf"))


def test_gerar_com_erro_na_reconsulta_sai_com_1(tmp_path, base_arg, config_arg, portal):
    preparar_apto(tmp_path, base_arg, config_arg)
    portal["falhas"] = {"0001000000000011"}
    r = rodar("gerar", "--pasta", str(tmp_path / "r"), *base_arg, *config_arg)
    assert r.exit_code == 1 and "portal fora do ar" in r.output


def test_gerar_sem_importacao_e_uso_incorreto(tmp_path, base_arg, config_arg, portal):
    migrar_antes(tmp_path, base_arg)
    r = rodar("gerar", "--pasta", str(tmp_path / "r"), *base_arg, *config_arg)
    assert r.exit_code == 2 and "importar" in r.output


def test_enviado_registra_entrega(tmp_path, base_arg, config_arg, portal):
    preparar_apto(tmp_path, base_arg, config_arg)
    rodar("gerar", "--pasta", str(tmp_path / "r"), *base_arg, *config_arg)
    hoje = datetime.now().strftime("%d/%m/%Y")
    r = rodar("enviado", "--remessa", "1", "--data", hoje, *base_arg)
    assert r.exit_code == 0, r.output
    assert "1 lote" in r.output
    base = Base.abrir(tmp_path / "pasta" / "t.db")
    assert base.envio_do_lote("0001000000000011") is not None
    base.fechar()


def test_enviado_em_outra_data_avisa(tmp_path, base_arg, config_arg, portal):
    preparar_apto(tmp_path, base_arg, config_arg)
    rodar("gerar", "--pasta", str(tmp_path / "r"), *base_arg, *config_arg)
    base = Base.abrir(tmp_path / "pasta" / "t.db")  # a remessa foi gerada há dois dias
    base._con.execute("UPDATE remessa SET criada_em = ?", ((datetime.now() - timedelta(days=2)).isoformat(),))
    base._con.commit()
    base.fechar()
    r = rodar("enviado", "--remessa", "1", "--data", datetime.now().strftime("%d/%m/%Y"), *base_arg)
    assert r.exit_code == 0 and "defasada" in r.output


def test_enviado_data_invalida_e_uso_incorreto(tmp_path, base_arg):
    r = rodar("enviado", "--remessa", "1", "--data", "ontem", *base_arg)
    assert r.exit_code == 2 and "dd/mm/aaaa" in r.output


def test_enviado_remessa_inexistente_e_uso_incorreto(tmp_path, base_arg):
    migrar_antes(tmp_path, base_arg)
    r = rodar("enviado", "--remessa", "9", "--data", "01/01/2030", *base_arg)
    assert r.exit_code == 2 and "não existe" in r.output


def test_enviado_exceto(tmp_path, base_arg, config_arg, portal):
    preparar_apto(tmp_path, base_arg, config_arg)
    rodar("gerar", "--pasta", str(tmp_path / "r"), *base_arg, *config_arg)
    hoje = datetime.now().strftime("%d/%m/%Y")
    r = rodar("enviado", "--remessa", "1", "--data", hoje, "--exceto", "A01", *base_arg)
    assert r.exit_code == 0 and "A01" in r.output
    base = Base.abrir(tmp_path / "pasta" / "t.db")
    assert base.envio_do_lote("0001000000000011") is None
    base.fechar()


def test_enviado_com_data_futura_e_uso_incorreto(tmp_path, base_arg, config_arg, portal):
    preparar_apto(tmp_path, base_arg, config_arg)
    rodar("gerar", "--pasta", str(tmp_path / "r"), *base_arg, *config_arg)
    r = rodar("enviado", "--remessa", "1", "--data", "01/01/2099", *base_arg)
    assert r.exit_code == 2 and "futura" in r.output


def test_enviado_com_data_futura_proxima_e_aceito_com_aviso(tmp_path, base_arg, config_arg, portal):
    preparar_apto(tmp_path, base_arg, config_arg)
    rodar("gerar", "--pasta", str(tmp_path / "r"), *base_arg, *config_arg)
    amanha = (datetime.now() + timedelta(days=3)).strftime("%d/%m/%Y")
    r = rodar("enviado", "--remessa", "1", "--data", amanha, *base_arg)
    assert r.exit_code == 0 and "futura" in r.output


def test_gerar_duas_vezes_nao_duplica_a_remessa(tmp_path, base_arg, config_arg, portal):
    preparar_apto(tmp_path, base_arg, config_arg)
    rodar("gerar", "--pasta", str(tmp_path / "r"), *base_arg, *config_arg)
    r = rodar("gerar", "--pasta", str(tmp_path / "r"), *base_arg, *config_arg)
    assert "já na remessa 1" in r.output and not (tmp_path / "r" / "remessa-2.pdf").exists()


def test_pasta_temporaria_do_portal_e_removida_ao_final(tmp_path, base_arg, config_arg, portal):
    migrar_antes(tmp_path, base_arg)
    rodar("verificar", *base_arg, *config_arg)
    assert not portal["pasta"].exists()


def test_pasta_temporaria_do_gerar_e_removida_ao_final(tmp_path, base_arg, config_arg, portal):
    preparar_apto(tmp_path, base_arg, config_arg)
    rodar("gerar", "--pasta", str(tmp_path / "r"), *base_arg, *config_arg)
    assert not portal["pasta"].exists()


# --- painel ------------------------------------------------------------------------------------------


class ServidorFalso:
    def __init__(self, porta):
        self.server_address = ("127.0.0.1", porta)
        self.fechado = False

    def serve_forever(self):
        raise KeyboardInterrupt

    def server_close(self):
        self.fechado = True


@pytest.fixture
def servidor_falso(monkeypatch):
    registro = {"abertos": [], "servidores": []}

    def criar(painel, porta):
        registro["painel"] = painel
        registro["servidores"].append(ServidorFalso(porta))
        return registro["servidores"][-1]

    monkeypatch.setattr(cli_titularidade, "criar_servidor", criar)
    monkeypatch.setattr(cli_titularidade.webbrowser, "open", lambda url: registro["abertos"].append(url))
    return registro


def test_painel_mostra_endereco_com_token_e_abre_o_navegador(tmp_path, base_arg, config_arg, servidor_falso):
    r = rodar("painel", "--porta", "8123", *base_arg, *config_arg)
    assert r.exit_code == 0, r.output
    (url,) = servidor_falso["abertos"]
    assert url.startswith("http://127.0.0.1:8123/?t=") and len(url.split("?t=")[1]) >= 20
    assert url in r.output.replace("\n", "")
    assert servidor_falso["servidores"][0].fechado


def test_painel_sem_abrir_nao_chama_o_navegador(tmp_path, base_arg, config_arg, servidor_falso):
    rodar("painel", "--sem-abrir", *base_arg, *config_arg)
    assert servidor_falso["abertos"] == []


def test_painel_recebe_a_base_e_a_empresa(tmp_path, base_arg, config_arg, servidor_falso):
    rodar("painel", "--sem-abrir", *base_arg, *config_arg)
    painel = servidor_falso["painel"]
    assert painel.caminho_base == tmp_path / "pasta" / "t.db"
    assert painel.empresa.razao_social == "Empresa Exemplo Ltda" and len(painel.token) >= 20


def test_painel_com_porta_ocupada_e_uso_incorreto(tmp_path, base_arg, config_arg, monkeypatch):
    def ocupada(painel, porta):
        raise OSError("porta em uso")

    monkeypatch.setattr(cli_titularidade, "criar_servidor", ocupada)
    r = rodar("painel", "--porta", "8123", *base_arg, *config_arg)
    assert r.exit_code == 2 and "--porta" in r.output


def test_painel_sem_configuracao_abre_mesmo_assim_e_avisa(tmp_path, base_arg, servidor_falso):
    r = rodar("painel", "--sem-abrir", *base_arg, "--config", str(tmp_path / "nao.toml"))
    assert r.exit_code == 0 and "requerimento" in r.output
    painel = servidor_falso["painel"]
    assert painel.empresa is None and "exemplo" in painel.config_erro


def test_painel_funciona_tambem_como_comando_principal(tmp_path, base_arg, config_arg, servidor_falso):
    r = runner.invoke(cli.app, ["--sem-banner", "painel", "--sem-abrir", *base_arg, *config_arg])
    assert r.exit_code == 0, r.output
    assert servidor_falso["painel"].pasta_saida.name == "pref-scraper"  # a pasta de dados padrão


def test_painel_apaga_as_planilhas_enviadas_ao_encerrar(tmp_path, base_arg, config_arg, servidor_falso):
    rodar("painel", "--sem-abrir", *base_arg, *config_arg)
    assert not servidor_falso["painel"].envios.pasta.exists()


# --- spec 005: lotes à venda ------------------------------------------------------------------------

VENDAS = f"""
[vendas]
planilha_id = "abcDEF123_-abcDEF123_-xyz"
aba = "Aba"
empreendimento = "{EMP}"
"""


@pytest.fixture
def config_vendas_arg(tmp_path):
    f = tmp_path / "titularidade-vendas.toml"
    f.write_text(CONFIG + VENDAS, encoding="utf-8")
    return ["--config", str(f)]


def planilha_vendas(monkeypatch, texto):
    monkeypatch.setattr(cli_titularidade, "buscar_csv", lambda url: texto)


def test_vendas_sem_secao_explica_como_configurar(tmp_path, base_arg, config_arg):
    migrar_antes(tmp_path, base_arg)
    r = rodar("vendas", *base_arg, *config_arg)
    assert r.exit_code == 2 and "[vendas]" in r.output


def test_vendas_marca_o_lote_com_contrato_para_revisao(
    tmp_path, base_arg, config_vendas_arg, portal, monkeypatch
):
    preparar_apto(tmp_path, base_arg, config_vendas_arg)
    planilha_vendas(monkeypatch, "Status,Quadra,Lote\nLIVRE,A,1\n")
    r = rodar("vendas", *base_arg, *config_vendas_arg)
    assert r.exit_code == 0, r.output
    assert "1 lote à venda" in r.output and "A01" in r.output and "revisão" in r.output


def test_vendas_com_planilha_ilegivel_sai_com_2(tmp_path, base_arg, config_vendas_arg, monkeypatch):
    migrar_antes(tmp_path, base_arg)
    planilha_vendas(monkeypatch, "<html>login</html>")
    r = rodar("vendas", *base_arg, *config_vendas_arg)
    assert r.exit_code == 2 and "CSV" in r.output


def test_gerar_nao_gera_se_a_planilha_de_vendas_falhar(
    tmp_path, base_arg, config_vendas_arg, portal, monkeypatch
):
    preparar_apto(tmp_path, base_arg, config_vendas_arg)
    planilha_vendas(monkeypatch, "<html>login</html>")
    pasta = tmp_path / "remessas"
    r = rodar("gerar", "--pasta", str(pasta), *base_arg, *config_vendas_arg)
    assert r.exit_code == 2 and "CSV" in r.output
    assert not pasta.exists() or not list(pasta.glob("*.pdf"))


def test_gerar_deixa_de_fora_o_lote_que_voltou_para_a_venda(
    tmp_path, base_arg, config_vendas_arg, portal, monkeypatch
):
    preparar_apto(tmp_path, base_arg, config_vendas_arg)
    planilha_vendas(monkeypatch, "Status,Quadra,Lote\nRESERVADO,A,1\n")
    pasta = tmp_path / "remessas"
    r = rodar("gerar", "--pasta", str(pasta), *base_arg, *config_vendas_arg)
    assert r.exit_code == 0 and "nenhum lote apto" in r.output.lower()
    assert not pasta.exists() or not list(pasta.glob("*.pdf"))


# --- cancelar remessa ---------------------------------------------------------------------------------


def test_cancelar_remessa_pede_confirmacao_e_libera_os_lotes(tmp_path, base_arg, config_arg, portal):
    preparar_apto(tmp_path, base_arg, config_arg)
    pasta = tmp_path / "remessas"
    rodar("gerar", "--pasta", str(pasta), *base_arg, *config_arg)
    r = runner.invoke(
        cli.app, ["--sem-banner", "titularidade", "cancelar", "-r", "1", "--pasta", str(pasta), *base_arg],
        input="n\n",
    )
    assert r.exit_code != 0 and (pasta / "remessa-1.pdf").exists()  # não confirmou: nada muda
    r = rodar("cancelar", "-r", "1", "--sim", "--pasta", str(pasta), *base_arg)
    assert r.exit_code == 0, r.output
    assert "cancelada" in r.output and not (pasta / "remessa-1.pdf").exists()
    assert len(list(pasta.glob("remessa-1-cancelada-*.pdf"))) == 1
    r = rodar("gerar", "--pasta", str(pasta), *base_arg, *config_arg)
    assert r.exit_code == 0 and "remessa 1" in r.output  # o lote voltou a entrar


def test_cancelar_remessa_inexistente_e_uso_incorreto(tmp_path, base_arg):
    migrar_antes(tmp_path, base_arg)
    r = rodar("cancelar", "-r", "5", "--sim", *base_arg)
    assert r.exit_code == 2 and "não existe" in r.output
