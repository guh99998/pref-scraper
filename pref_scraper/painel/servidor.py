"""Servidor local do painel: só 127.0.0.1, com token, usando apenas a biblioteca padrão."""

import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from dataclasses import asdict
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from pref_scraper.cli_comum import pasta_temporaria
from pref_scraper.documentos import DOCUMENTOS, selecionar
from pref_scraper.painel import operacoes
from pref_scraper.painel.dados import _iso, estado_vazio, montar_estado
from pref_scraper.painel.tarefas import Tarefas
from pref_scraper.painel.uploads import EnvioInvalidoError, Envios
from pref_scraper.planilha import PlanilhaError, ler_colunas, ler_inscricoes
from pref_scraper.relatorio import gravar_resultados_csv
from pref_scraper.titularidade.base import Base
from pref_scraper.titularidade.configuracao import Empresa, Vendas
from pref_scraper.titularidade.importacao import importar_contratos
from pref_scraper.titularidade.lotes import normalizar_codigo_lote
from pref_scraper.titularidade.migracao import EMPREENDIMENTO_PADRAO
from pref_scraper.titularidade.migracao import migrar as migrar_planilhas
from pref_scraper.titularidade.relatorio import gravar_relatorio, montar_linhas
from pref_scraper.titularidade.requerimento_pdf import gerar_modelo
from pref_scraper.titularidade.servico import (
    LIMITE_DIAS_DADOS_ANTIGOS,
    Servico,
    cancelar_remessa,
    registrar_envio,
)
from pref_scraper.titularidade.servico import (
    EnvioInvalidoError as EntregaInvalidaError,
)
from pref_scraper.titularidade.vendas import VendasError, buscar_csv

PAGINA = Path(__file__).with_name("pagina.html")
HOSTS_PERMITIDOS = {"127.0.0.1", "localhost"}
LIMITE_CORPO = 10_000
TIPOS_BAIXAVEIS = {".pdf": "application/pdf", ".csv": "text/csv; charset=utf-8"}
MAX_INSCRICAO = 40


def abrir_no_sistema(caminho: Path) -> None:
    """Abre a pasta no Explorer/Finder. Só recebe a pasta de saída do painel, nunca um caminho da tela."""
    if sys.platform == "win32":
        os.startfile(caminho)  # noqa: S606
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(caminho)])  # noqa: S603, S607


class ErroPedido(Exception):
    """Pedido que o painel recusa, com o status HTTP e a mensagem para a tela."""

    def __init__(self, status: int, mensagem: str):
        super().__init__(mensagem)
        self.status = status
        self.mensagem = mensagem


def novo_token() -> str:
    return secrets.token_urlsafe(24)


def _contar(itens: list[dict]) -> dict:
    return {
        "ok": sum(i["estado"] == "ok" for i in itens),
        "ignorados": sum(i["estado"] == "ignorado" for i in itens),
        "erros": sum(i["estado"] == "erro" for i in itens),
    }


ROTAS_ADMIN = frozenset({"/api/importar", "/api/migrar", "/api/correcao", "/api/correcao/remover"})


class Painel:
    """Tudo que o painel faz. Cada chamada abre a própria conexão com a base (há threads)."""

    def __init__(
        self,
        caminho_base,
        empresa: Empresa | None,
        criar_portal,
        pasta_remessas,
        token: str,
        visivel: bool = False,
        agora=datetime.now,
        pasta_saida=None,
        config_erro: str = "",
        admin: bool = False,
        vendas: Vendas | None = None,
        buscar_vendas=buscar_csv,
    ):
        self.caminho_base = Path(caminho_base)
        self.empresa = empresa
        self.criar_portal = criar_portal
        self.pasta_remessas = Path(pasta_remessas)
        self.pasta_saida = Path(pasta_saida) if pasta_saida else self.pasta_remessas.parent
        self.token = token
        self.visivel = visivel
        self.config_erro = config_erro
        self.admin = admin  # só o administrador mexe nos dados (importar, migrar, correções)
        self.vendas = vendas  # planilha de lotes à venda (spec 005); None: regra desligada
        self.buscar_vendas = buscar_vendas
        self._agora = agora
        self.tarefas = Tarefas()
        self.envios = Envios()

    def fechar(self) -> None:
        self.envios.fechar()

    def _abrir(self) -> tuple[Base, Servico]:
        base = Base.abrir(self.caminho_base)
        return base, Servico(base, self.empresa, self._agora)

    # --- leitura ---------------------------------------------------------------------------------

    def estado(self) -> dict:
        hoje = self._agora().date()
        if self.caminho_base.exists():  # só olhar não cria a base
            base, servico = self._abrir()
            try:
                estado = montar_estado(servico, hoje, self.pasta_remessas)
            finally:
                base.fechar()
        else:
            estado = estado_vazio(hoje)
        estado["tarefa"] = self.tarefas.estado()
        estado["limite_dias_dados_antigos"] = LIMITE_DIAS_DADOS_ANTIGOS
        estado["documentos"] = [{"flag": d.flag, "nome": d.nome} for d in DOCUMENTOS]
        estado["saida"] = str(self.pasta_saida)
        estado["pasta_remessas"] = str(self.pasta_remessas)
        estado["empresa_configurada"] = self.empresa is not None
        estado["config_erro"] = self.config_erro
        estado["admin"] = self.admin
        estado["vendas"] = self._estado_vendas()
        return estado

    def _estado_vendas(self) -> dict:
        atualizada = None
        if self.vendas is not None and self.caminho_base.exists():
            base = Base.abrir(self.caminho_base)
            try:
                atualizada = base.vendas_atualizadas_em()
            finally:
                base.fechar()
        return {"configurada": self.vendas is not None, "atualizada_em": _iso(atualizada)}

    def relatorio_xlsx(self) -> bytes:
        base, servico = self._abrir()
        try:
            hoje = self._agora().date()
            linhas = montar_linhas(servico, hoje)
        finally:
            base.fechar()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            destino = gravar_relatorio(linhas, Path(pasta) / "controle.xlsx", hoje)
            return destino.read_bytes()

    def caminho_pdf(self, remessa: int) -> Path | None:
        caminho = self.pasta_remessas / f"remessa-{remessa}.pdf"
        return caminho if caminho.is_file() else None

    def caminho_baixavel(self, relativo: str) -> Path | None:
        """Arquivo (PDF ou CSV) dentro da pasta de saída; qualquer outra coisa é 'não encontrado'."""
        raiz = self.pasta_saida.resolve()
        try:
            alvo = (raiz / relativo).resolve()
        except (OSError, ValueError):
            return None
        if alvo.suffix.lower() not in TIPOS_BAIXAVEIS or not alvo.is_relative_to(raiz) or not alvo.is_file():
            return None
        return alvo

    def modelo_requerimento(self) -> bytes:
        """PDF de exemplo, com cliente fictício, para ver o requerimento antes de gerar uma remessa."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            destino = gerar_modelo(self.empresa, Path(pasta) / "modelo.pdf", self._agora().date())
            return destino.read_bytes()

    def salvar_correcao(self, contrato, lote, motivo) -> dict:
        numero = str(contrato or "").strip()
        if not numero:
            raise ErroPedido(422, "Informe o número do contrato.")
        try:
            codigo = normalizar_codigo_lote(lote)
        except ValueError as e:
            raise ErroPedido(422, str(e)) from None
        base = Base.abrir(self.caminho_base)
        try:
            base.salvar_correcao(numero, codigo, str(motivo or "").strip(), self._agora())
        finally:
            base.fechar()
        return {"contrato": numero, "lote": codigo}

    def remover_correcao(self, contrato) -> dict:
        base = Base.abrir(self.caminho_base)
        try:
            achou = base.remover_correcao(str(contrato or "").strip())
        finally:
            base.fechar()
        if not achou:
            raise ErroPedido(422, "Não há correção para esse contrato.")
        return {"removida": str(contrato).strip()}

    def abrir_pasta(self) -> dict:
        self.pasta_saida.mkdir(parents=True, exist_ok=True)
        abrir_no_sistema(self.pasta_saida)
        return {"aberta": str(self.pasta_saida)}

    # --- apoio -----------------------------------------------------------------------------------

    def _iniciar(self, nome: str, trabalho) -> dict:
        if not self.tarefas.iniciar(nome, trabalho):
            raise ErroPedido(409, "Já há uma tarefa em andamento. Aguarde terminar.")
        return {"iniciado": nome}

    def _exigir_lotes(self) -> None:
        if not self.caminho_base.exists():
            raise ErroPedido(422, "A base está vazia. Importe os dados na aba Dados antes.")
        base = Base.abrir(self.caminho_base)
        try:
            vazia = not base.lotes()
        finally:
            base.fechar()
        if vazia:
            raise ErroPedido(422, "A base está vazia. Importe os dados na aba Dados antes.")

    @staticmethod
    def _inscricao(valor) -> str:
        texto = str(valor or "").strip()
        if not texto:
            raise ErroPedido(422, "Informe a inscrição municipal.")
        if len(texto) > MAX_INSCRICAO:
            raise ErroPedido(422, "A inscrição municipal informada é longa demais.")
        return texto

    @staticmethod
    def _documentos(escolha) -> list:
        if escolha == "todos":
            return selecionar(True, [])
        if not isinstance(escolha, list) or not all(isinstance(x, str) for x in escolha):
            raise ErroPedido(422, "Escolha os documentos que quer gerar.")
        try:
            docs = selecionar(False, escolha)
        except ValueError as e:
            raise ErroPedido(422, str(e)) from None
        if not docs:
            raise ErroPedido(422, "Escolha ao menos um documento.")
        return docs

    def _pasta_execucao(self, tipo: str) -> tuple[Path, str]:
        relativo = f"{tipo}/{self._agora():%Y%m%d-%H%M%S}"
        pasta = self.pasta_saida / relativo
        pasta.mkdir(parents=True, exist_ok=True)
        return pasta, relativo

    # --- consultas e documentos ------------------------------------------------------------------

    def consultar_imovel(self, inscricao) -> dict:
        inscricao = self._inscricao(inscricao)

        def trabalho(progresso):
            progresso.total(1)
            with pasta_temporaria() as pasta, self.criar_portal(self.visivel, pasta) as portal:
                resultado = operacoes.consultar_imovel(portal, inscricao)
            progresso.avancar()
            progresso.resultado(resultado)

        return self._iniciar("imovel", trabalho)

    def _baixar(self, inscricoes: list[str], docs: list, progresso) -> dict:
        pasta, relativo = self._pasta_execucao("documentos")
        progresso.total(len(inscricoes))

        def ao_gerar(inscricao, estado, detalhe):
            if estado == "erro":
                progresso.mensagem("erro", f"{inscricao}: {detalhe}")

        itens = []
        with self.criar_portal(self.visivel, str(pasta)) as portal:
            for inscricao in inscricoes:
                itens += operacoes.gerar_documentos(portal, inscricao, docs, ao_gerar)
                progresso.avancar()
        for item in itens:
            item["arquivo"] = f"{relativo}/{item['arquivo']}" if item["arquivo"] else None
        return {"pasta": relativo, "itens": itens, **_contar(itens)}

    def baixar_documentos(self, inscricao, escolha) -> dict:
        inscricao = self._inscricao(inscricao)
        docs = self._documentos(escolha)

        def trabalho(progresso):
            progresso.resultado(self._baixar([inscricao], docs, progresso))

        return self._iniciar("documentos", trabalho)

    def processar_planilha(self, upload, coluna, escolha) -> dict:
        try:
            caminho = self.envios.caminho(upload)
            inscricoes = ler_inscricoes(caminho, str(coluna or ""))
        except (PlanilhaError, EnvioInvalidoError) as e:
            raise ErroPedido(422, str(e)) from None
        docs = self._documentos(escolha) if escolha else []

        def trabalho(progresso):
            try:
                if docs:
                    progresso.resultado(self._baixar(inscricoes, docs, progresso))
                else:
                    progresso.resultado(self._consultar(inscricoes, progresso))
            finally:
                self.envios.remover(upload)

        return self._iniciar("planilha-documentos" if docs else "planilha", trabalho)

    def _consultar(self, inscricoes: list[str], progresso) -> dict:
        progresso.total(len(inscricoes))

        def ao_consultar(inscricao, ok, detalhe):
            progresso.avancar()
            if not ok:
                progresso.mensagem("erro", f"{inscricao}: {detalhe}")

        with pasta_temporaria() as pasta, self.criar_portal(self.visivel, pasta) as portal:
            linhas = operacoes.consultar_planilha(portal, inscricoes, ao_consultar)
        pasta_csv, relativo = self._pasta_execucao("consultas")
        gravar_resultados_csv(pasta_csv, linhas)
        erros = sum(1 for x in linhas if x["erro"])
        return {
            "total": len(linhas),
            "ok": len(linhas) - erros,
            "erros": erros,
            "csv": f"{relativo}/resultados.csv",
            "linhas": linhas,
        }

    # --- dados da titularidade -------------------------------------------------------------------

    def importar(self, upload, parceiros) -> dict:
        try:
            caminho, nome = self.envios.caminho(upload), self.envios.nome(upload)
            separado = self.envios.caminho(parceiros) if parceiros else None
        except EnvioInvalidoError as e:
            raise ErroPedido(422, str(e)) from None

        def trabalho(progresso):
            base = Base.abrir(self.caminho_base)
            try:
                r = importar_contratos(base, caminho, separado, nome, self._agora())
            finally:
                base.fechar()
                self.envios.remover(upload)
                self.envios.remover(parceiros)
            progresso.resultado(
                {
                    "contratos": r.contratos,
                    "parceiros": r.parceiros,
                    "ignorados": r.ignorados,
                    "outros_empreendimentos": r.outros_empreendimentos,
                    "correcoes_aplicadas": r.correcoes_aplicadas,
                    "backup": r.backup.name,
                    "divergencias": [asdict(d) for d in r.divergencias],
                }
            )

        return self._iniciar("importar", trabalho)

    def migrar(self, cadastro, controle, concluidos, empreendimento) -> dict:
        try:
            arq_cadastro, arq_controle = self.envios.caminho(cadastro), self.envios.caminho(controle)
            arq_concluidos = self.envios.caminho(concluidos) if concluidos else None
        except EnvioInvalidoError as e:
            raise ErroPedido(422, str(e)) from None
        nome = str(empreendimento or "").strip() or EMPREENDIMENTO_PADRAO

        def trabalho(progresso):
            base = Base.abrir(self.caminho_base)
            try:
                r = migrar_planilhas(base, arq_cadastro, arq_controle, nome, self._agora(), arq_concluidos)
            finally:
                base.fechar()
                self.envios.remover(cadastro)
                self.envios.remover(controle)
                self.envios.remover(concluidos)
            resultado = asdict(r)
            resultado["divergencias"] = [asdict(d) for d in r.divergencias]
            progresso.resultado(resultado)

        return self._iniciar("migrar", trabalho)

    # --- rotina da titularidade --------------------------------------------------------------------

    def verificar(self, limite) -> dict:
        if limite is not None and (isinstance(limite, bool) or not isinstance(limite, int) or limite < 1):
            raise ErroPedido(422, "O limite deve ser um número inteiro maior que zero.")
        self._exigir_lotes()

        def trabalho(progresso):
            base, servico = self._abrir()
            try:
                feitos = base.consultados_no_dia(self._agora().date())
                faltam = len([x for x in base.lotes() if x.inscricao not in feitos])
                progresso.total(min(faltam, limite) if limite else faltam)

                def ao_consultar(lote, ok, detalhe):
                    progresso.avancar()
                    if not ok:
                        progresso.mensagem("erro", f"{lote.lote}: {detalhe}")

                with pasta_temporaria() as pasta, self.criar_portal(self.visivel, pasta) as portal:
                    resumo = servico.verificar(portal, limite, ao_consultar)
                progresso.resultado(asdict(resumo))
            finally:
                base.fechar()

        return self._iniciar("verificar", trabalho)

    def atualizar_vendas(self) -> dict:
        """Lê a planilha de vendas (uma chamada rápida) e marca os lotes à venda."""
        if self.vendas is None:
            raise ErroPedido(
                422, "A planilha de vendas não está configurada (seção [vendas] do titularidade.toml)."
            )
        if self.empresa is None:
            raise ErroPedido(
                422, f"Faltam os dados da empresa (titularidade.toml). {self.config_erro}".strip()
            )
        self._exigir_lotes()
        base, servico = self._abrir()
        try:
            r = servico.atualizar_vendas(self.vendas, self.buscar_vendas)
        except VendasError as e:
            raise ErroPedido(422, str(e)) from None
        finally:
            base.fechar()
        return {"a_venda": r.a_venda, "com_contrato": r.com_contrato}

    def gerar(self, aceitar_dados_antigos: bool) -> dict:
        if self.empresa is None:
            motivo = f" {self.config_erro}" if self.config_erro else ""
            raise ErroPedido(
                422, f"Faltam os dados da empresa para o requerimento (arquivo titularidade.toml).{motivo}"
            )
        self._exigir_lotes()
        base, servico = self._abrir()
        try:
            dias = servico.dias_desde_importacao(self._agora().date())
        finally:
            base.fechar()
        if dias is None:
            raise ErroPedido(422, "Nenhuma importação de contratos feita. Importe na aba Dados.")
        if dias > LIMITE_DIAS_DADOS_ANTIGOS and not aceitar_dados_antigos:
            raise ErroPedido(
                422,
                f"Os contratos foram importados há {dias} dias (dados antigos). "
                "Confirme para gerar mesmo assim.",
            )
        if self.vendas is not None:  # lote que voltou para a venda não entra; sem a planilha, não gera
            self.atualizar_vendas()

        def trabalho(progresso):
            base, servico = self._abrir()
            try:

                def ao_consultar(lote, ok, detalhe):
                    progresso.avancar()
                    if not ok:
                        progresso.mensagem("erro", f"{lote.lote}: {detalhe}")

                with pasta_temporaria() as pasta, self.criar_portal(self.visivel, pasta) as portal:
                    r = servico.gerar(
                        portal, self.pasta_remessas, self._agora().date(), aceitar_dados_antigos, ao_consultar
                    )
                progresso.resultado(
                    {
                        "remessa": r.remessa,
                        "pdf": r.pdf.name if r.pdf else None,
                        "incluidos": [x.lote for x in r.incluidos],
                        "excluidos": [{"lote": x.lote, "situacao": c.situacao.value} for x, c in r.excluidos],
                        "erros": [{"lote": x.lote, "erro": e} for x, e in r.erros],
                        "em_remessa": [{"lote": x.lote, "remessa": n} for x, n in r.em_remessa],
                    }
                )
            finally:
                base.fechar()

        return self._iniciar("gerar", trabalho)

    def cancelar_remessa(self, remessa) -> dict:
        if isinstance(remessa, bool) or not isinstance(remessa, int):
            raise ErroPedido(422, "Informe o número da remessa.")
        base = Base.abrir(self.caminho_base)
        try:
            pdf = cancelar_remessa(base, remessa, self.pasta_remessas, self._agora())
        except EntregaInvalidaError as e:
            raise ErroPedido(422, str(e)) from None
        finally:
            base.fechar()
        return {"pdf": pdf.name if pdf else None}

    def registrar_entrega(self, remessa, data, exceto) -> dict:
        if isinstance(remessa, bool) or not isinstance(remessa, int):
            raise ErroPedido(422, "Informe o número da remessa.")
        try:
            entrega = date.fromisoformat(str(data))
        except ValueError:
            raise ErroPedido(422, "Data inválida: use o formato aaaa-mm-dd.") from None
        codigos = [c for c in re.split(r"[,\s;]+", str(exceto or "")) if c]
        base = Base.abrir(self.caminho_base)
        try:
            r = registrar_envio(base, remessa, entrega, codigos, self._agora().date())
        except EntregaInvalidaError as e:
            raise ErroPedido(422, str(e)) from None
        finally:
            base.fechar()
        return {"enviados": r.enviados, "exceto": r.exceto, "avisos": r.avisos}


class Manipulador(BaseHTTPRequestHandler):
    server_version = "pref-scraper-painel"

    def log_message(self, *args):  # a URL leva o token: nada de log
        pass

    # --- utilidades ------------------------------------------------------------------------------

    @property
    def painel(self) -> Painel:
        return self.server.painel

    def _responder(self, status: int, corpo: bytes, tipo: str, extras: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extras or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(corpo)

    def _json(self, status: int, valor):
        corpo = json.dumps(valor, ensure_ascii=False).encode("utf-8")
        self._responder(status, corpo, "application/json; charset=utf-8")

    def _erro(self, status: int, mensagem: str):
        self._json(status, {"erro": mensagem})

    def _autorizado(self, consulta: dict) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        if host not in HOSTS_PERMITIDOS:
            return False
        enviado = self.headers.get("X-Token") or (consulta.get("t") or [""])[0]
        if not secrets.compare_digest(enviado.encode(), self.painel.token.encode()):
            return False
        origem = self.headers.get("Origin")
        if origem and urlparse(origem).hostname not in HOSTS_PERMITIDOS:
            return False
        return True

    def _descartar(self, tamanho: int):
        """Lê (até um teto) o corpo que será recusado, para a resposta de erro chegar a quem enviou."""
        restante = min(tamanho, 64 * 1024 * 1024)
        while restante > 0:
            lido = self.rfile.read(min(restante, 1024 * 1024))
            if not lido:
                break
            restante -= len(lido)
        self.close_connection = True

    # --- rotas -----------------------------------------------------------------------------------

    def do_GET(self):
        url = urlparse(self.path)
        consulta = parse_qs(url.query)
        if not self._autorizado(consulta):
            return self._erro(403, "Acesso negado.")
        if url.path == "/":
            csp = (
                "default-src 'self'; img-src data:; style-src 'unsafe-inline'; "
                "script-src 'unsafe-inline'; base-uri 'none'"
            )
            return self._responder(
                200, PAGINA.read_bytes(), "text/html; charset=utf-8", {"Content-Security-Policy": csp}
            )
        if url.path == "/api/estado":
            return self._json(200, self.painel.estado())
        if url.path == "/api/relatorio.xlsx":
            nome = f"controle-titularidade-{datetime.now():%Y%m%d}.xlsx"
            tipo = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            anexo = {"Content-Disposition": f'attachment; filename="{nome}"'}
            return self._responder(200, self.painel.relatorio_xlsx(), tipo, anexo)
        if url.path == "/api/modelo-requerimento.pdf":
            aberto = {"Content-Disposition": 'inline; filename="modelo-requerimento.pdf"'}
            return self._responder(200, self.painel.modelo_requerimento(), "application/pdf", aberto)
        if url.path == "/api/arquivo":
            caminho = self.painel.caminho_baixavel((consulta.get("p") or [""])[0])
            if caminho is None:
                return self._erro(404, "Arquivo não encontrado.")
            tipo = TIPOS_BAIXAVEIS[caminho.suffix.lower()]
            modo = "inline" if caminho.suffix.lower() == ".pdf" else "attachment"
            aberto = {"Content-Disposition": f'{modo}; filename="{caminho.name}"'}
            return self._responder(200, caminho.read_bytes(), tipo, aberto)
        m = re.fullmatch(r"/remessa/(\d+)\.pdf", url.path)
        if m:
            caminho = self.painel.caminho_pdf(int(m.group(1)))
            if caminho is None:
                return self._erro(404, "PDF não encontrado.")
            aberto = {"Content-Disposition": f'inline; filename="{caminho.name}"'}
            return self._responder(200, caminho.read_bytes(), "application/pdf", aberto)
        self._erro(404, "Não encontrado.")

    def _rotas_json(self) -> dict:
        p = self.painel
        return {
            "/api/verificar": lambda c: p.verificar(c.get("limite")),
            "/api/vendas": lambda c: p.atualizar_vendas(),
            "/api/gerar": lambda c: p.gerar(bool(c.get("aceitar_dados_antigos"))),
            "/api/cancelar": lambda c: p.cancelar_remessa(c.get("remessa")),
            "/api/enviado": lambda c: p.registrar_entrega(c.get("remessa"), c.get("data"), c.get("exceto")),
            "/api/imovel": lambda c: p.consultar_imovel(c.get("inscricao")),
            "/api/documentos": lambda c: p.baixar_documentos(c.get("inscricao"), c.get("documentos")),
            "/api/planilha": lambda c: p.processar_planilha(
                c.get("upload"), c.get("coluna"), c.get("documentos")
            ),
            "/api/importar": lambda c: p.importar(c.get("upload"), c.get("parceiros")),
            "/api/migrar": lambda c: p.migrar(
                c.get("cadastro"), c.get("controle"), c.get("concluidos"), c.get("empreendimento")
            ),
            "/api/abrir-pasta": lambda c: p.abrir_pasta(),
            "/api/correcao": lambda c: p.salvar_correcao(c.get("contrato"), c.get("lote"), c.get("motivo")),
            "/api/correcao/remover": lambda c: p.remover_correcao(c.get("contrato")),
        }

    def _upload(self, consulta: dict, tamanho: int):
        envios = self.painel.envios
        if tamanho > envios.limite:
            self._descartar(tamanho)
            return self._erro(413, envios.mensagem_limite())
        nome = (consulta.get("nome") or [""])[0]
        id_ = envios.guardar(nome, self.rfile.read(tamanho))
        try:
            colunas = ler_colunas(envios.caminho(id_))
        except PlanilhaError as e:
            envios.remover(id_)
            return self._erro(422, str(e))
        self._json(200, {"id": id_, "nome": envios.nome(id_), "colunas": colunas})

    def do_POST(self):
        url = urlparse(self.path)
        consulta = parse_qs(url.query)
        if not self._autorizado(consulta):
            return self._erro(403, "Acesso negado.")
        try:
            tamanho = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._erro(400, "Pedido inválido.")
        try:
            if url.path == "/api/upload":
                return self._upload(consulta, tamanho)
            rota = self._rotas_json().get(url.path)
            if rota is None:
                return self._erro(404, "Não encontrado.")
            if url.path in ROTAS_ADMIN and not self.painel.admin:
                self._descartar(tamanho)
                return self._erro(403, "Só o administrador altera os dados.")
            if tamanho > LIMITE_CORPO:
                self._descartar(tamanho)
                return self._erro(413, "Pedido grande demais.")
            try:
                corpo = json.loads(self.rfile.read(tamanho) or b"{}")
                if not isinstance(corpo, dict):
                    raise ValueError
            except ValueError:
                return self._erro(400, "O pedido não é um JSON válido.")
            resposta = rota(corpo)
            self._json(202 if "iniciado" in resposta else 200, resposta)
        except (ErroPedido, EnvioInvalidoError) as e:
            self._erro(getattr(e, "status", 422), getattr(e, "mensagem", None) or str(e))


def criar_servidor(painel: Painel, porta: int = 8765) -> ThreadingHTTPServer:
    servidor = ThreadingHTTPServer(("127.0.0.1", porta), Manipulador)
    servidor.painel = painel
    servidor.daemon_threads = True
    return servidor
