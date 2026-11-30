"""Orquestra base, portal e regras. O portal entra por parâmetro, para testar com um falso."""

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from pref_scraper.cli_comum import descrever
from pref_scraper.titularidade.base import Base, LoteCadastro
from pref_scraper.titularidade.configuracao import Empresa, Vendas
from pref_scraper.titularidade.regras import (
    MOTIVO_A_VENDA,
    Classificacao,
    Situacao,
    Titular,
    classificar,
    normalizar_nome,
)
from pref_scraper.titularidade.requerimento_pdf import gerar_pdf, montar_dados, montar_dados_retorno
from pref_scraper.titularidade.vendas import buscar_csv, ler_vendas, url_csv

LIMITE_DIAS_DADOS_ANTIGOS = 7


# situações que entram na remessa: troca para o cliente (apto) e retorno à empresa (distrato)
EMITE_REQUERIMENTO = {Situacao.APTO, Situacao.RETORNO}


class DadosAntigosError(Exception):
    """Contratos importados há tempo demais (ou nunca) para gerar requerimentos."""


DIAS_MAX_ENVIO_FUTURO = 7  # registra o envio com a data combinada (ex.: segunda), mas barra erro de digitação


class EnvioInvalidoError(Exception):
    """Registro de entrega inválido (remessa inexistente, já entregue, lote fora da remessa)."""


@dataclass
class ResumoVerificacao:
    ok: int = 0
    erros: int = 0
    ja_feitos: int = 0
    restantes: int = 0


@dataclass
class ResultadoGeracao:
    remessa: int | None = None
    pdf: Path | None = None
    incluidos: list[LoteCadastro] = field(default_factory=list)
    excluidos: list[tuple[LoteCadastro, Classificacao]] = field(default_factory=list)
    erros: list[tuple[LoteCadastro, str]] = field(default_factory=list)
    em_remessa: list[tuple[LoteCadastro, int]] = field(default_factory=list)  # já em remessa não entregue


@dataclass
class ResultadoVendas:
    a_venda: int
    com_contrato: list[str]  # lotes à venda que ainda têm contrato ativo (vão para revisão)


@dataclass
class ResultadoEnvio:
    enviados: int
    exceto: list[str]
    avisos: list[str]


class Servico:
    def __init__(self, base: Base, empresa: Empresa, agora: Callable[[], datetime] = datetime.now):
        self.base = base
        self.empresa = empresa
        self._agora = agora

    def _consultar(self, portal, lote: LoteCadastro) -> tuple[bool, str]:
        """Consulta o portal e grava o resultado na hora. Erro é registrado e nunca vira 'sem dívida'."""
        try:
            info = portal.obter_informacoes(lote.inscricao)
        except Exception as e:
            detalhe = descrever(e)
            self.base.registrar_consulta(lote.inscricao, self._agora(), None, None, erro=detalhe)
            return False, detalhe
        self.base.registrar_consulta(
            lote.inscricao,
            self._agora(),
            Titular(info.nome_proprietario, info.doc_proprietario),
            info.existe_debito,
        )
        return True, ""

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
            ok, detalhe = self._consultar(portal, lote)
            if ok:
                resumo.ok += 1
            else:
                resumo.erros += 1
            if ao_consultar:
                ao_consultar(lote, ok, detalhe)
        return resumo

    def classificar_lote(self, lote: LoteCadastro, hoje: date) -> Classificacao:
        return classificar(
            consulta=self.base.ultima_consulta_valida(lote.inscricao),
            contratos=self.base.contratos_do_lote(lote.empreendimento, lote.lote),
            envio=self.base.envio_do_lote(lote.inscricao),
            unidade_legivel=self.base.unidade_legivel(lote.empreendimento, lote.lote),
            empresa=self.empresa.titular,
            hoje=hoje,
            a_venda=self.base.lote_a_venda(lote.empreendimento, lote.lote),
            ignorado=self.base.motivo_ignorado(lote.empreendimento, lote.lote),
            permutantes=self.empresa.permutantes,
            cessao_de=normalizar_nome(self.base.cedente_da_cessao(lote.empreendimento, lote.lote)),
        )

    def atualizar_vendas(self, vendas: Vendas, buscar: Callable[[str], str] = buscar_csv) -> ResultadoVendas:
        """Lê a planilha de vendas e troca a lista de lotes à venda (VendasError: não grava nada)."""
        a_venda = ler_vendas(buscar(url_csv(vendas.planilha_id, vendas.aba)))
        self.base.substituir_vendas(vendas.empreendimento, a_venda, self._agora())
        hoje = self._agora().date()
        com_contrato = [
            lote.lote
            for lote in self.base.lotes()
            if lote.empreendimento == vendas.empreendimento
            and lote.lote in a_venda
            and any(m.startswith(MOTIVO_A_VENDA) for m in self.classificar_lote(lote, hoje).motivos)
        ]
        return ResultadoVendas(len(a_venda), sorted(com_contrato))

    def dias_desde_importacao(self, hoje: date) -> int | None:
        imp = self.base.ultima_importacao()
        return None if imp is None else (hoje - imp.data.date()).days

    # --- remessa -----------------------------------------------------------------------------------

    def gerar(
        self,
        portal,
        pasta,
        hoje: date,
        aceitar_dados_antigos: bool = False,
        ao_consultar: Callable[[LoteCadastro, bool, str], None] | None = None,
    ) -> ResultadoGeracao:
        """Reconsulta os lotes aptos no portal e cria remessa + PDF só com os que continuam aptos agora.

        O requerimento declara o imóvel sem dívidas "até a presente data": uma consulta de dias
        anteriores nunca basta, e erro na reconsulta deixa o lote de fora.
        """
        dias = self.dias_desde_importacao(hoje)
        if dias is None:
            raise DadosAntigosError("Nenhuma importação de contratos feita: rode 'titularidade importar'.")
        if dias > LIMITE_DIAS_DADOS_ANTIGOS and not aceitar_dados_antigos:
            raise DadosAntigosError(
                f"Última importação há {dias} dias (limite de {LIMITE_DIAS_DADOS_ANTIGOS}): importe de novo "
                "ou use --aceitar-dados-antigos."
            )

        resultado = ResultadoGeracao()
        pendentes = self.base.lotes_em_remessa_pendente()
        candidatos = []
        for lote in self.base.lotes():
            if self.classificar_lote(lote, hoje).situacao not in EMITE_REQUERIMENTO:
                continue
            if lote.inscricao in pendentes:  # evita requerimento duplicado enquanto o 'enviado' não vem
                resultado.em_remessa.append((lote, pendentes[lote.inscricao]))
            else:
                candidatos.append(lote)
        for lote in candidatos:
            ok, detalhe = self._consultar(portal, lote)  # grava a consulta de agora
            if ao_consultar:
                ao_consultar(lote, ok, detalhe)
            if not ok:
                resultado.erros.append((lote, detalhe))
                continue
            situacao = self.classificar_lote(lote, hoje)
            if situacao.situacao in EMITE_REQUERIMENTO:
                resultado.incluidos.append(lote)
            else:
                resultado.excluidos.append((lote, situacao))
        if not resultado.incluidos:
            return resultado

        dados = []
        for lote in resultado.incluidos:
            if self.classificar_lote(lote, hoje).situacao is Situacao.RETORNO:
                dono = self.base.ultima_consulta_valida(lote.inscricao).proprietario  # a consulta de agora
                dados.append(montar_dados_retorno(lote, dono, hoje))
            else:
                (contrato,) = self.base.contratos_do_lote(
                    lote.empreendimento, lote.lote
                )  # apto: um só contrato
                dados.append(montar_dados(lote, contrato, hoje))

        pasta = Path(pasta)
        pasta.mkdir(parents=True, exist_ok=True)
        provisorio = pasta / f".remessa-{os.getpid()}.pdf.tmp"
        try:
            gerar_pdf(dados, self.empresa, provisorio)
            remessa = self.base.criar_remessa_com_requerimentos(
                self._agora(), [(d.inscricao, d.como_dict()) for d in dados]
            )
            definitivo = pasta / f"remessa-{remessa}.pdf"
            try:
                os.replace(provisorio, definitivo)
            except Exception:
                self.base.excluir_remessa_pendente(remessa)  # sem arquivo, não fica remessa registrada
                raise
        finally:
            provisorio.unlink(missing_ok=True)
        resultado.remessa, resultado.pdf = remessa, definitivo
        return resultado

    def registrar_envio(
        self, remessa: int, data: date, exceto: list[str] = (), hoje: date | None = None
    ) -> ResultadoEnvio:
        return registrar_envio(self.base, remessa, data, exceto, hoje or self._agora().date())


def cancelar_remessa(base: Base, remessa: int, pasta, agora: datetime) -> Path | None:
    """Desfaz uma remessa que ainda não foi entregue: os lotes voltam a poder entrar em outra.

    O PDF não é apagado: vira `remessa-N-cancelada-<data>.pdf` (o número pode ser reaproveitado pela
    próxima remessa). Devolve o novo caminho do PDF, ou None se ele não estava na pasta.
    """
    registro = base.remessa(remessa)
    if registro is None:
        raise EnvioInvalidoError(f"Remessa {remessa} não existe")
    if registro.entregue_em:
        raise EnvioInvalidoError(
            f"Remessa {remessa} já foi entregue em {registro.entregue_em:%d/%m/%Y}: não dá para cancelar"
        )
    pdf = Path(pasta) / f"remessa-{remessa}.pdf"
    guardado = None
    if pdf.exists():
        guardado = pdf.with_name(f"remessa-{remessa}-cancelada-{agora:%Y%m%d-%H%M%S}.pdf")
        os.replace(pdf, guardado)  # primeiro o arquivo: se falhar, a remessa continua valendo
    base.excluir_remessa_pendente(remessa)
    return guardado


def registrar_envio(
    base: Base, remessa: int, data: date, exceto: list[str] = (), hoje: date | None = None
) -> ResultadoEnvio:
    """Registra a entrega de uma remessa. Só precisa da base (nem portal, nem configuração da empresa)."""
    registro = base.remessa(remessa)
    if registro is None:
        raise EnvioInvalidoError(f"Remessa {remessa} não existe")
    if registro.entregue_em:
        raise EnvioInvalidoError(f"Remessa {remessa} já foi entregue em {registro.entregue_em:%d/%m/%Y}")

    hoje = hoje or date.today()
    if data > hoje + timedelta(days=DIAS_MAX_ENVIO_FUTURO):
        raise EnvioInvalidoError(
            f"Data futura demais: {data:%d/%m/%Y} (o limite é {DIAS_MAX_ENVIO_FUTURO} dias à frente)"
        )
    if data < registro.criada_em.date():
        raise EnvioInvalidoError(
            f"Data anterior à geração da remessa ({registro.criada_em:%d/%m/%Y}): {data:%d/%m/%Y}"
        )

    por_inscricao = {lote.inscricao: lote.lote for lote in base.lotes()}
    da_remessa: dict[str, list[str]] = {}  # código do lote -> inscrições (mais de uma: outro empreendimento)
    for inscricao, _ in base.requerimentos_da_remessa(remessa):
        da_remessa.setdefault(por_inscricao.get(inscricao, inscricao), []).append(inscricao)
    codigos = [c.strip().upper() for c in exceto if c.strip()]
    fora = [c for c in codigos if c not in da_remessa]
    if fora:
        raise EnvioInvalidoError(f"Lote(s) fora da remessa {remessa}: {', '.join(fora)}")
    ambiguos = [c for c in codigos if len(da_remessa[c]) > 1]
    if ambiguos:
        raise EnvioInvalidoError(
            f"Lote(s) ambíguos na remessa {remessa} (há em mais de um empreendimento): {', '.join(ambiguos)}"
        )

    base.registrar_entrega(remessa, data, [da_remessa[c][0] for c in codigos])
    avisos = []
    if data > hoje:
        avisos.append(f"Envio registrado com data futura ({data:%d/%m/%Y}): confirme que será feito no dia.")
    if data != registro.criada_em.date():
        avisos.append(
            f"A remessa foi gerada em {registro.criada_em:%d/%m/%Y} e entregue em {data:%d/%m/%Y}: "
            "a declaração de 'sem dívidas até a presente data' ficou defasada."
        )
    total = sum(len(v) for v in da_remessa.values())
    return ResultadoEnvio(total - len(set(codigos)), sorted(set(codigos)), avisos)
