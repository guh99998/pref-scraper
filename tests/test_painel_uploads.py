import openpyxl
import pytest

from pref_scraper.painel.uploads import EnvioInvalidoError, Envios
from pref_scraper.planilha import PlanilhaError, ler_colunas


def planilha(caminho, colunas=("Inscrição", "Dono")):
    wb = openpyxl.Workbook()
    wb.active.append(list(colunas))
    wb.active.append(["0001", "Ana"])
    wb.save(caminho)
    return caminho.read_bytes()


@pytest.fixture
def envios():
    e = Envios(limite=1000)
    yield e
    e.fechar()


def test_guarda_e_devolve_o_caminho_pelo_id(envios, tmp_path):
    id_ = envios.guardar("controle.xlsx", b"conteudo")
    assert envios.caminho(id_).read_bytes() == b"conteudo"
    assert envios.nome(id_) == "controle.xlsx"


def test_o_nome_enviado_nunca_vira_caminho_no_disco(envios):
    id_ = envios.guardar("..\\..\\fora.xlsx", b"x")
    assert envios.caminho(id_).parent == envios.pasta
    assert envios.caminho(id_).name == f"{id_}.xlsx"


def test_so_aceita_xlsx(envios):
    with pytest.raises(EnvioInvalidoError, match="xlsx"):
        envios.guardar("dados.docx", b"x")


def test_recusa_arquivo_vazio_e_grande_demais(envios):
    with pytest.raises(EnvioInvalidoError, match="vazio"):
        envios.guardar("a.xlsx", b"")
    with pytest.raises(EnvioInvalidoError, match="grande"):
        envios.guardar("a.xlsx", b"x" * 1001)


def test_id_desconhecido_ou_malformado_e_recusado(envios):
    for ruim in ("naoexiste", "../x", "", None):
        with pytest.raises(EnvioInvalidoError, match="não enviada"):
            envios.caminho(ruim)


def test_remover_apaga_o_arquivo_e_o_id(envios):
    id_ = envios.guardar("a.xlsx", b"x")
    caminho = envios.caminho(id_)
    envios.remover(id_)
    assert not caminho.exists()
    with pytest.raises(EnvioInvalidoError):
        envios.caminho(id_)
    envios.remover(id_)  # remover de novo não falha


def test_fechar_apaga_a_pasta_inteira():
    e = Envios()
    e.guardar("a.xlsx", b"x")
    pasta = e.pasta
    e.fechar()
    assert not pasta.exists()


def test_ler_colunas_devolve_os_cabecalhos(tmp_path):
    planilha(tmp_path / "p.xlsx", ("Inscrição", "Dono", "Obs"))
    assert ler_colunas(tmp_path / "p.xlsx") == ["Inscrição", "Dono", "Obs"]


def test_ler_colunas_de_arquivo_quebrado_explica(tmp_path):
    (tmp_path / "p.xlsx").write_text("não é excel")
    with pytest.raises(PlanilhaError, match="ler a planilha"):
        ler_colunas(tmp_path / "p.xlsx")
