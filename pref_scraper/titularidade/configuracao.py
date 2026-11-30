"""Configuração local com os dados da empresa (fora do repositório, que leva só um exemplo fictício)."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

from pref_scraper.titularidade.regras import Titular, normalizar_nome

CHAVES = ("razao_social", "nome_curto", "cnpj", "endereco", "cidade", "representante")
EXEMPLO = "config/titularidade.exemplo.toml"


class ConfiguracaoError(Exception):
    """Configuração ausente ou incompleta (mensagem pronta para o usuário)."""


@dataclass(frozen=True)
class Empresa:
    razao_social: str
    nome_curto: str
    cnpj: str
    endereco: str
    cidade: str
    representante: str
    # nomes (normalizados) de quem recebeu lotes na permuta do loteamento; vêm de [permuta] clientes
    permutantes: frozenset[str] = frozenset()

    @property
    def titular(self) -> Titular:
        return Titular(self.razao_social, self.cnpj)


def carregar(caminho) -> Empresa:
    caminho = Path(caminho)
    if not caminho.exists():
        raise ConfiguracaoError(
            f"Configuração não encontrada: {caminho}. Copie {EXEMPLO} para esse caminho e preencha os dados."
        )
    try:
        dados = tomllib.loads(caminho.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfiguracaoError(f"Configuração inválida em {caminho}: {e}") from e
    empresa = dados.get("empresa", {})
    faltando = [c for c in CHAVES if not str(empresa.get(c, "")).strip()]
    if faltando:
        raise ConfiguracaoError(f"Faltam em [empresa] de {caminho}: {', '.join(faltando)}")
    permutantes = frozenset(normalizar_nome(str(n)) for n in dados.get("permuta", {}).get("clientes", []))
    return Empresa(**{c: str(empresa[c]).strip() for c in CHAVES}, permutantes=permutantes)


CHAVES_VENDAS = ("planilha_id", "aba", "empreendimento")


@dataclass(frozen=True)
class Vendas:
    """Onde ler a planilha de vendas (spec 005)."""

    planilha_id: str
    aba: str
    empreendimento: str


def carregar_vendas(caminho) -> Vendas | None:
    """None se a seção [vendas] não existe (a regra de lote à venda fica desligada)."""
    caminho = Path(caminho)
    try:
        dados = tomllib.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfiguracaoError(f"Configuração inválida em {caminho}: {e}") from e
    vendas = dados.get("vendas")
    if vendas is None:
        return None
    faltando = [c for c in CHAVES_VENDAS if not str(vendas.get(c, "")).strip()]
    if faltando:
        raise ConfiguracaoError(f"Faltam em [vendas] de {caminho}: {', '.join(faltando)}")
    return Vendas(**{c: str(vendas[c]).strip() for c in CHAVES_VENDAS})
