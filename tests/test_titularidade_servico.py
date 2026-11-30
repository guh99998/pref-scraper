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
    assert servico.classificar_lote(_lote(base, "A03"), HOJE).situacao is Situacao.SEM_CLIENTE


def test_idade_da_importacao_em_dias(servico):
    assert servico.dias_desde_importacao(date(2026, 11, 14)) == 10


def test_idade_sem_importacao_e_none(tmp_path):
    b = Base.abrir(tmp_path / "x.db")
    assert Servico(b, EMPRESA, lambda: AGORA).dias_desde_importacao(HOJE) is None
    b.fechar()


def _lote(base, codigo):
    return next(item for item in base.lotes() if item.lote == codigo)
