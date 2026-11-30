import pytest

from pref_scraper.titularidade.configuracao import ConfiguracaoError, carregar

TOML = """
[empresa]
razao_social = "Empresa Exemplo Ltda"
nome_curto = "Exemplo"
cnpj = "11.222.333/0001-81"
endereco = "Rua Exemplo, 100 - Centro"
cidade = "Monte Sião"
representante = "Maria Exemplo"
"""


def test_carrega_dados_da_empresa(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text(TOML, encoding="utf-8")
    e = carregar(f)
    assert e.razao_social == "Empresa Exemplo Ltda" and e.cnpj == "11.222.333/0001-81"
    assert e.nome_curto == "Exemplo" and e.representante == "Maria Exemplo"
    assert e.titular.nome == "Empresa Exemplo Ltda"


def test_arquivo_ausente_explica_como_criar(tmp_path):
    with pytest.raises(ConfiguracaoError, match="exemplo"):
        carregar(tmp_path / "nao.toml")


def test_chave_faltando_diz_qual(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text(TOML.replace('cnpj = "11.222.333/0001-81"\n', ""), encoding="utf-8")
    with pytest.raises(ConfiguracaoError, match="cnpj"):
        carregar(f)


def test_toml_invalido(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text("isto = [nao fecha", encoding="utf-8")
    with pytest.raises(ConfiguracaoError, match="inválid"):
        carregar(f)
