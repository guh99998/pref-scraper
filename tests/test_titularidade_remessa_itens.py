from datetime import date, datetime

import pytest

from pref_scraper.titularidade.base import Base, LoteCadastro


@pytest.fixture
def base(tmp_path):
    b = Base.abrir(tmp_path / "t.db")
    yield b
    b.fechar()


def criar(base, lotes):
    inscricoes = [f"000100000000000{i}" for i in range(len(lotes))]
    base.salvar_lotes([LoteCadastro(i, "Jardim", lote) for i, lote in zip(inscricoes, lotes, strict=True)])
    itens = [(i, {"migrado": True}) for i in inscricoes]  # remessa do histórico: sem lote no JSON
    return base.criar_remessa_com_requerimentos(datetime(2026, 11, 1), itens)


def test_remessa_nao_entregue_marca_todos_como_aguardando(base):
    n = criar(base, ["A01", "A02"])
    assert base.itens_da_remessa(n) == [("A01", "aguardando entrega"), ("A02", "aguardando entrega")]


def test_entrega_distingue_entregues_e_fora_da_entrega(base):
    n = criar(base, ["A01", "A02", "A03"])
    base.registrar_entrega(n, date(2026, 11, 3), ["0001000000000001"])
    assert base.itens_da_remessa(n) == [("A01", "entregue"), ("A02", "fora da entrega"), ("A03", "entregue")]
