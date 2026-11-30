# 005 — Lote à venda com contrato ativo vai para revisão

## Objetivo
A planilha de vendas da empresa diz quais lotes estão à venda (LIVRE ou RESERVADO). Um lote à venda **com contrato
ativo** no sistema é uma contradição: o lote voltou para a venda, então o IPTU precisa sair do nome do cliente e o
contrato precisa ser baixado no sistema. Esse lote vai para **revisão**, em qualquer situação (inclusive concluído),
e portanto nunca entra em remessa.

## Contexto
- Planilha Google "Imóveis Portucale e Outros para Vendas", aba do loteamento: colunas Status, Quadra, Lote
  (o cabeçalho não está na primeira linha). Status: VENDIDO, LIVRE, RESERVADO.
- A planilha está compartilhada como "qualquer pessoa com o link pode ver"; ela só tem status de lote, sem dados de cliente.
- Distrato continua sendo o caso **sem** contrato ativo (spec 004); esta spec trata o caso **com** contrato ativo.

## Comportamento
### Regra (`regras.classificar`, parâmetro novo `a_venda`)
- `a_venda` e pelo menos um contrato ativo → **revisão**, antes de qualquer outra regra (vale até para "não verificado"
  e "concluído"). Motivo: `à venda na planilha, mas com contrato ativo de '<cliente(s)>': tirar o IPTU do nome do cliente`.
- `a_venda` sem contrato ativo → nada muda (é o lote disponível/retorno de sempre).
- Sem `a_venda` → comportamento atual, sem regressão.

### Dados
- Tabela `venda_lote (empreendimento, lote, status)`: só lotes LIVRE/RESERVADO; a data da leitura fica em `meta`. Cada atualização
  **substitui tudo** numa transação; se a leitura falhar, a tabela anterior é mantida.
- `Servico.classificar_lote` consulta a base e passa `a_venda`.

### Leitura da planilha (`vendas.py`, lógica pura + busca)
- Configuração local `[vendas]` no `titularidade.toml`: `planilha_id`, `aba`, `empreendimento`.
- A busca baixa o CSV em `https://docs.google.com/spreadsheets/d/<id>/gviz/tq?tqx=out:csv&sheet=<aba>` (https, com limite de tempo).
- O Google devolve só as linhas visíveis (a aba tem filtro: os VENDIDO não vêm) e deixa sem título a coluna do lote. O cabeçalho é a linha que começa com Status e tem Quadra; o lote é a coluna ao lado da quadra.
- Conferência: o topo da aba traz "Lotes sem reserva" (LIVRE) e "Lotes reservados". Se o total não bate com as linhas lidas, é erro (linha escondida ou formato mudou), nunca uma lista incompleta.
- Código do lote = quadra + número com 2 dígitos (`A`,`1` → `A01`).
- Status desconhecido, cabeçalho ausente, lote inválido, lote repetido ou resposta que não é CSV (ex.: página de login)
  → erro com mensagem pronta; nada é gravado. Planilha sem nenhum LIVRE/RESERVADO é válida (ninguém à venda).
- Comando `titularidade vendas` e botão no painel atualizam a tabela. `titularidade gerar` e o "Gerar" do painel
  atualizam antes de gerar quando `[vendas]` existe; se a atualização falhar, **não gera** (estado desconhecido é erro).
- Relatório, painel e CLI mostram o motivo na revisão (já exibem os motivos).

## Fora de escopo
- Lote à venda **sem** contrato com IPTU em nome de cliente (já é distrato/retorno, spec 004).
- Mais de uma aba/empreendimento na planilha.
- Baixar o contrato no sistema da empresa.

## Critérios de aceite
- `classificar`: à venda + contrato ativo + IPTU na empresa/no cliente/em terceiro/sem consulta → `REVISAO` com o motivo.
- `classificar`: à venda + sem contrato ativo → mesma situação de antes; contrato cancelado não conta como ativo.
- Parser: formato real do Google (colunas sem nome), totais do topo conferidos; LIVRE e RESERVADO entram, VENDIDO não; `A`,`1` vira `A01`; cabeçalho fora da linha 1; status desconhecido, lote repetido e HTML dão erro.
- Base: atualizar substitui a lista anterior; erro de leitura não apaga; lote só é "à venda" no empreendimento configurado.
- `Servico.classificar_lote` devolve revisão para lote à venda com contrato ativo.
- `gerar` (CLI/painel) não gera se `[vendas]` existe e a atualização falha.
