import threading

from pref_scraper.titularidade.painel.tarefas import Tarefas


def test_comeca_ocioso():
    assert Tarefas().estado()["situacao"] == "ocioso"


def test_executa_em_segundo_plano_e_guarda_resultado_e_mensagens():
    t = Tarefas()

    def trabalho(p):
        p.total(2)
        p.mensagem("ok", "A01")
        p.avancar()
        p.mensagem("erro", "A02: portal fora do ar")
        p.avancar()
        p.resultado({"ok": 1, "erros": 1})

    assert t.iniciar("verificar", trabalho) is True
    t.aguardar(5)
    e = t.estado()
    assert e["situacao"] == "concluida" and e["nome"] == "verificar"
    assert (e["feitos"], e["total"]) == (2, 2)
    assert e["resultado"] == {"ok": 1, "erros": 1}
    assert e["mensagens"] == [
        {"tipo": "ok", "texto": "A01"},
        {"tipo": "erro", "texto": "A02: portal fora do ar"},
    ]


def test_segunda_tarefa_enquanto_uma_roda_e_recusada():
    t = Tarefas()
    liberar = threading.Event()
    t.iniciar("verificar", lambda p: liberar.wait(5))
    assert t.estado()["situacao"] == "rodando"
    assert t.iniciar("gerar", lambda p: None) is False
    assert t.estado()["nome"] == "verificar"
    liberar.set()
    t.aguardar(5)


def test_depois_de_concluir_aceita_nova_tarefa():
    t = Tarefas()
    t.iniciar("verificar", lambda p: None)
    t.aguardar(5)
    assert t.iniciar("gerar", lambda p: None) is True
    t.aguardar(5)
    assert t.estado()["nome"] == "gerar"


def test_excecao_vira_estado_de_erro_com_mensagem():
    t = Tarefas()

    def quebra(p):
        raise RuntimeError("o portal mudou")

    t.iniciar("verificar", quebra)
    t.aguardar(5)
    e = t.estado()
    assert e["situacao"] == "erro" and "o portal mudou" in e["erro"]


def test_nova_tarefa_zera_o_estado_anterior():
    t = Tarefas()
    t.iniciar("verificar", lambda p: p.mensagem("ok", "velha"))
    t.aguardar(5)
    t.iniciar("gerar", lambda p: None)
    t.aguardar(5)
    assert t.estado()["mensagens"] == [] and t.estado()["resultado"] is None


def test_guarda_so_as_ultimas_mensagens():
    t = Tarefas(limite_mensagens=3)
    t.iniciar("verificar", lambda p: [p.mensagem("ok", str(i)) for i in range(10)])
    t.aguardar(5)
    assert [m["texto"] for m in t.estado()["mensagens"]] == ["7", "8", "9"]


def test_estado_devolvido_e_copia():
    t = Tarefas()
    t.iniciar("verificar", lambda p: p.mensagem("ok", "x"))
    t.aguardar(5)
    t.estado()["mensagens"].clear()
    assert len(t.estado()["mensagens"]) == 1
