from datetime import datetime

import openpyxl
import pytest

from pref_scraper.planilha import PlanilhaError
from pref_scraper.titularidade.base import Base, ContratoLinha, LoteCadastro, ParceiroLinha
from pref_scraper.titularidade.importacao import comparar, ler_planilha, montar_endereco

EMP = "Loteamento Teste"
CAB_CONTRATOS = [
    "Nº contrato", "Situação", "Parceiro/Resp. finan.", "Nome empreendimento", "Unidades do Contrato",
]
CAB_PARCEIROS = [
    "Código", "Nome/Razão social do parceiro", "CPF/CNPJ", "RG", "Cidade", "UF", "Telefone 1", "CEP",
    "Logradouro", "Número", "Bairro", "Complemento",
]


def planilha(
    tmp_path, contratos, parceiros, cab_contratos=None, cab_parceiros=None, abas=("Sheet1", "Parceiros")
):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet(abas[0])
    ws.append(cab_contratos or CAB_CONTRATOS)
    for linha in contratos:
        ws.append(linha)
    wp = wb.create_sheet(abas[1])
    wp.append(cab_parceiros or CAB_PARCEIROS)
    for linha in parceiros:
        wp.append(linha)
    caminho = tmp_path / "dados.xlsx"
    wb.save(caminho)
    return caminho


PARCEIRO = ["1", "Ana Souza", "111.444.777-35", "MG123", "Monte Sião", "MG", "(35)99999-0000",
            "37580-000", "Rua Um", "10", "Centro", ""]


def contrato(numero="10", situacao="Confirmado", parceiro="1", unidades="QUADRA A LOTE 01"):
    return [numero, situacao, parceiro, EMP, unidades]


def test_le_parceiros_e_contratos_pelos_nomes_das_colunas(tmp_path):
    p = ler_planilha(planilha(tmp_path, [contrato()], [PARCEIRO]))
    (par,) = p.parceiros
    assert (par.codigo, par.nome, par.doc, par.rg, par.telefone) == (
        "1", "Ana Souza", "111.444.777-35", "MG123", "(35)99999-0000",
    )
    assert par.endereco == "Rua Um, nº 10 - Centro | CEP:37580-000 Cidade: Monte Sião/MG"
    (c,) = p.contratos
    assert (c.numero, c.situacao, c.parceiro, c.empreendimento, c.lotes) == (
        "10", "Confirmado", "1", EMP, ["A01"],
    )


def test_ordem_das_colunas_nao_importa(tmp_path):
    cab = list(reversed(CAB_CONTRATOS))
    linha = list(reversed(contrato()))
    p = ler_planilha(planilha(tmp_path, [linha], [PARCEIRO], cab_contratos=cab))
    assert p.contratos[0].lotes == ["A01"]


def test_codigos_numericos_viram_texto_sem_ponto_zero(tmp_path):
    linhas = [[10, "Confirmado", 1, EMP, "QUADRA A LOTE 01"]]
    p = ler_planilha(planilha(tmp_path, linhas, [[1, *PARCEIRO[1:]]]))
    assert p.contratos[0].numero == "10" and p.contratos[0].parceiro == "1"
    assert p.parceiros[0].codigo == "1"


def test_distrato_e_cancelado_ficam_de_fora_e_sao_contados(tmp_path):
    p = ler_planilha(
        planilha(tmp_path, [contrato("1"), contrato("2", "Distrato"), contrato("3", "Cancelado")], [PARCEIRO])
    )
    assert [c.numero for c in p.contratos] == ["1"]
    assert p.ignorados == 2


@pytest.mark.parametrize("situacao", ["Confirmado", "Quitado", "Escriturado"])
def test_situacoes_ativas_sao_mantidas(tmp_path, situacao):
    p = ler_planilha(planilha(tmp_path, [contrato(situacao=situacao)], [PARCEIRO]))
    assert len(p.contratos) == 1


def test_contrato_com_varios_lotes(tmp_path):
    linhas = [contrato(unidades="QUADRA A LOTE 01 / QUADRA B LOTE 2")]
    p = ler_planilha(planilha(tmp_path, linhas, [PARCEIRO]))
    assert p.contratos[0].lotes == ["A01", "B02"] and p.contratos[0].legivel


def test_unidade_totalmente_ilegivel_marca_contrato(tmp_path):
    p = ler_planilha(planilha(tmp_path, [contrato(unidades="Teste")], [PARCEIRO]))
    assert p.contratos[0].lotes == [] and not p.contratos[0].legivel


def test_trecho_ilegivel_junto_de_trecho_legivel_marca_contrato(tmp_path):
    p = ler_planilha(planilha(tmp_path, [contrato(unidades="QUADRA A LOTE 01 / LOTE 02")], [PARCEIRO]))
    assert p.contratos[0].lotes == ["A01"] and not p.contratos[0].legivel


def test_arquivo_inexistente(tmp_path):
    with pytest.raises(PlanilhaError, match="não encontrado"):
        ler_planilha(tmp_path / "nao.xlsx")


def test_formato_nao_suportado(tmp_path):
    f = tmp_path / "a.docx"
    f.write_text("x")
    with pytest.raises(PlanilhaError, match="xlsx"):
        ler_planilha(f)


def test_aba_faltando(tmp_path):
    with pytest.raises(PlanilhaError, match="Parceiros"):
        ler_planilha(planilha(tmp_path, [contrato()], [PARCEIRO], abas=("Sheet1", "Outra")))


def test_coluna_faltando_diz_qual_e_quais_existem(tmp_path):
    cab = [c for c in CAB_CONTRATOS if c != "Situação"]
    linha = [contrato()[i] for i in (0, 2, 3, 4)]
    with pytest.raises(PlanilhaError, match="Situação"):
        ler_planilha(planilha(tmp_path, [linha], [PARCEIRO], cab_contratos=cab))


def test_planilha_sem_contratos(tmp_path):
    with pytest.raises(PlanilhaError, match="Nenhum contrato"):
        ler_planilha(planilha(tmp_path, [], [PARCEIRO]))


def test_endereco_com_complemento_e_campos_vazios():
    assert montar_endereco("Rua Um", "10", "Centro", "37580-000", "Monte Sião", "MG", "Casa 2") == (
        "Rua Um, nº 10, Casa 2 - Centro | CEP:37580-000 Cidade: Monte Sião/MG"
    )
    assert montar_endereco("", "", "", "", "", "", "") == ""


# --- divergências em relação à base ---------------------------------------------------------------


@pytest.fixture
def base(tmp_path):
    b = Base.abrir(tmp_path / "t.db")
    b.salvar_lotes([
        LoteCadastro("0001000000000001", EMP, "A01"),
        LoteCadastro("0001000000000002", EMP, "A02"),
    ])
    yield b
    b.fechar()


def importar(tmp_path, linhas, parceiros=(PARCEIRO,)):
    return ler_planilha(planilha(tmp_path, linhas, list(parceiros)))


def tipos(divergencias):
    return {(d.tipo, d.lote) for d in divergencias}


def test_sem_divergencias_quando_tudo_casa(tmp_path, base):
    p = importar(tmp_path, [contrato(unidades="QUADRA A LOTE 01 / QUADRA A LOTE 02")])
    assert comparar(base, p) == []


def test_lote_que_nunca_teve_contrato_e_so_um_lote_disponivel(tmp_path, base):
    p = importar(tmp_path, [contrato(unidades="QUADRA A LOTE 01")])
    assert not any(lote == "A02" for _, lote in tipos(comparar(base, p)))


def test_lote_que_tinha_contrato_e_perdeu_avisa_que_voltou_a_ficar_disponivel(tmp_path, base):
    primeira = importar(tmp_path, [contrato(unidades="QUADRA A LOTE 01 / QUADRA A LOTE 02")])
    base.substituir_contratos(primeira.parceiros, primeira.contratos, "x.xlsx", datetime(2026, 11, 1))
    segunda = importar(tmp_path, [contrato(unidades="QUADRA A LOTE 01")])
    assert ("voltou a ficar disponível", "A02") in tipos(comparar(base, segunda))


def test_lote_do_contrato_fora_do_cadastro(tmp_path, base):
    p = importar(tmp_path, [contrato(unidades="QUADRA A LOTE 01 / QUADRA Z LOTE 99")])
    assert ("lote fora do cadastro", "Z99") in tipos(comparar(base, p))


def test_dois_contratos_ativos_no_mesmo_lote(tmp_path, base):
    p = importar(tmp_path, [contrato("10"), contrato("11"), contrato("12", unidades="QUADRA A LOTE 02")])
    assert ("mais de um contrato", "A01") in tipos(comparar(base, p))


def test_unidade_ilegivel_e_listada(tmp_path, base):
    p = importar(tmp_path, [contrato(unidades="QUADRA A LOTE 01"), contrato("11", unidades="Teste")])
    assert ("unidade ilegível", "") in tipos(comparar(base, p))


def test_cliente_diferente_da_importacao_anterior(tmp_path, base):
    base.substituir_contratos(
        [ParceiroLinha("1", "Ana Souza", "111", "", "", "")],
        [ContratoLinha("10", "Confirmado", "1", EMP, "QUADRA A LOTE 01", ["A01"])],
        "antes.xlsx",
        datetime(2026, 10, 1),
    )
    novo = ["2", "Bia Lima", "529.982.247-25", "", "Monte Sião", "MG", "", "", "Rua", "1", "Centro", ""]
    p = importar(tmp_path, [contrato(parceiro="2", unidades="QUADRA A LOTE 01 / QUADRA A LOTE 02")], [novo])
    d = [x for x in comparar(base, p) if x.tipo == "cliente mudou"]
    assert [x.lote for x in d] == ["A01"]
    assert "Ana Souza" in d[0].detalhe and "Bia Lima" in d[0].detalhe


def test_primeira_importacao_nao_acusa_cliente_mudou(tmp_path, base):
    p = importar(tmp_path, [contrato()])
    assert not [x for x in comparar(base, p) if x.tipo == "cliente mudou"]


def test_comparar_nao_altera_a_base(tmp_path, base):
    p = importar(tmp_path, [contrato()])
    comparar(base, p)
    assert base.ultima_importacao() is None


def test_parceiro_ausente_em_parceiros_indica_aba_desatualizada(tmp_path, base):
    p = importar(tmp_path, [contrato(parceiro="999", unidades="QUADRA A LOTE 01 / QUADRA A LOTE 02")])
    d = [x for x in comparar(base, p) if x.tipo == "parceiro ausente"]
    assert {x.lote for x in d} == {"A01", "A02"}
    assert "Parceiros" in d[0].detalhe and "999" in d[0].detalhe


def test_parceiros_de_outro_arquivo_com_rg_ie_e_aba_unica(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    cab = [c if c != "RG" else "RG/IE" for c in CAB_PARCEIROS] + ["Status"]
    ws.append(cab)
    ws.append([*PARCEIRO[:3], "MG999", *PARCEIRO[4:], "Ativo"])
    novo = tmp_path / "parceiros novos.xlsx"
    wb.save(novo)
    principal = planilha(tmp_path, [contrato()], [])  # aba Parceiros vazia: só vale o arquivo novo
    p = ler_planilha(principal, parceiros=novo)
    assert [x.nome for x in p.parceiros] == ["Ana Souza"] and p.parceiros[0].rg == "MG999"


def test_parceiros_arquivo_inexistente(tmp_path):
    principal = planilha(tmp_path, [contrato()], [PARCEIRO])
    with pytest.raises(PlanilhaError, match="não encontrado"):
        ler_planilha(principal, parceiros=tmp_path / "nao.xlsx")


def test_numero_de_contrato_repetido_e_erro_claro(tmp_path):
    linhas = [contrato("10"), contrato("10", unidades="QUADRA A LOTE 02")]
    with pytest.raises(PlanilhaError, match="contrato 10"):
        ler_planilha(planilha(tmp_path, linhas, [PARCEIRO]))


def test_codigo_de_parceiro_repetido_e_erro_claro(tmp_path):
    with pytest.raises(PlanilhaError, match="parceiro 1"):
        ler_planilha(planilha(tmp_path, [contrato()], [PARCEIRO, PARCEIRO]))
