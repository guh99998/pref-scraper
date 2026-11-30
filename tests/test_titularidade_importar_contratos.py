from datetime import datetime

import pytest
from test_cli_titularidade import EMP, xlsx_cadastro, xlsx_contratos, xlsx_controle

from pref_scraper.planilha import PlanilhaError
from pref_scraper.titularidade.base import Base
from pref_scraper.titularidade.importacao import importar_contratos
from pref_scraper.titularidade.migracao import migrar

AGORA = datetime(2026, 11, 4, 10, 0)


@pytest.fixture
def base(tmp_path):
    cad, ctl = tmp_path / "cad.xlsx", tmp_path / "ctl.xlsx"
    xlsx_cadastro(cad)
    xlsx_controle(ctl)
    b = Base.abrir(tmp_path / "pasta" / "t.db")
    migrar(b, cad, ctl, EMP, AGORA)
    yield b
    b.fechar()


def test_importa_grava_contratos_e_devolve_divergencias_e_backup(base, tmp_path):
    arquivo = tmp_path / "dados.xlsx"
    xlsx_contratos(arquivo)
    r = importar_contratos(base, arquivo, None, "colado.xlsx", AGORA)
    assert (r.contratos, r.parceiros) == (1, 1)
    assert any(d.tipo == "sem cliente" and d.lote == "A02" for d in r.divergencias)
    assert r.backup.exists() and r.backup.suffix == ".bak"
    assert base.ultima_importacao().arquivo == "colado.xlsx"  # o nome mostrado, não o do arquivo temporário


def test_base_vazia_pede_a_migracao_antes(tmp_path):
    vazia = Base.abrir(tmp_path / "vazia.db")
    arquivo = tmp_path / "dados.xlsx"
    xlsx_contratos(arquivo)
    with pytest.raises(PlanilhaError, match="migrar"):
        importar_contratos(vazia, arquivo, None, "x.xlsx", AGORA)
    vazia.fechar()


def test_planilha_invalida_nao_cria_backup_nem_grava(base, tmp_path):
    ruim = tmp_path / "ruim.xlsx"
    ruim.write_text("não é excel")
    with pytest.raises(PlanilhaError):
        importar_contratos(base, ruim, None, "ruim.xlsx", AGORA)
    assert base.ultima_importacao() is None
    assert not list((tmp_path / "pasta").glob("*.bak"))
