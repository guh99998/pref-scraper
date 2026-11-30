import io
import urllib.error

import pytest

from pref_scraper.titularidade.vendas import VendasError, buscar_csv, ler_vendas, url_csv

ID = "abcDEF123_-abcDEF123_-xyz"
CABECALHO = "Status,Corretor,Data,Quadra,Lote,m²\n"


def csv(*linhas, antes="\n\n"):
    return antes + CABECALHO + "".join(linhas)


def test_livre_e_reservado_entram_vendido_nao():
    texto = csv("VENDIDO,,,A,1,250\n", "LIVRE,,,B,31,250\n", "RESERVADO,,,C,6,250\n")
    assert ler_vendas(texto) == {"B31": "LIVRE", "C06": "RESERVADO"}


def test_cabecalho_fora_da_primeira_linha_e_caixa_e_espacos_nao_importam():
    texto = '"Título"\n\n" status ","x","y","QUADRA","lote"\n"livre ","","","d"," 9 "\n'
    assert ler_vendas(texto) == {"D09": "LIVRE"}


def test_linhas_vazias_e_sem_quadra_sao_ignoradas():
    assert ler_vendas(csv(",,,,,\n", "LIVRE,,,F,2,100\n", "\n")) == {"F02": "LIVRE"}


def test_planilha_sem_ninguem_a_venda_e_valida():
    assert ler_vendas(csv("VENDIDO,,,A,1,250\n")) == {}


def test_status_desconhecido_e_erro():
    with pytest.raises(VendasError, match="DOADO"):
        ler_vendas(csv("DOADO,,,A,1,250\n"))


def test_lote_repetido_e_erro():
    with pytest.raises(VendasError, match="A01"):
        ler_vendas(csv("LIVRE,,,A,1,1\n", "RESERVADO,,,A,01,1\n"))


def test_lote_invalido_e_erro():
    with pytest.raises(VendasError, match="lote"):
        ler_vendas(csv("LIVRE,,,AA,x,1\n"))


def test_sem_cabecalho_e_erro():
    with pytest.raises(VendasError, match="Cabeçalho"):
        ler_vendas("a,b,c\n1,2,3\n")


def test_html_de_login_nao_e_csv():
    with pytest.raises(VendasError, match="CSV"):
        ler_vendas("<!DOCTYPE html><html><body>Fazer login</body></html>")


def test_url_do_csv_usa_id_e_aba_codificada():
    url = url_csv(ID, "Loteamento Jardim dos Lagos")
    assert url == (
        f"https://docs.google.com/spreadsheets/d/{ID}/gviz/tq?tqx=out%3Acsv&sheet=Loteamento+Jardim+dos+Lagos"
    )


def test_id_com_caractere_estranho_e_recusado():
    with pytest.raises(VendasError, match="planilha"):
        url_csv("abc/../x", "Aba")


class Resposta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def test_buscar_csv_decodifica_utf8_e_usa_timeout():
    chamadas = []

    def abrir(url, timeout):
        chamadas.append((url, timeout))
        return Resposta("Status,m²\n".encode())

    assert buscar_csv("https://x/y", abrir) == "Status,m²\n"
    assert chamadas[0][1] > 0


def test_buscar_csv_erro_de_rede_vira_mensagem_pronta():
    def abrir(url, timeout):
        raise urllib.error.URLError("sem rede")

    with pytest.raises(VendasError, match="Não foi possível"):
        buscar_csv("https://x/y", abrir)


def test_buscar_csv_recusa_http_simples():
    with pytest.raises(VendasError, match="https"):
        buscar_csv("http://x/y", lambda u, timeout: Resposta(b""))


# --- formato real devolvido pelo Google (cabeçalho com colunas sem nome; só linhas visíveis) --------

REAL = (
    '"LOTEAMENTO TESTE (Liberado)","","","","",""\n'
    '"Lotes sem reserva","1","","Juros mensal","0,70%",""\n'
    '"Lotes reservados","1","","Correção anual","",""\n'
    '"Lotes disponíveis","2","","Entrada","10%",""\n'
    '"Status","","Data","Quadra","","m²"\n'
    '"LIVRE","","","B","31","250,00"\n'
    '"RESERVADO","","","C","6","484,61"\n'
)


def test_formato_real_com_colunas_sem_nome():
    assert ler_vendas(REAL) == {"B31": "LIVRE", "C06": "RESERVADO"}


def test_total_da_planilha_diferente_das_linhas_e_erro_porque_pode_haver_linha_escondida():
    with pytest.raises(VendasError, match="não bate"):
        ler_vendas(REAL.replace('"Lotes sem reserva","1"', '"Lotes sem reserva","3"'))
    with pytest.raises(VendasError, match="não bate"):
        ler_vendas(REAL.replace('"Lotes reservados","1"', '"Lotes reservados","0"'))


def test_sem_os_totais_no_topo_nao_ha_conferencia():
    sem_totais = REAL.split('"Status"', 1)[1]
    assert ler_vendas('"Status"' + sem_totais) == {"B31": "LIVRE", "C06": "RESERVADO"}
