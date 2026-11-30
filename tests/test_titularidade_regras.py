from datetime import date

import pytest

from pref_scraper.titularidade.regras import (
    Cliente,
    Consulta,
    Contrato,
    Envio,
    Situacao,
    Titular,
    campos_faltando,
    classificar,
    mesmo_titular,
    normalizar_nome,
)

HOJE = date(2026, 11, 4)
EMPRESA = Titular("Empresa Exemplo Ltda", "11222333000181")
ANA = Titular("Ana Maria Souza", "11144477735")


def cliente(**kw):
    base = dict(
        nome="Ana Maria Souza",
        doc="111.444.777-35",
        rg="",
        endereco="Rua Um, 10",
        telefone="(35) 99999-0000",
    )
    base.update(kw)
    return Cliente(**base)


def contrato(situacao="Confirmado", **kw):
    return Contrato(numero="1", situacao=situacao, cliente=cliente(**kw))


def consulta(dono=EMPRESA, vencida=False):
    return Consulta(proprietario=dono, divida_vencida=vencida)


def cls(**kw):
    args = dict(
        consulta=consulta(),
        contratos=[contrato()],
        envio=None,
        unidade_legivel=True,
        empresa=EMPRESA,
        hoje=HOJE,
    )
    args.update(kw)
    return classificar(**args)


# --- apoio -------------------------------------------------------------------------------------


def test_normalizar_nome_tira_acento_caixa_e_espacos():
    assert normalizar_nome("  José   da  SILVA ") == "jose da silva"


def test_mesmo_titular_por_documento_ignora_pontuacao():
    assert mesmo_titular(Titular("A", "111.444.777-35"), Titular("B", "11144477735"))


def test_mesmo_titular_documentos_diferentes_nao_casam_mesmo_com_nome_igual():
    assert not mesmo_titular(Titular("Ana", "11144477735"), Titular("Ana", "52998224725"))


def test_mesmo_titular_sem_documento_usa_nome_normalizado():
    assert mesmo_titular(Titular("JOSÉ Silva", ""), Titular("jose  silva", "11144477735"))


def test_mesmo_titular_portal_com_cpf_colado_no_nome():
    portal = Titular("ANA MARIA SOUZA 11144477735", "")
    assert mesmo_titular(portal, Titular("Ana Maria Souza", ""))
    assert mesmo_titular(portal, Titular("Ana Maria Souza", "111.444.777-35"))


def test_mesmo_titular_portal_com_cpf_formatado_e_nome_com_acento():
    assert mesmo_titular(Titular("FULANO FRANCA 111.444.777-35", ""), Titular("Fulano França", ""))


def test_mesmo_titular_portal_com_cnpj_colado_no_nome():
    assert mesmo_titular(Titular("EMPRESA EXEMPLO LTDA 11.222.333/0001-81", ""), EMPRESA)


def test_mesmo_titular_cpf_do_nome_vale_mais_que_o_campo_de_documento_do_portal():
    # o portal atualiza o nome (com o CPF) e deixa um documento antigo no campo CPF
    portal = Titular("ANA MARIA SOUZA 11144477735", "11222333000181")
    assert mesmo_titular(portal, Titular("Ana Maria Souza", "11144477735"))
    assert not mesmo_titular(portal, EMPRESA)


def test_mesmo_titular_cpf_colado_de_outra_pessoa_nao_casa():
    outra = Titular("ANA MARIA SOUZA 52998224725", "")
    assert not mesmo_titular(outra, Titular("Ana Maria Souza", "11144477735"))


def test_mesmo_titular_nome_diferente_com_cpf_colado_nao_casa():
    assert not mesmo_titular(Titular("JOAQUIM PEREIRA 11144477735", ""), Titular("Joao Pereira", ""))


def test_titular_sem_nome_nem_documento_nao_casa():
    assert not mesmo_titular(Titular("", ""), Titular("", ""))


def test_campos_faltando_lista_o_que_falta():
    assert campos_faltando(cliente(nome="", endereco=" ")) == ["nome", "endereço"]


def test_rg_e_opcional():
    assert campos_faltando(cliente(rg="")) == []


@pytest.mark.parametrize("tel", ["", "(  )", "(  )     -    ", None])
def test_telefone_e_opcional(tel):
    assert campos_faltando(cliente(telefone=tel)) == []


def test_cpf_vazio_falta():
    assert campos_faltando(cliente(doc="")) == ["CPF/CNPJ"]


# --- classificação, na ordem das regras ----------------------------------------------------------


def test_1_sem_consulta_e_nao_verificado():
    assert cls(consulta=None).situacao is Situacao.NAO_VERIFICADO


def test_1_prevalece_sobre_todas_as_outras():
    r = cls(consulta=None, unidade_legivel=False, contratos=[])
    assert r.situacao is Situacao.NAO_VERIFICADO


def test_2_dono_e_o_cliente_e_concluido():
    assert cls(consulta=consulta(ANA)).situacao is Situacao.CONCLUIDO


def test_2_concluido_mesmo_com_divida_e_envio():
    r = cls(consulta=consulta(ANA, vencida=True), envio=Envio(date(2026, 9, 17), ANA))
    assert r.situacao is Situacao.CONCLUIDO


def test_2_concluido_por_nome_quando_portal_nao_mostra_documento():
    r = cls(consulta=consulta(Titular("ANA MARIA SOUZA", "")))
    assert r.situacao is Situacao.CONCLUIDO


def test_3_dono_terceiro_e_revisao_com_os_dois_nomes():
    r = cls(consulta=consulta(Titular("Outra Pessoa", "52998224725")))
    assert r.situacao is Situacao.REVISAO
    texto = " ".join(r.motivos)
    assert "Outra Pessoa" in texto and "Ana Maria Souza" in texto


OUTRA = Titular("Outra Pessoa", "52998224725")


def test_3_dono_terceiro_com_contrato_ativo_e_possivel_cessao():
    r = cls(consulta=consulta(OUTRA))
    assert r.situacao is Situacao.REVISAO
    assert "possível cessão" in " ".join(r.motivos)


def test_3_dono_terceiro_sem_contrato_e_sem_divida_e_retorno():
    r = cls(consulta=consulta(OUTRA), contratos=[])
    assert r.situacao is Situacao.RETORNO
    assert r.motivos == ["distrato: IPTU em nome de 'Outra Pessoa'"]


def test_3_dono_terceiro_sem_contrato_e_com_divida_e_revisao():
    r = cls(consulta=consulta(OUTRA, vencida=True), contratos=[])
    assert r.situacao is Situacao.REVISAO
    assert r.motivos == ["distrato com dívida: IPTU em nome de 'Outra Pessoa'"]


def test_3_retorno_ignora_envio_antigo_de_troca():
    r = cls(consulta=consulta(OUTRA), contratos=[], envio=Envio(date(2026, 3, 13), None))
    assert r.situacao is Situacao.RETORNO


def test_3_retorno_ja_entregue_e_terceiro_ainda_no_portal_aguarda():
    envio = Envio(date(2026, 10, 25), None, tipo="retorno")
    r = cls(consulta=consulta(OUTRA), contratos=[], envio=envio)
    assert r.situacao is Situacao.AGUARDANDO
    assert r.dias_desde_envio == 10
    assert not r.alerta_divida


def test_3_retorno_entregue_com_divida_aguarda_com_alerta():
    envio = Envio(date(2026, 10, 25), None, tipo="retorno")
    r = cls(consulta=consulta(OUTRA, vencida=True), contratos=[], envio=envio)
    assert r.situacao is Situacao.AGUARDANDO
    assert r.alerta_divida


def test_3_retorno_concluido_quando_portal_mostra_a_empresa_sem_contrato():
    envio = Envio(date(2026, 10, 25), None, tipo="retorno")
    assert cls(contratos=[], envio=envio).situacao is Situacao.DISPONIVEL


def test_envio_de_retorno_nao_conta_como_envio_para_o_novo_comprador():
    envio = Envio(date(2026, 10, 25), None, tipo="retorno")
    assert cls(envio=envio).situacao is Situacao.APTO


def test_4_unidade_ilegivel_e_revisao():
    r = cls(unidade_legivel=False)
    assert r.situacao is Situacao.REVISAO
    assert "unidade" in " ".join(r.motivos).lower()


def test_4_dois_contratos_ativos_no_lote_e_revisao():
    r = cls(contratos=[contrato(), contrato(nome="Bia", doc="52998224725")])
    assert r.situacao is Situacao.REVISAO


def test_4_cliente_mudou_depois_do_envio_e_revisao():
    r = cls(envio=Envio(date(2026, 9, 17), Titular("Antigo Cliente", "52998224725")))
    assert r.situacao is Situacao.REVISAO
    assert "mudou" in " ".join(r.motivos).lower()


def test_5_sem_contrato_ativo_e_dono_empresa_e_sem_cliente():
    assert cls(contratos=[]).situacao is Situacao.DISPONIVEL


def test_5_contrato_distratado_nao_conta_como_ativo():
    assert cls(contratos=[contrato("Distrato")]).situacao is Situacao.DISPONIVEL


def test_5_contrato_cancelado_nao_conta_como_ativo():
    assert cls(contratos=[contrato("Cancelado")]).situacao is Situacao.DISPONIVEL


def test_6_escriturado_e_revisao():
    assert cls(contratos=[contrato("Escriturado")]).situacao is Situacao.REVISAO


def test_7_enviado_e_aguardando_com_dias():
    r = cls(envio=Envio(date(2026, 10, 25), ANA))
    assert r.situacao is Situacao.AGUARDANDO
    assert r.dias_desde_envio == 10
    assert not r.alerta_divida


def test_7_aguardando_com_divida_alerta():
    r = cls(consulta=consulta(vencida=True), envio=Envio(date(2026, 10, 25), ANA))
    assert r.situacao is Situacao.AGUARDANDO
    assert r.alerta_divida


def test_7_quitado_enviado_tambem_aguarda():
    r = cls(contratos=[contrato("Quitado")], envio=Envio(date(2026, 10, 25), ANA))
    assert r.situacao is Situacao.AGUARDANDO


def test_8_parcela_vencida_sem_envio_e_vencido():
    assert cls(consulta=consulta(vencida=True)).situacao is Situacao.VENCIDO


def test_8_vencido_vem_antes_de_campos_faltando():
    r = cls(consulta=consulta(vencida=True), contratos=[contrato(telefone="")])
    assert r.situacao is Situacao.VENCIDO


def test_9_campo_obrigatorio_faltando_e_revisao_listando():
    r = cls(contratos=[contrato(doc="", endereco="")])
    assert r.situacao is Situacao.REVISAO
    assert "CPF/CNPJ" in " ".join(r.motivos) and "endereço" in " ".join(r.motivos)


def test_9_sem_telefone_continua_apto():
    assert cls(contratos=[contrato(telefone="(  )")]).situacao is Situacao.APTO


def test_10_caso_contrario_e_apto():
    r = cls()
    assert r.situacao is Situacao.APTO
    assert r.motivos == []


def test_quitado_sem_envio_e_apto():
    assert cls(contratos=[contrato("Quitado")]).situacao is Situacao.APTO


def test_4_envio_legado_sem_cliente_conhecido_nao_aciona_revisao():
    r = cls(envio=Envio(date(2026, 9, 17), None))
    assert r.situacao is Situacao.AGUARDANDO


# --- spec 005: lote à venda com contrato ativo --------------------------------------------------


@pytest.mark.parametrize(
    "dono",
    [EMPRESA, ANA, OUTRA, None],
    ids=["empresa", "cliente (concluído)", "terceiro", "sem consulta"],
)
def test_005_a_venda_com_contrato_ativo_vai_para_revisao(dono):
    r = cls(consulta=consulta(dono) if dono else None, a_venda=True)
    assert r.situacao is Situacao.REVISAO
    texto = " ".join(r.motivos)
    assert "à venda" in texto and "Ana Maria Souza" in texto


def test_005_a_venda_sem_contrato_ativo_nao_muda():
    assert cls(contratos=[], a_venda=True).situacao is Situacao.DISPONIVEL
    cancelado = [contrato("Cancelado")]
    assert cls(contratos=cancelado, a_venda=True).situacao is Situacao.DISPONIVEL


def test_005_sem_a_venda_nada_muda():
    assert cls().situacao is Situacao.APTO
    assert cls(consulta=consulta(ANA)).situacao is Situacao.CONCLUIDO


# --- spec 006: lotes ignorados, permuta e escriturado ---------------------------------------------


def _classificar(**kw):
    args = dict(
        consulta=consulta(dono=Titular("Outra Pessoa", "")),
        contratos=[contrato("Quitado")],
        envio=None,
        unidade_legivel=True,
        empresa=EMPRESA,
        hoje=HOJE,
    )
    args.update(kw)
    return classificar(**args)


def test_lote_ignorado_vale_mesmo_sem_consulta():
    r = _classificar(consulta=None, ignorado="unificado ao B12")
    assert r.situacao is Situacao.IGNORADO
    assert r.motivos == ["unificado ao B12"]


def test_permuta_com_iptu_em_terceiro_e_ignorada():
    r = _classificar(permutantes=frozenset({"ana maria souza"}))
    assert r.situacao is Situacao.IGNORADO
    assert "permuta" in r.motivos[0]


def test_sem_permuta_iptu_em_terceiro_continua_revisao():
    assert _classificar().situacao is Situacao.REVISAO


def test_permuta_com_iptu_na_empresa_nao_e_ignorada():
    r = _classificar(consulta=consulta(dono=EMPRESA), permutantes=frozenset({"ana maria souza"}))
    assert r.situacao is not Situacao.IGNORADO


def test_escriturado_com_iptu_em_terceiro_e_ignorado():
    r = _classificar(contratos=[contrato("Escriturado")])
    assert r.situacao is Situacao.IGNORADO
    assert "escriturado" in r.motivos[0]


def test_escriturado_com_iptu_na_empresa_continua_revisao():
    r = _classificar(consulta=consulta(dono=EMPRESA), contratos=[contrato("Escriturado")])
    assert r.situacao is Situacao.REVISAO


def test_escriturado_no_nome_do_comprador_continua_concluido():
    r = _classificar(consulta=consulta(dono=ANA), contratos=[contrato("Escriturado")])
    assert r.situacao is Situacao.CONCLUIDO


def test_cessao_confirmada_vira_apto_enquanto_o_portal_segue_no_cedente():
    r = _classificar(cessao_de="outra pessoa")
    assert r.situacao is Situacao.APTO


def test_cessao_confirmada_com_divida_vira_vencido():
    dono = Titular("Outra Pessoa", "")
    r = _classificar(consulta=consulta(dono=dono, vencida=True), cessao_de="outra pessoa")
    assert r.situacao is Situacao.VENCIDO


def test_cessao_confirmada_perde_efeito_se_o_portal_mudar_para_outro_nome():
    r = _classificar(consulta=consulta(dono=Titular("Terceira Pessoa", "")), cessao_de="outra pessoa")
    assert r.situacao is Situacao.REVISAO


def test_cessao_confirmada_conclui_quando_o_portal_passa_ao_comprador():
    r = _classificar(consulta=consulta(dono=ANA), cessao_de="outra pessoa")
    assert r.situacao is Situacao.CONCLUIDO


def test_cessao_confirmada_ignora_envio_anterior_sem_cliente_ou_para_o_cedente():
    antigo = Envio(date(2026, 9, 16), None)
    para_cedente = Envio(date(2026, 9, 16), Titular("Outra Pessoa", ""))
    assert _classificar(cessao_de="outra pessoa", envio=antigo).situacao is Situacao.APTO
    assert _classificar(cessao_de="outra pessoa", envio=para_cedente).situacao is Situacao.APTO


def test_cessao_confirmada_com_envio_para_o_comprador_atual_fica_aguardando():
    r = _classificar(cessao_de="outra pessoa", envio=Envio(date(2026, 11, 6), ANA))
    assert r.situacao is Situacao.AGUARDANDO
