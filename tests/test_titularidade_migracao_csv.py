from datetime import datetime

import pytest
from test_cli_titularidade import EMP, base_arg, rodar  # noqa: F401  (fixture base_arg)

from pref_scraper.planilha import PlanilhaError
from pref_scraper.titularidade.base import Base
from pref_scraper.titularidade.migracao import migrar

AGORA = datetime(2026, 11, 4, 10, 0)

CADASTRO = "Q;L;Lote;Inscrição;Matricula\nA;01;A01;0001000000000011;m1\nA;02;A02;0001000000000022;m2\n"
PENDENTES = (
    "Lote;Numero;Portucale;Cliente;Aberto Dívida;Enviado Prefeitura;Obs:\n"
    "A01;1000000000011;x;;;17/09/2026;aguardando matrícula\n"
)
CONCLUIDOS = "Lote;Numero;Cliente;Enviado Prefeitura\nA02;1000000000022;x;\n"


def gravar(caminho, texto, codificacao="utf-8-sig"):
    caminho.write_bytes(texto.encode(codificacao))
    return caminho


@pytest.fixture
def base(tmp_path):
    b = Base.abrir(tmp_path / "t.db")
    yield b
    b.fechar()


def arquivos(tmp_path, codificacao="utf-8-sig"):
    return (
        gravar(tmp_path / "dados.csv", CADASTRO, codificacao),
        gravar(tmp_path / "pendentes.csv", PENDENTES, codificacao),
        gravar(tmp_path / "concluidos.csv", CONCLUIDOS, codificacao),
    )


def test_carga_inicial_com_tres_csv(tmp_path, base):
    cad, pend, conc = arquivos(tmp_path)
    r = migrar(base, cad, pend, EMP, AGORA, concluidos=conc)
    assert (r.lotes, r.concluidos, r.envios_pendentes) == (2, 1, 1)
    assert {x.lote: x.inscricao for x in base.lotes()}["A01"] == "0001000000000011"
    assert [x for x in base.lotes() if x.lote == "A01"][0].observacao == "aguardando matrícula"


def test_carga_inicial_em_windows_1252(tmp_path, base):
    cad, pend, conc = arquivos(tmp_path, "cp1252")
    r = migrar(base, cad, pend, EMP, AGORA, concluidos=conc)
    assert r.lotes == 2 and base.lotes()[0].inscricao.startswith("0001")


def test_controle_em_csv_sem_o_arquivo_de_concluidos_explica(tmp_path, base):
    cad, pend, _ = arquivos(tmp_path)
    with pytest.raises(PlanilhaError, match="concluídos"):
        migrar(base, cad, pend, EMP, AGORA)
    assert base.lotes() == []


def test_csv_sem_coluna_obrigatoria_diz_quais_existem(tmp_path, base):
    cad, pend, conc = arquivos(tmp_path)
    gravar(cad, "Q;L;Lote;Matricula\nA;01;A01;m1\n")
    with pytest.raises(PlanilhaError, match="Inscrição"):
        migrar(base, cad, pend, EMP, AGORA, concluidos=conc)


def test_cli_migrar_aceita_csv_e_concluidos(tmp_path, base_arg):  # noqa: F811
    cad, pend, conc = arquivos(tmp_path)
    r = rodar(
        "migrar", "--cadastro", str(cad), "--controle", str(pend), "--concluidos", str(conc),
        "--empreendimento", EMP, *base_arg,
    )  # fmt: skip
    assert r.exit_code == 0, r.output
    assert "2 lotes" in r.output
