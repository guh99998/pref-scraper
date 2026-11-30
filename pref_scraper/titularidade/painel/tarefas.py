"""Uma tarefa longa por vez, em segundo plano, com andamento que a tela consulta."""

import copy
import threading

from pref_scraper.cli_comum import descrever


class Progresso:
    """Entregue à função da tarefa para ela informar andamento."""

    def __init__(self, tarefas: "Tarefas"):
        self._t = tarefas

    def total(self, n: int):
        with self._t._lock:
            self._t._estado["total"] = n

    def avancar(self):
        with self._t._lock:
            self._t._estado["feitos"] += 1

    def mensagem(self, tipo: str, texto: str):
        with self._t._lock:
            mensagens = self._t._estado["mensagens"]
            mensagens.append({"tipo": tipo, "texto": texto})
            del mensagens[: max(0, len(mensagens) - self._t._limite)]

    def resultado(self, valor: dict):
        with self._t._lock:
            self._t._estado["resultado"] = valor


def _estado_inicial(nome: str = "", situacao: str = "ocioso") -> dict:
    return {
        "nome": nome,
        "situacao": situacao,
        "feitos": 0,
        "total": 0,
        "mensagens": [],
        "resultado": None,
        "erro": None,
    }


class Tarefas:
    def __init__(self, limite_mensagens: int = 200):
        self._lock = threading.Lock()
        self._limite = limite_mensagens
        self._estado = _estado_inicial()
        self._thread: threading.Thread | None = None

    def estado(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._estado)

    def iniciar(self, nome: str, funcao) -> bool:
        """Roda `funcao(progresso)` em segundo plano. False se já há uma tarefa rodando."""
        with self._lock:
            if self._estado["situacao"] == "rodando":
                return False
            self._estado = _estado_inicial(nome, "rodando")
            self._thread = threading.Thread(target=self._rodar, args=(funcao,), daemon=True)
            self._thread.start()
            return True

    def _rodar(self, funcao):
        try:
            funcao(Progresso(self))
        except Exception as e:
            with self._lock:
                self._estado["situacao"] = "erro"
                self._estado["erro"] = descrever(e)
            return
        with self._lock:
            self._estado["situacao"] = "concluida"

    def aguardar(self, timeout: float | None = None):
        thread = self._thread
        if thread:
            thread.join(timeout)
