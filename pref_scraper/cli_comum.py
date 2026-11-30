"""Peças de CLI compartilhadas entre `cli.py` e `cli_titularidade.py` (evita import circular)."""

import tempfile
import time

import typer

from pref_scraper import ui
from pref_scraper.ui import plural  # noqa: F401  (reexportado para as CLIs)

estado = {"banner": True}


def iniciar(comando: str, itens: list[tuple[str, str]]):
    if estado["banner"]:
        ui.exibir_banner()
    ui.cabecalho([("Comando", comando), *itens])


def pasta_temporaria():
    """Pasta temporária que some ao final; com o Chrome visível ele pode segurar arquivos: não falhar."""
    return tempfile.TemporaryDirectory(prefix="pref-scraper-", ignore_cleanup_errors=True)


def descrever(e: Exception) -> str:
    # Selenium traz "Message: ..." seguido de "Stacktrace: ..." e, às vezes, a mensagem vem vazia
    msg = getattr(e, "msg", None)
    texto = msg if isinstance(msg, str) else str(e)
    primeira = (texto.strip().splitlines() or [""])[0].strip().removeprefix("Message:").strip()
    if primeira == "None":
        primeira = ""
    return primeira or f"{type(e).__name__} (o portal não respondeu como esperado)"


def uso_incorreto(mensagem: str):
    ui.aviso("!", mensagem)
    raise typer.Exit(2)


class Contagem:
    def __init__(self):
        self.inicio = time.monotonic()
        self.ok = self.falhas = self.ignoradas = 0

    def finalizar(self):
        ui.resumo(time.monotonic() - self.inicio, self.ok, self.falhas, self.ignoradas)
        if self.falhas:
            raise typer.Exit(1)
