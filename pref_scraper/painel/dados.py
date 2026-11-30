"""Estado que a tela do painel consome (tudo serializável em JSON)."""

from collections import Counter
from datetime import date
from pathlib import Path

from pref_scraper.titularidade.relatorio import ORDEM, montar_linhas
from pref_scraper.titularidade.servico import Servico


def _iso(valor) -> str | None:
    return valor.isoformat() if valor else None


def estado_vazio(hoje: date) -> dict:
    """O que a tela mostra enquanto a base ainda não existe (nada é criado em disco só por olhar)."""
    return {
        "gerado_em": hoje.isoformat(),
        "total": 0,
        "importacao": None,
        "resumo": [],
        "lotes": [],
        "remessas": [],
        "correcoes": [],
    }


def montar_estado(servico: Servico, hoje: date, pasta_remessas: Path) -> dict:
    linhas = montar_linhas(servico, hoje)
    contagem = Counter(x.situacao for x in linhas)
    importacao = servico.base.ultima_importacao()
    return {
        "gerado_em": hoje.isoformat(),
        "total": len(linhas),
        "importacao": None
        if importacao is None
        else {
            "data": importacao.data.isoformat(),
            "dias": (hoje - importacao.data.date()).days,
            "arquivo": importacao.arquivo,
        },
        "resumo": [
            {"situacao": s.value, "total": contagem[s.value]} for s in ORDEM if contagem[s.value]
        ],
        "lotes": [
            {
                "lote": x.lote,
                "inscricao": x.inscricao,
                "cliente": x.cliente,
                "situacao": x.situacao,
                "proprietario": x.proprietario,
                "divida_vencida": x.divida_vencida,
                "enviado_em": _iso(x.enviado_em),
                "dias_desde_envio": x.dias_desde_envio,
                "alerta": x.alerta,
                "motivos": x.motivos,
                "observacao": x.observacao,
                "consultado_em": _iso(x.consultado_em),
                "erro": x.erro,
            }
            for x in linhas
        ],
        "correcoes": [
            {"contrato": c.contrato, "lote": c.lote, "motivo": c.motivo} for c in servico.base.correcoes()
        ],
        "remessas": [
            {
                "id": r.id,
                "criada_em": r.criada_em.isoformat(),
                "entregue_em": _iso(r.entregue_em),
                "lotes": total,
                "itens": [
                    {"lote": lote, "estado": estado} for lote, estado in servico.base.itens_da_remessa(r.id)
                ],
                "pdf": (Path(pasta_remessas) / f"remessa-{r.id}.pdf").exists(),
            }
            for r, total in servico.base.listar_remessas()
        ],
    }
