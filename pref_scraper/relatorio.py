import csv
from pathlib import Path

COLUNAS = ["inscricao", "proprietario", "quadra", "lote", "existe_debito", "erro"]


def linha_resultado(inscricao: str, informacoes=None, erro: str = "") -> dict:
    """Uma linha do resultados.csv: os dados do imóvel ou, se a consulta falhou, só a mensagem de erro."""
    if informacoes is None:
        vazio = dict.fromkeys(("proprietario", "quadra", "lote", "existe_debito"), "")
        return {"inscricao": inscricao, **vazio, "erro": erro}
    return {
        "inscricao": inscricao,
        "proprietario": informacoes.nome_proprietario,
        "quadra": informacoes.quadra,
        "lote": informacoes.lote,
        "existe_debito": "sim" if informacoes.existe_debito else "não",
        "erro": "",
    }


def gravar_resultados_csv(pasta, linhas: list[dict]) -> Path:
    """Grava resultados.csv em utf-8-sig (abre com acentos corretos no Excel)."""
    caminho = Path(pasta) / "resultados.csv"
    with open(caminho, "w", newline="", encoding="utf-8-sig") as f:
        escritor = csv.DictWriter(f, fieldnames=COLUNAS, delimiter=";")
        escritor.writeheader()
        escritor.writerows(linhas)
    return caminho
