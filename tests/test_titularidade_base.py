import sqlite3
from datetime import date, datetime

import pytest

from pref_scraper.titularidade.base import (
    Base,
    ContratoLinha,
    LoteCadastro,
    ParceiroLinha,
)
from pref_scraper.titularidade.regras import Titular

AGORA = datetime(2026, 11, 4, 10, 0)
EMP = "Loteamento Teste"


@pytest.fixture
def base(tmp_path):
    b = Base.abrir(tmp_path / "pasta" / "titularidade.db")
    yield b
    b.fechar()


def lote(codigo="A01", inscricao="0001000000000001", matricula="100"):
    return LoteCadastro(inscricao, EMP, codigo, matricula, "")


def parceiro(codigo="1", nome="Ana Souza", doc="111.444.777-35"):
    return ParceiroLinha(codigo, nome, doc, "", "Rua Um, 10", "(35) 99999-0000")


def contrato(numero="10", situacao="Confirmado", parceiro_codigo="1", lotes=("A01",)):
    return ContratoLinha(numero, situacao, parceiro_codigo, EMP, "QUADRA A LOTE 01", list(lotes))


def test_abrir_cria_pasta_e_esquema_versionado(base):
    assert base.versao_esquema() == 1
    assert base.caminho.exists()


def test_reabrir_mantem_dados(tmp_path):
    caminho = tmp_path / "x.db"
    b = Base.abrir(caminho)
    b.salvar_lotes([lote()])
    b.fechar()
    b2 = Base.abrir(caminho)
    assert [x.lote for x in b2.lotes()] == ["A01"]
    b2.fechar()


def test_esquema_de_versao_futura_e_recusado(tmp_path):
    caminho = tmp_path / "x.db"
    b = Base.abrir(caminho)
    b._con.execute("UPDATE meta SET valor='99' WHERE chave='versao_esquema'")
    b._con.commit()
    b.fechar()
    with pytest.raises(RuntimeError, match="versão"):
        Base.abrir(caminho)


def test_salvar_lotes_atualiza_sem_apagar_observacao(base):
    base.salvar_lotes([lote()])
    base.definir_observacao("0001000000000001", "conferir com o cartório")
    base.salvar_lotes([lote(matricula="200")])
    (item,) = base.lotes()
    assert item.matricula == "200" and item.observacao == "conferir com o cartório"


def test_contratos_do_lote_junta_cliente_e_filtra_por_lote(base):
    base.salvar_lotes([lote("A01"), lote("A02", "0001000000000002")])
    base.substituir_contratos(
        [parceiro()],
        [contrato("10", lotes=("A01",)), contrato("11", lotes=("A02",))],
        "arq.xlsx",
        AGORA,
    )
    (c,) = base.contratos_do_lote(EMP, "A01")
    assert c.numero == "10" and c.situacao == "Confirmado"
    assert c.cliente.nome == "Ana Souza" and c.cliente.telefone == "(35) 99999-0000"


def test_contrato_com_varios_lotes_aparece_em_cada_um(base):
    base.substituir_contratos([parceiro()], [contrato(lotes=("A01", "A02"))], "a.xlsx", AGORA)
    assert len(base.contratos_do_lote(EMP, "A01")) == 1
    assert len(base.contratos_do_lote(EMP, "A02")) == 1


def test_substituir_contratos_troca_a_importacao_anterior(base):
    base.substituir_contratos([parceiro()], [contrato("10")], "a.xlsx", AGORA)
    base.substituir_contratos([parceiro("2", "Bia")], [contrato("20", parceiro_codigo="2")], "b.xlsx", AGORA)
    (c,) = base.contratos_do_lote(EMP, "A01")
    assert c.numero == "20" and c.cliente.nome == "Bia"


def test_importacao_registra_data_e_totais(base):
    assert base.ultima_importacao() is None
    base.substituir_contratos([parceiro()], [contrato()], "a.xlsx", AGORA)
    imp = base.ultima_importacao()
    assert imp.data == AGORA and imp.arquivo == "a.xlsx"
    assert imp.total_contratos == 1 and imp.total_parceiros == 1


def test_consulta_valida_guarda_a_mais_recente(base):
    base.registrar_consulta("I1", AGORA, Titular("Empresa", "123"), False)
    base.registrar_consulta("I1", datetime(2026, 11, 5, 9, 0), Titular("Ana", ""), True)
    c = base.ultima_consulta_valida("I1")
    assert c.proprietario.nome == "Ana" and c.divida_vencida is True


def test_erro_do_portal_mantem_o_ultimo_resultado_valido(base):
    base.registrar_consulta("I1", AGORA, Titular("Empresa", "123"), False)
    base.registrar_consulta("I1", datetime(2026, 11, 5), None, None, erro="portal fora do ar")
    c = base.ultima_consulta_valida("I1")
    assert c.proprietario.nome == "Empresa" and c.divida_vencida is False
    assert base.ultimo_erro("I1") == "portal fora do ar"


def test_sem_consulta_devolve_none(base):
    assert base.ultima_consulta_valida("I1") is None


def test_consultados_no_dia_lista_so_as_validas_daquele_dia(base):
    base.registrar_consulta("I1", AGORA, Titular("E", ""), False)
    base.registrar_consulta("I2", AGORA, None, None, erro="x")
    base.registrar_consulta("I3", datetime(2026, 11, 3, 10), Titular("E", ""), False)
    assert base.consultados_no_dia(date(2026, 11, 4)) == {"I1"}


def test_envio_so_existe_depois_da_entrega(base):
    r = base.criar_remessa(AGORA)
    base.registrar_requerimento(r, "I1", {"cliente": {"nome": "Ana", "doc": "1"}})
    assert base.envio_do_lote("I1") is None
    base.registrar_entrega(r, date(2026, 11, 5))
    envio = base.envio_do_lote("I1")
    assert envio.data == date(2026, 11, 5) and envio.cliente == Titular("Ana", "1")


def test_entrega_exceto_nao_conta_como_enviado(base):
    r = base.criar_remessa(AGORA)
    base.registrar_requerimento(r, "I1", {})
    base.registrar_requerimento(r, "I2", {})
    base.registrar_entrega(r, date(2026, 11, 5), exceto=["I2"])
    assert base.envio_do_lote("I1") is not None
    assert base.envio_do_lote("I2") is None


def test_entrega_duas_vezes_e_recusada(base):
    r = base.criar_remessa(AGORA)
    base.registrar_entrega(r, date(2026, 11, 5))
    with pytest.raises(ValueError, match="já"):
        base.registrar_entrega(r, date(2026, 11, 6))


def test_remessa_inexistente_e_recusada(base):
    with pytest.raises(ValueError, match="não existe"):
        base.registrar_entrega(99, date(2026, 11, 5))


def test_envio_legado_nao_tem_cliente(base):
    r = base.criar_remessa(AGORA)
    base.registrar_requerimento(r, "I1", {})
    base.registrar_entrega(r, date(2026, 9, 17))
    assert base.envio_do_lote("I1").cliente is None


def test_envio_comum_e_de_troca(base):
    r = base.criar_remessa(AGORA)
    base.registrar_requerimento(r, "I1", {"cliente": {"nome": "Ana", "doc": "1"}})
    base.registrar_entrega(r, date(2026, 11, 5))
    assert base.envio_do_lote("I1").tipo == "troca"


def test_envio_de_retorno_traz_o_tipo_e_nao_tem_cliente(base):
    r = base.criar_remessa(AGORA)
    base.registrar_requerimento(r, "I1", {"tipo": "retorno", "removido": {"nome": "Marcelo", "doc": "2"}})
    base.registrar_entrega(r, date(2026, 11, 5))
    envio = base.envio_do_lote("I1")
    assert envio.tipo == "retorno" and envio.cliente is None


def test_reimportar_nao_apaga_envios_nem_consultas(base):
    base.substituir_contratos([parceiro()], [contrato()], "a.xlsx", AGORA)
    base.registrar_consulta("I1", AGORA, Titular("E", ""), False)
    r = base.criar_remessa(AGORA)
    base.registrar_requerimento(r, "I1", {})
    base.registrar_entrega(r, date(2026, 11, 5))
    base.substituir_contratos([parceiro()], [contrato()], "b.xlsx", AGORA)
    assert base.envio_do_lote("I1").data == date(2026, 11, 5)
    assert base.ultima_consulta_valida("I1") is not None


def test_backup_copia_a_base(base):
    base.salvar_lotes([lote()])
    destino = base.backup(AGORA)
    assert destino.exists() and destino.suffix == ".bak" and destino.stat().st_size > 0
    con = sqlite3.connect(destino)
    assert con.execute("SELECT COUNT(*) FROM lote").fetchone()[0] == 1
    con.close()


def test_unidade_ilegivel_do_contrato_marca_o_lote(base):
    base.substituir_contratos(
        [parceiro()],
        [ContratoLinha("10", "Confirmado", "1", EMP, "QUADRA A LOTE 01 / LOTE 02", ["A01"], legivel=False)],
        "a.xlsx",
        AGORA,
    )
    assert base.unidade_legivel(EMP, "A01") is False
    assert base.unidade_legivel(EMP, "A02") is True


def test_consultado_em_devolve_a_data_da_ultima_consulta_valida(base):
    assert base.consultado_em("I1") is None
    base.registrar_consulta("I1", AGORA, Titular("E", ""), False)
    base.registrar_consulta("I1", datetime(2026, 11, 5), None, None, erro="fora")
    assert base.consultado_em("I1") == AGORA


def test_excluir_remessa_pendente_nao_apaga_remessa_entregue(base):
    entregue = base.criar_remessa_com_requerimentos(AGORA, [("I1", {})])
    base.registrar_entrega(entregue, date(2026, 11, 5))
    pendente = base.criar_remessa_com_requerimentos(AGORA, [("I2", {})])
    base.excluir_remessa_pendente(entregue)
    base.excluir_remessa_pendente(pendente)
    assert base.remessa(entregue) is not None and base.envio_do_lote("I1") is not None
    assert base.remessa(pendente) is None and base.lotes_em_remessa_pendente() == {}


# --- spec 005: lotes à venda -----------------------------------------------------------------------


def test_005_substituir_vendas_troca_a_lista_anterior(tmp_path):
    from datetime import datetime

    base = Base.abrir(tmp_path / "v.db")
    try:
        assert base.vendas_atualizadas_em() is None
        assert not base.lote_a_venda("Emp", "B31")
        base.substituir_vendas("Emp", {"B31": "LIVRE", "C06": "RESERVADO"}, datetime(2026, 11, 6, 9, 0))
        assert base.lote_a_venda("Emp", "B31") and base.lote_a_venda("Emp", "C06")
        assert not base.lote_a_venda("Outro", "B31")  # só vale no empreendimento da planilha
        base.substituir_vendas("Emp", {"C06": "RESERVADO"}, datetime(2026, 11, 7, 9, 0))
        assert not base.lote_a_venda("Emp", "B31") and base.lote_a_venda("Emp", "C06")
        assert base.vendas_atualizadas_em() == datetime(2026, 11, 7, 9, 0)
        base.substituir_vendas("Emp", {}, datetime(2026, 11, 8, 9, 0))  # ninguém à venda é válido
        assert not base.lote_a_venda("Emp", "C06")
        assert base.vendas_atualizadas_em() == datetime(2026, 11, 8, 9, 0)
    finally:
        base.fechar()


def test_005_base_antiga_ganha_a_tabela_de_vendas(tmp_path):
    import sqlite3

    from pref_scraper.titularidade.base import Base

    caminho = tmp_path / "antiga.db"
    Base.abrir(caminho).fechar()
    con = sqlite3.connect(caminho)
    con.execute("DROP TABLE IF EXISTS venda_lote")
    con.commit()
    con.close()
    base = Base.abrir(caminho)
    try:
        assert not base.lote_a_venda("Emp", "A01")
    finally:
        base.fechar()


def test_lote_ignorado_grava_lista_e_desfaz(tmp_path):
    from pref_scraper.titularidade.base import Base

    b = Base.abrir(tmp_path / "t.db")
    assert b.motivo_ignorado("Jardim", "B07") == ""
    b.ignorar_lote("Jardim", "B07", "unificado ao B12")
    assert b.motivo_ignorado("Jardim", "B07") == "unificado ao B12"
    assert b.lotes_ignorados() == [("Jardim", "B07", "unificado ao B12")]
    assert b.deixar_de_ignorar_lote("Jardim", "B07") is True
    assert b.deixar_de_ignorar_lote("Jardim", "B07") is False
    assert b.motivo_ignorado("Jardim", "B07") == ""


def test_cessao_confirmada_grava_e_desfaz(tmp_path):
    from pref_scraper.titularidade.base import Base

    b = Base.abrir(tmp_path / "t.db")
    assert b.cedente_da_cessao("Jardim", "B33") == ""
    b.confirmar_cessao("Jardim", "B33", "Ana Cedente", "cessão para o comprador")
    assert b.cedente_da_cessao("Jardim", "B33") == "Ana Cedente"
    assert b.deixar_de_confirmar_cessao("Jardim", "B33") is True
    assert b.cedente_da_cessao("Jardim", "B33") == ""
