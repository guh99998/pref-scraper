from datetime import date, datetime

import pytest

from pref_scraper.models import InformacoesImovel
from pref_scraper.titularidade.base import Base, ContratoLinha, LoteCadastro, ParceiroLinha
from pref_scraper.titularidade.configuracao import Empresa
from pref_scraper.titularidade.regras import Situacao, Titular
from pref_scraper.titularidade.servico import Servico

EMP = "Loteamento Teste"
EMPRESA = Empresa(
    "Empresa Exemplo Ltda", "Exemplo", "11.222.333/0001-81", "Rua Exemplo, 100", "Monte Sião", "Maria Exemplo"
)
HOJE = date(2026, 11, 4)
AGORA = datetime(2026, 11, 4, 10, 0)
INS = {"A01": "0001000000000011", "A02": "0001000000000022", "A03": "0001000000000033"}


class PortalFalso:
    """Substitui o ScraperService: nada de Chrome."""

    def __init__(self, respostas):
        self.respostas = respostas  # inscricao -> InformacoesImovel | Exception
        self.consultadas = []

    def obter_informacoes(self, inscricao):
        self.consultadas.append(inscricao)
        r = self.respostas[inscricao]
        if isinstance(r, Exception):
            raise r
        return r


def info(dono, doc="", debito=False):
    return InformacoesImovel("1", "1", dono, debito, doc)


@pytest.fixture
def base(tmp_path):
    b = Base.abrir(tmp_path / "t.db")
    b.salvar_lotes([LoteCadastro(INS[c], EMP, c) for c in INS])
    b.substituir_contratos(
        [ParceiroLinha("1", "Ana Souza", "111.444.777-35", "", "Rua Um, 10", "(35)99999-0000")],
        [ContratoLinha("10", "Confirmado", "1", EMP, "QUADRA A LOTE 01", ["A01", "A02"])],
        "a.xlsx",
        AGORA,
    )
    yield b
    b.fechar()


@pytest.fixture
def servico(base):
    return Servico(base, EMPRESA, lambda: AGORA)


def portal_padrao():
    return PortalFalso({i: info("EMPRESA EXEMPLO LTDA", "11.222.333/0001-81") for i in INS.values()})


def test_verificar_consulta_todos_e_registra(servico, base):
    portal = portal_padrao()
    r = servico.verificar(portal)
    assert (r.ok, r.erros) == (3, 0)
    assert base.ultima_consulta_valida(INS["A01"]).proprietario.nome == "EMPRESA EXEMPLO LTDA"


def test_verificar_registra_documento_e_divida(servico, base):
    portal = PortalFalso({**portal_padrao().respostas, INS["A01"]: info("Ana Souza", "111.444.777-35", True)})
    servico.verificar(portal)
    c = base.ultima_consulta_valida(INS["A01"])
    assert c.proprietario == Titular("Ana Souza", "111.444.777-35") and c.divida_vencida is True


def test_erro_em_um_lote_nao_interrompe_e_nao_vira_sem_divida(servico, base):
    portal = PortalFalso({**portal_padrao().respostas, INS["A02"]: RuntimeError("portal fora do ar")})
    r = servico.verificar(portal)
    assert (r.ok, r.erros) == (2, 1)
    assert base.ultima_consulta_valida(INS["A02"]) is None
    assert base.ultimo_erro(INS["A02"]) == "portal fora do ar"
    assert servico.classificar_lote(_lote(base, "A02"), HOJE).situacao is Situacao.NAO_VERIFICADO


def test_erro_mantem_ultimo_resultado_valido(servico, base):
    base.registrar_consulta(INS["A01"], datetime(2026, 11, 3), Titular("Ana Souza", "111.444.777-35"), False)
    portal = PortalFalso({**portal_padrao().respostas, INS["A01"]: RuntimeError("fora")})
    servico.verificar(portal)
    assert servico.classificar_lote(_lote(base, "A01"), HOJE).situacao is Situacao.CONCLUIDO


def test_retoma_sem_repetir_lotes_ja_consultados_no_dia(servico, base):
    base.registrar_consulta(INS["A01"], AGORA, EMPRESA.titular, False)
    portal = portal_padrao()
    r = servico.verificar(portal)
    assert INS["A01"] not in portal.consultadas and r.ja_feitos == 1 and r.ok == 2


def test_lote_com_erro_e_tentado_de_novo_na_retomada(servico, base):
    base.registrar_consulta(INS["A01"], AGORA, None, None, erro="fora")
    portal = portal_padrao()
    servico.verificar(portal)
    assert INS["A01"] in portal.consultadas


def test_limite_restringe_a_quantidade_consultada(servico):
    portal = portal_padrao()
    r = servico.verificar(portal, limite=2)
    assert len(portal.consultadas) == 2 and r.ok == 2 and r.restantes == 1


def test_enviados_sao_consultados_primeiro(servico, base):
    rem = base.criar_remessa(AGORA)
    base.registrar_requerimento(rem, INS["A03"], {})
    base.registrar_entrega(rem, date(2026, 9, 17))
    portal = portal_padrao()
    servico.verificar(portal, limite=1)
    assert portal.consultadas == [INS["A03"]]


def test_progresso_e_informado_por_lote(servico):
    eventos = []
    servico.verificar(portal_padrao(), ao_consultar=lambda lote, ok, detalhe: eventos.append((lote.lote, ok)))
    assert sorted(eventos) == [("A01", True), ("A02", True), ("A03", True)]


def test_classifica_apto_depois_de_verificar(servico, base):
    servico.verificar(portal_padrao())
    assert servico.classificar_lote(_lote(base, "A01"), HOJE).situacao is Situacao.APTO
    assert servico.classificar_lote(_lote(base, "A03"), HOJE).situacao is Situacao.DISPONIVEL


def test_idade_da_importacao_em_dias(servico):
    assert servico.dias_desde_importacao(date(2026, 11, 14)) == 10


def test_idade_sem_importacao_e_none(tmp_path):
    b = Base.abrir(tmp_path / "x.db")
    assert Servico(b, EMPRESA, lambda: AGORA).dias_desde_importacao(HOJE) is None
    b.fechar()


def _lote(base, codigo):
    return next(item for item in base.lotes() if item.lote == codigo)


# --- gerar remessa e registrar entrega -------------------------------------------------------------

from pref_scraper.titularidade.servico import DadosAntigosError, EnvioInvalidoError  # noqa: E402


def portal_com(**por_lote):
    respostas = portal_padrao().respostas
    for codigo, resposta in por_lote.items():
        respostas[INS[codigo]] = resposta
    return PortalFalso(respostas)


def test_gerar_inclui_so_aptos_reconsultados_e_cria_remessa_e_pdf(servico, base, tmp_path):
    servico.verificar(portal_padrao())
    portal = portal_padrao()
    r = servico.gerar(portal, tmp_path / "saida", HOJE)
    assert [x.lote for x in r.incluidos] == ["A01", "A02"]
    assert sorted(portal.consultadas) == sorted([INS["A01"], INS["A02"]])  # reconsultou só os aptos
    assert r.pdf.name == f"remessa-{r.remessa}.pdf" and r.pdf.exists()
    assert base.envio_do_lote(INS["A01"]) is None  # só vira envio depois do `enviado`


def test_gerar_guarda_copia_dos_dados_usados(servico, base, tmp_path):
    servico.verificar(portal_padrao())
    r = servico.gerar(portal_padrao(), tmp_path, HOJE)
    itens = dict(base.requerimentos_da_remessa(r.remessa))
    assert itens[INS["A01"]]["cliente"]["nome"] == "Ana Souza"
    assert itens[INS["A01"]]["data"] == "2026-11-04"


def test_gerar_exclui_quem_ficou_com_divida_na_reconsulta(servico, base, tmp_path):
    servico.verificar(portal_padrao())
    portal = portal_com(A02=info("EMPRESA EXEMPLO LTDA", "11.222.333/0001-81", debito=True))
    r = servico.gerar(portal, tmp_path, HOJE)
    assert [x.lote for x in r.incluidos] == ["A01"]
    assert [(lote.lote, c.situacao) for lote, c in r.excluidos] == [("A02", Situacao.VENCIDO)]


def test_gerar_exclui_quem_deu_erro_na_reconsulta_mesmo_com_consulta_antiga(servico, base, tmp_path):
    # consulta válida de ontem: não pode ser usada, o documento declara "sem dívidas até a presente data"
    for codigo in ("A01", "A02"):
        base.registrar_consulta(INS[codigo], datetime(2026, 11, 3, 9), EMPRESA.titular, False)
    portal = portal_com(A01=RuntimeError("fora do ar"))
    r = servico.gerar(portal, tmp_path, HOJE)
    assert [x.lote for x in r.incluidos] == ["A02"]
    assert [lote.lote for lote, _ in r.erros] == ["A01"]


def test_gerar_nunca_usa_consulta_de_ontem_sem_reconsultar(servico, base, tmp_path):
    for codigo in ("A01", "A02"):
        base.registrar_consulta(INS[codigo], datetime(2026, 11, 3, 9), EMPRESA.titular, False)
    portal = portal_padrao()
    servico.gerar(portal, tmp_path, HOJE)
    assert sorted(portal.consultadas) == sorted([INS["A01"], INS["A02"]])


def test_gerar_sem_aptos_nao_cria_remessa_nem_pdf(servico, base, tmp_path):
    r = servico.gerar(portal_padrao(), tmp_path, HOJE)  # nada verificado: ninguém é apto
    assert r.remessa is None and r.pdf is None and r.incluidos == []
    assert not base.tem_remessas() and not list(tmp_path.glob("*.pdf"))


def test_gerar_recusa_dados_de_contrato_antigos(servico, tmp_path):
    servico.verificar(portal_padrao())
    with pytest.raises(DadosAntigosError, match="importação"):
        servico.gerar(portal_padrao(), tmp_path, date(2026, 11, 12))  # 8 dias depois


def test_gerar_aceita_dados_antigos_com_confirmacao(servico, tmp_path):
    servico.verificar(portal_padrao())
    r = servico.gerar(portal_padrao(), tmp_path, date(2026, 11, 12), aceitar_dados_antigos=True)
    assert r.remessa is not None


def test_gerar_com_sete_dias_ainda_vale(servico, tmp_path):
    servico.verificar(portal_padrao())
    assert servico.gerar(portal_padrao(), tmp_path, date(2026, 11, 11)).remessa is not None


def test_gerar_sem_importacao_e_recusado(tmp_path):
    b = Base.abrir(tmp_path / "x.db")
    with pytest.raises(DadosAntigosError, match="Nenhuma importação"):
        Servico(b, EMPRESA, lambda: AGORA).gerar(portal_padrao(), tmp_path, HOJE)
    b.fechar()


def test_pdf_nao_fica_orfao_se_a_remessa_falha(servico, base, tmp_path, monkeypatch):
    servico.verificar(portal_padrao())

    def quebra(*a, **k):
        raise RuntimeError("disco cheio")

    monkeypatch.setattr(base, "criar_remessa_com_requerimentos", quebra)
    with pytest.raises(RuntimeError):
        servico.gerar(portal_padrao(), tmp_path, HOJE)
    assert not list(tmp_path.glob("*.pdf"))


def _gerar_remessa(servico, tmp_path):
    servico.verificar(portal_padrao())
    return servico.gerar(portal_padrao(), tmp_path, HOJE).remessa


def test_enviado_registra_entrega_e_vira_aguardando(servico, base, tmp_path):
    remessa = _gerar_remessa(servico, tmp_path)
    r = servico.registrar_envio(remessa, date(2026, 11, 4))
    assert r.enviados == 2 and r.avisos == []
    assert servico.classificar_lote(_lote(base, "A01"), HOJE).situacao is Situacao.AGUARDANDO


def test_enviado_avisa_quando_a_entrega_e_em_outra_data(servico, tmp_path):
    remessa = _gerar_remessa(servico, tmp_path)
    r = servico.registrar_envio(remessa, date(2026, 11, 6), hoje=date(2026, 11, 6))
    assert len(r.avisos) == 1 and "04/11/2026" in r.avisos[0] and "defasada" in r.avisos[0]


def test_enviado_exceto_deixa_o_lote_de_fora(servico, base, tmp_path):
    remessa = _gerar_remessa(servico, tmp_path)
    r = servico.registrar_envio(remessa, date(2026, 11, 4), exceto=["a02"])
    assert r.enviados == 1 and r.exceto == ["A02"]
    assert base.envio_do_lote(INS["A02"]) is None
    assert servico.classificar_lote(_lote(base, "A02"), HOJE).situacao is Situacao.APTO


def test_enviado_exceto_de_lote_fora_da_remessa_e_erro_e_nao_grava(servico, base, tmp_path):
    remessa = _gerar_remessa(servico, tmp_path)
    with pytest.raises(EnvioInvalidoError, match="Z99"):
        servico.registrar_envio(remessa, date(2026, 11, 4), exceto=["Z99"])
    assert base.envio_do_lote(INS["A01"]) is None


def test_enviado_remessa_inexistente(servico):
    with pytest.raises(EnvioInvalidoError, match="não existe"):
        servico.registrar_envio(42, date(2026, 11, 4))


def test_enviado_duas_vezes_e_recusado(servico, tmp_path):
    remessa = _gerar_remessa(servico, tmp_path)
    servico.registrar_envio(remessa, date(2026, 11, 4))
    with pytest.raises(EnvioInvalidoError, match="já"):
        servico.registrar_envio(remessa, date(2026, 11, 5))


# --- correções da revisão --------------------------------------------------------------------------


def test_lote_em_remessa_ainda_nao_entregue_nao_entra_em_outra_remessa(servico, base, tmp_path):
    servico.verificar(portal_padrao())
    primeira = servico.gerar(portal_padrao(), tmp_path, HOJE)
    segunda = servico.gerar(portal_padrao(), tmp_path, HOJE)
    assert segunda.remessa is None and segunda.incluidos == []
    em_remessa = {lote.lote: r for lote, r in segunda.em_remessa}
    assert em_remessa == {"A01": primeira.remessa, "A02": primeira.remessa}


def test_lote_excluido_do_enviado_volta_a_poder_entrar_em_nova_remessa(servico, base, tmp_path):
    servico.verificar(portal_padrao())
    r1 = servico.gerar(portal_padrao(), tmp_path, HOJE)
    servico.registrar_envio(r1.remessa, HOJE, exceto=["A02"])
    servico.verificar(portal_padrao())  # nova verificação no mesmo dia: já feita, vale a de hoje
    r2 = servico.gerar(portal_padrao(), tmp_path, HOJE)
    assert [x.lote for x in r2.incluidos] == ["A02"]


def test_exceto_ambiguo_entre_empreendimentos_e_erro(servico, base, tmp_path):
    base.salvar_lotes([LoteCadastro("0002000000000011", "Outro Loteamento", "A01")])
    rem = base.criar_remessa_com_requerimentos(AGORA, [(INS["A01"], {}), ("0002000000000011", {})])
    with pytest.raises(EnvioInvalidoError, match="ambígu"):
        servico.registrar_envio(rem, HOJE, exceto=["A01"])
    assert base.remessa(rem).entregue_em is None


def test_remessa_some_se_o_pdf_nao_puder_ser_gravado(servico, base, tmp_path, monkeypatch):
    servico.verificar(portal_padrao())

    def trava(*a, **k):
        raise PermissionError("arquivo aberto no leitor de PDF")

    monkeypatch.setattr("pref_scraper.titularidade.servico.os.replace", trava)
    with pytest.raises(PermissionError):
        servico.gerar(portal_padrao(), tmp_path, HOJE)
    assert not base.tem_remessas()
    assert not list(tmp_path.glob("*.tmp")) and not list(tmp_path.glob("*.pdf"))


def test_enviado_com_data_futura_e_recusado(servico, base, tmp_path):
    remessa = _gerar_remessa(servico, tmp_path)
    with pytest.raises(EnvioInvalidoError, match="futura"):
        servico.registrar_envio(remessa, date(2062, 11, 5), hoje=HOJE)
    assert base.remessa(remessa).entregue_em is None


def test_enviado_com_data_anterior_a_geracao_e_recusado(servico, base, tmp_path):
    remessa = _gerar_remessa(servico, tmp_path)
    with pytest.raises(EnvioInvalidoError, match="anterior"):
        servico.registrar_envio(remessa, date(2026, 11, 1), hoje=HOJE)


# --- retorno à empresa (distrato) ------------------------------------------------------------------

EX_COMPRADOR = ("MARCELO EXEMPLO", "222.555.888-96")


def test_lote_sem_contrato_em_nome_de_terceiro_e_retorno(servico, base):
    servico.verificar(portal_com(A03=info(*EX_COMPRADOR)))
    assert servico.classificar_lote(_lote(base, "A03"), HOJE).situacao is Situacao.RETORNO


def test_gerar_inclui_retorno_com_o_titular_removido(servico, base, tmp_path):
    portal = portal_com(A03=info(*EX_COMPRADOR))
    servico.verificar(portal)
    r = servico.gerar(portal_com(A03=info(*EX_COMPRADOR)), tmp_path, HOJE)
    assert [x.lote for x in r.incluidos] == ["A01", "A02", "A03"]
    itens = dict(base.requerimentos_da_remessa(r.remessa))
    assert itens[INS["A03"]]["tipo"] == "retorno"
    assert itens[INS["A03"]]["removido"] == {"nome": "MARCELO EXEMPLO", "doc": "222.555.888-96"}
    assert "cliente" in itens[INS["A01"]]  # os outros seguem sendo troca


def test_gerar_retorno_que_ficou_com_divida_na_reconsulta_fica_de_fora(servico, base, tmp_path):
    servico.verificar(portal_com(A03=info(*EX_COMPRADOR)))
    r = servico.gerar(portal_com(A03=info(*EX_COMPRADOR, debito=True)), tmp_path, HOJE)
    assert [x.lote for x in r.incluidos] == ["A01", "A02"]
    assert [(lote.lote, c.situacao) for lote, c in r.excluidos] == [("A03", Situacao.REVISAO)]


def test_gerar_nao_inclui_possivel_cessao(servico, base, tmp_path):
    portal = portal_com(A01=info("OUTRA PESSOA", "529.982.247-25"))
    servico.verificar(portal)
    r = servico.gerar(portal_com(A01=info("OUTRA PESSOA", "529.982.247-25")), tmp_path, HOJE)
    assert [x.lote for x in r.incluidos] == ["A02"]


def test_retorno_entregue_aguarda_e_fecha_quando_o_portal_volta_para_a_empresa(servico, base, tmp_path):
    servico.verificar(portal_com(A03=info(*EX_COMPRADOR)))
    r = servico.gerar(portal_com(A03=info(*EX_COMPRADOR)), tmp_path, HOJE)
    servico.registrar_envio(r.remessa, date(2026, 11, 4), hoje=HOJE)
    assert servico.classificar_lote(_lote(base, "A03"), HOJE).situacao is Situacao.AGUARDANDO
    base.registrar_consulta(INS["A03"], AGORA, EMPRESA.titular, False)
    assert servico.classificar_lote(_lote(base, "A03"), HOJE).situacao is Situacao.DISPONIVEL


# --- spec 005: lote à venda com contrato ativo -----------------------------------------------------


def test_005_lote_a_venda_com_contrato_ativo_vira_revisao_e_nao_entra_na_remessa(servico, base, tmp_path):
    from pref_scraper.titularidade.configuracao import Vendas

    # A01 e A02 têm contrato ativo (Ana); A03 não tem contrato
    servico.verificar(portal_padrao())
    antes = {c: servico.classificar_lote(LoteCadastro(INS[c], EMP, c), HOJE).situacao for c in INS}
    assert antes["A01"] is Situacao.APTO

    csv_texto = "Status,Quadra,Lote\nLIVRE,A,1\nVENDIDO,A,2\nRESERVADO,A,3\n"
    r = servico.atualizar_vendas(Vendas("abcDEF123_-abcDEF123_-xyz", "Aba", EMP), lambda url: csv_texto)
    assert r.a_venda == 2 and r.com_contrato == ["A01"]

    depois = {c: servico.classificar_lote(LoteCadastro(INS[c], EMP, c), HOJE) for c in INS}
    assert depois["A01"].situacao is Situacao.REVISAO
    assert "à venda" in " ".join(depois["A01"].motivos)
    assert depois["A02"].situacao is Situacao.APTO  # VENDIDO: nada muda
    assert depois["A03"].situacao is Situacao.DISPONIVEL  # à venda e sem contrato: nada muda

    g = servico.gerar(portal_padrao(), tmp_path / "r", HOJE, aceitar_dados_antigos=True)
    assert [x.lote for x in g.incluidos] == ["A02"]


def test_005_falha_na_leitura_mantem_a_lista_anterior(servico, base):
    from pref_scraper.titularidade.configuracao import Vendas
    from pref_scraper.titularidade.vendas import VendasError

    cfg = Vendas("abcDEF123_-abcDEF123_-xyz", "Aba", EMP)
    servico.atualizar_vendas(cfg, lambda url: "Status,Quadra,Lote\nLIVRE,A,1\n")
    with pytest.raises(VendasError):
        servico.atualizar_vendas(cfg, lambda url: "<html>login</html>")
    assert base.lote_a_venda(EMP, "A01")


# --- cancelar remessa ---------------------------------------------------------------------------------


def gerar_remessa(servico, pasta):
    servico.verificar(portal_padrao())
    return servico.gerar(portal_padrao(), pasta, HOJE, aceitar_dados_antigos=True)


def test_cancelar_remessa_pendente_libera_os_lotes_e_guarda_o_pdf(servico, base, tmp_path):
    from pref_scraper.titularidade.servico import cancelar_remessa

    pasta = tmp_path / "r"
    g = gerar_remessa(servico, pasta)
    assert g.remessa == 1 and base.lotes_em_remessa_pendente()
    pdf = cancelar_remessa(base, 1, pasta, AGORA)
    assert base.remessa(1) is None and not base.lotes_em_remessa_pendente()
    assert not (pasta / "remessa-1.pdf").exists()
    assert pdf == pasta / "remessa-1-cancelada-20261104-100000.pdf" and pdf.exists()
    nova = servico.gerar(portal_padrao(), pasta, HOJE, aceitar_dados_antigos=True)
    assert [x.lote for x in nova.incluidos] == ["A01", "A02"]
    assert (pasta / "remessa-1.pdf").exists() and pdf.exists()  # o número volta; o PDF cancelado fica


def test_cancelar_remessa_sem_pdf_na_pasta_funciona(servico, base, tmp_path):
    from pref_scraper.titularidade.servico import cancelar_remessa

    gerar_remessa(servico, tmp_path / "r")
    (tmp_path / "r" / "remessa-1.pdf").unlink()
    assert cancelar_remessa(base, 1, tmp_path / "r", AGORA) is None
    assert base.remessa(1) is None


def test_cancelar_remessa_inexistente_ou_entregue_e_erro(servico, base, tmp_path):
    from pref_scraper.titularidade.servico import EnvioInvalidoError, cancelar_remessa

    with pytest.raises(EnvioInvalidoError, match="não existe"):
        cancelar_remessa(base, 9, tmp_path, AGORA)
    gerar_remessa(servico, tmp_path / "r")
    servico.registrar_envio(1, HOJE)
    with pytest.raises(EnvioInvalidoError, match="já foi entregue"):
        cancelar_remessa(base, 1, tmp_path / "r", AGORA)
    assert base.remessa(1) is not None
