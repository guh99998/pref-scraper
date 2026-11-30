"""Base SQLite do controle de titularidade (esquema versionado e consultas)."""

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from pref_scraper.titularidade.regras import Cliente, Consulta, Contrato, Envio, Titular

VERSAO_ESQUEMA = 1

_ESQUEMA = """
CREATE TABLE meta (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE lote (
    inscricao TEXT PRIMARY KEY, empreendimento TEXT NOT NULL, lote TEXT NOT NULL,
    matricula TEXT NOT NULL DEFAULT '', observacao TEXT NOT NULL DEFAULT '',
    UNIQUE (empreendimento, lote)
);
CREATE TABLE parceiro (
    codigo TEXT PRIMARY KEY, nome TEXT NOT NULL, doc TEXT NOT NULL, rg TEXT NOT NULL,
    endereco TEXT NOT NULL, telefone TEXT NOT NULL
);
CREATE TABLE contrato (
    numero TEXT PRIMARY KEY, situacao TEXT NOT NULL, parceiro TEXT NOT NULL,
    empreendimento TEXT NOT NULL, unidades TEXT NOT NULL,
    legivel INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE contrato_lote (
    numero TEXT NOT NULL, empreendimento TEXT NOT NULL, lote TEXT NOT NULL,
    PRIMARY KEY (numero, empreendimento, lote)
);
CREATE TABLE importacao (
    id INTEGER PRIMARY KEY, data TEXT NOT NULL, arquivo TEXT NOT NULL,
    total_contratos INTEGER NOT NULL, total_parceiros INTEGER NOT NULL
);
CREATE TABLE consulta_portal (
    id INTEGER PRIMARY KEY, inscricao TEXT NOT NULL, data TEXT NOT NULL, ok INTEGER NOT NULL,
    proprietario_nome TEXT, proprietario_doc TEXT, divida_vencida INTEGER, erro TEXT
);
CREATE INDEX ix_consulta ON consulta_portal (inscricao, id);
CREATE TABLE remessa (id INTEGER PRIMARY KEY, criada_em TEXT NOT NULL, entregue_em TEXT);
CREATE TABLE requerimento (
    id INTEGER PRIMARY KEY, remessa INTEGER NOT NULL REFERENCES remessa (id),
    inscricao TEXT NOT NULL, dados TEXT NOT NULL, enviado INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX ix_requerimento ON requerimento (inscricao);
"""


@dataclass(frozen=True)
class RemessaRegistro:
    id: int
    criada_em: datetime
    entregue_em: date | None


@dataclass(frozen=True)
class LoteCadastro:
    inscricao: str
    empreendimento: str
    lote: str
    matricula: str = ""
    observacao: str = ""


@dataclass(frozen=True)
class ParceiroLinha:
    codigo: str
    nome: str
    doc: str
    rg: str
    endereco: str
    telefone: str


@dataclass(frozen=True)
class ContratoLinha:
    numero: str
    situacao: str
    parceiro: str
    empreendimento: str
    unidades: str
    lotes: list[str]
    legivel: bool = True


@dataclass(frozen=True)
class CorrecaoRegistro:
    """O sistema da empresa exporta o lote errado deste contrato; vale o lote daqui."""

    contrato: str
    lote: str
    motivo: str
    criada_em: datetime


@dataclass(frozen=True)
class ImportacaoRegistro:
    data: datetime
    arquivo: str
    total_contratos: int
    total_parceiros: int


class Base:
    def __init__(self, caminho: Path, con: sqlite3.Connection):
        self.caminho = caminho
        self._con = con

    @classmethod
    def abrir(cls, caminho) -> "Base":
        caminho = Path(caminho)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        novo = not caminho.exists()
        con = sqlite3.connect(caminho)
        base = cls(caminho, con)
        if novo:
            with con:
                con.executescript(_ESQUEMA)
                con.execute("INSERT INTO meta VALUES ('versao_esquema', ?)", (str(VERSAO_ESQUEMA),))
        elif base.versao_esquema() > VERSAO_ESQUEMA:
            versao = base.versao_esquema()
            con.close()
            raise RuntimeError(
                f"Base com versão {versao} do esquema; esta ferramenta entende até "
                f"{VERSAO_ESQUEMA}. Atualize o pref-scraper."
            )
        with con:  # tabela acrescentada depois: criada também em bases que já existiam
            con.execute(
                "CREATE TABLE IF NOT EXISTS correcao_contrato "
                "(contrato TEXT PRIMARY KEY, lote TEXT NOT NULL, motivo TEXT NOT NULL DEFAULT '', "
                "criada_em TEXT NOT NULL)"
            )
        with con:  # tabela acrescentada depois: criada também em bases que já existiam
            con.execute(
                "CREATE TABLE IF NOT EXISTS correcao_contrato "
                "(contrato TEXT PRIMARY KEY, lote TEXT NOT NULL, "
                "motivo TEXT NOT NULL DEFAULT '', criada_em TEXT NOT NULL)"
            )
            con.execute(
                "CREATE TABLE IF NOT EXISTS lote_ignorado "
                "(empreendimento TEXT NOT NULL, lote TEXT NOT NULL, motivo TEXT NOT NULL, "
                "PRIMARY KEY (empreendimento, lote))"
            )
            con.execute(
                "CREATE TABLE IF NOT EXISTS cessao_confirmada "
                "(empreendimento TEXT NOT NULL, lote TEXT NOT NULL, cedente TEXT NOT NULL, "
                "motivo TEXT NOT NULL DEFAULT '', PRIMARY KEY (empreendimento, lote))"
            )
            con.execute(
                "CREATE TABLE IF NOT EXISTS venda_lote "
                "(empreendimento TEXT NOT NULL, lote TEXT NOT NULL, status TEXT NOT NULL, "
                "PRIMARY KEY (empreendimento, lote))"
            )
        return base

    def fechar(self):
        self._con.close()

    def versao_esquema(self) -> int:
        return int(self._con.execute("SELECT valor FROM meta WHERE chave='versao_esquema'").fetchone()[0])

    def backup(self, agora: datetime) -> Path:
        destino = self.caminho.with_name(f"{self.caminho.stem}-{agora:%Y%m%d-%H%M%S}.bak")
        copia = sqlite3.connect(destino)
        with copia:
            self._con.backup(copia)
        copia.close()
        return destino

    # --- lotes ---------------------------------------------------------------------------------

    def salvar_lotes(self, lotes: list[LoteCadastro]):
        """Insere ou atualiza (a observação já gravada é preservada se a nova vier vazia)."""
        with self._con:
            for item in lotes:
                self._con.execute(
                    """INSERT INTO lote (inscricao, empreendimento, lote, matricula, observacao)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT (inscricao) DO UPDATE SET
                         empreendimento = excluded.empreendimento, lote = excluded.lote,
                         matricula = excluded.matricula,
                         observacao = CASE WHEN excluded.observacao = '' THEN observacao
                                           ELSE excluded.observacao END""",
                    (item.inscricao, item.empreendimento, item.lote, item.matricula, item.observacao),
                )

    def lotes(self) -> list[LoteCadastro]:
        linhas = self._con.execute(
            "SELECT inscricao, empreendimento, lote, matricula, observacao FROM lote ORDER BY lote"
        )
        return [LoteCadastro(*r) for r in linhas]

    # --- lotes à venda (planilha de vendas, spec 005) -------------------------------------------------

    def substituir_vendas(self, empreendimento: str, vendas: dict[str, str], agora: datetime):
        """Troca, numa transação, a lista de lotes à venda (código -> LIVRE|RESERVADO)."""
        with self._con:
            self._con.execute("DELETE FROM venda_lote")
            self._con.executemany(
                "INSERT INTO venda_lote (empreendimento, lote, status) VALUES (?, ?, ?)",
                [(empreendimento, lote, status) for lote, status in vendas.items()],
            )
            self._con.execute(
                "INSERT INTO meta (chave, valor) VALUES ('vendas_atualizadas_em', ?) "
                "ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor",
                (agora.isoformat(),),
            )

    def ignorar_lote(self, empreendimento: str, lote: str, motivo: str):
        with self._con:
            self._con.execute(
                "INSERT INTO lote_ignorado VALUES (?, ?, ?) ON CONFLICT (empreendimento, lote) "
                "DO UPDATE SET motivo = excluded.motivo",
                (empreendimento, lote, motivo),
            )

    def deixar_de_ignorar_lote(self, empreendimento: str, lote: str) -> bool:
        with self._con:
            cur = self._con.execute(
                "DELETE FROM lote_ignorado WHERE empreendimento = ? AND lote = ?", (empreendimento, lote)
            )
        return cur.rowcount > 0

    def motivo_ignorado(self, empreendimento: str, lote: str) -> str:
        r = self._con.execute(
            "SELECT motivo FROM lote_ignorado WHERE empreendimento = ? AND lote = ?", (empreendimento, lote)
        ).fetchone()
        return r[0] if r else ""

    def lotes_ignorados(self) -> list[tuple[str, str, str]]:
        return [
            tuple(r)
            for r in self._con.execute(
                "SELECT empreendimento, lote, motivo FROM lote_ignorado ORDER BY empreendimento, lote"
            )
        ]

    def confirmar_cessao(self, empreendimento: str, lote: str, cedente: str, motivo: str = ""):
        """Guarda o nome do cedente (como está no portal): o lote passa a valer como troca comum."""
        with self._con:
            self._con.execute(
                "INSERT INTO cessao_confirmada VALUES (?, ?, ?, ?) ON CONFLICT (empreendimento, lote) "
                "DO UPDATE SET cedente = excluded.cedente, motivo = excluded.motivo",
                (empreendimento, lote, cedente, motivo),
            )

    def deixar_de_confirmar_cessao(self, empreendimento: str, lote: str) -> bool:
        with self._con:
            cur = self._con.execute(
                "DELETE FROM cessao_confirmada WHERE empreendimento = ? AND lote = ?", (empreendimento, lote)
            )
        return cur.rowcount > 0

    def cedente_da_cessao(self, empreendimento: str, lote: str) -> str:
        r = self._con.execute(
            "SELECT cedente FROM cessao_confirmada WHERE empreendimento = ? AND lote = ?",
            (empreendimento, lote),
        ).fetchone()
        return r[0] if r else ""

    def cessoes_confirmadas(self) -> list[tuple[str, str, str, str]]:
        return [
            tuple(r)
            for r in self._con.execute(
                "SELECT empreendimento, lote, cedente, motivo FROM cessao_confirmada ORDER BY lote"
            )
        ]

    def lote_a_venda(self, empreendimento: str, lote: str) -> bool:
        r = self._con.execute(
            "SELECT 1 FROM venda_lote WHERE empreendimento = ? AND lote = ?", (empreendimento, lote)
        ).fetchone()
        return r is not None

    def vendas_atualizadas_em(self) -> datetime | None:
        r = self._con.execute("SELECT valor FROM meta WHERE chave = 'vendas_atualizadas_em'").fetchone()
        return datetime.fromisoformat(r[0]) if r else None

    def tem_remessas(self) -> bool:
        return self._con.execute("SELECT COUNT(*) FROM remessa").fetchone()[0] > 0

    def definir_observacao(self, inscricao: str, texto: str):
        with self._con:
            self._con.execute("UPDATE lote SET observacao = ? WHERE inscricao = ?", (texto, inscricao))

    # --- contratos (última importação) -----------------------------------------------------------

    def substituir_contratos(
        self,
        parceiros: list[ParceiroLinha],
        contratos: list[ContratoLinha],
        arquivo: str,
        agora: datetime,
    ):
        """Só troca parceiro/contrato; envios e consultas não são tocados."""
        with self._con:
            for tabela in ("parceiro", "contrato", "contrato_lote"):
                self._con.execute(f"DELETE FROM {tabela}")
            self._con.executemany(
                "INSERT INTO parceiro VALUES (?, ?, ?, ?, ?, ?)",
                [(p.codigo, p.nome, p.doc, p.rg, p.endereco, p.telefone) for p in parceiros],
            )
            for c in contratos:
                self._con.execute(
                    "INSERT INTO contrato VALUES (?, ?, ?, ?, ?, ?)",
                    (c.numero, c.situacao, c.parceiro, c.empreendimento, c.unidades, int(c.legivel)),
                )
                self._con.executemany(
                    "INSERT OR IGNORE INTO contrato_lote VALUES (?, ?, ?)",
                    [(c.numero, c.empreendimento, lote) for lote in c.lotes],
                )
            self._con.execute(
                "INSERT INTO importacao (data, arquivo, total_contratos, total_parceiros) VALUES (?,?,?,?)",
                (agora.isoformat(), arquivo, len(contratos), len(parceiros)),
            )

    # --- correções de lote (o sistema exporta o lote errado em alguns contratos) -------------------------

    # --- correções de lote (o sistema exporta o lote errado em alguns contratos) -------------------------

    def salvar_correcao(self, contrato: str, lote: str, motivo: str, agora: datetime):
        """Guarda a correção para as próximas importações e já a aplica ao contrato que estiver na base."""
        with self._con:
            self._con.execute(
                "INSERT OR REPLACE INTO correcao_contrato VALUES (?, ?, ?, ?)",
                (contrato, lote, motivo, agora.isoformat()),
            )
            atual = self._con.execute(
                "SELECT empreendimento FROM contrato WHERE numero = ?", (contrato,)
            ).fetchone()
            if atual:
                self._con.execute("DELETE FROM contrato_lote WHERE numero = ?", (contrato,))
                self._con.execute("INSERT INTO contrato_lote VALUES (?, ?, ?)", (contrato, atual[0], lote))
                self._con.execute("UPDATE contrato SET legivel = 1 WHERE numero = ?", (contrato,))

    def remover_correcao(self, contrato: str) -> bool:
        """Remove a correção; o contrato volta ao lote do sistema na próxima importação."""
        with self._con:
            cursor = self._con.execute("DELETE FROM correcao_contrato WHERE contrato = ?", (contrato,))
            return cursor.rowcount > 0

    def correcoes(self) -> list[CorrecaoRegistro]:
        linhas = self._con.execute(
            "SELECT contrato, lote, motivo, criada_em FROM correcao_contrato ORDER BY contrato"
        ).fetchall()
        return [CorrecaoRegistro(c, lote, m, datetime.fromisoformat(d)) for c, lote, m, d in linhas]

    def ultima_importacao(self) -> ImportacaoRegistro | None:
        r = self._con.execute(
            "SELECT data, arquivo, total_contratos, total_parceiros FROM importacao ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return ImportacaoRegistro(datetime.fromisoformat(r[0]), r[1], r[2], r[3]) if r else None

    def contratos_do_lote(self, empreendimento: str, lote: str) -> list[Contrato]:
        linhas = self._con.execute(
            """SELECT c.numero, c.situacao, p.nome, p.doc, p.rg, p.endereco, p.telefone
               FROM contrato_lote cl
               JOIN contrato c ON c.numero = cl.numero
               LEFT JOIN parceiro p ON p.codigo = c.parceiro
               WHERE cl.empreendimento = ? AND cl.lote = ?
               ORDER BY c.numero""",
            (empreendimento, lote),
        )
        return [
            Contrato(r[0], r[1], Cliente(r[2] or "", r[3] or "", r[4] or "", r[5] or "", r[6]))
            for r in linhas
        ]

    def unidade_legivel(self, empreendimento: str, lote: str) -> bool:
        """False se algum contrato do lote tem trecho de unidade que não foi possível ler."""
        r = self._con.execute(
            """SELECT COUNT(*) FROM contrato_lote cl JOIN contrato c ON c.numero = cl.numero
               WHERE cl.empreendimento = ? AND cl.lote = ? AND c.legivel = 0""",
            (empreendimento, lote),
        ).fetchone()
        return r[0] == 0

    # --- consultas ao portal (histórico, só acrescenta) ---------------------------------------------

    def registrar_consulta(
        self,
        inscricao: str,
        agora: datetime,
        proprietario: Titular | None,
        divida_vencida: bool | None,
        erro: str | None = None,
    ):
        with self._con:
            self._con.execute(
                """INSERT INTO consulta_portal
                   (inscricao, data, ok, proprietario_nome, proprietario_doc, divida_vencida, erro)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    inscricao,
                    agora.isoformat(),
                    0 if erro else 1,
                    proprietario.nome if proprietario else None,
                    proprietario.doc if proprietario else None,
                    None if divida_vencida is None else int(divida_vencida),
                    erro,
                ),
            )

    def ultima_consulta_valida(self, inscricao: str) -> Consulta | None:
        r = self._con.execute(
            """SELECT proprietario_nome, proprietario_doc, divida_vencida FROM consulta_portal
               WHERE inscricao = ? AND ok = 1 ORDER BY id DESC LIMIT 1""",
            (inscricao,),
        ).fetchone()
        return Consulta(Titular(r[0], r[1] or ""), bool(r[2])) if r else None

    def consultado_em(self, inscricao: str) -> datetime | None:
        r = self._con.execute(
            "SELECT data FROM consulta_portal WHERE inscricao = ? AND ok = 1 ORDER BY id DESC LIMIT 1",
            (inscricao,),
        ).fetchone()
        return datetime.fromisoformat(r[0]) if r else None

    def ultimo_erro(self, inscricao: str) -> str | None:
        """Erro da consulta mais recente, se ela falhou."""
        r = self._con.execute(
            "SELECT ok, erro FROM consulta_portal WHERE inscricao = ? ORDER BY id DESC LIMIT 1",
            (inscricao,),
        ).fetchone()
        return r[1] if r and not r[0] else None

    def consultados_no_dia(self, dia: date) -> set[str]:
        linhas = self._con.execute(
            "SELECT DISTINCT inscricao FROM consulta_portal WHERE ok = 1 AND substr(data, 1, 10) = ?",
            (dia.isoformat(),),
        )
        return {r[0] for r in linhas}

    # --- remessas e requerimentos -----------------------------------------------------------------

    def criar_remessa(self, agora: datetime) -> int:
        with self._con:
            cur = self._con.execute("INSERT INTO remessa (criada_em) VALUES (?)", (agora.isoformat(),))
            return cur.lastrowid

    def lotes_em_remessa_pendente(self) -> dict[str, int]:
        """inscrição -> remessa já gerada e ainda não entregue (não pode entrar em outra)."""
        linhas = self._con.execute(
            """SELECT q.inscricao, MAX(q.remessa) FROM requerimento q JOIN remessa r ON r.id = q.remessa
               WHERE r.entregue_em IS NULL AND q.enviado = 1 GROUP BY q.inscricao"""
        )
        return {i: r for i, r in linhas}

    def excluir_remessa_pendente(self, remessa: int):
        """Desfaz uma remessa que ainda não foi entregue (ex.: o PDF não pôde ser gravado)."""
        with self._con:
            self._con.execute(
                "DELETE FROM requerimento WHERE remessa = ? AND remessa IN "
                "(SELECT id FROM remessa WHERE id = ? AND entregue_em IS NULL)",
                (remessa, remessa),
            )
            self._con.execute("DELETE FROM remessa WHERE id = ? AND entregue_em IS NULL", (remessa,))

    def listar_remessas(self) -> list[tuple[RemessaRegistro, int]]:
        """Remessas da mais nova para a mais antiga, com a quantidade de requerimentos de cada uma."""
        linhas = self._con.execute(
            """SELECT r.id, r.criada_em, r.entregue_em, COUNT(q.id)
               FROM remessa r LEFT JOIN requerimento q ON q.remessa = r.id
               GROUP BY r.id ORDER BY r.id DESC"""
        )
        return [
            (RemessaRegistro(i, datetime.fromisoformat(c), date.fromisoformat(e) if e else None), n)
            for i, c, e, n in linhas
        ]

    def criar_remessa_com_requerimentos(self, agora: datetime, itens: list[tuple[str, dict]]) -> int:
        """Cria a remessa e todos os requerimentos numa só transação (ou nada)."""
        with self._con:
            cur = self._con.execute("INSERT INTO remessa (criada_em) VALUES (?)", (agora.isoformat(),))
            remessa = cur.lastrowid
            self._con.executemany(
                "INSERT INTO requerimento (remessa, inscricao, dados) VALUES (?, ?, ?)",
                [(remessa, i, json.dumps(d, ensure_ascii=False)) for i, d in itens],
            )
            return remessa

    def remessa(self, remessa: int) -> RemessaRegistro | None:
        r = self._con.execute(
            "SELECT id, criada_em, entregue_em FROM remessa WHERE id = ?", (remessa,)
        ).fetchone()
        if r is None:
            return None
        return RemessaRegistro(r[0], datetime.fromisoformat(r[1]), date.fromisoformat(r[2]) if r[2] else None)

    def requerimentos_da_remessa(self, remessa: int) -> list[tuple[str, dict]]:
        linhas = self._con.execute(
            "SELECT inscricao, dados FROM requerimento WHERE remessa = ? ORDER BY id", (remessa,)
        )
        return [(i, json.loads(d)) for i, d in linhas]

    def itens_da_remessa(self, remessa: int) -> list[tuple[str, str]]:
        """(lote, estado) de cada requerimento: aguardando entrega, entregue ou fora da entrega."""
        linhas = self._con.execute(
            """SELECT l.lote, q.inscricao, q.enviado, r.entregue_em
               FROM requerimento q JOIN remessa r ON r.id = q.remessa
               LEFT JOIN lote l ON l.inscricao = q.inscricao
               WHERE q.remessa = ? ORDER BY q.id""",
            (remessa,),
        )
        itens = []
        for lote, inscricao, enviado, entregue_em in linhas:
            estado = "aguardando entrega" if not entregue_em else "entregue" if enviado else "fora da entrega"
            itens.append((lote or inscricao, estado))
        return itens

    def registrar_requerimento(self, remessa: int, inscricao: str, dados: dict):
        with self._con:
            self._con.execute(
                "INSERT INTO requerimento (remessa, inscricao, dados) VALUES (?, ?, ?)",
                (remessa, inscricao, json.dumps(dados, ensure_ascii=False)),
            )

    def registrar_entrega(self, remessa: int, data: date, exceto: list[str] = ()):
        r = self._con.execute("SELECT entregue_em FROM remessa WHERE id = ?", (remessa,)).fetchone()
        if r is None:
            raise ValueError(f"Remessa {remessa} não existe")
        if r[0]:
            raise ValueError(f"Remessa {remessa} já foi entregue em {r[0]}")
        with self._con:
            self._con.execute("UPDATE remessa SET entregue_em = ? WHERE id = ?", (data.isoformat(), remessa))
            self._con.executemany(
                "UPDATE requerimento SET enviado = 0 WHERE remessa = ? AND inscricao = ?",
                [(remessa, i) for i in exceto],
            )

    def envio_do_lote(self, inscricao: str) -> Envio | None:
        r = self._con.execute(
            """SELECT r.entregue_em, q.dados FROM requerimento q JOIN remessa r ON r.id = q.remessa
               WHERE q.inscricao = ? AND q.enviado = 1 AND r.entregue_em IS NOT NULL
               ORDER BY r.entregue_em DESC, q.id DESC LIMIT 1""",
            (inscricao,),
        ).fetchone()
        if r is None:
            return None
        dados = json.loads(r[1])
        cliente = dados.get("cliente")
        titular = Titular(cliente["nome"], cliente.get("doc", "")) if cliente else None
        return Envio(date.fromisoformat(r[0]), titular, dados.get("tipo", "troca"))
