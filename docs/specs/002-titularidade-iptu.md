# 002 — Troca de titularidade do IPTU

## Objetivo
Controlar a transferência da responsabilidade do IPTU dos lotes vendidos para os clientes,
substituindo as três planilhas manuais por uma base SQLite local e comandos na CLI. Colar os
dados do sistema da empresa, rodar poucos comandos e obter: (1) a classificação de cada lote
pelo portal, (2) os requerimentos prontos para imprimir e (3) o acompanhamento do que foi
enviado e efetivado. Escopo inicial: Jardim dos Lagos (366 lotes); outros loteamentos de
Monte Sião depois, com o mesmo portal e modelo.

## Comportamento

### Comandos (`pref-scraper titularidade ...`)
```
importar  --arquivo "Requerimento Prefeitura Jd Lagos.xlsx"
verificar [--limite N]            # consulta o portal; retoma de onde parou
gerar     [--aceitar-dados-antigos]  # reconsulta os aptos e cria remessa + PDF
enviado   --remessa 3 --data 05/11/2026 [--exceto A01,B12]
relatorio --saida controle.xlsx
migrar                            # carga inicial, uma única vez
```
Todos aceitam `--base` para trocar o caminho do banco. Códigos de saída: 0, 1, 2 (como na spec 001).

### Dados e decisões
- **Entrada:** abas `Sheet1` e `Parceiros` do Excel colado do sistema da empresa, lidas pelos
  **nomes das colunas**. Erro de layout vira `PlanilhaError`.
- **Elegíveis:** contratos Confirmado e Quitado. Distrato e Cancelado ficam fora.
- **Campos obrigatórios:** nome, CPF/CNPJ e endereço. RG e telefone são opcionais (mudou em 06/11: cliente sem telefone segue normalmente). Telefone só com a
  máscara `( )` conta como vazio.
- **Dívida:** separada da etapa do processo e relida a cada consulta. Só parcelas **vencidas**
  barram (`ha_debito_vencido`); a vencer não.
- **Entrega:** impressa, em conjunto, sem protocolo. Registra uma data por remessa.
- **Sem resposta da prefeitura:** só mostra os dias desde o envio; sem alerta nem reenvio automático.

### Classificação
Função pura, aplicada na ordem; a situação é **calculada**, nunca gravada.

1. Sem consulta válida ao portal: **não verificado**. Erro do portal mantém o último resultado
   e é informado, nunca vira "sem dívida".
2. Proprietário no portal é o cliente do contrato: **concluído**.
3. Proprietário não é a Portucale nem o cliente: **revisão** (mostra os dois nomes).
4. Unidade ilegível, mais de um contrato ativo no lote, ou cliente mudou depois do envio: **revisão**.
5. Lote sem contrato ativo, em nome da Portucale: **disponível** (para venda), sem ação.
6. Contrato Escriturado: **revisão** (a expectativa é já estar no nome do cliente), sem requerimento.
7. Confirmado ou Quitado já enviado: **aguardando**, com dias desde o envio e alerta se houver dívida.
8. Com parcela vencida: **vencido**.
9. Faltando campo obrigatório: **revisão**, listando o que falta.
10. Caso contrário: **apto**.

Comparação de titular: CPF/CNPJ quando o portal mostrar; senão, nome normalizado (sem acentos,
caixa ou espaços extras).

### Requerimento
- `gerar` **reconsulta o portal na hora** e só inclui lotes aprovados nessa consulta (o documento
  declara "sem dívidas de IPTU até a presente data"). Nunca usa consulta de dias anteriores.
- Data do documento = data da geração. `enviado` avisa se a entrega for em outra data.
- Um requerimento por lote (cada lote tem sua inscrição), em **PDF único por remessa**, uma
  página por lote.
- Layout: aba `Declaração` recriada em PDF (A4, Trebuchet MS), mesmo texto e layout; sem depender
  do Excel. Nova dependência: `reportlab`.
- Cada `requerimento` guarda **cópia dos dados usados**, para o histórico mostrar o que foi enviado.

### Base (SQLite, esquema versionado)
`lote` (inscrição como chave), `parceiro` e `contrato` (última importação), `importacao`,
`consulta_portal` (só acrescenta), `remessa`, `requerimento`.
- A importação só substitui `parceiro` e `contrato`; nunca toca em envios ou consultas, e lista
  divergências em relação à base. Antes dela, a base é copiada para backup.
- Comandos que usam dados de contrato informam a idade da última importação; `gerar` exige
  `--aceitar-dados-antigos` se tiver mais de 7 dias.
- **Migração:** das planilhas atuais vêm envios, datas, conclusões e observações. As marcas
  `Portucale`, `Cliente` e `Aberto Dívida` **não** valem como verdade atual; a primeira
  verificação no portal as substitui. Envios antigos entram como remessas por data.

### Lotes
`QUADRA X LOTE 99` vira `X99`, aceitando vários lotes e textos soltos; a inscrição é completada
com zeros.

### Dados pessoais
- Banco, backups, PDFs e relatórios ficam fora do repositório, em
  `%USERPROFILE%\Documents\pref-scraper\` (`--base` troca o caminho). `.gitignore` ganha
  `*.db`, `*.sqlite`, `*.bak`.
- Dados da Portucale no modelo (razão social, CNPJ, endereço, sócia) em arquivo de configuração
  local; o repositório leva só um exemplo fictício.
- Spec, testes e fixtures usam apenas dados fictícios. O banco não é criptografado.

### Arquitetura
Pacote `pref_scraper/titularidade/` com `lotes.py`, `regras.py`, `importacao.py`, `base.py`,
`requerimento_pdf.py`, `relatorio.py`, `servico.py` (recebe o portal por parâmetro, para testar
com um falso). CLI em `pref_scraper/cli_titularidade.py`, via `app.add_typer`; `_descrever`,
`Contagem` e `_uso_incorreto` vão para um módulo comum (evita import circular).
Reaproveita `ScraperService.obter_informacoes`, acrescentando `doc_proprietario` a
`InformacoesImovel`, e `EstadoDesconhecidoError`.

## Fora de escopo
- Automatizar o sistema da empresa ou o protocolo na prefeitura.
- Tela no navegador (pode vir depois sobre a mesma base).
- Alertas por prazo e reenvio automático.
- Outro município ou outro modelo de requerimento.

## Pontos a confirmar no portal real
- Como o portal mostra o documento do proprietário **pessoa jurídica** (hoje só o rótulo `CPF` é
  lido, `informacoes_completas_page.py:24`); pode falhar justamente nos lotes da Portucale.
- Tempo por consulta nos 366 lotes, para calibrar a retomada.

## Critérios de aceite
- `ruff check .`, `pytest` e `pytest -m navegador` passam; `pip-audit` limpo.
- Cada regra da classificação (1–10) e cada caso de `lotes.py` tem teste.
- Migração com dados reais: 366 lotes, 98 concluídos e 214 envios, e toda diferença listada.
- Importação aponta os casos conhecidos (4 clientes divergentes, lotes disponíveis).
- Reimportação mantém datas de envio e histórico iguais.
- `verificar --limite 5` confere com o portal manualmente; interromper e retomar não repete lotes.
- PDF comparado lado a lado com a aba `Declaração` impressa antes de uso na prefeitura.
- `gerar`, `enviado` e `relatorio` funcionam de ponta a ponta numa remessa pequena e real.
- `git status --ignored` confirma que nenhum dado real ficou versionável.
