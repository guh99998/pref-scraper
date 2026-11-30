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


# --- spec 005 ---------------------------------------------------------------------------------------

VENDAS = """
[vendas]
planilha_id = "abcDEF123_-abcDEF123_-xyz"
aba = "Loteamento Teste"
empreendimento = "LOTEAMENTO TESTE"
"""


def test_005_sem_secao_vendas_nao_ha_planilha(tmp_path):
    from pref_scraper.titularidade.configuracao import carregar_vendas

    f = tmp_path / "c.toml"
    f.write_text(TOML, encoding="utf-8")
    assert carregar_vendas(f) is None


def test_005_carrega_secao_vendas(tmp_path):
    from pref_scraper.titularidade.configuracao import carregar_vendas

    f = tmp_path / "c.toml"
    f.write_text(TOML + VENDAS, encoding="utf-8")
    v = carregar_vendas(f)
    assert (v.planilha_id, v.aba, v.empreendimento) == (
        "abcDEF123_-abcDEF123_-xyz",
        "Loteamento Teste",
        "LOTEAMENTO TESTE",
    )


def test_005_secao_vendas_incompleta_diz_o_que_falta(tmp_path):
    from pref_scraper.titularidade.configuracao import carregar_vendas

    f = tmp_path / "c.toml"
    f.write_text(TOML + '[vendas]\nplanilha_id = "x"\n', encoding="utf-8")
    with pytest.raises(ConfiguracaoError, match="aba, empreendimento"):
        carregar_vendas(f)


def test_permutantes_lidos_da_secao_permuta(tmp_path):
    from pref_scraper.titularidade.configuracao import carregar

    arq = tmp_path / "t.toml"
    arq.write_text(
        '[empresa]\nrazao_social="X"\nnome_curto="X"\ncnpj="1"\nendereco="R"\ncidade="C"\nrepresentante="M"\n'
        '[permuta]\nclientes=["José Carlos Fonseca"]\n',
        encoding="utf-8",
    )
    assert carregar(arq).permutantes == frozenset({"jose carlos fonseca"})


def test_sem_secao_permuta_nao_ha_permutantes(tmp_path):
    from pref_scraper.titularidade.configuracao import carregar

    arq = tmp_path / "t.toml"
    arq.write_text(
        '[empresa]\nrazao_social="X"\nnome_curto="X"\ncnpj="1"\nendereco="R"\ncidade="C"\nrepresentante="M"\n',
        encoding="utf-8",
    )
    assert carregar(arq).permutantes == frozenset()
