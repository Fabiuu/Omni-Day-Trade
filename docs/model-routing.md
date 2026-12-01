# Registro de escolha de modelos - Omni Day Trade

## Regras operacionais

Somente cota grátis. Sem upgrade, compra de créditos, chave paga, troca de conta para contornar limite ou segredos no código/logs. O nome e tamanho de um modelo não comprovam qualidade para uma tarefa. Mudanças de produto/dinheiro/operação real continuam fora do escopo demo/sombra. Reservar arquivos/worktrees separados e revisar pessoalmente cada diff; testes escritos pelo próprio modelo não bastam.

Consultar a cota nativa antes/depois de cada lote e avisar ao atingir80% de uso para poupar o restante. Não usar mais modelos só para aumentar contagem de sessões. Modelo indisponível/limitado não autoriza fallback de qualidade ou provedor sem registro.

## Experimento curto - 2026-11-07

Mesma instrução: função Python para validar candle público, sem ferramentas, arquivos ou rede. Mesma máquina/CLI, execução paralela somente-leitura, uma resposta por modelo. Preços decimais finitos, epoch inteiro sem bool/fracionário, OHLC, rejeição com ValueError e preservação de entrada. Avaliação independente com72 casos. É uma amostra única de geração curta, não um benchmark geral de desenvolvimento, edição de repo, custo por token ou raciocínio longo. Tempo inclui rede/servidor e geração; não foi medido tempo puro de inferência.

| Modelo/rota | Tempo de parede | Casos independentes | Testes próprios | Revisão |
|---|---:|---:|---:|---|
| GPT-6-Luna / Codex nativo |19,35s|72/72|3/3|Nenhum defeito encontrado nesses casos|
| Nemotron3Ultra / Free Claude Code |28,40s|67/72|19/19|Aceitou high='1e1000' como infinito;4 inteiros enormes lançaram OverflowError em vez de ValueError|

O teste próprio de overflow em open passou por causa da regra OHLC, não por checagem de finitude após conversão. Ao testar high isolado, apareceu o defeito. Nenhuma saída dos dois foi aplicada ao produto automaticamente. As rotas usam contextos de implementação diferentes; instrução igual não significa todo o contexto interno idêntico. Não comparar os totais de tokens do CLI como custo financeiro equivalente.

## Uso inicial e hipóteses

- GPT-6-Luna: primeira opção para correções pequenas e validações estritas enquanto houver cota, baseado somente na amostra acima. Revisão obrigatória.
- Nemotron3Ultra: propostas/cobertura isoladas com requisitos curtos e checkpoints, não mudanças amplas sem revisão. As sessões longas desta execução repetiram leitura/setup e pararam antes de concluir; não atribuir toda a falha ao modelo sem separar ambiente/provedor/orquestração.
- GPT-5.6-Terra: avaliado depois no T97 abaixo. GPT-5.6-Luna permanece sem avaliação; não atribuir ponto forte sem teste.
- Outros modelos cadastrados: disponibilidade/cota atuais precisam ser verificadas antes do uso; nenhum resultado atribuído sem execução.

Codex nativo desta consulta usa plano Free via ChatGPT, não API key. Essa cota é limitada e não é promessa de uso ilimitado/produção. A política pode mudar. Fontes atuais: https://chatgpt.com/codex/pricing/ e https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan .

## Lote do importador e pipeline - 2026-11-07

| Rota | Resultado observado | Decisão de revisão |
|---|---|---|
| GPT-6-Luna / T96 parser |3 arquivos e11 testes básicos; resumo final disse incorretamente que os arquivos não existiam. Conferência direta encontrou os arquivos e passou11/11. |Corrigir tipagem de epoch SQLite, inteiro CSV gigante, busca limitada de linhas, snapshot/hash/WAL, sidecar e fechamento da conexão.22 testes após revisão.|
| GPT-5.6-Terra / T97 causalidade |Escreveu módulo, CLI, docs e7 testes. Execução no ambiente restrito falhou por cache Numba; revisão fora dele revelou6 aprovados e1 fixture de empate incorreta. |Corrigir corte dependente de candidatos filtrados, pesos sem separar regime, abstinência zero e instantes de fechamento.24 testes após revisão, incluindo CLI sintético e analistas reais.|
| Nemotron3Ultra / T98 cobertura |Primeira rodada dispersa sem arquivo útil; interrompida. Segunda rodada curta produziu arquivo que nem coletava por parametrização inválida, além de fixtures de aspas/fuso/WAL/granularidade incorretas. |Corrigir fixtures, não afrouxar produto.109 casos sintéticos após revisão, sem novo bug de implementação nesta rodada.|

A cota nativa saiu de58% antes do lote para79% na leitura intermediária. O T97 foi interrompido e não foram abertas novas chamadas nativas de inferência; a revisão própria continuou. A primeira leitura após interrupção permaneceu79%; a leitura final consolidada às14:26 atualizou para81%, plano Free sem créditos pagos. Não houve nova inferência nativa entre essas leituras, somente consulta de status. O aviso preventivo79% e o alerta ao confirmar81% foram enviados. Isso não estima consumo por modelo, pois as chamadas ocorreram juntas e a contabilização pode se atualizar depois de parar. Futuras chamadas nativas aguardam nova decisão de roteamento. Não usar contas/rotas alternativas para contornar limite.

Amostra pequena e ambientes diferentes não sustentam um ranking geral. Nesta tarefa os dois nativos exigiram revisão lógica; a cobertura FCC também exigiu correção de fixtures. O trabalho final é responsabilidade do revisor, não do nome do modelo. Dados só sintéticos, nenhum resultado de contrato demo nem validação Windows afirmados. Suíte integrada desta rodada:1152 testes aprovados,2 avisos preexistentes.

T99 delimitado (Nemotron, um arquivo):11 testes de CLI/atomic write entregues dentro de5min. Revisão corrigiu dois testes que alegavam colisão sem realmente usar o mesmo caminho e trocou symlink para arquivo de fixture local.11/11 focados e1163 globais aprovados/2 avisos antigos. Sem novo bug de implementação encontrado; sem inferência nativa.

## Outras rotas e concorrência - 2026-11-07,14:40

Consulta do FCC:17 provedores remotos com configuração presente,3 conectores locais e1576 nomes no catálogo. Presença de chave/configuração não comprova autenticação, gratuidade ou execução. Catálogo inclui modelos pagos, voz e embeddings. Não ativar todos por volume. Nenhuma conta nova criada nesta etapa; nenhum modelo local carregado no Codespace2core/8GB.

Duas rotas OpenRouter com pricingprompt/completion0 confirmados na API pública foram tentadas com o mesmo exercício sintético curto, sem repo/contexto privado: cohere/north-mini-code:free e google/gemma-4-31b-it:free. Ambas falharam401Authentication/Usernotfound, antes de gerar resposta útil.49,196s e45,255s de parede, respectivamente, incluem tentativas internas do cliente. Não existe avaliação72casos nem nota desses modelos. Não repetir a chave inválida, criar conta duplicada ou cair em rota paga. Auth precisa ser reparada antes de novo uso. API de preço: https://openrouter.ai/api/v1/models ; variante grátis e fallbackpago: https://openrouter.ai/docs/guides/routing/model-variants/free .

Plano operacional: até2 sessões explícitas com modelo fixo por tarefa e worktrees distintos, integração serial depois de revisão/testes. Nemotron3Ultra permanece executor estável. Auxiliares só entram após teste de resposta/edição e confirmação de rota gratuita. Sem mudança contínua de defaultglobal, cadeias cegas de fallback, fila infinita de retries ou chamadas nativas. Papel de revisão usa read-only; implementação usa workspace-write. Encadeamento interno de agentes desativado nestas sessões para conter concorrência e deixar o modelo real auditável. O parser de configuração local do Codex0.167.0 aceitou agents.enabled=false e max_concurrent_threads_per_session=1 no comando debugmodels sem inferência. Isso valida configuração, não prova execução interna de subagentes por provedor.

O esquema atual expõe papéis com config_file e default_subagent_model, mas o suporte de cada camada/provedor precisa ser testado. Não prometer que uma configuração de papel comprovou multi-provedor interno. Fontes: https://github.com/openai/codex/blob/main/codex-rs/core/config.schema.json e https://github.com/openai/codex/issues/14039 .

## Revisao de Volume Profile e diagnostico - 07/11,15:30

T101 Nemotron criou modulo/testes mas encerrou sem rodar a suite. Revisao achou
5 fixtures incorretas e validacao numerica incompleta. O modulo foi refeito pelo
revisor: None/bool/string, metadados temporais, overflow de soma, resolucao float,
conservacao e faixa estreita nao colapsada.46 testes focados e1222 integrados
passaram apos merge serial. Nao prova qualidade do modelo sem revisao.

T102 Kilo North Mini respondeu texto mas falhou em tool calling com argumentos
JSON invalidos/HTTP400. Gerou somente arquivoHelloWorld fora de escopo, preservado
em temporario antes da remocao do worktree. A correcao de handshake foi feita
pelo revisor,12 casos novos. Kilo nao e fallback automatico de desenvolvimento.
Outras rotas com texto200 ainda nao tem compatibilidade de ferramentas provada.
Codex nativo permaneceu pausado, sem nova chamada de inferencia.

## 07/11,15:52 - provas e limites novos

T106Groq gpt-oss20b executou uma leitura de arquivo por toolcall, mas a
solicitacao seguinte ultrapassou8kTPM (9468solicitados), retornou413e encerrou.
Sem retry/upgrade. Nao e uma revisao concluida nem avaliacao de qualidade.
Groq fica manual no instalador; catalogo9rotas preservado. Rotas alternativas
textuais ainda nao demonstram estabilidade em sessoes longas de desenvolvimento.
T105Nemotronauditoria sugeriu policy temporal nao ancorada no contrato e alegou
falsamente ausencia de teste de isolamentoBinance; test65ja cobre isso. Nao
aplicar sugestoes de auditor sem ler o produto/testes. Revisao direta achou
