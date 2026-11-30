import pytest

from pref_scraper.titularidade.lotes import completar_inscricao, extrair_lotes


def test_lote_simples():
    assert extrair_lotes("QUADRA A LOTE 01") == ["A01"]


def test_lote_de_um_digito_completa_zero():
    assert extrair_lotes("QUADRA K LOTE 3") == ["K03"]


def test_varios_lotes_separados_por_barra():
    assert extrair_lotes("QUADRA B LOTE 27 / QUADRA E LOTE 18 / QUADRA K LOTE 32") == ["B27", "E18", "K32"]


def test_texto_solto_depois_do_lote_e_ignorado():
    assert extrair_lotes("QUADRA J LOTE 26 NOV") == ["J26"]
    assert extrair_lotes("QUADRA E LOTE 41 - TROCA PARA FULANA") == ["E41"]


def test_aceita_erro_de_digitacao_em_quadra():
    assert extrair_lotes("QUARA K LOTE 20") == ["K20"]


def test_minusculas_e_espacos_extras():
    assert extrair_lotes("  quadra  d   lote  7 ") == ["D07"]


def test_remove_repetidos_mantendo_ordem():
    assert extrair_lotes("QUADRA A LOTE 01 / QUADRA B LOTE 02 / QUADRA A LOTE 01") == ["A01", "B02"]


@pytest.mark.parametrize("texto", ["Teste", "", None, "LOTE 12"])
def test_ilegivel_devolve_lista_vazia(texto):
    assert extrair_lotes(texto) == []


def test_inscricao_completa_zeros_a_esquerda():
    assert completar_inscricao("123456789012") == "0000123456789012"


def test_inscricao_completa_ja_fica_igual():
    assert completar_inscricao("0000123456789012") == "0000123456789012"


def test_inscricao_remove_espacos_e_sufixo_decimal_do_excel():
    assert completar_inscricao(" 123456789012.0 ") == "0000123456789012"


@pytest.mark.parametrize("valor", ["", "abc", "12345678901234567", None])
def test_inscricao_invalida_levanta_erro(valor):
    with pytest.raises(ValueError):
        completar_inscricao(valor)
