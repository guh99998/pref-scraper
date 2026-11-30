"""Onde ficam o banco, a configuração e as remessas (fora do repositório)."""

import os
import sys
from pathlib import Path


def _documentos_do_windows() -> Path:
    """Pergunta ao Windows qual é a pasta Documentos (pode estar no OneDrive e ter outro nome)."""
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    # FOLDERID_Documents = {FDD39AD0-238F-46AF-ADB4-6C85480369C7}
    final = (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7)
    folderid = GUID(0xFDD39AD0, 0x238F, 0x46AF, final)
    caminho = ctypes.c_wchar_p()
    obter = ctypes.windll.shell32.SHGetKnownFolderPath
    resultado = obter(ctypes.byref(folderid), 0, None, ctypes.byref(caminho))
    if resultado != 0 or not caminho.value:
        raise OSError(f"SHGetKnownFolderPath falhou ({resultado})")
    try:
        return Path(caminho.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(caminho)


def pasta_documentos() -> Path:
    if sys.platform == "win32":
        try:
            return _documentos_do_windows()
        except Exception:
            pass
    return Path.home() / "Documents"


def pasta_dados() -> Path:
    """`PREF_SCRAPER_PASTA` troca o local; senão, `<Documentos>/pref-scraper`."""
    escolhida = os.environ.get("PREF_SCRAPER_PASTA")
    return Path(escolhida) if escolhida else pasta_documentos() / "pref-scraper"


def base_padrao() -> Path:
    return pasta_dados() / "titularidade.db"


def config_padrao() -> Path:
    return pasta_dados() / "titularidade.toml"


def remessas_padrao() -> Path:
    return pasta_dados() / "remessas"
