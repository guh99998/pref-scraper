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
    assert "sem cliente" in r.output and "A02" in r.output  # A02 não tem contrato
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

    def fabrica(visivel):
        criado["portal"] = PortalFalso(criado.get("falhas", ()))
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
    assert "sem cliente" in r.output  # lotes da empresa, sem contrato importado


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
