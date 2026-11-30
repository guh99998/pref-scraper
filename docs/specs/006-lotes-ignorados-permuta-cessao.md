# 006 — Lotes ignorados, permuta, escriturado, cessão confirmada e telefone opcional

## Problema
A revisão do Jardim dos Lagos misturava casos que não exigem ação (lotes unificados, permuta, escriturados)
com casos reais, e cessão conferida pelo usuário não tinha como virar requerimento.

## Regras
- **Lote ignorado** (`titularidade ignorar --lote X --motivo ...`): situação `ignorado`, vale antes de qualquer
  outra regra e mesmo sem consulta (ex.: lotes unificados). `--listar` e `--remover`.
- **Permuta** (`[permuta] clientes` no `titularidade.toml` local): contrato em nome deles com IPTU em terceiro
  vira `ignorado`. Com IPTU na empresa, segue o fluxo normal.
- **Escriturado:** contrato escriturado com IPTU em terceiro vira `ignorado`. Escriturado com IPTU na empresa
  continua em revisão.
- **Cessão confirmada** (`titularidade cessao --lote X`): guarda o nome do cedente no portal. Enquanto o portal
  seguir nele, o lote é uma troca comum (apto/vencido). Só vale o envio feito ao comprador atual do contrato.
  Se o portal mudar para outro nome, volta a "possível cessão".
- **Telefone** é opcional (nome, CPF/CNPJ e endereço seguem obrigatórios); o PDF omite a máscara `( )`.

## Fora de escopo
- Estado "concluído" manual; detecção automática de permuta; histórico de contratos.
