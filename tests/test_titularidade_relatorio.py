from datetime import date, datetime

import openpyxl
import pytest

from pref_scraper.titularidade.base import Base, ContratoLinha, LoteCadastro, ParceiroLinha
from pref_scraper.titularidade.configuracao import Empresa
from pref_scraper.titularidade.regras import Titular
from pref_scraper.titularidade.relatorio import gravar_relatorio, montar_linhas
from pref_scraper.titularidade.servico import Servico

EMP = "Loteamento Teste"
EMPRESA = Empresa(
    "Empresa Exemplo Ltda", "Exemplo", "11.222.333/0001-81", "Rua Exemplo, 100", "Monte Sião", "Maria Exemplo"
)
HOJE = date(2026, 11, 4)
AGORA = datetime(2026, 11, 4, 10, 0)
INS = {c: f"000100000000{n:04d}" for n, c in enumerate(["A01", "A02", "A03", "A04", "A05"], 1)}


@pytest.fixture
def servico(tmp_path):
    base = Base.abrir(tmp_path / "t.db")
    base.salvar_lotes([LoteCadastro(INS[c], EMP, c) for c in INS])
    base.substituir_contratos(
        [
            ParceiroLinha("1", "Ana Souza", "111.444.777-35", "", "Rua Um, 10", "(35)99999-0000"),
            ParceiroLinha("2", "Bia Lima", "529.982.247-25", "", "Rua Dois, 5", "(  )"),
        ],
        [
            ContratoLinha("10", "Confirmado", "1", EMP, "x", ["A01", "A02"]),
            ContratoLinha("11", "Confirmado", "2", EMP, "x", ["A03"]),
        ],
        "a.xlsx",
        AGORA,
    )
    emp = EMPRESA.titular
    # A01 apto; A02 aguardando (enviado há 10 dias); A03 revisão (telefone vazio);
    # A04 disponível; A05 não verificado
    for c in ("A01", "A02", "A03", "A04"):
        base.registrar_consulta(INS[c], AGORA, emp, c == "A02")
    rem = base.criar_remessa(AGORA)
    base.registrar_requerimento(rem, INS["A02"], {})
    base.registrar_entrega(rem, date(2026, 10, 25))
    yield Servico(base, EMPRESA, lambda: AGORA)
    base.fechar()


def por_lote(linhas):
    return {x.lote: x for x in linhas}


def test_uma_linha_por_lote_com_a_situacao(servico):
    linhas = por_lote(montar_linhas(servico, HOJE))
    assert {k: v.situacao for k, v in linhas.items()} == {
        "A01": "apto",
        "A02": "aguardando",
        "A03": "revisão",
        "A04": "disponível",
        "A05": "não verificado",
    }


def test_linha_traz_cliente_dias_alerta_e_motivos(servico):
    linhas = por_lote(montar_linhas(servico, HOJE))
    assert linhas["A01"].cliente == "Ana Souza" and linhas["A01"].inscricao == INS["A01"]
    assert linhas["A02"].dias_desde_envio == 10 and linhas["A02"].enviado_em == date(2026, 10, 25)
    assert "dívida" in linhas["A02"].alerta.lower()
    assert "telefone" in linhas["A03"].motivos
    assert linhas["A04"].cliente == ""


def test_gravar_cria_resumo_e_uma_aba_por_situacao_presente(servico, tmp_path):
    destino = tmp_path / "sub" / "controle.xlsx"
    gravar_relatorio(montar_linhas(servico, HOJE), destino, HOJE)
    wb = openpyxl.load_workbook(destino)
    assert wb.sheetnames[0] == "Resumo"
    assert set(wb.sheetnames[1:]) == {"Apto", "Aguardando", "Revisão", "Disponível", "Não verificado"}


def test_resumo_conta_por_situacao(servico, tmp_path):
    destino = tmp_path / "c.xlsx"
    gravar_relatorio(montar_linhas(servico, HOJE), destino, HOJE)
    ws = openpyxl.load_workbook(destino)["Resumo"]
    contagens = {ws.cell(r, 1).value: ws.cell(r, 2).value for r in range(1, ws.max_row + 1)}
    assert contagens["apto"] == 1 and contagens["revisão"] == 1 and contagens["Total"] == 5


def test_inscricao_fica_como_texto_com_zeros(servico, tmp_path):
    destino = tmp_path / "c.xlsx"
    gravar_relatorio(montar_linhas(servico, HOJE), destino, HOJE)
    ws = openpyxl.load_workbook(destino)["Apto"]
    cabecalho = [c.value for c in ws[1]]
    assert ws.cell(2, cabecalho.index("Inscrição") + 1).value == INS["A01"]


def test_aba_so_existe_se_houver_lotes_na_situacao(servico, tmp_path):
    destino = tmp_path / "c.xlsx"
    linhas = [x for x in montar_linhas(servico, HOJE) if x.situacao == "apto"]
    gravar_relatorio(linhas, destino, HOJE)
    assert openpyxl.load_workbook(destino).sheetnames == ["Resumo", "Apto"]


def test_retorno_tem_linha_motivo_e_aba(servico, tmp_path):
    # A04 não tem contrato; o portal mostra um ex-comprador como dono do IPTU
    servico.base.registrar_consulta(INS["A04"], AGORA, Titular("Marcelo Exemplo", "222.555.888-96"), False)
    linhas = por_lote(montar_linhas(servico, HOJE))
    assert linhas["A04"].situacao == "retorno"
    assert "distrato" in linhas["A04"].motivos and "Marcelo Exemplo" in linhas["A04"].motivos
    destino = gravar_relatorio(list(linhas.values()), tmp_path / "c.xlsx", HOJE)
    wb = openpyxl.load_workbook(destino)
    assert "Retorno" in wb.sheetnames
    assert ["retorno", 1] in [list(r) for r in wb["Resumo"].iter_rows(values_only=True)]
