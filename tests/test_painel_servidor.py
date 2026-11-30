import http.client
import json
import threading
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

import openpyxl
import pytest
from test_cli_titularidade import EMP as EMP_CLI
from test_cli_titularidade import xlsx_cadastro, xlsx_contratos, xlsx_controle

from pref_scraper.models import DadosImovel, InformacoesImovel
from pref_scraper.painel.servidor import Painel, criar_servidor
from pref_scraper.titularidade.base import Base, ContratoLinha, LoteCadastro, ParceiroLinha
from pref_scraper.titularidade.configuracao import Empresa

EMP = "Loteamento Teste"
EMPRESA = Empresa(
    "Empresa Exemplo Ltda", "Exemplo", "11.222.333/0001-81", "Rua Exemplo, 100", "Monte Sião", "Maria Exemplo"
)
INS = {"A01": "0001000000000011", "A02": "0001000000000022", "A03": "0001000000000033"}
TOKEN = "token-de-teste"
NL = chr(10)


class PortalFalso:
    def __init__(self, falhas=(), pasta=None):
        self.falhas = set(falhas)
        self.consultadas = []
        self.pasta = pasta
        self.dados = DadosImovel("Centro", "3", "8", "Rua Um", "10", "", "EMPRESA EXEMPLO LTDA", "")

    def buscar_imovel(self, inscricao):
        if inscricao in self.falhas:
            raise RuntimeError("imóvel não localizado")
        return self.dados

    def gerar(self, documento):
        arquivo = Path(self.pasta) / f"Centro_3_8 - {documento.nome}.pdf"
        arquivo.write_bytes(b"%PDF-1.4 falso")
        return arquivo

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
        portal = PortalFalso(falhas, pasta)
        portais.append(portal)
        return portal

    painel = Painel(caminho, EMPRESA, fabrica, tmp_path / "remessas", TOKEN, admin=True)
    servidor = criar_servidor(painel, 0)
    thread = threading.Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    yield painel, servidor, portais, falhas
    servidor.shutdown()
    servidor.server_close()
    painel.fechar()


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


def enviar(servidor, nome, conteudo, token=TOKEN):
    porta = servidor.server_address[1]
    con = http.client.HTTPConnection("127.0.0.1", porta, timeout=10)
    cabecalhos = {"Host": f"127.0.0.1:{porta}", "X-Token": token, "Content-Type": "application/octet-stream"}
    con.request("POST", "/api/upload?nome=" + quote(nome), body=conteudo, headers=cabecalhos)
    r = con.getresponse()
    bruto = r.read()
    con.close()
    return r, bruto


def xlsx_bytes(tmp_path, colunas=("Inscrição", "Dono"), linhas=(("0001", "Ana"), ("0002", "Beto"))):
    wb = openpyxl.Workbook()
    wb.active.append(list(colunas))
    for linha in linhas:
        wb.active.append(list(linha))
    caminho = tmp_path / "enviar.xlsx"
    wb.save(caminho)
    return caminho.read_bytes()


def arquivo_bytes(caminho):
    return Path(caminho).read_bytes()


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
    assert {x["situacao"] for x in estado["lotes"]} == {"apto", "disponível"}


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


# --- consulta de imóvel e documentos -------------------------------------------------------------------


def test_estado_lista_os_documentos_e_a_pasta_de_saida(ambiente):
    estado = estado_de(ambiente[1])
    assert [d["flag"] for d in estado["documentos"]][:2] == ["extrato", "certidao-negativa"]
    assert estado["saida"] == str(ambiente[0].pasta_saida)
    assert estado["empresa_configurada"] is True


def test_imovel_consulta_em_segundo_plano(ambiente):
    painel, servidor, portais, _ = ambiente
    r, _ = chamar(servidor, "POST", "/api/imovel", {"inscricao": " 0001000000000011 "})
    assert r.status == 202
    painel.tarefas.aguardar(10)
    resultado = estado_de(servidor)["tarefa"]["resultado"]
    assert resultado["inscricao"] == "0001000000000011" and resultado["endereco"] == "Rua Um, 10 - Centro"
    assert resultado["existe_debito"] is False


def test_imovel_sem_inscricao_e_422(ambiente):
    r, corpo = chamar(ambiente[1], "POST", "/api/imovel", {"inscricao": "  "})
    assert r.status == 422 and "inscrição" in json_de(corpo)["erro"].lower()


def test_documentos_gravam_na_pasta_de_saida_e_podem_ser_baixados(ambiente):
    painel, servidor, _, _ = ambiente
    pedido = {"inscricao": "0001", "documentos": ["extrato", "valor-venal"]}
    r, _ = chamar(servidor, "POST", "/api/documentos", pedido)
    assert r.status == 202
    painel.tarefas.aguardar(10)
    itens = estado_de(servidor)["tarefa"]["resultado"]["itens"]
    assert [i["estado"] for i in itens] == ["ok", "ok"]
    rel = itens[0]["arquivo"]
    assert rel.startswith("documentos/") and (painel.pasta_saida / rel).is_file()
    r, pdf = chamar(servidor, "GET", f"/api/arquivo?p={quote(rel)}", via="query")
    assert r.status == 200 and pdf.startswith(b"%PDF") and r.getheader("Content-Type") == "application/pdf"


def test_documentos_todos_e_nenhum(ambiente):
    painel, servidor, _, _ = ambiente
    r, corpo = chamar(servidor, "POST", "/api/documentos", {"inscricao": "0001", "documentos": []})
    assert r.status == 422 and "documento" in json_de(corpo)["erro"].lower()
    r, _ = chamar(servidor, "POST", "/api/documentos", {"inscricao": "0001", "documentos": "todos"})
    assert r.status == 202
    painel.tarefas.aguardar(10)
    assert len(estado_de(servidor)["tarefa"]["resultado"]["itens"]) == 6


def test_documento_desconhecido_e_422(ambiente):
    r, corpo = chamar(ambiente[1], "POST", "/api/documentos", {"inscricao": "1", "documentos": ["xyz"]})
    assert r.status == 422 and "xyz" in json_de(corpo)["erro"]


def test_arquivo_fora_da_pasta_de_saida_e_404(ambiente):
    painel, servidor, _, _ = ambiente
    (painel.pasta_saida.parent / "segredo.pdf").write_bytes(b"%PDF segredo")
    for ruim in ("../segredo.pdf", "..%2Fsegredo.pdf", "documentos/../../segredo.pdf", "/etc/passwd", "t.db"):
        r, _ = chamar(servidor, "GET", f"/api/arquivo?p={ruim}", via="query")
        assert r.status == 404, ruim


def test_arquivo_so_serve_pdf_e_csv(ambiente):
    painel, servidor, _, _ = ambiente
    (painel.pasta_saida / "x.db").write_bytes(b"sqlite")
    r, _ = chamar(servidor, "GET", "/api/arquivo?p=x.db", via="query")
    assert r.status == 404


def test_abrir_pasta_pede_ao_sistema_para_abrir_a_pasta_de_saida(ambiente, monkeypatch):
    painel, servidor, _, _ = ambiente
    abertas = []
    monkeypatch.setattr("pref_scraper.painel.servidor.abrir_no_sistema", abertas.append)
    r, _ = chamar(servidor, "POST", "/api/abrir-pasta", {})
    assert r.status == 200 and abertas == [painel.pasta_saida]


# --- planilhas ------------------------------------------------------------------------------------------


def test_upload_devolve_id_nome_e_colunas(ambiente, tmp_path):
    r, corpo = enviar(ambiente[1], "meus imóveis.xlsx", xlsx_bytes(tmp_path))
    dados = json_de(corpo)
    assert r.status == 200 and dados["nome"] == "meus imóveis.xlsx"
    assert dados["colunas"] == ["Inscrição", "Dono"]


def test_upload_recusa_outro_formato_e_arquivo_quebrado(ambiente):
    r, corpo = enviar(ambiente[1], "dados.docx", b"a;b")
    assert r.status == 422 and "xlsx" in json_de(corpo)["erro"]
    r, corpo = enviar(ambiente[1], "quebrada.xlsx", b"nao e excel")
    assert r.status == 422 and "planilha" in json_de(corpo)["erro"].lower()


def test_upload_sem_token_e_proibido(ambiente, tmp_path):
    r, _ = enviar(ambiente[1], "a.xlsx", xlsx_bytes(tmp_path), token="errado")
    assert r.status == 403


def test_upload_grande_demais_e_413(ambiente, tmp_path):
    ambiente[0].envios.limite = 10
    r, corpo = enviar(ambiente[1], "a.xlsx", xlsx_bytes(tmp_path))
    assert r.status == 413 and "grande" in json_de(corpo)["erro"]


def preparar_envio(ambiente, tmp_path, **opcoes):
    r, corpo = enviar(ambiente[1], "p.xlsx", xlsx_bytes(tmp_path, **opcoes))
    return json_de(corpo)["id"]


def test_planilha_consulta_e_grava_resultados_csv(ambiente, tmp_path):
    painel, servidor, _, _ = ambiente
    id_ = preparar_envio(ambiente, tmp_path)
    r, _ = chamar(servidor, "POST", "/api/planilha", {"upload": id_, "coluna": "inscrição", "documentos": []})
    assert r.status == 202
    painel.tarefas.aguardar(10)
    t = estado_de(servidor)["tarefa"]
    assert (t["feitos"], t["total"]) == (2, 2) and t["resultado"]["ok"] == 2
    csv = painel.pasta_saida / t["resultado"]["csv"]
    assert csv.name == "resultados.csv" and "0001" in csv.read_text(encoding="utf-8-sig")
    r, corpo = chamar(servidor, "GET", f"/api/arquivo?p={quote(t['resultado']['csv'])}", via="query")
    assert r.status == 200 and "attachment" in r.getheader("Content-Disposition")


def test_planilha_com_coluna_inexistente_e_422_sem_iniciar_tarefa(ambiente, tmp_path):
    painel, servidor, _, _ = ambiente
    id_ = preparar_envio(ambiente, tmp_path)
    r, corpo = chamar(servidor, "POST", "/api/planilha", {"upload": id_, "coluna": "Lote", "documentos": []})
    assert r.status == 422 and "Inscrição" in json_de(corpo)["erro"]
    assert estado_de(servidor)["tarefa"]["situacao"] == "ocioso"


def test_planilha_com_documentos_baixa_para_cada_inscricao(ambiente, tmp_path):
    painel, servidor, _, _ = ambiente
    id_ = preparar_envio(ambiente, tmp_path)
    pedido = {"upload": id_, "coluna": "Inscrição", "documentos": ["extrato"]}
    r, _ = chamar(servidor, "POST", "/api/planilha", pedido)
    assert r.status == 202
    painel.tarefas.aguardar(10)
    resultado = estado_de(servidor)["tarefa"]["resultado"]
    assert [i["inscricao"] for i in resultado["itens"]] == ["0001", "0002"]
    assert all(i["estado"] == "ok" for i in resultado["itens"])


def test_planilha_apaga_o_upload_ao_terminar(ambiente, tmp_path):
    painel, servidor, _, _ = ambiente
    id_ = preparar_envio(ambiente, tmp_path)
    chamar(servidor, "POST", "/api/planilha", {"upload": id_, "coluna": "Inscrição", "documentos": []})
    painel.tarefas.aguardar(10)
    assert not list(painel.envios.pasta.glob("*.xlsx"))


def test_upload_desconhecido_e_422(ambiente):
    r, corpo = chamar(ambiente[1], "POST", "/api/planilha", {"upload": "0" * 16, "coluna": "x", "documentos": []})
    assert r.status == 422 and "não enviada" in json_de(corpo)["erro"]


# --- migrar e importar -----------------------------------------------------------------------------------


def enviar_arquivo(ambiente, nome, escrever, tmp_path):
    caminho = tmp_path / nome
    escrever(caminho)
    r, corpo = enviar(ambiente[1], nome, caminho.read_bytes())
    return json_de(corpo)["id"]


def test_migrar_e_importar_pela_tela(tmp_path):
    caminho = tmp_path / "novo" / "t.db"
    portais = []
    painel = Painel(caminho, EMPRESA, lambda v, p: portais.append(1), tmp_path / "remessas", TOKEN)
    servidor = criar_servidor(painel, 0)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        amb = (painel, servidor)
        assert estado_de(servidor)["total"] == 0 and not caminho.exists()  # só olhar não cria a base
        cad = enviar_arquivo(amb, "cad.xlsx", xlsx_cadastro, tmp_path)
        ctl = enviar_arquivo(amb, "ctl.xlsx", xlsx_controle, tmp_path)
        r, _ = chamar(servidor, "POST", "/api/migrar", {"cadastro": cad, "controle": ctl, "empreendimento": EMP_CLI})
        assert r.status == 202
        painel.tarefas.aguardar(10)
        assert estado_de(servidor)["tarefa"]["resultado"]["lotes"] == 2

        contratos = enviar_arquivo(amb, "dados.xlsx", xlsx_contratos, tmp_path)
        r, _ = chamar(servidor, "POST", "/api/importar", {"upload": contratos})
        assert r.status == 202
        painel.tarefas.aguardar(10)
        resultado = estado_de(servidor)["tarefa"]["resultado"]
        assert resultado["contratos"] == 1 and resultado["parceiros"] == 1
        assert not any(d["lote"] == "A02" for d in resultado["divergencias"])
        assert estado_de(servidor)["importacao"]["arquivo"] == "dados.xlsx"
        assert not list(painel.envios.pasta.glob("*.xlsx"))
    finally:
        servidor.shutdown()
        servidor.server_close()
        painel.fechar()


def test_importar_com_base_vazia_mostra_o_que_fazer(ambiente, tmp_path):
    painel, servidor, _, _ = ambiente
    # base do fixture já tem lotes; esvazia para simular quem nunca migrou
    pasta = tmp_path / "vazia"
    painel.caminho_base = pasta / "t.db"
    contratos = enviar_arquivo(ambiente, "dados.xlsx", xlsx_contratos, tmp_path)
    chamar(servidor, "POST", "/api/importar", {"upload": contratos})
    painel.tarefas.aguardar(10)
    t = estado_de(servidor)["tarefa"]
    assert t["situacao"] == "erro" and "migrar" in t["erro"]


def test_sem_dados_da_empresa_gerar_explica_onde_criar(tmp_path):
    painel = Painel(tmp_path / "t.db", None, lambda v, p: None, tmp_path / "r", TOKEN, config_erro="sem toml")
    servidor = criar_servidor(painel, 0)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        estado = estado_de(servidor)
        assert estado["empresa_configurada"] is False and estado["config_erro"] == "sem toml"
        r, corpo = chamar(servidor, "POST", "/api/gerar", {})
        assert r.status == 422 and "titularidade.toml" in json_de(corpo)["erro"]
    finally:
        servidor.shutdown()
        servidor.server_close()
        painel.fechar()


# --- consulta de imóvel e documentos -------------------------------------------------------------------


def test_estado_lista_os_documentos_e_a_pasta_de_saida(ambiente):
    estado = estado_de(ambiente[1])
    assert [d["flag"] for d in estado["documentos"]][:2] == ["extrato", "certidao-negativa"]
    assert estado["saida"] == str(ambiente[0].pasta_saida)
    assert estado["empresa_configurada"] is True


def test_imovel_consulta_em_segundo_plano(ambiente):
    painel, servidor, portais, _ = ambiente
    r, _ = chamar(servidor, "POST", "/api/imovel", {"inscricao": " 0001000000000011 "})
    assert r.status == 202
    painel.tarefas.aguardar(10)
    resultado = estado_de(servidor)["tarefa"]["resultado"]
    assert resultado["inscricao"] == "0001000000000011" and resultado["endereco"] == "Rua Um, 10 - Centro"
    assert resultado["existe_debito"] is False


def test_imovel_sem_inscricao_e_422(ambiente):
    r, corpo = chamar(ambiente[1], "POST", "/api/imovel", {"inscricao": "  "})
    assert r.status == 422 and "inscrição" in json_de(corpo)["erro"].lower()


def test_documentos_gravam_na_pasta_de_saida_e_podem_ser_baixados(ambiente):
    painel, servidor, _, _ = ambiente
    pedido = {"inscricao": "0001", "documentos": ["extrato", "valor-venal"]}
    r, _ = chamar(servidor, "POST", "/api/documentos", pedido)
    assert r.status == 202
    painel.tarefas.aguardar(10)
    itens = estado_de(servidor)["tarefa"]["resultado"]["itens"]
    assert [i["estado"] for i in itens] == ["ok", "ok"]
    rel = itens[0]["arquivo"]
    assert rel.startswith("documentos/") and (painel.pasta_saida / rel).is_file()
    r, pdf = chamar(servidor, "GET", f"/api/arquivo?p={quote(rel)}", via="query")
    assert r.status == 200 and pdf.startswith(b"%PDF") and r.getheader("Content-Type") == "application/pdf"


def test_documentos_nenhum_e_todos(ambiente):
    painel, servidor, _, _ = ambiente
    r, corpo = chamar(servidor, "POST", "/api/documentos", {"inscricao": "0001", "documentos": []})
    assert r.status == 422 and "documento" in json_de(corpo)["erro"].lower()
    r, _ = chamar(servidor, "POST", "/api/documentos", {"inscricao": "0001", "documentos": "todos"})
    assert r.status == 202
    painel.tarefas.aguardar(10)
    assert len(estado_de(servidor)["tarefa"]["resultado"]["itens"]) == 6


def test_documento_desconhecido_e_422(ambiente):
    r, corpo = chamar(ambiente[1], "POST", "/api/documentos", {"inscricao": "1", "documentos": ["xyz"]})
    assert r.status == 422 and "xyz" in json_de(corpo)["erro"]


def test_arquivo_fora_da_pasta_de_saida_e_404(ambiente):
    painel, servidor, _, _ = ambiente
    (painel.pasta_saida.parent / "segredo.pdf").write_bytes(b"%PDF segredo")
    for ruim in ("../segredo.pdf", "..%2Fsegredo.pdf", "documentos/../../segredo.pdf", "/etc/passwd", "t.db"):
        r, _ = chamar(servidor, "GET", f"/api/arquivo?p={ruim}", via="query")
        assert r.status == 404, ruim


def test_arquivo_so_serve_pdf_e_csv(ambiente):
    painel, servidor, _, _ = ambiente
    (painel.pasta_saida / "x.db").write_bytes(b"sqlite")
    r, _ = chamar(servidor, "GET", "/api/arquivo?p=x.db", via="query")
    assert r.status == 404


def test_abrir_pasta_pede_ao_sistema_para_abrir_a_pasta_de_saida(ambiente, monkeypatch):
    painel, servidor, _, _ = ambiente
    abertas = []
    monkeypatch.setattr("pref_scraper.painel.servidor.abrir_no_sistema", abertas.append)
    r, _ = chamar(servidor, "POST", "/api/abrir-pasta", {})
    assert r.status == 200 and abertas == [painel.pasta_saida]


# --- planilhas ------------------------------------------------------------------------------------------


def test_upload_devolve_id_nome_e_colunas(ambiente, tmp_path):
    r, corpo = enviar(ambiente[1], "meus imóveis.xlsx", xlsx_bytes(tmp_path))
    dados = json_de(corpo)
    assert r.status == 200 and dados["nome"] == "meus imóveis.xlsx" and dados["colunas"] == ["Inscrição", "Dono"]


def test_upload_recusa_outro_formato_e_arquivo_quebrado(ambiente):
    r, corpo = enviar(ambiente[1], "dados.csv", b"a;b")
    assert r.status == 422 and "xlsx" in json_de(corpo)["erro"]
    r, corpo = enviar(ambiente[1], "quebrada.xlsx", b"nao e excel")
    assert r.status == 422 and "planilha" in json_de(corpo)["erro"].lower()


def test_upload_sem_token_e_proibido(ambiente, tmp_path):
    r, _ = enviar(ambiente[1], "a.xlsx", xlsx_bytes(tmp_path), token="errado")
    assert r.status == 403


def test_upload_grande_demais_e_413(ambiente, tmp_path):
    ambiente[0].envios.limite = 10
    r, corpo = enviar(ambiente[1], "a.xlsx", xlsx_bytes(tmp_path))
    assert r.status == 413 and "grande" in json_de(corpo)["erro"]


def preparar_envio(ambiente, tmp_path):
    r, corpo = enviar(ambiente[1], "p.xlsx", xlsx_bytes(tmp_path))
    return json_de(corpo)["id"]


def test_planilha_consulta_e_grava_resultados_csv(ambiente, tmp_path):
    painel, servidor, _, _ = ambiente
    id_ = preparar_envio(ambiente, tmp_path)
    r, _ = chamar(servidor, "POST", "/api/planilha", {"upload": id_, "coluna": "inscrição", "documentos": []})
    assert r.status == 202
    painel.tarefas.aguardar(10)
    t = estado_de(servidor)["tarefa"]
    assert (t["feitos"], t["total"]) == (2, 2) and t["resultado"]["ok"] == 2
    csv = painel.pasta_saida / t["resultado"]["csv"]
    assert csv.name == "resultados.csv" and "0001" in csv.read_text(encoding="utf-8-sig")
    r, corpo = chamar(servidor, "GET", f"/api/arquivo?p={quote(t['resultado']['csv'])}", via="query")
    assert r.status == 200 and "attachment" in r.getheader("Content-Disposition")


def test_planilha_com_coluna_inexistente_e_422_sem_iniciar_tarefa(ambiente, tmp_path):
    painel, servidor, _, _ = ambiente
    id_ = preparar_envio(ambiente, tmp_path)
    r, corpo = chamar(servidor, "POST", "/api/planilha", {"upload": id_, "coluna": "Lote", "documentos": []})
    assert r.status == 422 and "Inscrição" in json_de(corpo)["erro"]
    assert estado_de(servidor)["tarefa"]["situacao"] == "ocioso"


def test_planilha_com_documentos_baixa_para_cada_inscricao(ambiente, tmp_path):
    painel, servidor, _, _ = ambiente
    id_ = preparar_envio(ambiente, tmp_path)
    pedido = {"upload": id_, "coluna": "Inscrição", "documentos": ["extrato"]}
    r, _ = chamar(servidor, "POST", "/api/planilha", pedido)
    assert r.status == 202
    painel.tarefas.aguardar(10)
    resultado = estado_de(servidor)["tarefa"]["resultado"]
    assert [i["inscricao"] for i in resultado["itens"]] == ["0001", "0002"]
    assert all(i["estado"] == "ok" for i in resultado["itens"])


def test_planilha_apaga_o_upload_ao_terminar(ambiente, tmp_path):
    painel, servidor, _, _ = ambiente
    id_ = preparar_envio(ambiente, tmp_path)
    chamar(servidor, "POST", "/api/planilha", {"upload": id_, "coluna": "Inscrição", "documentos": []})
    painel.tarefas.aguardar(10)
    assert not list(painel.envios.pasta.glob("*.xlsx"))


def test_upload_desconhecido_e_422(ambiente):
    pedido = {"upload": "0" * 16, "coluna": "x", "documentos": []}
    r, corpo = chamar(ambiente[1], "POST", "/api/planilha", pedido)
    assert r.status == 422 and "não enviada" in json_de(corpo)["erro"]


# --- migrar e importar -----------------------------------------------------------------------------------


def enviar_arquivo(servidor, nome, escrever, tmp_path):
    caminho = tmp_path / nome
    escrever(caminho)
    r, corpo = enviar(servidor, nome, caminho.read_bytes())
    return json_de(corpo)["id"]


def test_migrar_e_importar_pela_tela(tmp_path):
    caminho = tmp_path / "novo" / "t.db"
    painel = Painel(caminho, EMPRESA, lambda v, p: None, tmp_path / "remessas", TOKEN, admin=True)
    servidor = criar_servidor(painel, 0)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        assert estado_de(servidor)["total"] == 0 and not caminho.exists()  # só olhar não cria a base
        cad = enviar_arquivo(servidor, "cad.xlsx", xlsx_cadastro, tmp_path)
        ctl = enviar_arquivo(servidor, "ctl.xlsx", xlsx_controle, tmp_path)
        pedido = {"cadastro": cad, "controle": ctl, "empreendimento": EMP_CLI}
        r, _ = chamar(servidor, "POST", "/api/migrar", pedido)
        assert r.status == 202
        painel.tarefas.aguardar(10)
        assert estado_de(servidor)["tarefa"]["resultado"]["lotes"] == 2

        contratos = enviar_arquivo(servidor, "dados.xlsx", xlsx_contratos, tmp_path)
        r, _ = chamar(servidor, "POST", "/api/importar", {"upload": contratos})
        assert r.status == 202
        painel.tarefas.aguardar(10)
        resultado = estado_de(servidor)["tarefa"]["resultado"]
        assert resultado["contratos"] == 1 and resultado["parceiros"] == 1
        assert any(d["tipo"] == "sem cliente" and d["lote"] == "A02" for d in resultado["divergencias"])
        assert estado_de(servidor)["importacao"]["arquivo"] == "dados.xlsx"
        assert not list(painel.envios.pasta.glob("*.xlsx"))
    finally:
        servidor.shutdown()
        servidor.server_close()
        painel.fechar()


def test_importar_com_base_vazia_mostra_o_que_fazer(tmp_path):
    painel = Painel(tmp_path / "vazia" / "t.db", EMPRESA, lambda v, p: None, tmp_path / "r", TOKEN, admin=True)
    servidor = criar_servidor(painel, 0)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        contratos = enviar_arquivo(servidor, "dados.xlsx", xlsx_contratos, tmp_path)
        chamar(servidor, "POST", "/api/importar", {"upload": contratos})
        painel.tarefas.aguardar(10)
        t = estado_de(servidor)["tarefa"]
        assert t["situacao"] == "erro" and "migrar" in t["erro"]
    finally:
        servidor.shutdown()
        servidor.server_close()
        painel.fechar()


def test_sem_dados_da_empresa_gerar_explica_onde_criar(tmp_path):
    painel = Painel(tmp_path / "t.db", None, lambda v, p: None, tmp_path / "r", TOKEN, config_erro="sem toml")
    servidor = criar_servidor(painel, 0)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        estado = estado_de(servidor)
        assert estado["empresa_configurada"] is False and estado["config_erro"] == "sem toml"
        r, corpo = chamar(servidor, "POST", "/api/gerar", {})
        assert r.status == 422 and "titularidade.toml" in json_de(corpo)["erro"]
    finally:
        servidor.shutdown()
        servidor.server_close()
        painel.fechar()


# --- modelo do requerimento e pasta das remessas ---------------------------------------------------------


def test_modelo_do_requerimento_abre_como_pdf_com_dados_ficticios(ambiente):
    r, corpo = chamar(ambiente[1], "GET", "/api/modelo-requerimento.pdf", via="query")
    assert r.status == 200 and corpo.startswith(b"%PDF") and r.getheader("Content-Type") == "application/pdf"


def test_modelo_do_requerimento_funciona_sem_os_dados_da_empresa(tmp_path):
    painel = Painel(tmp_path / "t.db", None, lambda v, p: None, tmp_path / "r", TOKEN)
    servidor = criar_servidor(painel, 0)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        r, corpo = chamar(servidor, "GET", "/api/modelo-requerimento.pdf", via="query")
        assert r.status == 200 and corpo.startswith(b"%PDF")
    finally:
        servidor.shutdown()
        servidor.server_close()
        painel.fechar()


def test_estado_informa_onde_ficam_os_pdfs_das_remessas(ambiente):
    assert estado_de(ambiente[1])["pasta_remessas"] == str(ambiente[0].pasta_remessas)


def test_migrar_com_csv_e_concluidos_pela_tela(tmp_path):
    painel = Painel(tmp_path / "novo" / "t.db", EMPRESA, lambda v, p: None, tmp_path / "remessas", TOKEN, admin=True)
    servidor = criar_servidor(painel, 0)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        textos = {
            "dados.csv": "Q;L;Lote;Inscrição;Matricula" + NL + "A;01;A01;0001000000000011;m1" + NL,
            "pend.csv": "Lote;Numero;Enviado Prefeitura;Obs:" + NL + "A01;1000000000011;17/09/2026;" + NL,
            "conc.csv": "Lote;Numero;Enviado Prefeitura" + NL,
        }
        ids = {n: json_de(enviar(servidor, n, t.encode("utf-8"))[1])["id"] for n, t in textos.items()}
        pedido = {
            "cadastro": ids["dados.csv"], "controle": ids["pend.csv"], "concluidos": ids["conc.csv"],
            "empreendimento": EMP_CLI,
        }  # fmt: skip
        r, _ = chamar(servidor, "POST", "/api/migrar", pedido)
        assert r.status == 202
        painel.tarefas.aguardar(10)
        t = estado_de(servidor)["tarefa"]
        assert t["situacao"] == "concluida" and t["resultado"]["lotes"] == 1
    finally:
        servidor.shutdown()
        servidor.server_close()
        painel.fechar()


# --- correções de lote ------------------------------------------------------------------------------------


def test_corrigir_lote_pela_tela_aparece_no_estado_e_pode_ser_removida(ambiente):
    servidor = ambiente[1]
    pedido = {"contrato": " 11016 ", "lote": "j16", "motivo": "sistema exporta errado"}
    r, corpo = chamar(servidor, "POST", "/api/correcao", pedido)
    assert r.status == 200 and json_de(corpo) == {"contrato": "11016", "lote": "J16"}
    assert estado_de(servidor)["correcoes"] == [
        {"contrato": "11016", "lote": "J16", "motivo": "sistema exporta errado"}
    ]
    r, _ = chamar(servidor, "POST", "/api/correcao/remover", {"contrato": "11016"})
    assert r.status == 200 and estado_de(servidor)["correcoes"] == []
    r, corpo = chamar(servidor, "POST", "/api/correcao/remover", {"contrato": "11016"})
    assert r.status == 422 and "correção" in json_de(corpo)["erro"]


def test_corrigir_lote_recusa_lote_invalido_e_contrato_vazio(ambiente):
    r, corpo = chamar(ambiente[1], "POST", "/api/correcao", {"contrato": "1", "lote": "16"})
    assert r.status == 422 and "lote" in json_de(corpo)["erro"].lower()
    r, corpo = chamar(ambiente[1], "POST", "/api/correcao", {"contrato": " ", "lote": "J16"})
    assert r.status == 422 and "contrato" in json_de(corpo)["erro"].lower()


def test_usuario_comum_nao_altera_os_dados(ambiente):
    painel, servidor, *_ = ambiente
    painel.admin = False
    rotas = {
        "/api/importar": {"upload": "x"},
        "/api/migrar": {"cadastro": "x", "controle": "y"},
        "/api/correcao": {"contrato": "1", "lote": "A01"},
        "/api/correcao/remover": {"contrato": "1"},
    }
    for rota, pedido in rotas.items():
        r, _ = chamar(servidor, "POST", rota, pedido)
        assert r.status == 403, rota
    assert painel.estado()["admin"] is False


def test_administrador_aparece_no_estado(ambiente):
    assert ambiente[0].estado()["admin"] is True


# --- spec 005: lotes à venda ------------------------------------------------------------------------


def _configurar_vendas(painel, texto):
    from pref_scraper.titularidade.configuracao import Vendas

    painel.vendas = Vendas("abcDEF123_-abcDEF123_-xyz", "Aba", EMP)
    painel.buscar_vendas = lambda url: texto


def test_vendas_sem_configuracao_explica(ambiente):
    _, servidor, _, _ = ambiente
    r, corpo = chamar(servidor, "POST", "/api/vendas", {})
    assert r.status == 422 and "[vendas]" in json_de(corpo)["erro"]
    assert estado_de(servidor)["vendas"] == {"configurada": False, "atualizada_em": None}


def test_vendas_atualiza_e_manda_o_lote_com_contrato_para_revisao(ambiente):
    painel, servidor, _, _ = ambiente
    _configurar_vendas(painel, "Status,Quadra,Lote\nLIVRE,A,1\nVENDIDO,A,2\n")
    r, corpo = chamar(servidor, "POST", "/api/vendas", {})
    assert r.status == 200 and json_de(corpo) == {"a_venda": 1, "com_contrato": ["A01"]}
    estado = estado_de(servidor)
    assert estado["vendas"]["configurada"] and estado["vendas"]["atualizada_em"]
    lotes = {x["lote"]: x for x in estado["lotes"]}
    assert lotes["A01"]["situacao"] == "revisão" and "à venda" in lotes["A01"]["motivos"]


def test_vendas_com_planilha_ilegivel_da_422_e_nao_grava(ambiente):
    painel, servidor, _, _ = ambiente
    _configurar_vendas(painel, "<html>login</html>")
    r, corpo = chamar(servidor, "POST", "/api/vendas", {})
    assert r.status == 422 and "CSV" in json_de(corpo)["erro"]
    assert estado_de(servidor)["vendas"]["atualizada_em"] is None


def test_gerar_atualiza_as_vendas_antes_e_nao_gera_se_falhar(ambiente):
    painel, servidor, _, _ = ambiente
    chamar(servidor, "POST", "/api/verificar", {})
    painel.tarefas.aguardar(10)
    _configurar_vendas(painel, "<html>login</html>")
    r, corpo = chamar(servidor, "POST", "/api/gerar", {})
    assert r.status == 422 and "CSV" in json_de(corpo)["erro"]
    _configurar_vendas(painel, "Status,Quadra,Lote\nLIVRE,A,1\n")
    r, _ = chamar(servidor, "POST", "/api/gerar", {})
    assert r.status == 202
    painel.tarefas.aguardar(20)
    assert estado_de(servidor)["tarefa"]["resultado"]["incluidos"] == ["A02"]


# --- cancelar remessa ---------------------------------------------------------------------------------


def test_cancelar_remessa_libera_os_lotes_e_guarda_o_pdf(ambiente):
    painel, servidor, _, _ = ambiente
    chamar(servidor, "POST", "/api/verificar", {})
    painel.tarefas.aguardar(10)
    chamar(servidor, "POST", "/api/gerar", {})
    painel.tarefas.aguardar(20)
    r, corpo = chamar(servidor, "POST", "/api/cancelar", {"remessa": 1})
    assert r.status == 200 and json_de(corpo)["pdf"].startswith("remessa-1-cancelada-")
    estado = estado_de(servidor)
    assert estado["remessas"] == []
    assert not (painel.pasta_remessas / "remessa-1.pdf").exists()
    assert len(list(painel.pasta_remessas.glob("remessa-1-cancelada-*.pdf"))) == 1


def test_cancelar_remessa_entregue_ou_inexistente_da_422(ambiente):
    painel, servidor, _, _ = ambiente
    r, corpo = chamar(servidor, "POST", "/api/cancelar", {"remessa": 7})
    assert r.status == 422 and "não existe" in json_de(corpo)["erro"]
    r, corpo = chamar(servidor, "POST", "/api/cancelar", {"remessa": "x"})
    assert r.status == 422
    chamar(servidor, "POST", "/api/verificar", {})
    painel.tarefas.aguardar(10)
    chamar(servidor, "POST", "/api/gerar", {})
    painel.tarefas.aguardar(20)
    chamar(servidor, "POST", "/api/enviado", {"remessa": 1, "data": date.today().isoformat(), "exceto": ""})
    r, corpo = chamar(servidor, "POST", "/api/cancelar", {"remessa": 1})
    assert r.status == 422 and "já foi entregue" in json_de(corpo)["erro"]
