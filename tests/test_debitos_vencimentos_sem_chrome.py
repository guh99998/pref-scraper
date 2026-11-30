import pytest

from pref_scraper.pages.debitos_em_aberto_page import (
    DebitosEmAbertoPage,
    EstadoDesconhecidoError,
    SituacaoDebitos,
)


class Celula:
    def __init__(self, texto):
        self.text = texto


class Cabecalho:
    def find_elements(self, *_):
        return []


class DriverFalso:
    def __init__(self, celulas):
        self.celulas = celulas

    def find_element(self, *_):
        return Cabecalho()

    def find_elements(self, *_):
        return [Celula(t) for t in self.celulas]


def pagina(celulas, monkeypatch):
    p = DebitosEmAbertoPage(DriverFalso(celulas))
    monkeypatch.setattr(p, "situacao", lambda: SituacaoDebitos.COM_DEBITOS)
    return p


def test_com_debitos_mas_sem_nenhuma_data_lida_e_erro_nunca_sem_divida(monkeypatch):
    with pytest.raises(EstadoDesconhecidoError, match="vencimento"):
        pagina([], monkeypatch).existe_debito_vencido()


def test_com_debitos_e_datas_em_branco_e_erro(monkeypatch):
    with pytest.raises(EstadoDesconhecidoError):
        pagina(["", "  "], monkeypatch).vencimentos()


def test_datas_lidas_continuam_funcionando(monkeypatch):
    assert pagina(["01/01/2020", "02/02/2030"], monkeypatch).vencimentos() == ["01/01/2020", "02/02/2030"]
