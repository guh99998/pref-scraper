from datetime import datetime

import pytest
from test_cli_titularidade import EMP, xlsx_cadastro, xlsx_controle

from pref_scraper.painel.uploads import Envios
from pref_scraper.planilha import PlanilhaError, ler_colunas, ler_inscricoes
from pref_scraper.titularidade.base import Base
from pref_scraper.titularidade.importacao import importar_contratos, ler_planilha
from pref_scraper.titularidade.migracao import migrar

AGORA = datetime(2026, 11, 4, 10, 0)

CONTRATOS = (
    "Nº contrato;Data Contrato;Situação;Parceiro/Resp. finan.;Nome/Razão parceiro;Empreendimento;"
    "Nome empreendimento;Unidades do Contrato;Cessão;\n"
    f"10;01/09/2026;Confirmado;1;Ana Souza;27;{EMP};QUADRA A LOTE 01;False;\n"
    f"11;01/09/2026;Confirmado;1;Ana Souza;31;Edifício Minas Gerais;SALÃO 3 RUA DO TANQUE;False;\n"
    f"12;01/09/2026;Distrato;1;Ana Souza;27;{EMP};QUADRA A LOTE 02;False;\n"
)
PARCEIROS = (
    "Código;Nome/Razão social do parceiro;CPF/CNPJ;RG;Cidade;UF;Telefone 1;CEP;Logradouro;Número;Bairro;"
    "Complemento\n"
    "1;Ana Souza;111.444.777-35;;Monte Sião;MG;(35)99999-0000;37580-000;Rua Um;10;Centro;\n"
)


def gravar(caminho, texto, codificacao="utf-8-sig"):
    caminho.write_bytes(texto.encode(codificacao))
    return caminho


@pytest.fixture
def base(tmp_path):
    cad, ctl = tmp_path / "cad.xlsx", tmp_path / "ctl.xlsx"
    xlsx_cadastro(cad)
    xlsx_controle(ctl)
    b = Base.abrir(tmp_path / "pasta" / "t.db")
    migrar(b, cad, ctl, EMP, AGORA)
    yield b
    b.fechar()


def test_le_contratos_e_parceiros_em_csv(tmp_path):
    contratos = gravar(tmp_path / "contratos.csv", CONTRATOS)
    parceiros = gravar(tmp_path / "parceiros.csv", PARCEIROS)
    p = ler_planilha(contratos, parceiros)
    assert [c.numero for c in p.contratos] == ["10", "11"]  # o distrato fica de fora
    assert p.ignorados == 1
    assert p.parceiros[0].nome == "Ana Souza" and p.parceiros[0].endereco.startswith("Rua Um")


def test_extensao_txt_tambem_vale_como_csv(tmp_path):
    contratos = gravar(tmp_path / "contratos-imob.txt", CONTRATOS)
    parceiros = gravar(tmp_path / "parceiros.txt", PARCEIROS)
    assert len(ler_planilha(contratos, parceiros).contratos) == 2


def test_csv_em_windows_1252_com_acentos(tmp_path):
    contratos = gravar(tmp_path / "c.csv", CONTRATOS, "cp1252")
    parceiros = gravar(tmp_path / "p.csv", PARCEIROS, "cp1252")
    p = ler_planilha(contratos, parceiros)
    assert p.contratos[0].unidades == "QUADRA A LOTE 01" and p.parceiros[0].nome == "Ana Souza"


def test_csv_de_contratos_sem_parceiros_pede_o_arquivo_de_parceiros(tmp_path):
    contratos = gravar(tmp_path / "contratos.csv", CONTRATOS)
    with pytest.raises(PlanilhaError, match="parceiros"):
        ler_planilha(contratos)


def test_formato_desconhecido_continua_recusado(tmp_path):
    f = tmp_path / "a.docx"
    f.write_text("x")
    with pytest.raises(PlanilhaError, match="xlsx"):
        ler_planilha(f)


def test_coluna_faltando_no_csv_diz_quais_existem(tmp_path):
    ruim = gravar(tmp_path / "c.csv", "Nº contrato;Situação\n1;Confirmado\n")
    parceiros = gravar(tmp_path / "p.csv", PARCEIROS)
    with pytest.raises(PlanilhaError, match="Disponíveis|disponíveis"):
        ler_planilha(ruim, parceiros)


def test_importar_ignora_contratos_de_outros_empreendimentos_e_conta(base, tmp_path):
    contratos = gravar(tmp_path / "contratos.csv", CONTRATOS)
    parceiros = gravar(tmp_path / "parceiros.csv", PARCEIROS)
    r = importar_contratos(base, contratos, parceiros, "contratos.csv", AGORA)
    assert r.contratos == 1 and r.outros_empreendimentos == 1
    assert base.contratos_do_lote(EMP, "A01")
    assert not any(d.tipo == "unidade ilegível" for d in r.divergencias)  # o salão não vira ruído


def test_importar_sem_nenhum_contrato_do_loteamento_explica(base, tmp_path):
    so_outro = CONTRATOS.replace(EMP, "Edifício Minas Gerais")
    contratos = gravar(tmp_path / "c.csv", so_outro)
    parceiros = gravar(tmp_path / "p.csv", PARCEIROS)
    with pytest.raises(PlanilhaError, match=EMP):
        importar_contratos(base, contratos, parceiros, "c.csv", AGORA)
    assert base.ultima_importacao() is None


def test_planilha_de_inscricoes_tambem_pode_ser_csv(tmp_path):
    f = gravar(tmp_path / "i.csv", "Inscrição;Dono\n0001;Ana\n0002;Beto\n")
    assert ler_colunas(f) == ["Inscrição", "Dono"]
    assert ler_inscricoes(f, "inscrição") == ["0001", "0002"]


def test_envios_aceita_csv_e_txt_alem_de_xlsx():
    e = Envios()
    try:
        for nome in ("a.csv", "b.TXT", "c.xlsx"):
            assert e.caminho(e.guardar(nome, b"x")).suffix == "." + nome.rsplit(".", 1)[1].lower()
        with pytest.raises(Exception, match="Excel|csv"):
            e.guardar("d.docx", b"x")
    finally:
        e.fechar()
