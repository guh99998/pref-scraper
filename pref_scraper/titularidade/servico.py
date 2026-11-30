"""Orquestra base, portal e regras. O portal entra por parâmetro, para testar com um falso."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from pref_scraper.cli_comum import descrever
from pref_scraper.titularidade.base import Base, LoteCadastro
from pref_scraper.titularidade.configuracao import Empresa
from pref_scraper.titularidade.regras import Classificacao, Titular, classificar


@dataclass
class ResumoVerificacao:
    ok: int = 0
    erros: int = 0
    ja_feitos: int = 0
    restantes: int = 0


class Servico:
    def __init__(self, base: Base, empresa: Empresa, agora: Callable[[], datetime] = datetime.now):
        self.base = base
        self.empresa = empresa
        self._agora = agora

    def verificar(
        self,
        portal,
        limite: int | None = None,
        ao_consultar: Callable[[LoteCadastro, bool, str], None] | None = None,
    ) -> ResumoVerificacao:
        """Consulta o portal lote a lote e grava cada resultado na hora (assim a retomada é segura).

        Pula quem já teve consulta válida hoje; enviados vão primeiro. Erro num lote é registrado,
        informado e não interrompe os demais.
        """
        resumo = ResumoVerificacao()
        feitos = self.base.consultados_no_dia(self._agora().date())
        lotes = sorted(self.base.lotes(), key=lambda lote: self.base.envio_do_lote(lote.inscricao) is None)
        pendentes = [lote for lote in lotes if lote.inscricao not in feitos]
        resumo.ja_feitos = len(lotes) - len(pendentes)
        if limite is not None:
            resumo.restantes = max(0, len(pendentes) - limite)
            pendentes = pendentes[:limite]

        for lote in pendentes:
            try:
                info = portal.obter_informacoes(lote.inscricao)
            except Exception as e:
                detalhe = descrever(e)
                self.base.registrar_consulta(lote.inscricao, self._agora(), None, None, erro=detalhe)
                resumo.erros += 1
                if ao_consultar:
                    ao_consultar(lote, False, detalhe)
                continue
            self.base.registrar_consulta(
                lote.inscricao,
                self._agora(),
                Titular(info.nome_proprietario, info.doc_proprietario),
                info.existe_debito,
            )
            resumo.ok += 1
            if ao_consultar:
                ao_consultar(lote, True, "")
        return resumo

    def classificar_lote(self, lote: LoteCadastro, hoje: date) -> Classificacao:
        return classificar(
            consulta=self.base.ultima_consulta_valida(lote.inscricao),
            contratos=self.base.contratos_do_lote(lote.empreendimento, lote.lote),
            envio=self.base.envio_do_lote(lote.inscricao),
            unidade_legivel=self.base.unidade_legivel(lote.empreendimento, lote.lote),
            empresa=self.empresa.titular,
            hoje=hoje,
        )

    def dias_desde_importacao(self, hoje: date) -> int | None:
        imp = self.base.ultima_importacao()
        return None if imp is None else (hoje - imp.data.date()).days
