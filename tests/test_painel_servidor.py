import http.client
import json
import threading
from datetime import date, datetime

import pytest

from pref_scraper.models import InformacoesImovel
from pref_scraper.titularidade.base import Base, ContratoLinha, LoteCadastro, ParceiroLinha
from pref_scraper.titularidade.configuracao import Empresa
from pref_scraper.titularidade.painel.servidor import Painel, criar_servidor

EMP = "Loteamento Teste"
EMPRESA = Empresa(
    "Empresa Exemplo Ltda", "Exemplo", "11.222.333/0001-81", "Rua Exemplo, 100", "Monte Sião", "Maria Exemplo"
)
INS = {"A01": "0001000000000011", "A02": "0001000000000022", "A03": "0001000000000033"}
TOKEN = "token-de-teste"


class PortalFalso:
    def __init__(self, falhas=()):
        self.falhas = set(falhas)
        self.consultadas = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def obter_informacoes(self, inscricao):
        self.consultadas.append(inscricao)
        if inscricao in self.falhas:
            raise RuntimeError("portal fora do ar")
        return InformacoesImovel("1", "1", "EMPRESA EXEMPLO LTDA", False, "11.222.333/0001-81")


@pytest.fixture
def ambiente(tmp_path):
    caminho = tmp_path / "t.db"
    base = Base.abrir(caminho)
    base.salvar_lotes([LoteCadastro(INS[c], EMP, c, "m") for c in INS])
    base.substituir_contratos(
        [ParceiroLinha("1", "Ana Souza", "111.444.777-35", "", "Rua Um, 10", "(35)99999-0000")],
        [ContratoLinha("10", "Confirmado", "1", EMP, "x", ["A01", "A02"])],
        "dados.xlsx",
        datetime.now(),
    )
    base.fechar()
    portais = []
    falhas = set()

    def fabrica(visivel, pasta):
        portal = PortalFalso(falhas)
        portais.append(portal)
        return portal

    painel = Painel(caminho, EMPRESA, fabrica, tmp_path / "remessas", TOKEN)
    servidor = criar_servidor(painel, 0)
    thread = threading.Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    yield painel, servidor, portais, falhas
    servidor.shutdown()
    servidor.server_close()


def chamar(servidor, metodo, caminho, corpo=None, token=TOKEN, host=None, cabecalhos=None, via="header"):
    porta = servidor.server_address[1]
    con = http.client.HTTPConnection("127.0.0.1", porta, timeout=10)
    headers = {"Host": host or f"127.0.0.1:{porta}", **(cabecalhos or {})}
    if token and via == "header":
        headers["X-Token"] = token
    if token and via == "query":
        caminho += ("&" if "?" in caminho else "?") + f"t={token}"
    dados = None
    if corpo is not None:
        dados = json.dumps(corpo)
        headers["Content-Type"] = "application/json"
    con.request(metodo, caminho, body=dados, headers=headers)
    r = con.getresponse()
    bruto = r.read()
    con.close()
    return r, bruto


def json_de(bruto):
    return json.loads(bruto.decode("utf-8"))


def estado_de(servidor):
    return json_de(chamar(servidor, "GET", "/api/estado")[1])


# --- segurança -----------------------------------------------------------------------------------


def test_servidor_so_escuta_em_127_0_0_1(ambiente):
    assert ambiente[1].server_address[0] == "127.0.0.1"


def test_sem_token_e_proibido(ambiente):
    r, _ = chamar(ambiente[1], "GET", "/api/estado", token=None)
    assert r.status == 403


def test_token_errado_e_proibido(ambiente):
    r, _ = chamar(ambiente[1], "GET", "/api/estado", token="outro")
    assert r.status == 403


def test_host_estranho_e_proibido_contra_dns_rebinding(ambiente):
    r, _ = chamar(ambiente[1], "GET", "/api/estado", host="atacante.example.com")
    assert r.status == 403


def test_localhost_tambem_e_aceito(ambiente):
    porta = ambiente[1].server_address[1]
    r, _ = chamar(ambiente[1], "GET", "/api/estado", host=f"localhost:{porta}")
    assert r.status == 200


def test_post_de_outra_origem_e_proibido(ambiente):
    origem = {"Origin": "http://atacante.example.com"}
    r, _ = chamar(ambiente[1], "POST", "/api/verificar", {}, cabecalhos=origem)
    assert r.status == 403


def test_respostas_nao_sao_guardadas_em_cache(ambiente):
    r, _ = chamar(ambiente[1], "GET", "/api/estado")
    assert r.getheader("Cache-Control") == "no-store"


def test_rota_inexistente_e_404(ambiente):
    r, _ = chamar(ambiente[1], "GET", "/nada")
    assert r.status == 404


# --- páginas e estado ------------------------------------------------------------------------------


def test_pagina_inicial_e_html_com_token_na_url(ambiente):
    r, corpo = chamar(ambiente[1], "GET", "/", via="query")
    assert r.status == 200 and r.getheader("Content-Type").startswith("text/html")
    assert b"<html" in corpo.lower()


def test_estado_traz_lotes_resumo_e_importacao(ambiente):
    r, corpo = chamar(ambiente[1], "GET", "/api/estado")
    estado = json_de(corpo)
    assert r.status == 200 and estado["total"] == 3
    assert {x["lote"] for x in estado["lotes"]} == {"A01", "A02", "A03"}
    assert estado["importacao"]["arquivo"] == "dados.xlsx"
    assert estado["tarefa"]["situacao"] == "ocioso"


def test_relatorio_excel_para_baixar(ambiente):
    r, corpo = chamar(ambiente[1], "GET", "/api/relatorio.xlsx", via="query")
    assert r.status == 200 and corpo[:2] == b"PK"
    assert "attachment" in r.getheader("Content-Disposition")


# --- tarefas -----------------------------------------------------------------------------------------


def test_verificar_roda_em_segundo_plano_e_grava(ambiente):
    painel, servidor, portais, _ = ambiente
    r, _ = chamar(servidor, "POST", "/api/verificar", {})
    assert r.status == 202
    painel.tarefas.aguardar(10)
    estado = estado_de(servidor)
    assert estado["tarefa"]["situacao"] == "concluida"
    assert (estado["tarefa"]["feitos"], estado["tarefa"]["total"]) == (3, 3)
    assert estado["tarefa"]["resultado"]["ok"] == 3
    assert {x["situacao"] for x in estado["lotes"]} == {"apto", "sem cliente"}


def test_verificar_com_limite(ambiente):
    painel, servidor, portais, _ = ambiente
    chamar(servidor, "POST", "/api/verificar", {"limite": 1})
    painel.tarefas.aguardar(10)
    assert len(portais[0].consultadas) == 1


def test_limite_invalido_e_422(ambiente):
    r, corpo = chamar(ambiente[1], "POST", "/api/verificar", {"limite": "muitos"})
    assert r.status == 422 and "limite" in json_de(corpo)["erro"]


def test_erro_de_um_lote_aparece_no_andamento_sem_parar(ambiente):
    painel, servidor, portais, falhas = ambiente
    falhas.add(INS["A01"])
    chamar(servidor, "POST", "/api/verificar", {})
    painel.tarefas.aguardar(10)
    t = estado_de(servidor)["tarefa"]
    assert t["resultado"] == {"ok": 2, "erros": 1, "ja_feitos": 0, "restantes": 0}
    assert any(m["tipo"] == "erro" and "portal fora do ar" in m["texto"] for m in t["mensagens"])


def test_segunda_tarefa_com_outra_rodando_e_409(ambiente):
    painel, servidor, _, _ = ambiente
    liberar = threading.Event()
    painel.tarefas.iniciar("verificar", lambda p: liberar.wait(10))
    r, corpo = chamar(servidor, "POST", "/api/verificar", {})
    assert r.status == 409 and "andamento" in json_de(corpo)["erro"]
    liberar.set()
    painel.tarefas.aguardar(10)


def test_gerar_cria_remessa_e_pdf_e_serve_o_pdf(ambiente):
    painel, servidor, _, _ = ambiente
    chamar(servidor, "POST", "/api/verificar", {})
    painel.tarefas.aguardar(10)
    r, _ = chamar(servidor, "POST", "/api/gerar", {})
    assert r.status == 202
    painel.tarefas.aguardar(20)
    estado = estado_de(servidor)
    assert estado["tarefa"]["resultado"]["remessa"] == 1
    assert estado["remessas"][0]["pdf"] is True
    r, pdf = chamar(servidor, "GET", "/remessa/1.pdf", via="query")
    assert r.status == 200 and pdf[:4] == b"%PDF"
    assert r.getheader("Content-Type") == "application/pdf"


def test_gerar_com_dados_antigos_pede_confirmacao(ambiente):
    painel, servidor, _, _ = ambiente
    base = Base.abrir(painel.caminho_base)
    base._con.execute("UPDATE importacao SET data = ?", (datetime(2020, 1, 1).isoformat(),))
    base._con.commit()
    base.fechar()
    r, corpo = chamar(servidor, "POST", "/api/gerar", {})
    assert r.status == 422 and "dados antigos" in json_de(corpo)["erro"].lower()
    r, _ = chamar(servidor, "POST", "/api/gerar", {"aceitar_dados_antigos": True})
    assert r.status == 202
    painel.tarefas.aguardar(10)


def test_enviado_registra_entrega(ambiente):
    painel, servidor, _, _ = ambiente
    chamar(servidor, "POST", "/api/verificar", {})
    painel.tarefas.aguardar(10)
    chamar(servidor, "POST", "/api/gerar", {})
    painel.tarefas.aguardar(20)
    pedido = {"remessa": 1, "data": date.today().isoformat(), "exceto": "A02"}
    r, corpo = chamar(servidor, "POST", "/api/enviado", pedido)
    assert r.status == 200 and json_de(corpo) == {"enviados": 1, "exceto": ["A02"], "avisos": []}
    lotes = {x["lote"]: x for x in estado_de(servidor)["lotes"]}
    assert lotes["A01"]["situacao"] == "aguardando" and lotes["A02"]["situacao"] == "apto"


def test_enviado_com_erro_de_regra_vira_422_com_mensagem(ambiente):
    r, corpo = chamar(ambiente[1], "POST", "/api/enviado", {"remessa": 99, "data": "2026-11-04"})
    assert r.status == 422 and "não existe" in json_de(corpo)["erro"]


def test_enviado_com_data_invalida_e_422(ambiente):
    r, corpo = chamar(ambiente[1], "POST", "/api/enviado", {"remessa": 1, "data": "ontem"})
    assert r.status == 422 and "data" in json_de(corpo)["erro"].lower()


def test_pdf_de_remessa_inexistente_e_404(ambiente):
    r, _ = chamar(ambiente[1], "GET", "/remessa/7.pdf", via="query")
    assert r.status == 404


def test_pdf_nao_sai_da_pasta_de_remessas(ambiente):
    r, _ = chamar(ambiente[1], "GET", "/remessa/..%2F..%2Ft.db.pdf", via="query")
    assert r.status == 404


def test_corpo_json_invalido_e_400(ambiente):
    porta = ambiente[1].server_address[1]
    con = http.client.HTTPConnection("127.0.0.1", porta, timeout=10)
    con.request("POST", "/api/verificar", body="{nao e json", headers={"X-Token": TOKEN})
    assert con.getresponse().status == 400


def test_pagina_tem_politica_de_seguranca_e_nao_chama_servicos_externos(ambiente):
    r, corpo = chamar(ambiente[1], "GET", "/", via="query")
    csp = r.getheader("Content-Security-Policy")
    assert "default-src 'self'" in csp and "img-src data:" in csp
    texto = corpo.decode("utf-8")
    assert "http://" not in texto and "https://" not in texto  # nada de CDN, fonte ou script externo
