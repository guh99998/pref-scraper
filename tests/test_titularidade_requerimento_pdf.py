from datetime import date
from pathlib import Path

import pytest
from pypdf import PdfReader

from pref_scraper.titularidade.base import LoteCadastro
from pref_scraper.titularidade.configuracao import Empresa
from pref_scraper.titularidade.regras import Cliente, Contrato, Titular
from pref_scraper.titularidade.requerimento_pdf import (
    DadosRequerimento,
    data_por_extenso,
    gerar_pdf,
    montar_dados,
    montar_dados_retorno,
)

EMPRESA = Empresa(
    razao_social="Empresa Exemplo Ltda",
    nome_curto="Exemplo",
    cnpj="11.222.333/0001-81",
    endereco="Rua Exemplo, 100, Centro",
    cidade="Monte Sião",
    representante="Maria Exemplo",
)
HOJE = date(2026, 11, 4)


def dados(
    lote="A01", nome="Ana Souza", endereco="Rua Um, nº 10 - Centro | CEP:37580-000 Cidade: Monte Sião/MG"
):
    return DadosRequerimento(
        lote=lote,
        inscricao="0001000000000011",
        matricula="14073",
        nome=nome,
        doc="111.444.777-35",
        rg="MG-12.345.678",
        endereco=endereco,
        telefone="(35)99999-0000",
        data=HOJE,
    )


def texto(caminho, pagina=0):
    return " ".join(PdfReader(caminho).pages[pagina].extract_text().split())


def test_uma_pagina_por_lote(tmp_path):
    destino = gerar_pdf([dados("A01"), dados("A02"), dados("B03")], EMPRESA, tmp_path / "r.pdf")
    assert len(PdfReader(destino).pages) == 3


def test_pagina_e_a4(tmp_path):
    destino = gerar_pdf([dados()], EMPRESA, tmp_path / "r.pdf")
    caixa = PdfReader(destino).pages[0].mediabox
    assert round(float(caixa.width)) == 595 and round(float(caixa.height)) == 842


def test_texto_do_requerimento(tmp_path):
    destino = gerar_pdf([dados("K40")], EMPRESA, tmp_path / "r.pdf")
    t = texto(destino)
    assert "REQUERIMENTO PARA ALTERAÇÃO DE TITULARIDADE DO IMÓVEL PARA FINS DE IPTU" in t
    assert (
        "Eu Empresa Exemplo Ltda, inscrita no Cadastro Nacional de Pessoa Jurídica sob o nº 11.222.333/0001-81"
        in t
    )
    assert "Rua Exemplo, 100, Centro, no município de Monte Sião, estado de Minas Gerais" in t
    assert "QUADRA LOTE" in t and "K 40" in t
    assert "MATRÍCULA MUNICIPALIDADE" in t and "14073 0001000000000011" in t
    assert "e que o IPTU seja enviado para o endereço indicado e para a responsabilidade de:" in t
    assert "sem dívidas de IPTU até a presente data" in t
    assert "A Exemplo, na qualidade de Vendedora autoriza a troca de titularidade" in t
    assert "Monte Sião, 4 de Novembro de 2026" in t
    assert "Empresa Exemplo Ltda" in t and "Sócia: Maria Exemplo" in t


def test_dados_do_cliente_no_documento(tmp_path):
    t = texto(gerar_pdf([dados()], EMPRESA, tmp_path / "r.pdf"))
    for esperado in (
        "NOME Ana Souza",
        "CPF/CNPJ 111.444.777-35",
        "RG MG-12.345.678",
        "TELEFONE (35)99999-0000",
    ):
        assert esperado in t
    assert "ENDEREÇO Rua Um, nº 10 - Centro | CEP:37580-000 Cidade: Monte Sião/MG" in t


def test_cada_pagina_tem_os_dados_do_seu_lote(tmp_path):
    destino = gerar_pdf([dados("A01", "Ana Souza"), dados("A02", "Bia Lima")], EMPRESA, tmp_path / "r.pdf")
    assert "Ana Souza" in texto(destino, 0) and "Bia Lima" not in texto(destino, 0)
    assert "Bia Lima" in texto(destino, 1)


def test_endereco_muito_longo_continua_numa_pagina(tmp_path):
    longo = "Rua Muito Comprida " * 25
    destino = gerar_pdf([dados(endereco=longo), dados("A02")], EMPRESA, tmp_path / "r.pdf")
    assert len(PdfReader(destino).pages) == 2


def test_caracteres_especiais_no_nome_nao_quebram_o_pdf(tmp_path):
    destino = gerar_pdf([dados(nome="José <Silva> & Filhos Ltda")], EMPRESA, tmp_path / "r.pdf")
    assert "José <Silva> & Filhos Ltda" in texto(destino)


@pytest.mark.skipif(not Path(r"C:\Windows\Fonts\trebuc.ttf").exists(), reason="Trebuchet MS só no Windows")
def test_usa_trebuchet_ms_quando_instalada(tmp_path):
    destino = gerar_pdf([dados()], EMPRESA, tmp_path / "r.pdf")
    fontes = {str(f.get("/BaseFont", "")) for f in _fontes(PdfReader(destino).pages[0])}
    assert any("Trebuchet" in f for f in fontes)


def test_sem_requerimentos_e_erro(tmp_path):
    with pytest.raises(ValueError, match="nenhum"):
        gerar_pdf([], EMPRESA, tmp_path / "r.pdf")


def test_cria_a_pasta_de_destino(tmp_path):
    destino = gerar_pdf([dados()], EMPRESA, tmp_path / "a" / "b" / "r.pdf")
    assert destino.exists()


def test_data_por_extenso():
    assert data_por_extenso(date(2026, 3, 1), "Monte Sião") == "Monte Sião, 1 de Março de 2026"
    assert data_por_extenso(date(2026, 12, 25), "Monte Sião") == "Monte Sião, 25 de Dezembro de 2026"


def test_montar_dados_a_partir_do_lote_e_do_contrato():
    lote = LoteCadastro("0001000000000011", "Emp", "K40", "14073")
    contrato = Contrato("10", "Confirmado", Cliente("Ana", "111", "RG1", "Rua Um", "(35)9"))
    d = montar_dados(lote, contrato, HOJE)
    assert (d.lote, d.inscricao, d.matricula, d.nome, d.doc, d.rg, d.endereco, d.telefone, d.data) == (
        "K40",
        "0001000000000011",
        "14073",
        "Ana",
        "111",
        "RG1",
        "Rua Um",
        "(35)9",
        HOJE,
    )


def test_dicionario_guarda_o_cliente_e_volta_igual():
    d = dados()
    j = d.como_dict()
    assert j["cliente"]["nome"] == "Ana Souza" and j["cliente"]["doc"] == "111.444.777-35"
    assert DadosRequerimento.de_dict(j) == d


def _fontes(pagina):
    recursos = pagina["/Resources"]["/Font"]
    return [recursos[k].get_object() for k in recursos]


# --- retorno à empresa (distrato) ------------------------------------------------------------------


def retorno(lote="D41"):
    return montar_dados_retorno(
        LoteCadastro("0001000000000022", "Emp", lote, "20001"),
        Titular("Marcelo Exemplo", "222.555.888-96"),
        HOJE,
    )


def test_montar_dados_retorno_guarda_quem_sai_e_nao_tem_cliente():
    d = retorno()
    assert (d.tipo, d.lote, d.inscricao, d.matricula, d.data) == (
        "retorno",
        "D41",
        "0001000000000022",
        "20001",
        HOJE,
    )
    assert (d.remover_nome, d.remover_doc) == ("Marcelo Exemplo", "222.555.888-96")
    assert (d.nome, d.doc, d.rg, d.endereco, d.telefone) == ("", "", "", "", "")


def test_dicionario_do_retorno_volta_igual_e_marca_o_tipo():
    d = retorno()
    j = d.como_dict()
    assert j["tipo"] == "retorno" and "cliente" not in j
    assert j["removido"] == {"nome": "Marcelo Exemplo", "doc": "222.555.888-96"}
    assert DadosRequerimento.de_dict(j) == d


def test_dicionario_antigo_sem_tipo_e_troca():
    j = dados().como_dict()
    j.pop("tipo", None)
    assert DadosRequerimento.de_dict(j).tipo == "troca"


def test_pdf_do_retorno_pede_remocao_do_titular(tmp_path):
    t = texto(gerar_pdf([retorno()], EMPRESA, tmp_path / "r.pdf"))
    assert "REQUERIMENTO PARA ALTERAÇÃO DE TITULARIDADE DO IMÓVEL PARA FINS DE IPTU" in t
    assert (
        "Eu Empresa Exemplo Ltda, inscrita no Cadastro Nacional de Pessoa Jurídica sob o nº 11.222.333/0001-81"
        in t
    )
    assert (
        "removido o titular atual" in t
        and "retornando a titularidade para fins de IPTU ao nome da requerente" in t
    )
    assert "QUADRA LOTE" in t and "D 41" in t and "20001 0001000000000022" in t
    assert "Titular a ser removido:" in t
    assert "NOME Marcelo Exemplo" in t and "CPF/CNPJ 222.555.888-96" in t
    assert "foi rescindido" in t and "sem dívidas de IPTU até a presente data" in t
    assert "Monte Sião, 4 de Novembro de 2026" in t and "Sócia: Maria Exemplo" in t


def test_pdf_do_retorno_nao_tem_rg_endereco_nem_telefone(tmp_path):
    t = texto(gerar_pdf([retorno()], EMPRESA, tmp_path / "r.pdf"))
    for rotulo in ("RG ", "ENDEREÇO ", "TELEFONE ", "Compromissário Comprador", "Vendedora"):
        assert rotulo not in t


def test_pdf_mistura_troca_e_retorno_pagina_a_pagina(tmp_path):
    destino = gerar_pdf([dados("A01"), retorno()], EMPRESA, tmp_path / "r.pdf")
    assert "responsabilidade de:" in texto(destino, 0) and "removido" not in texto(destino, 0)
    assert "removido" in texto(destino, 1) and "responsabilidade de:" not in texto(destino, 1)
