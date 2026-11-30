import json
from datetime import date, datetime

import pytest

from pref_scraper.painel.dados import montar_estado
from pref_scraper.titularidade.base import Base, ContratoLinha, LoteCadastro, ParceiroLinha
from pref_scraper.titularidade.configuracao import Empresa
from pref_scraper.titularidade.servico import Servico

EMP = "Loteamento Teste"
EMPRESA = Empresa(
    "Empresa Exemplo Ltda", "Exemplo", "11.222.333/0001-81", "Rua Exemplo, 100", "Monte Sião", "Maria Exemplo"
)
HOJE = date(2026, 11, 4)
AGORA = datetime(2026, 11, 4, 10, 0)
INS = {c: f"000100000000{n:04d}" for n, c in enumerate(["A01", "A02", "A03", "A04"], 1)}


@pytest.fixture
def servico(tmp_path):
    base = Base.abrir(tmp_path / "t.db")
    base.salvar_lotes([LoteCadastro(INS[c], EMP, c) for c in INS])
    base.substituir_contratos(
        [ParceiroLinha("1", "Ana Souza", "111.444.777-35", "", "Rua Um, 10", "(35)99999-0000")],
        [ContratoLinha("10", "Confirmado", "1", EMP, "x", ["A01", "A02"])],
        "dados.xlsx",
        datetime(2026, 11, 1, 9, 0),
    )
    for c in ("A01", "A02", "A03"):
        base.registrar_consulta(INS[c], AGORA, EMPRESA.titular, False)
    rem = base.criar_remessa_com_requerimentos(AGORA, [(INS["A02"], {})])
    base.registrar_entrega(rem, date(2026, 10, 25))
    base.criar_remessa_com_requerimentos(AGORA, [(INS["A01"], {})])  # remessa 2, ainda não entregue
    yield Servico(base, EMPRESA, lambda: AGORA)
    base.fechar()


def estado(servico, tmp_path):
    return montar_estado(servico, HOJE, tmp_path / "remessas")


def test_estado_e_serializavel_em_json(servico, tmp_path):
    json.dumps(estado(servico, tmp_path))


def test_resumo_na_ordem_do_relatorio_com_total(servico, tmp_path):
    e = estado(servico, tmp_path)
    assert e["resumo"] == [
        {"situacao": "apto", "total": 1},
        {"situacao": "aguardando", "total": 1},
        {"situacao": "não verificado", "total": 1},
        {"situacao": "disponível", "total": 1},
    ]
    assert e["total"] == 4


def test_lotes_trazem_os_campos_da_tabela(servico, tmp_path):
    lotes = {x["lote"]: x for x in estado(servico, tmp_path)["lotes"]}
    a02 = lotes["A02"]
    assert a02["cliente"] == "Ana Souza" and a02["situacao"] == "aguardando"
    assert a02["enviado_em"] == "2026-10-25" and a02["dias_desde_envio"] == 10
    assert lotes["A01"]["inscricao"] == INS["A01"] and lotes["A01"]["enviado_em"] is None


def test_importacao_informa_data_dias_e_arquivo(servico, tmp_path):
    imp = estado(servico, tmp_path)["importacao"]
    assert imp == {"data": "2026-11-01T09:00:00", "dias": 3, "arquivo": "dados.xlsx"}


def test_sem_importacao_vem_nulo(tmp_path):
    base = Base.abrir(tmp_path / "x.db")
    assert montar_estado(Servico(base, EMPRESA, lambda: AGORA), HOJE, tmp_path)["importacao"] is None
    base.fechar()


def test_remessas_listam_entrega_totais_e_pdf(servico, tmp_path):
    pasta = tmp_path / "remessas"
    pasta.mkdir()
    (pasta / "remessa-2.pdf").write_bytes(b"%PDF")
    r = {x["id"]: x for x in estado(servico, tmp_path)["remessas"]}
    assert r[1]["entregue_em"] == "2026-10-25" and r[1]["lotes"] == 1 and r[1]["pdf"] is False
    assert r[2]["entregue_em"] is None and r[2]["pdf"] is True


def test_remessas_mais_recentes_primeiro(servico, tmp_path):
    assert [x["id"] for x in estado(servico, tmp_path)["remessas"]] == [2, 1]


def test_base_vazia_devolve_listas_vazias(tmp_path):
    base = Base.abrir(tmp_path / "x.db")
    e = montar_estado(Servico(base, EMPRESA, lambda: AGORA), HOJE, tmp_path)
    assert e["lotes"] == [] and e["remessas"] == [] and e["resumo"] == [] and e["total"] == 0
    base.fechar()


def test_remessas_trazem_cada_lote_com_o_estado_da_entrega(servico, tmp_path):
    r = {x["id"]: x for x in estado(servico, tmp_path)["remessas"]}
    assert len(r[1]["itens"]) == r[1]["lotes"] and len(r[2]["itens"]) == r[2]["lotes"]
    assert {i["estado"] for i in r[1]["itens"]} == {"entregue"}
    assert {i["estado"] for i in r[2]["itens"]} == {"aguardando entrega"}
