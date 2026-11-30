import sys
from pathlib import Path

import pytest

from pref_scraper.titularidade import caminhos


def test_variavel_de_ambiente_tem_prioridade(monkeypatch, tmp_path):
    monkeypatch.setenv("PREF_SCRAPER_PASTA", str(tmp_path / "meus dados"))
    assert caminhos.pasta_dados() == tmp_path / "meus dados"


def test_pasta_padrao_fica_dentro_de_documentos(monkeypatch, tmp_path):
    monkeypatch.delenv("PREF_SCRAPER_PASTA", raising=False)
    monkeypatch.setattr(caminhos, "pasta_documentos", lambda: tmp_path / "Documentos")
    assert caminhos.pasta_dados() == tmp_path / "Documentos" / "pref-scraper"


def test_caminhos_padrao_da_base_da_config_e_das_remessas(monkeypatch, tmp_path):
    monkeypatch.delenv("PREF_SCRAPER_PASTA", raising=False)
    monkeypatch.setattr(caminhos, "pasta_documentos", lambda: tmp_path)
    assert caminhos.base_padrao() == tmp_path / "pref-scraper" / "titularidade.db"
    assert caminhos.config_padrao() == tmp_path / "pref-scraper" / "titularidade.toml"
    assert caminhos.remessas_padrao() == tmp_path / "pref-scraper" / "remessas"


def test_se_o_windows_nao_responde_usa_documents_na_pasta_do_usuario(monkeypatch):
    def falha():
        raise OSError("sem shell")

    monkeypatch.setattr(caminhos, "_documentos_do_windows", falha)
    assert caminhos.pasta_documentos() == Path.home() / "Documents"


@pytest.mark.skipif(sys.platform != "win32", reason="pasta conhecida do Windows")
def test_no_windows_usa_a_pasta_documentos_real_mesmo_redirecionada():
    real = caminhos.pasta_documentos()
    assert real.is_dir() and real == caminhos._documentos_do_windows()
