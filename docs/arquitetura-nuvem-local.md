# Arquitetura nuvem + local (plano, 06/11)

Decisões do dono (06/11, áudios) e pesquisa de hospedagem
grátis verificada nas fontes oficiais no mesmo dia.

## Decisões do dono

1. O PC da empresa **pode ficar ligado 24/7**. CORREÇÃO (12:54): o
   programa local **NÃO inicia junto com o PC** - é um **.exe manual**,
   aberto pelo dono com duplo clique, como qualquer programa. Sem
   auto-start. Enquanto aberto, **reconexão automática com backoff**; o
   motor na nuvem deve **tolerar a ponte offline sem falhar** (pausa de
   coleta/operações até a ponte voltar).
2. É PC de escritório, **sem GPU e com CPU modesta**, usado ao mesmo tempo
   para planilhas e softwares da empresa → o programa local precisa ser o
   **mais leve possível** (baixa RAM/CPU, prioridade baixa, sem atrapalhar
   o uso).
3. Futuro **app mobile**: celular de entrada, **só como painel**.
4. Estratégia: **o máximo na nuvem grátis validada** (Render + Turso);
   local só a **ponte Deriv**; nada pesado é transferido para esse PC;

PC informado em 06/11 às 15:55: Windows 64-bit x64, Intel Core i3-7100
3,90GHz (2 núcleos/4 threads), 8GB DDR3 (7,89GB utilizáveis), Intel HD 630,
SSD de 224GB com aproximadamente 94GB livres. O usuário precisa trabalhar
normalmente com o Omni Day Trade aberto. Teto absoluto solicitado: nunca mais
da metade dos recursos. RAM: usar 3,5GB como corte conservador abaixo da
metade utilizável; CPU: no máximo 50% da capacidade total da máquina.
Isso é teto de emergência, NÃO orçamento normal da ponte.

## Pesquisa de hospedagem grátis (fontes oficiais, 06/11)

Nada grátis é "infinito": todo compute grátis tem cota de horas, dorme por
inatividade ou pede cartão.

- **Render free** (render.com/docs/free): 512MB RAM, 750 horas/mês
  (mês = 744h: dá exato para UM serviço 24/7, sem folga), dorme após 15
  min sem tráfego (precisa de ping externo, ex. cron-job.org), disco
  efêmero (SQLite local se perde em redeploy → banco externo), 100GB/mês
  de banda. Cobra por hora de instância ligada, não por requisição.
- **Turso free** (turso.tech/pricing): sem cartão; 5GB de armazenamento +
  cotas mensais de linhas lidas/escritas (altas, ~1 bi leituras). SQLite
  nativo → migração mínima do `storage/db.py`.
- **Neon free** (neon.com/faqs/free-plan-limits-and-quotas): 1GB storage
  por projeto, 100 CU-horas de compute (hiberna sozinho), 5GB transfer.
  Alternativa Postgres.
- **Fora do escopo (pedem cartão ou ficaram pagos):** Koyeb (pré-autorização
  US$ 29), Fly.io, Oracle Always Free (o melhor tecnicamente - cota ARM a verificar no Console; documentação de 06/11 informa 2 OCPUs/
  12GB equivalentes, sem garantia de capacidade ou permanência - mas exige cartão no cadastro), HF Spaces (Docker/Gradio
  virou pago; só estáticos e 2 Spaces ZeroGPU seguem grátis).

## Volume de dados estimado

- Ticks Deriv (~1 a cada 2s por símbolo, 3 símbolos): ~130 mil/dia ≈
  10MB/dia ≈ 300MB/mês bruto.
- Com retenção (ticks 7-14 dias, depois apaga; candles 1min + journal para
  sempre, ~1-2MB/dia): estado estável ~150-300MB → cabe no Turso 5GB com
  folga.

## O que roda onde (arquitetura alvo)

- **Nuvem grátis (Render + Turso):** motor (orquestrador, votos, executor
  via ponte), painel PWA, banco. ~150-300MB RAM → cabe nos 512MB.
- **PC da empresa (local, mínimo):** ponte Deriv (WebSocket ticks +
  relay de ordens) sem motor completo nem jobs pesados.
  o modelo exige no mínimo 4-8GB RAM em CPU (fonte: system_requirements
  idem, como jobs pontuais.
- **Agentes LLM:** processamento na API externa (NVIDIA NIM via fcc +
  fallback) → quase zero recurso local.
- **Celular:** apenas painel (PWA).

## Metas de consumo no PC e critérios de liberação

- RAM alvo da ponte: **≤ 300MB** (ideal ≤ 150MB; processo Python único).
- CPU: **< 5% em média**; picos curtos só durante reconexão.
- Prioridade: **abaixo do normal** (Windows: BelowNormal; Linux: nice 10+).
- Início: **manual, duplo clique no .exe** - SEM auto-start (correção do
  dono,). Enquanto aberto, restart automático em crash.
- Reconexão: backoff exponencial; estado retomado do SQLite/outbox local.
- Tolerância: o motor na nuvem segue operante (coleta pausada) com a
  ponte offline; nenhum componente pode falhar por ela cair.
- Disco: logs rotativos (≤ 100MB), banco local só da ponte (pequeno).
- Regra dura da empresa (já registrada neste doc e no AGENTS.md):
  fazer SOMENTE o necessário para o Omni Day Trade; proibido vasculhar rede,
  pastas e dispositivos da empresa.

## Pendências (plano, não implementação)

- Build Windows x64 mínimo e medição real de RAM/CPU/tamanho ainda pendentes.
- Especificar o relay PC↔nuvem (auth, outbox transacional, reconciliação
  com `portfolio`) - ver "Fase 2" em `docs/operacao-local.md`.
- Definir retenção exata de ticks e rotina de compactação no Turso.


## Guarda de recursos e pacote Windows (requisito, ainda não implementado)

- Alvo permanece RAM <=300MB, ideal <=150MB, CPU média <5%, prioridade
  backtests, pandas/numba e compilação também ficam fora do processo local.
- A ponte deve ter build separado com apenas sua árvore de imports. Inspeção
  inicial: DerivClient, modelos e configuração não exigem numba/pandas.
  Não incluir requirements.txt inteiro. Remover imports acidentais de
  dependências não declaradas (ex.: aiohttp no rascunho da ponte).
- Tamanho do .exe, compatibilidade das wheels x64 e consumo real NÃO
  comprovados: medir no build Windows e teste real antes de liberar.
  Numba não deve ser requisito do .exe mínimo; não prometer tamanho antes
  do build. Objetivo de pacote/disco: mínimo necessário, com tamanho medido.
- Implementar supervisão fail-closed e limite de memória no Windows,
  preferencialmente Job Object via ctypes, sem dependência nova. Avaliar
  hard cap de CPU total, considerando todos os processos/filhos, não apenas
  amostragem. Medir CPU normalizada pela capacidade total da máquina.
- Amostragem é proteção auxiliar: NÃO garante teto instantâneo. Sem
  hard cap verificável, informar a limitação e não alegar garantia absoluta.
  Ao limite de emergência ou falha da guarda: bloquear novas ordens,
  registrar motivo sem segredos, encerrar processo sob supervisão e deixar
  nuvem em modo ponte offline. Retomada manual, sem loop de restart pesado.
- Validar que o encerramento não duplica ordens e que portfolio/outbox
  reconciliam na retomada. Nenhuma instalação ou teste no PC antes do
  fechamento do back end e combinação com o dono.


## Correção de pesquisa e requisito de produto - 06/11 16:03

remover nem substituir silenciosamente. Ambos ficam fora do PC; fallback
estatístico é apenas segurança durante indisponibilidade, não substituto.
Integração efetiva e política de frescor/falha precisam validação no código:
requisito de produto não prova que a integração completa já exista.

pequeno (~800MB pesos), recomendando máquina de 4-8GB. Isso NÃO é requisito
~1,32GB por cálculo, não RAM total. Não há benchmark do i3 alvo. A afirmação
poderia ser candidato a experimento futuro limitado, mas não muda a escolha
atual 3.0 externo e não autoriza instalar modelo no PC.

LLM + Zep, não um simples backtest nem um modelo com GPU local obrigatória.
README alerta alto consumo e sugere menos de 40 rodadas; não publica mínimo
RAM/CPU. Não confundir mínimos publicados por forks com o projeto original.

30h ou mais conforme demanda. HF Spaces atualmente exige plano pago para
criar Gradio/Docker, com exceção ZeroGPU elegível; Static grátis não executa
modelo. Oracle A1: documentação atual 1500 OCPU-h/9000GB-h por mês, equivalente
a 2 OCPUs/12GB; capacidade pode faltar e instância ociosa ser retomada. Não
migrar sem novo sinal. Valores anteriores 4/24GB não são base atual segura.


Licença consultada integralmente: não comercial E não produção, limitada a
teste/avaliação/pesquisa. Exclui uso em produção e interações com end users;
proíbe distribuição do modelo ou derivados. Estar em conta demo não elimina
essas restrições. Manter experimentação permitida, não embutir pesos/derivados
no .exe e revisar enquadramento antes de liberar uso rotineiro. Autorização
do dono não substitui licença do titular. Serviço Google autorizado pode ter
termos próprios, sem presumir gratuidade. NÃO remover o componente por isso:
resolver a forma permitida de uso e registrar o bloqueio de liberação.

Fontes oficiais verificadas:
- https://www.kaggle.com/docs/efficient-gpu-usage
- https://huggingface.co/docs/hub/spaces-overview
- https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm

## Operação aprovada em 06/11 16:16 - sem keep-alive artificial

- Render: requisição necessária da ponte abre o serviço sob demanda;
  aguardar saúde com timeout/backoff, mantendo estado indisponível até
  pronto. Mensagens WSS reais contam como atividade. Não criar ping vazio
  para driblar suspensão, nem usar /robots.txt para acordar.
  fila, duração e ociosidade. Sem clique simulado, loop de atividade falsa,
  keep-alive ou servidor permanente mascarado de notebook. Uma requisição
  da ponte não reinicia automaticamente runtime encerrado de notebook.
- Oracle: reclaim por ociosidade não é sleep HTTP; não fabricar carga para
  evitar política. Nada de migração sem novo sinal.
- Preferir conexão/loop da ponte já necessários, sem processo pesado novo.
  Consumo incremental ainda não medido. Resultados externos ausentes ou
  vencidos permanecem explícitos, não viram dado fresco por cold start.
- Viabilidade grátis dos dois modelos (T58) vem antes de aprofundar
  integração/deploy: teste real medido e repetível, sem cartão/cobrança.

https://www.kaggle.com/aup , https://www.kaggle.com/docs/notebooks ,
https://render.com/docs/free ,
https://render.com/changelog/free-web-services-now-remain-active-while-receiving-websocket-messages ,
https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm .

## Escopo dos modelos - 06/11 16:18

Uso exclusivo: análise de mercado para opções binárias Deriv DEMO.
públicas econômicas, não tarefas gerais nem dados da empresa/pessoas.
Saídas em contrato validado com origem/frescor/ativo/horizonte; sem poder
executar ordem, alterar risco, acessar credenciais ou gastar dinheiro.
Estatísticas de consumo/custo e stake demo não autorizam pagamento real.

e CSV. T57 deve acrescentar task_scope explícito, allowlist e testes de
rejeição. Integração efetiva e delimitador completo ainda pendentes, não
confundir plano com recurso pronto. Texto livre não admite garantia de
filtro semântico perfeito; nunca é tratado como instrução executável.

### Correção de escopo do dono - 06/11

O escopo é MERCADO COMO UM TODO relacionado ao projeto: ativos, macro,
notícias econômicas, gráficos/dados numéricos, indicadores e cenários.
Substitui a formulação estrita anterior. Fontes/ativos de análise devem ser
recebe séries numéricas; não afirmar que lê notícia/texto ou imagem de
outro mercado não autoriza operar outro ativo. Saída continua dado, nunca
comando; risco, credenciais, gasto e execução demo continuam protegidos.
T57 ajustada antes de implementação aprovada.

### Simplificação aprovada 06/11 16:43 (substitui Job Object acima)

O dono aprovou prioridade baixa e autovigilância simples no lugar de
limite do sistema Windows: corte amostrado em 500MiB de RAM e CPU total
sustentada alta (escolha técnica: 50% por10s, polling1s), com bloqueio de
novas ordens/encerramento seguro, sem restart automático. Alvo normal
<=300MiB e <5% CPU permanece. Teto de metade dos recursos permanece como
regra do produto, mas vigilância NÃO garante teto instantâneo: pode haver
pico ou atraso entre amostras. Medição real no PC dele antes de deixar
ligado é critério de liberação. Não declarar guarda implementada/validada
até testes e integração no entrypoint. Build/tamanho ainda pendentes.


