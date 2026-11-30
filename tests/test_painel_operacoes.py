from pathlib import Path

import pytest

from pref_scraper.documentos import selecionar
from pref_scraper.models import DadosImovel, InformacoesImovel
from pref_scraper.painel.operacoes import consultar_imovel, consultar_planilha, gerar_documentos
from pref_scraper.scraper_service import DocumentoIndisponivel

DADOS = DadosImovel("Centro", "3", "8", "Rua das Flores", "123", "Casa 2", "FULANO DE TAL", "111")


class PortalFalso:
    def __init__(self, pasta, falhas=(), indisponiveis=()):
        self.pasta = Path(pasta)
        self.falhas = set(falhas)
        self.indisponiveis = set(indisponiveis)
        self.dados = DADOS

    def obter_informacoes(self, inscricao):
        if inscricao in self.falhas:
            raise RuntimeError("portal fora do ar")
        return InformacoesImovel("3", "8", "FULANO DE TAL", inscricao.endswith("2"))

    def buscar_imovel(self, inscricao):
        if inscricao in self.falhas:
            raise RuntimeError("imóvel não localizado")
        return DADOS

    def gerar(self, documento):
        if documento.flag in self.indisponiveis:
            raise DocumentoIndisponivel("sem parcelas em aberto")
        if documento.flag == "extrato" and self.falhas == {"extrato"}:
            raise RuntimeError("tela inesperada")
        arquivo = self.pasta / f"Centro_3_8 - {documento.nome}.pdf"
        arquivo.write_bytes(b"%PDF-1.4")
        return arquivo


def test_consultar_imovel_devolve_dados_e_endereco(tmp_path):
    r = consultar_imovel(PortalFalso(tmp_path), "0001")
    assert r == {
        "inscricao": "0001",
        "proprietario": "FULANO DE TAL",
        "quadra": "3",
        "lote": "8",
        "endereco": "Rua das Flores, 123 - Casa 2 - Centro",
        "existe_debito": False,
    }


def test_consultar_imovel_com_debito(tmp_path):
    assert consultar_imovel(PortalFalso(tmp_path), "0002")["existe_debito"] is True


def test_documentos_geram_arquivos_e_informam_o_estado_de_cada_um(tmp_path):
    docs = selecionar(False, ["extrato", "carne-iptu"])
    avisos = []
    portal = PortalFalso(tmp_path, indisponiveis={"carne-iptu"})
    linhas = gerar_documentos(portal, "0001", docs, lambda *a: avisos.append(a))
    assert [(x["documento"], x["estado"]) for x in linhas] == [
        ("Extrato de Pagamentos", "ok"),
        ("Carnê do IPTU", "ignorado"),
    ]
    assert linhas[0]["arquivo"] == "Centro_3_8 - Extrato de Pagamentos.pdf"
    assert "sem parcelas" in linhas[1]["detalhe"] and linhas[1]["arquivo"] is None
    assert len(avisos) == 2


def test_falha_em_um_documento_nao_impede_os_outros(tmp_path):
    docs = selecionar(False, ["extrato", "valor-venal"])
    linhas = gerar_documentos(PortalFalso(tmp_path, falhas={"extrato"}), "0001", docs, lambda *a: None)
    assert [x["estado"] for x in linhas] == ["erro", "ok"]
    assert "tela inesperada" in linhas[0]["detalhe"]


def test_imovel_nao_encontrado_vira_uma_linha_de_erro(tmp_path):
    docs = selecionar(True, [])
    linhas = gerar_documentos(PortalFalso(tmp_path, falhas={"9"}), "9", docs, lambda *a: None)
    assert len(linhas) == 1 and linhas[0]["estado"] == "erro" and "não localizado" in linhas[0]["detalhe"]


def test_planilha_consulta_cada_inscricao_e_segue_apos_erro(tmp_path):
    vistos = []
    portal = PortalFalso(tmp_path, falhas={"0003"})
    linhas = consultar_planilha(portal, ["0001", "0003", "0002"], lambda *a: vistos.append(a))
    assert [x["inscricao"] for x in linhas] == ["0001", "0003", "0002"]
    assert [x["existe_debito"] for x in linhas] == ["não", "", "sim"]
    assert "portal fora do ar" in linhas[1]["erro"] and linhas[0]["erro"] == ""
    assert [v[1] for v in vistos] == [True, False, True]


def test_planilha_com_documentos_baixa_para_cada_inscricao(tmp_path):
    docs = selecionar(False, ["extrato"])
    linhas = gerar_documentos(PortalFalso(tmp_path), "0001", docs, lambda *a: None)
    outra = gerar_documentos(PortalFalso(tmp_path), "0002", docs, lambda *a: None)
    assert linhas[0]["inscricao"] == "0001" and outra[0]["inscricao"] == "0002"


@pytest.mark.parametrize("texto", ["", "  "])
def test_endereco_vazio_nao_quebra(texto):
    assert DadosImovel(texto, "1", "1", texto, texto, texto, "X", "").endereco_completo == ""
