"""PDF da remessa: um requerimento por lote (uma página cada), no texto e layout da aba Declaração."""

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from pref_scraper.titularidade.base import LoteCadastro
from pref_scraper.titularidade.configuracao import Empresa
from pref_scraper.titularidade.regras import Contrato, Titular, _digitos

MESES = [
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
]  # fmt: skip


@dataclass(frozen=True)
class DadosRequerimento:
    """Tudo que vai no documento. É gravado na base: o histórico mostra o que foi realmente enviado."""

    lote: str
    inscricao: str
    matricula: str
    nome: str
    doc: str
    rg: str
    endereco: str
    telefone: str
    data: date
    tipo: str = "troca"  # "troca" (para o cliente) ou "retorno" (remove o titular e volta para a empresa)
    remover_nome: str = ""  # retorno: titular que sai (nome e documento como estão no portal)
    remover_doc: str = ""

    def como_dict(self) -> dict:
        base = {
            "lote": self.lote,
            "inscricao": self.inscricao,
            "matricula": self.matricula,
            "data": self.data.isoformat(),
        }
        if self.tipo == "retorno":
            return {
                **base,
                "tipo": "retorno",
                "removido": {"nome": self.remover_nome, "doc": self.remover_doc},
            }
        return {
            **base,
            "cliente": {
                "nome": self.nome,
                "doc": self.doc,
                "rg": self.rg,
                "endereco": self.endereco,
                "telefone": self.telefone,
            },
        }

    @classmethod
    def de_dict(cls, d: dict) -> "DadosRequerimento":
        if d.get("tipo") == "retorno":
            r = d["removido"]
            return cls(
                d["lote"], d["inscricao"], d["matricula"], "", "", "", "", "", date.fromisoformat(d["data"]),
                tipo="retorno", remover_nome=r["nome"], remover_doc=r["doc"],
            )  # fmt: skip
        c = d["cliente"]
        return cls(
            d["lote"], d["inscricao"], d["matricula"], c["nome"], c["doc"], c["rg"], c["endereco"],
            c["telefone"], date.fromisoformat(d["data"]),
        )  # fmt: skip


def montar_dados(lote: LoteCadastro, contrato: Contrato, hoje: date) -> DadosRequerimento:
    c = contrato.cliente
    return DadosRequerimento(
        lote=lote.lote,
        inscricao=lote.inscricao,
        matricula=lote.matricula,
        nome=c.nome,
        doc=c.doc,
        rg=c.rg,
        endereco=c.endereco,
        telefone=c.telefone if _digitos(c.telefone) else "",  # só a máscara "( )" = sem telefone
        data=hoje,
    )


def montar_dados_retorno(lote: LoteCadastro, removido: Titular, hoje: date) -> DadosRequerimento:
    """Distrato: pede à prefeitura que tire o titular atual e devolva o IPTU à empresa."""
    return DadosRequerimento(
        lote.lote, lote.inscricao, lote.matricula, "", "", "", "", "", hoje,
        tipo="retorno", remover_nome=removido.nome, remover_doc=removido.doc,
    )  # fmt: skip


def data_por_extenso(dia: date, cidade: str) -> str:
    return f"{cidade}, {dia.day} de {MESES[dia.month - 1]} de {dia.year}"


# --- fontes ----------------------------------------------------------------------------------------


def _registrar_fontes() -> tuple[str, str]:
    """Trebuchet MS (a do modelo) quando instalada; senão Helvetica."""
    pasta = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    normal, negrito = pasta / "trebuc.ttf", pasta / "trebucbd.ttf"
    if normal.exists() and negrito.exists():
        if "TrebuchetMS" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("TrebuchetMS", str(normal)))
            pdfmetrics.registerFont(TTFont("TrebuchetMS-Bold", str(negrito)))
        return "TrebuchetMS", "TrebuchetMS-Bold"
    return "Helvetica", "Helvetica-Bold"


# --- documento -------------------------------------------------------------------------------------


def _estilos(normal: str, negrito: str) -> dict[str, ParagraphStyle]:
    base = dict(fontName=negrito, fontSize=10, leading=13)
    return {
        "titulo": ParagraphStyle("titulo", fontName=negrito, fontSize=19, leading=24, alignment=TA_CENTER),
        "texto": ParagraphStyle("texto", alignment=TA_JUSTIFY, **base),
        "centro": ParagraphStyle("centro", alignment=TA_CENTER, **base),
        "rotulo": ParagraphStyle("rotulo", alignment=TA_LEFT, **base),
        "valor": ParagraphStyle("valor", alignment=TA_LEFT, fontName=normal, fontSize=10, leading=13),
    }


def _p(texto: str, estilo: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(texto).replace("\n", "<br/>"), estilo)


def _grade(dados: list[list], larguras: list[float]) -> Table:
    tabela = Table(dados, colWidths=larguras)
    tabela.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return tabela


def _bloco_imovel(d: DadosRequerimento, e: dict[str, ParagraphStyle], largura: float) -> Table:
    quadra, numero = d.lote[0], d.lote[1:]
    meia = largura / 2
    return _grade(
        [
            [_p("QUADRA", e["centro"]), _p("LOTE", e["centro"])],
            [_p(quadra, e["centro"]), _p(numero, e["centro"])],
            [_p("MATRÍCULA", e["centro"]), _p("MUNICIPALIDADE", e["centro"])],
            [_p(d.matricula, e["centro"]), _p(d.inscricao, e["centro"])],
        ],
        [meia, meia],
    )


def _bloco_pessoa(campos: list[tuple[str, str]], e: dict[str, ParagraphStyle], largura: float) -> Table:
    return _grade(
        [[_p(r, e["rotulo"]), _p(v, e["valor"])] for r, v in campos], [0.2 * largura, 0.8 * largura]
    )


def _requerimento(
    d: DadosRequerimento, empresa: Empresa, e: dict[str, ParagraphStyle], largura: float
) -> list:
    qualificacao = (
        f"Eu {empresa.razao_social}, inscrita no Cadastro Nacional de Pessoa Jurídica sob o nº {empresa.cnpj}, "
        f"com endereço localizado à {empresa.endereco}, no município de {empresa.cidade}, estado de Minas "
        "Gerais, venho por meio do presente requerer que seja "
    )
    assinatura = [
        Spacer(1, 10),
        _p(data_por_extenso(d.data, empresa.cidade), e["centro"]),
        Spacer(1, 48),
        _p("_" * 48, e["centro"]),
        _p(empresa.razao_social, e["centro"]),
        _p(f"Sócia: {empresa.representante}", e["centro"]),
    ]
    if d.tipo == "retorno":
        cabecalho = (
            qualificacao
            + "removido o titular atual do imóvel descrito abaixo, retornando a titularidade para "
            "fins de IPTU ao nome da requerente:"
        )
        rotulo = "Titular a ser removido:"
        pessoa = _bloco_pessoa([("NOME", d.remover_nome), ("CPF/CNPJ", d.remover_doc)], e, largura)
        declaracao = [
            "Declaro que o contrato de compra e venda que originou a titularidade acima foi rescindido e que o "
            f"imóvel retornou à posse e à propriedade da {empresa.nome_curto}.",
            "Declaro, outrossim, que este imóvel se encontra sem dívidas de IPTU até a presente data e que, a "
            f"partir da presente data, o IPTU é de integral responsabilidade da {empresa.nome_curto}.",
        ]
    else:
        cabecalho = qualificacao + "alterada a titularidade do imóvel descrito abaixo:"
        rotulo = "e que o IPTU seja enviado para o endereço indicado e para a responsabilidade de:"
        campos = [
            ("NOME", d.nome), ("CPF/CNPJ", d.doc), ("RG", d.rg), ("ENDEREÇO", d.endereco), ("TELEFONE", d.telefone),
        ]  # fmt: skip
        pessoa = _bloco_pessoa(campos, e, largura)
        declaracao = [
            "Estando ciente de que a propriedade efetiva do imóvel está em meu nome, sendo transferida a "
            "responsabilidade para o Compromissário Comprador apenas após o recolhimento do ITBI e posterior "
            "escritura.",
            "Declaro, outrossim, que este imóvel se encontra sem dívidas de IPTU até a presente data e que a "
            "partir da presente data, o IPTU será de integral responsabilidade do Compromissário Comprador.",
            f"A {empresa.nome_curto}, na qualidade de Vendedora autoriza a troca de titularidade, conforme "
            "contrato de compra e venda celebrado entre as partes, que está arquivado em nossa sede e poderá ser "
            "requerido em época oportuna caso seja necessário.",
        ]
    return [
        _p("REQUERIMENTO PARA ALTERAÇÃO DE TITULARIDADE DO IMÓVEL PARA FINS DE IPTU", e["titulo"]),
        Spacer(1, 14),
        _p(cabecalho, e["texto"]),
        Spacer(1, 10),
        _bloco_imovel(d, e, largura),
        Spacer(1, 12),
        _p(rotulo, e["rotulo"]),
        Spacer(1, 8),
        pessoa,
        Spacer(1, 16),
        *[item for texto in declaracao for item in (_p(texto, e["texto"]), Spacer(1, 10))],
        *assinatura,
    ]


def gerar_pdf(requerimentos: list[DadosRequerimento], empresa: Empresa, destino) -> Path:
    """Um PDF A4 com uma página por requerimento."""
    if not requerimentos:
        raise ValueError("Não há nenhum requerimento para gerar")
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    normal, negrito = _registrar_fontes()
    estilos = _estilos(normal, negrito)
    margem_lateral, margem_vertical = 0.51 * inch, 0.79 * inch
    doc = SimpleDocTemplate(
        str(destino),
        pagesize=A4,
        leftMargin=margem_lateral,
        rightMargin=margem_lateral,
        topMargin=margem_vertical,
        bottomMargin=margem_vertical,
        title="Requerimento de alteração de titularidade para fins de IPTU",
    )
    largura = A4[0] - 2 * margem_lateral
    historia: list = []
    for i, d in enumerate(requerimentos):
        if i:
            historia.append(PageBreak())
        historia.extend(_requerimento(d, empresa, estilos, largura))
    doc.build(historia)
    return destino


__all__ = ["DadosRequerimento", "data_por_extenso", "gerar_pdf", "montar_dados", "montar_dados_retorno"]


EMPRESA_EXEMPLO = Empresa(
    "Empresa Exemplo Ltda",
    "Exemplo",
    "11.222.333/0001-81",
    "Rua Exemplo, 100, Centro",
    "Monte Sião",
    "Maria Exemplo",
)


def gerar_modelo(empresa: Empresa | None, destino, hoje: date) -> Path:
    """Uma página com cliente e lote fictícios, só para ver o texto e o layout. Sem os dados da empresa,
    usa uma empresa de exemplo."""
    exemplo = DadosRequerimento(
        lote="A01",
        inscricao="0001000000000011",
        matricula="12345",
        nome="Cliente Exemplo da Silva",
        doc="111.444.777-35",
        rg="MG-00.000.000",
        endereco="Rua das Flores, nº 100, Centro | CEP:37580-000 Cidade: Monte Sião/MG",
        telefone="(35) 99999-0000",
        data=hoje,
    )
    return gerar_pdf([exemplo], empresa or EMPRESA_EXEMPLO, destino)
