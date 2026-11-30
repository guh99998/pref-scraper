"""Servidor local do painel: só 127.0.0.1, com token, usando apenas a biblioteca padrão."""

import json
import re
import secrets
import tempfile
from dataclasses import asdict
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from pref_scraper.cli_comum import pasta_temporaria
from pref_scraper.titularidade.base import Base
from pref_scraper.titularidade.configuracao import Empresa
from pref_scraper.titularidade.painel.dados import montar_estado
from pref_scraper.titularidade.painel.tarefas import Tarefas
from pref_scraper.titularidade.relatorio import gravar_relatorio, montar_linhas
from pref_scraper.titularidade.servico import (
    LIMITE_DIAS_DADOS_ANTIGOS,
    EnvioInvalidoError,
    Servico,
    registrar_envio,
)

PAGINA = Path(__file__).with_name("pagina.html")
HOSTS_PERMITIDOS = {"127.0.0.1", "localhost"}
LIMITE_CORPO = 10_000


class ErroPedido(Exception):
    """Pedido que o painel recusa, com o status HTTP e a mensagem para a tela."""

    def __init__(self, status: int, mensagem: str):
        super().__init__(mensagem)
        self.status = status
        self.mensagem = mensagem


def novo_token() -> str:
    return secrets.token_urlsafe(24)


class Painel:
    """Tudo que o painel faz. Cada chamada abre a própria conexão com a base (há threads)."""

    def __init__(
        self,
        caminho_base,
        empresa: Empresa,
        criar_portal,
        pasta_remessas,
        token: str,
        visivel: bool = False,
        agora=datetime.now,
    ):
        self.caminho_base = Path(caminho_base)
        self.empresa = empresa
        self.criar_portal = criar_portal
        self.pasta_remessas = Path(pasta_remessas)
        self.token = token
        self.visivel = visivel
        self._agora = agora
        self.tarefas = Tarefas()

    def _abrir(self) -> tuple[Base, Servico]:
        base = Base.abrir(self.caminho_base)
        return base, Servico(base, self.empresa, self._agora)

    # --- leitura ---------------------------------------------------------------------------------

    def estado(self) -> dict:
        base, servico = self._abrir()
        try:
            estado = montar_estado(servico, self._agora().date(), self.pasta_remessas)
        finally:
            base.fechar()
        estado["tarefa"] = self.tarefas.estado()
        estado["limite_dias_dados_antigos"] = LIMITE_DIAS_DADOS_ANTIGOS
        return estado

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

    # --- tarefas ---------------------------------------------------------------------------------

    def _iniciar(self, nome: str, trabalho):
        if not self.tarefas.iniciar(nome, trabalho):
            raise ErroPedido(409, "Já há uma tarefa em andamento. Aguarde terminar.")

    def verificar(self, limite) -> None:
        if limite is not None and (isinstance(limite, bool) or not isinstance(limite, int) or limite < 1):
            raise ErroPedido(422, "O limite deve ser um número inteiro maior que zero.")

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

        self._iniciar("verificar", trabalho)

    def gerar(self, aceitar_dados_antigos: bool) -> None:
        base, servico = self._abrir()
        try:
            dias = servico.dias_desde_importacao(self._agora().date())
        finally:
            base.fechar()
        if dias is None:
            raise ErroPedido(422, "Nenhuma importação de contratos feita. Rode 'titularidade importar'.")
        if dias > LIMITE_DIAS_DADOS_ANTIGOS and not aceitar_dados_antigos:
            raise ErroPedido(
                422,
                f"Os contratos foram importados há {dias} dias (dados antigos). "
                "Confirme para gerar mesmo assim.",
            )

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

        self._iniciar("gerar", trabalho)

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
        except EnvioInvalidoError as e:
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
        m = re.fullmatch(r"/remessa/(\d+)\.pdf", url.path)
        if m:
            caminho = self.painel.caminho_pdf(int(m.group(1)))
            if caminho is None:
                return self._erro(404, "PDF não encontrado.")
            aberto = {"Content-Disposition": f'inline; filename="{caminho.name}"'}
            return self._responder(200, caminho.read_bytes(), "application/pdf", aberto)
        self._erro(404, "Não encontrado.")

    def do_POST(self):
        url = urlparse(self.path)
        if not self._autorizado(parse_qs(url.query)):
            return self._erro(403, "Acesso negado.")
        tamanho = int(self.headers.get("Content-Length") or 0)
        if tamanho > LIMITE_CORPO:
            return self._erro(413, "Pedido grande demais.")
        try:
            corpo = json.loads(self.rfile.read(tamanho) or b"{}")
            if not isinstance(corpo, dict):
                raise ValueError
        except ValueError:
            return self._erro(400, "O pedido não é um JSON válido.")
        try:
            if url.path == "/api/verificar":
                self.painel.verificar(corpo.get("limite"))
                return self._json(202, {"iniciado": "verificar"})
            if url.path == "/api/gerar":
                self.painel.gerar(bool(corpo.get("aceitar_dados_antigos")))
                return self._json(202, {"iniciado": "gerar"})
            if url.path == "/api/enviado":
                pedido = (corpo.get("remessa"), corpo.get("data"), corpo.get("exceto"))
                return self._json(200, self.painel.registrar_entrega(*pedido))
        except ErroPedido as e:
            return self._erro(e.status, e.mensagem)
        self._erro(404, "Não encontrado.")


def criar_servidor(painel: Painel, porta: int = 8765) -> ThreadingHTTPServer:
    servidor = ThreadingHTTPServer(("127.0.0.1", porta), Manipulador)
    servidor.painel = painel
    servidor.daemon_threads = True
    return servidor
