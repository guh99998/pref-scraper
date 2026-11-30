from pathlib import Path

import pandas as pd


class PlanilhaError(Exception):
    """Erro ao ler a planilha de inscrições (mensagem pronta para o usuário)."""


EXTENSOES = (".xlsx", ".csv", ".txt")


def _ler_csv(arquivo: Path, **opcoes) -> pd.DataFrame:
    """CSV do sistema da empresa: `;` (ou `,`), UTF-8 com BOM ou Windows-1252, coluna final vazia ignorada."""
    erro = None
    for codificacao in ("utf-8-sig", "cp1252"):
        try:
            df = pd.read_csv(arquivo, sep=";", encoding=codificacao, **opcoes)
            if df.shape[1] == 1 and "," in str(df.columns[0]):
                df = pd.read_csv(arquivo, sep=",", encoding=codificacao, **opcoes)
            break
        except UnicodeDecodeError as e:
            erro = e
    else:
        raise erro
    vazias = [c for c in df.columns if str(c).startswith("Unnamed") and df[c].isna().all()]
    return df.drop(columns=vazias)


def ler_tabela(arquivo, aba=0, **opcoes) -> pd.DataFrame:
    """Lê .xlsx (a aba pedida) ou .csv/.txt. Erros viram PlanilhaError com mensagem pronta."""
    arquivo = Path(arquivo)
    if not arquivo.exists():
        raise PlanilhaError(f"Arquivo não encontrado: {arquivo}")
    extensao = arquivo.suffix.lower()
    if extensao not in EXTENSOES:
        raise PlanilhaError(f"Formato não suportado ({arquivo.suffix}): use .xlsx, .csv ou .txt")
    try:
        if extensao == ".xlsx":
            return pd.read_excel(arquivo, sheet_name=aba, **opcoes)
        return _ler_csv(arquivo, **opcoes)
    except PlanilhaError:
        raise
    except ValueError as e:
        if extensao == ".xlsx" and ("Worksheet" in str(e) or "not found" in str(e)):
            raise PlanilhaError(f"Aba '{aba}' não encontrada em {arquivo.name}") from e
        raise PlanilhaError(f"Não foi possível ler a planilha: {e}") from e
    except Exception as e:
        raise PlanilhaError(f"Não foi possível ler a planilha: {e}") from e


def _ler(arquivo, **opcoes) -> pd.DataFrame:
    return ler_tabela(arquivo, 0, dtype=str, **opcoes)


def ler_colunas(arquivo) -> list[str]:
    """Cabeçalhos da primeira aba, para a tela oferecer a escolha da coluna das inscrições."""
    return [str(c) for c in _ler(arquivo, nrows=0).columns]


def ler_inscricoes(arquivo, coluna: str) -> list[str]:
    df = _ler(arquivo)

    alvo = coluna.strip().lower()
    encontrada = next((c for c in df.columns if str(c).strip().lower() == alvo), None)
    if encontrada is None:
        disponiveis = ", ".join(str(c) for c in df.columns)
        raise PlanilhaError(f"Coluna '{coluna}' não encontrada. Colunas disponíveis: {disponiveis}")

    inscricoes = [v.strip() for v in df[encontrada].dropna() if v.strip()]
    if not inscricoes:
        raise PlanilhaError(f"Nenhuma inscrição encontrada na coluna '{coluna}'")
    return inscricoes
