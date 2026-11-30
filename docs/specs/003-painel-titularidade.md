# 003 — Painel local (tudo do pref-scraper + titularidade)

## Objetivo
Dar uma tela no navegador para acompanhar os lotes e disparar as rotinas do dia a dia
(verificar, gerar remessa, registrar entrega), sobre a mesma base SQLite da spec 002.
Nada sai da máquina: o painel é um servidor local, sem serviços externos.

## Decisões tomadas (revisar)
| Tema | Decisão |
|---|---|
| Tecnologia | `http.server` da biblioteca padrão + uma página HTML única, sem dependência nova nem CDN |
| Acesso | Só `127.0.0.1`. Token aleatório por execução na URL e em todo pedido da API; `Host` fora de `127.0.0.1`/`localhost` é recusado (evita DNS rebinding) |
| Comando | `pref-scraper titularidade painel [--porta 8765] [--sem-abrir] [--visivel]` |
| Ações no painel | Verificar (com limite opcional), Gerar remessa, Registrar entrega (data, `--exceto`), baixar relatório Excel, abrir o PDF de uma remessa |
| Fora do painel (continuam no terminal) | `migrar` e `importar`: dependem de arquivos Excel e são raros |
| Tarefas longas | Uma por vez, em segundo plano, com andamento atualizado a cada 1,5 s. Fechar a aba não interrompe; fechar o terminal sim (retoma depois, como no `verificar`) |
| Regras de negócio | Nenhuma nova: o painel chama `Servico` e `registrar_envio`, os mesmos da CLI |
| Dados pessoais | Nada vai para nuvem ou para o repositório. Cabeçalho `Cache-Control: no-store` |

## Comportamento
- **Régua de situações:** uma faixa proporcional com todos os lotes por situação; clicar numa parte filtra a tabela.
- **Tabela de lotes:** lote, cliente, situação, dívida vencida, enviado em (e dias), motivos/alerta. Busca por lote, cliente ou inscrição.
- **Ações:** botões com o que acontece escrito (ex.: "Verificar no portal", "Gerar remessa dos lotes aptos"). Durante uma tarefa, os botões ficam desativados e aparece o andamento.
- **Remessas:** lista com data de criação, nº de lotes, link do PDF e, se ainda não entregue, formulário para registrar a entrega.
- **Aviso de dados antigos:** mostra há quantos dias foi a última importação e, se passar de 7 dias, `Gerar` pede confirmação explícita.
- **Erros:** mensagem em português dizendo o que houve e o que fazer; erro de um lote não derruba a tarefa.

## Fora de escopo
- Importar/migrar planilhas pela tela.
- Acesso por outro computador, login de usuários, HTTPS.
- Editar observações ou dados de contrato.

## Critérios de aceite
- Servidor só atende `127.0.0.1`; pedido sem token (ou com token errado) recebe 403; `Host` estranho recebe 403.
- `GET /api/estado` devolve resumo, lotes, remessas e dados da importação, iguais aos do relatório Excel.
- `POST /api/verificar`, `/api/gerar` e `/api/enviado` produzem o mesmo efeito que os comandos; segunda tarefa enquanto uma roda recebe 409.
- Erro de portal em um lote aparece no andamento e não interrompe os demais.
- PDF só é servido para remessa existente (sem sair da pasta de remessas).
- Teste manual em tela: filtro pela régua, busca, tarefa em andamento, formulário de entrega, uso por teclado e largura de celular.

## Ampliação: painel geral (revisar)
| Tema | Decisão |
|---|---|
| Comando | `pref-scraper painel` (e `titularidade painel`, igual). `python main.py` sem argumentos abre o painel |
| Abas | Titularidade, Imóvel (`info` + `documentos`), Planilhas (`lote` + `lote-documentos`), Dados (`importar` + `migrar`) |
| Envio de planilhas | Pela tela, em pasta temporária, só por id aleatório, `.xlsx` até 25 MB; apagadas ao usar ou ao encerrar. Nome enviado nunca vira caminho em disco |
| Arquivos gerados | `Documentos/pref-scraper/documentos/<data-hora>/` e `consultas/<data-hora>/resultados.csv`; baixáveis só se forem `.pdf`/`.csv` dentro dessa pasta |
| Abrir pasta | Botão que abre apenas a pasta de dados do painel no Explorer (nunca um caminho vindo da tela) |
| Sem `titularidade.toml` | O painel abre; só `gerar` remessa é recusado com a explicação |
| Importar/migrar | Rodam como tarefa (uma por vez), com a mesma função da CLI (`importar_contratos`) |
| Formatos | Contratos e parceiros aceitam `.xlsx`, `.csv` e `.txt` (`;` ou `,`, UTF-8 ou Windows-1252). CSV de contratos exige o arquivo de parceiros. Só entram contratos do empreendimento já cadastrado; os demais são contados e ignorados |
| Fora do painel | `relatorio` por caminho livre e `--base`/`--config` seguem só na CLI |
