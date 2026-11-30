# 004 — Retorno do IPTU à Portucale (distrato) e cessão

## Objetivo
Hoje todo IPTU em nome de terceiro cai em "revisão", sem distinguir distrato de cessão. Esta spec separa os dois casos
e gera o requerimento de volta para a empresa quando o contrato foi rescindido.

## Contexto
- O sistema da empresa só tem contratos Confirmado/Quitado/Escriturado na base. Um distrato some do sistema: o lote
  fica **sem contrato ativo** (e como disponível na planilha de vendas).
- Uma cessão aparece só como o novo comprador no contrato: o IPTU segue no nome do comprador anterior.
- Distrato com dívida é raro (a empresa paga o IPTU); não ganha fluxo próprio.
- Primeiros casos: D09 e D41 (IPTU em nome do ex-comprador, sem contrato, sem dívida vencida em 05/11/2026).

## Comportamento
Na classificação (`regras.classificar`), quando o proprietário do portal **não** é a empresa e **não** é o cliente do
contrato ativo (hoje: revisão "IPTU em nome de terceiro"):

1. **Sem contrato ativo e sem dívida vencida** → nova situação **retorno** ("devolver à Portucale").
   Motivo exibido: `distrato: IPTU em nome de '<nome do portal>'`.
2. **Sem contrato ativo e com dívida vencida** → continua **revisão**, motivo
   `distrato com dívida: IPTU em nome de '<nome>'`.
3. **Com contrato ativo** → continua **revisão**, motivo
   `possível cessão: portal '<nome do portal>', contrato '<cliente>'`.

Retorno entra na remessa como as demais situações aptas, com requerimento próprio:
- Mesmo layout do requerimento atual; mudam o cabeçalho e as declarações (texto proposto abaixo).
- Quem é removido (nome e CPF/CNPJ do proprietário do portal) é gravado em `dados` junto com `tipo: "retorno"`.
  Requerimentos antigos, sem `tipo`, continuam sendo de troca para o cliente.
- Cessão não muda o requerimento: segue em nome do novo comprador, sem citar o cedente.

Depois do envio de um retorno entregue:
- Lote **aguardando** (retorno) enquanto o portal ainda mostrar o terceiro; o "cliente mudou depois do envio" não se
  aplica a retorno.
- Quando o portal mostrar a empresa e não houver contrato ativo → **disponível** (regra 5 atual).

Painel, relatório e CLI mostram a nova situação "retorno" (aba, filtro, contagem e planilha), com o motivo.

### Texto proposto do retorno (a revisar por você)
Cabeçalho:
> Eu {razão social}, inscrita no CNPJ sob o nº {cnpj}, com endereço à {endereço}, no município de {cidade}, estado de
> Minas Gerais, venho por meio do presente requerer que seja **removido o titular atual** do imóvel descrito abaixo,
> **retornando a titularidade para fins de IPTU ao nome da requerente**:

Bloco de dados do imóvel igual ao atual. Em vez de "responsabilidade de:" →
"Titular a ser removido:" com NOME e CPF/CNPJ (os dados do portal; sem RG, endereço e telefone).

Declarações:
> Declaro que o contrato de compra e venda que originou a titularidade acima foi rescindido e que o imóvel retornou à
> posse e à propriedade da {nome curto}.
> Declaro, outrossim, que este imóvel se encontra sem dívidas de IPTU até a presente data e que, a partir da presente
> data, o IPTU é de integral responsabilidade da {nome curto}.

Assinatura e data iguais ao requerimento atual.

## Fora de escopo
- Cruzar a planilha de vendas com o sistema (alerta de "lote de fora"): decisão pendente; por ora, a conferência é
  feita sob demanda, lendo a planilha.
- Detectar cessão ou distrato por histórico de contratos (exigiria exportar contratos cancelados).
- Fluxo próprio para distrato com dívida.
- Desfazer envio no código (os 13 casos de 05/11/2026 foram corrigidos direto no banco com `enviado = 0`).

## Critérios de aceite
- `classificar`: proprietário terceiro + nenhum contrato ativo + sem dívida → `RETORNO` com o motivo do item 1.
- `classificar`: terceiro + sem contrato ativo + dívida → `REVISAO` com o motivo do item 2.
- `classificar`: terceiro + contrato ativo → `REVISAO` com o motivo do item 3 (B33 como exemplo).
- `classificar`: proprietário é a empresa + sem contrato → `DISPONIVEL` (sem regressão).
- `classificar`: retorno já entregue e portal ainda no terceiro → `AGUARDANDO`, sem "cliente mudou depois do envio".
- `DadosRequerimento` de retorno faz ida e volta em `como_dict`/`de_dict`; um dict antigo (sem `tipo`) é lido como troca.
- O PDF de retorno contém "removido", o nome e o CPF/CNPJ do titular removido e não contém RG, endereço nem telefone.
- Remessa: lote em `RETORNO` entra como apto; lote em `REVISAO` continua fora.
- Painel e relatório listam a situação "retorno" e o motivo; dados de teste anonimizados.
- Com os dados atuais: D09 e D41 aparecem como retorno; B33 como possível cessão.
