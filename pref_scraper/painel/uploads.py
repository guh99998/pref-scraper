"""Planilhas enviadas pela tela: guardadas numa pasta temporária, só por id, e apagadas ao fechar."""

import re
import secrets
import shutil
import tempfile
from pathlib import Path

LIMITE_PADRAO = 25 * 1024 * 1024
_ID = re.compile(r"[0-9a-f]{16}")


class EnvioInvalidoError(Exception):
    """Arquivo enviado que o painel recusa (mensagem pronta para a tela)."""


class Envios:
    def __init__(self, limite: int = LIMITE_PADRAO):
        self.limite = limite
        self.pasta = Path(tempfile.mkdtemp(prefix="pref-scraper-envios-"))
        self._nomes: dict[str, str] = {}

    def mensagem_limite(self) -> str:
        return f"Arquivo grande demais (máximo {max(1, self.limite // (1024 * 1024))} MB)."

    def guardar(self, nome: str, conteudo: bytes) -> str:
        nome = Path(nome.replace("\\", "/")).name
        if not nome.lower().endswith(".xlsx"):
            raise EnvioInvalidoError("Envie uma planilha do Excel (.xlsx).")
        if not conteudo:
            raise EnvioInvalidoError("O arquivo está vazio.")
        if len(conteudo) > self.limite:
            raise EnvioInvalidoError(self.mensagem_limite())
        id_ = secrets.token_hex(8)
        (self.pasta / f"{id_}.xlsx").write_bytes(conteudo)
        self._nomes[id_] = nome
        return id_

    def _validar(self, id_) -> str:
        if not isinstance(id_, str) or not _ID.fullmatch(id_) or id_ not in self._nomes:
            raise EnvioInvalidoError("Planilha não enviada. Escolha o arquivo de novo.")
        return id_

    def caminho(self, id_) -> Path:
        return self.pasta / f"{self._validar(id_)}.xlsx"

    def nome(self, id_) -> str:
        return self._nomes[self._validar(id_)]

    def remover(self, id_) -> None:
        if isinstance(id_, str) and id_ in self._nomes:
            (self.pasta / f"{id_}.xlsx").unlink(missing_ok=True)
            del self._nomes[id_]

    def fechar(self) -> None:
        shutil.rmtree(self.pasta, ignore_errors=True)
        self._nomes.clear()
