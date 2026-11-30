from datetime import datetime

import pytest
from test_cli_titularidade import base_arg, rodar  # noqa: F401  (fixture base_arg)

from pref_scraper.titularidade.base import Base, ContratoLinha, LoteCadastro, ParceiroLinha
from pref_scraper.titularidade.importacao import importar_contratos
from pref_scraper.titularidade.lotes import normalizar_codigo_lote

EMP = "Jardim dos Lagos"
AGORA = datetime(2026, 11, 4, 10, 0)
CAB = (
    "Nº contrato;Situação;Parceiro/Resp. finan.;Nome empreendimento;Unidades do Contrato\n"
)
PARCEIROS = (
    "Código;Nome/Razão social do parceiro;CPF/CNPJ;RG;Cidade;UF;Telefone 1;CEP;Logradouro;Número;Bairro;"
    "Complemento\n1;Ana Souza;111.444.777-35;;Monte Sião;MG;;;Rua Um;10;Centro;\n"
)


@pytest.fixture
def base(tmp_path):
    b = Base.abrir(tmp_path / "t.db")
    b.salvar_lotes(
        [LoteCadastro("0001000000000026", EMP, "J26", ""), LoteCadastro("0001000000000016", EMP, "J16", "")]
    )
    yield b
    b.fechar()


def csvs(tmp_path, linhas):
    contratos = tmp_path / "c.csv"
    contratos.write_text(CAB + "".join(f"{x}\n" for x in linhas), encoding="utf-8-sig")
    parceiros = tmp_path / "p.csv"
    parceiros.write_text(PARCEIROS, encoding="utf-8-sig")
    return contratos, parceiros


DOIS_J26 = [
    f"10260;Escriturado;1;{EMP};QUADRA J LOTE 26",
    f"11016;Confirmado;1;{EMP};QUADRA J LOTE 26 NOV",
]


def test_codigo_de_lote_e_normalizado():
    esperado = ["J16", "J16", "J16", "J06"]
    assert [normalizar_codigo_lote(x) for x in ("j16", " J 16 ", "J-16", "j6")] == esperado
    for ruim in ("", "16", "JJ16", "J160", "quadra J lote 16"):
        with pytest.raises(ValueError, match="lote"):
            normalizar_codigo_lote(ruim)


def test_correcao_fica_guardada_e_pode_ser_removida(base):
    base.salvar_correcao("11016", "J16", "sistema exporta errado", AGORA)
    (c,) = base.correcoes()
    assert (c.contrato, c.lote, c.motivo) == ("11016", "J16", "sistema exporta errado")
    base.salvar_correcao("11016", "J16", "outro motivo", AGORA)  # trocar não duplica
    assert len(base.correcoes()) == 1 and base.correcoes()[0].motivo == "outro motivo"
    assert base.remover_correcao("11016") is True and base.remover_correcao("11016") is False
    assert base.correcoes() == []


def test_correcao_vale_na_hora_para_contrato_ja_importado(base):
    base.substituir_contratos(
        [ParceiroLinha("1", "Ana", "111", "", "", "")],
        [ContratoLinha("11016", "Confirmado", "1", EMP, "QUADRA J LOTE 26 NOV", ["J26"])],
        "x.csv",
        AGORA,
    )
    base.salvar_correcao("11016", "J16", "", AGORA)
    assert base.contratos_do_lote(EMP, "J16") and not base.contratos_do_lote(EMP, "J26")


def test_importacao_aplica_a_correcao_e_o_conflito_some(base, tmp_path):
    base.salvar_correcao("11016", "J16", "", AGORA)
    contratos, parceiros = csvs(tmp_path, DOIS_J26)
    r = importar_contratos(base, contratos, parceiros, "c.csv", AGORA)
    assert r.correcoes_aplicadas == 1
    assert [c.numero for c in base.contratos_do_lote(EMP, "J16")] == ["11016"]
    assert [c.numero for c in base.contratos_do_lote(EMP, "J26")] == ["10260"]
    assert not any(d.tipo == "mais de um contrato" for d in r.divergencias)


def test_sem_correcao_o_conflito_aparece(base, tmp_path):
    contratos, parceiros = csvs(tmp_path, DOIS_J26)
    r = importar_contratos(base, contratos, parceiros, "c.csv", AGORA)
    assert any(d.tipo == "mais de um contrato" and d.lote == "J26" for d in r.divergencias)


def test_correcao_de_contrato_que_nao_veio_no_arquivo_e_avisada(base, tmp_path):
    base.salvar_correcao("99999", "J16", "", AGORA)
    contratos, parceiros = csvs(tmp_path, DOIS_J26[:1])
    r = importar_contratos(base, contratos, parceiros, "c.csv", AGORA)
    assert any(d.tipo == "correção sem contrato" and "99999" in d.detalhe for d in r.divergencias)


def test_correcao_que_o_sistema_ja_fez_e_avisada_como_desnecessaria(base, tmp_path):
    base.salvar_correcao("11016", "J16", "", AGORA)
    contratos, parceiros = csvs(tmp_path, [f"11016;Confirmado;1;{EMP};QUADRA J LOTE 16"])
    r = importar_contratos(base, contratos, parceiros, "c.csv", AGORA)
    assert any(d.tipo == "correção desnecessária" for d in r.divergencias)
    assert r.correcoes_aplicadas == 0


def test_cli_corrigir_listar_e_remover(tmp_path, base_arg):  # noqa: F811
    r = rodar("corrigir-lote", "-c", "11016", "-l", "j16", "--motivo", "sistema errado", *base_arg)
    assert r.exit_code == 0, r.output
    r = rodar("corrigir-lote", "--listar", *base_arg)
    assert "11016" in r.output and "J16" in r.output and "sistema errado" in r.output
    r = rodar("corrigir-lote", "--contrato", "11016", "--remover", *base_arg)
    assert r.exit_code == 0
    assert "11016" not in rodar("corrigir-lote", "--listar", *base_arg).output


def test_cli_recusa_lote_invalido_e_pedido_incompleto(tmp_path, base_arg):  # noqa: F811
    assert rodar("corrigir-lote", "--contrato", "1", "--lote", "16", *base_arg).exit_code == 2
    assert rodar("corrigir-lote", "--contrato", "1", *base_arg).exit_code == 2
