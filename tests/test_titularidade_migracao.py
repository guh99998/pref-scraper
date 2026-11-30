from datetime import date, datetime

import openpyxl
import pytest

from pref_scraper.planilha import PlanilhaError
from pref_scraper.titularidade.base import Base
from pref_scraper.titularidade.migracao import migrar

EMP = "Loteamento Teste"
AGORA = datetime(2026, 11, 4, 9, 0)


def cadastro(tmp_path, linhas, aba="Dados"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = aba
    ws.append(["Q", "L", "Lote", "Inscrição", "Matricula", "Parceiro"])
    for lote, inscricao, matricula in linhas:
        ws.append([lote[0], lote[1:], lote, inscricao, matricula, ""])
    caminho = tmp_path / "cadastro.xlsx"
    wb.save(caminho)
    return caminho


def controle(tmp_path, pendentes, concluidos):
    wb = openpyxl.Workbook()
    wp = wb.active
    wp.title = "Pendentes"
    wp.append(["Lote", "Numero", "Portucale", "Cliente", "Aberto Dívida", "Enviado Prefeitura", "Obs:"])
    for linha in pendentes:
        wp.append(linha)
    wc = wb.create_sheet("Concluidos")
    wc.append(["Lote", "Numero", "Cliente", "Enviado Prefeitura"])
    for linha in concluidos:
        wc.append(linha)
    caminho = tmp_path / "controle.xlsx"
    wb.save(caminho)
    return caminho


@pytest.fixture
def base(tmp_path):
    b = Base.abrir(tmp_path / "t.db")
    yield b
    b.fechar()


# inscrição de 16 dígitos no cadastro; 13 dígitos (sem os zeros) na planilha de controle
INS = {"A01": "0001000000000011", "A02": "0001000000000022", "A03": "0001000000000033"}
NUM = {k: v.lstrip("0") for k, v in INS.items()}


def preparar(tmp_path, pendentes, concluidos, lotes_cadastro=("A01", "A02", "A03")):
    cad = cadastro(tmp_path, [(c, INS[c], f"m{c}") for c in lotes_cadastro])
    return cad, controle(tmp_path, pendentes, concluidos)


def test_cadastra_lotes_com_inscricao_e_matricula(tmp_path, base):
    cad, ctl = preparar(tmp_path, [["A01", NUM["A01"], "x", None, "x", None, None]], [])
    migrar(base, cad, ctl, EMP, AGORA)
    por_lote = {item.lote: item for item in base.lotes()}
    assert por_lote["A01"].inscricao == INS["A01"] and por_lote["A01"].matricula == "mA01"
    assert por_lote["A01"].empreendimento == EMP


def test_envios_viram_remessas_por_data_com_entrega_na_mesma_data(tmp_path, base):
    pend = [
        ["A01", NUM["A01"], "x", None, "x", datetime(2026, 9, 17), None],
        ["A02", NUM["A02"], "x", None, "x", datetime(2026, 9, 17), None],
        ["A03", NUM["A03"], "x", None, "x", datetime(2026, 9, 16), None],
    ]
    cad, ctl = preparar(tmp_path, pend, [])
    r = migrar(base, cad, ctl, EMP, AGORA)
    assert base.envio_do_lote(INS["A01"]).data == date(2026, 9, 17)
    assert base.envio_do_lote(INS["A03"]).data == date(2026, 9, 16)
    assert base.envio_do_lote(INS["A01"]).cliente is None
    assert r.remessas == 2 and r.envios_pendentes == 3


def test_totais_conferem_com_a_planilha(tmp_path, base):
    pend = [
        ["A01", NUM["A01"], "x", None, "x", datetime(2026, 9, 17), None],
        ["A02", NUM["A02"], "x", None, "x", None, None],
    ]
    conc = [["A03", NUM["A03"], "x", datetime(2026, 3, 13)]]
    cad, ctl = preparar(tmp_path, pend, conc)
    r = migrar(base, cad, ctl, EMP, AGORA)
    assert (r.lotes, r.concluidos, r.envios_pendentes, r.envios_concluidos) == (3, 1, 1, 1)


def test_concluido_sem_data_e_listado(tmp_path, base):
    cad, ctl = preparar(tmp_path, [], [["A03", NUM["A03"], "x", None]])
    r = migrar(base, cad, ctl, EMP, AGORA)
    assert ("concluído sem data de envio", "A03") in {(d.tipo, d.lote) for d in r.divergencias}
    assert base.envio_do_lote(INS["A03"]) is None


def test_lote_so_na_planilha_de_controle_usa_a_inscricao_dela_e_e_listado(tmp_path, base):
    cad, ctl = preparar(
        tmp_path, [["A02", NUM["A02"], "x", None, "x", None, None]], [], lotes_cadastro=("A01",)
    )
    r = migrar(base, cad, ctl, EMP, AGORA)
    assert {item.lote: item.inscricao for item in base.lotes()}["A02"] == INS["A02"]
    assert ("lote fora do cadastro", "A02") in {(d.tipo, d.lote) for d in r.divergencias}


def test_inscricao_diferente_entre_as_planilhas_e_listada_e_vale_o_cadastro(tmp_path, base):
    cad, ctl = preparar(tmp_path, [["A01", "999", "x", None, "x", None, None]], [])
    r = migrar(base, cad, ctl, EMP, AGORA)
    assert {item.lote: item.inscricao for item in base.lotes()}["A01"] == INS["A01"]
    assert "inscrição divergente" in {d.tipo for d in r.divergencias}


def test_observacao_e_migrada(tmp_path, base):
    cad, ctl = preparar(tmp_path, [["A01", NUM["A01"], "x", None, "x", None, "aguardando cartório"]], [])
    migrar(base, cad, ctl, EMP, AGORA)
    assert {item.lote: item.observacao for item in base.lotes()}["A01"] == "aguardando cartório"


def test_migrar_duas_vezes_e_recusado_e_nao_duplica(tmp_path, base):
    pend = [["A01", NUM["A01"], "x", None, "x", datetime(2026, 9, 17), None]]
    cad, ctl = preparar(tmp_path, pend, [])
    migrar(base, cad, ctl, EMP, AGORA)
    with pytest.raises(PlanilhaError, match="já foi feita"):
        migrar(base, cad, ctl, EMP, AGORA)
    assert len(base.lotes()) == 3


def test_aba_ausente(tmp_path, base):
    cad = cadastro(tmp_path, [("A01", INS["A01"], "m")], aba="Outra")
    ctl = controle(tmp_path, [], [])
    with pytest.raises(PlanilhaError, match="Dados"):
        migrar(base, cad, ctl, EMP, AGORA)


def test_data_de_envio_invalida_e_erro_claro(tmp_path, base):
    cad, ctl = preparar(tmp_path, [["A01", NUM["A01"], "x", None, "x", "ontem", None]], [])
    with pytest.raises(PlanilhaError, match="ontem"):
        migrar(base, cad, ctl, EMP, AGORA)
    assert base.lotes() == []  # nada gravado quando falha


def test_lote_combinado_do_controle_vira_os_lotes_do_cadastro(tmp_path, base):
    pend = [["A01-02", NUM["A01"], "x", None, "x", datetime(2026, 9, 17), "junto"]]
    cad, ctl = preparar(tmp_path, pend, [], lotes_cadastro=("A01", "A02", "A03"))
    r = migrar(base, cad, ctl, EMP, AGORA)
    assert {item.lote for item in base.lotes()} == {"A01", "A02", "A03"}  # nenhum lote "A01-02"
    assert base.envio_do_lote(INS["A01"]).data == date(2026, 9, 17)
    assert base.envio_do_lote(INS["A02"]).data == date(2026, 9, 17)
    assert {item.lote: item.observacao for item in base.lotes()}["A02"] == "junto"
    assert r.envios_pendentes == 1  # uma linha da planilha = um envio, como no total de origem
    assert ("lote combinado", "A01-02") in {(d.tipo, d.lote) for d in r.divergencias}


def test_lote_combinado_sem_cadastro_nao_inventa_inscricao(tmp_path, base):
    pend = [["A01-02", NUM["A01"], "x", None, "x", None, None]]
    cad, ctl = preparar(tmp_path, pend, [], lotes_cadastro=("A03",))
    r = migrar(base, cad, ctl, EMP, AGORA)
    assert {item.lote for item in base.lotes()} == {"A03"}
    assert "lote combinado sem cadastro" in {d.tipo for d in r.divergencias}


@pytest.mark.parametrize("texto", ["2026-09-17", "17/09/2026", "2026-09-17 00:00:00"])
def test_data_de_envio_em_texto_nos_formatos_comuns(tmp_path, base, texto):
    cad, ctl = preparar(tmp_path, [["A01", NUM["A01"], "x", None, "x", texto, None]], [])
    migrar(base, cad, ctl, EMP, AGORA)
    assert base.envio_do_lote(INS["A01"]).data == date(2026, 9, 17)


def test_inscricao_invalida_no_cadastro_diz_qual_lote(tmp_path, base):
    cad = cadastro(tmp_path, [("A01", "", "m1"), ("A02", INS["A02"], "m2")])
    ctl = controle(tmp_path, [], [])
    with pytest.raises(PlanilhaError, match="A01"):
        migrar(base, cad, ctl, EMP, AGORA)
    assert base.lotes() == []


def test_inscricao_invalida_no_controle_diz_qual_lote(tmp_path, base):
    cad, ctl = preparar(tmp_path, [["A01", "abc", "x", None, "x", None, None]], [])
    with pytest.raises(PlanilhaError, match="A01"):
        migrar(base, cad, ctl, EMP, AGORA)


def test_lote_combinado_com_numero_em_branco_nao_aborta(tmp_path, base):
    pend = [["A01-02", None, "x", None, "x", datetime(2026, 9, 17), None]]
    cad, ctl = preparar(tmp_path, pend, [])
    r = migrar(base, cad, ctl, EMP, AGORA)
    assert base.envio_do_lote(INS["A01"]).data == date(2026, 9, 17)
    assert "lote combinado" in {d.tipo for d in r.divergencias}


def test_mesma_inscricao_em_dois_lotes_do_cadastro_e_erro(tmp_path, base):
    cad = cadastro(tmp_path, [("A01", INS["A01"], "m1"), ("A02", INS["A01"], "m2")])
    ctl = controle(tmp_path, [], [])
    with pytest.raises(PlanilhaError, match="repetida"):
        migrar(base, cad, ctl, EMP, AGORA)
    assert base.lotes() == []


def test_lote_so_no_controle_com_inscricao_de_outro_lote_e_erro(tmp_path, base):
    # B01 não está no cadastro e reaproveitaria a inscrição de A01: sobrescreveria o lote em silêncio
    cad, ctl = preparar(
        tmp_path, [["B01", NUM["A01"], "x", None, "x", None, None]], [], lotes_cadastro=("A01",)
    )
    with pytest.raises(PlanilhaError, match="repetida"):
        migrar(base, cad, ctl, EMP, AGORA)
