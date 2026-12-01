# Coleta continua somente-leitura: desenho pendente de liberacao

Data: 07/11/2026. Nao e autorizacao de instalar, iniciar servico ou coletar em loop.

## Etapa atual e gates

O caminho escolhido e uma exportacao manual do DTrader, R_100, candle de 1 minuto,
pela host. O arquivo ainda precisa chegar e ser validado. Um CSV valido
comprova a rota de exportacao, nao corrige nem comprova o handshake WebSocket.
O diagnostico PC e o unico comparativo autorizado no Codespace retornaram HTTP520.

Antes da etapa 2: validar arquivo real e sua proveniencia; distinguir exportacao
manual de conectividade do coletor; confirmar com o dono o escopo da coleta
continua e como o software vai receber dados. Nao escolher nova fonte, intervalo
de consulta, execucao continua ou instalacao em nome dele.

## Desenho proposto, nao implementacao liberada

- Processo local leve e somente-leitura, iniciado manualmente. PC ligado nao
  implica programa iniciado com Windows. Nao instalar segundo software pesado.
- Um coletor e uma fila local de candles fechados; o motor consome o mesmo
  contrato de dados, sem dois processos duplicando coleta.
- CSV manual e uma entrada separada. Importacao de arquivo nao e feed continuo.
  Adaptador so depois de conferir cabecalho, formato e timezone do CSV real.
- Chave de identidade: fonte, classe do ativo, simbolo exato, granularidade,
  epoch de abertura UTC. R_100 nao e 1HZ100V nem EURUSD. Nunca renomear um no outro.
- Validar finitos, OHLC, duplicatas, ordem, gaps e fechamento antes da publicacao.
  Nao preencher gaps com candles inventados; registrar integridade e origem.
- Gravar transacao atomica e proveniencia, sem senha/token. Retomada idempotente
  pelo ultimo candle fechado confirmado, nao pela ultima linha parcial.
- Estados visiveis: parado, conectando, coletando, atrasado, bloqueado. Dados
  atrasados nao podem aparecer como mercado fechado nem feed saudavel.
- Backoff e circuit breaker sao desenho futuro. Cadencia/limites devem seguir
  a fonte oficial e o escopo aprovado. Os testes atuais continuam sem retry.
- Guarda de recursos, log rotativo e botao Parar. Medir no Windows real antes
  de prometer consumo; manter trabalho normal da empresa. Sem scan de rede,
  leitura de outras pastas, OCR, modelos locais, start automatico ou exclusoes.
- Nenhum authorize, buy, deposito, saque, executor de ordens ou calibracao.

## Contrato com o software final

O backend deve receber candles validados pela mesma interface offline atual,
conservar fonte/classe/UTC e expor estado de frescor. Painel e modelos nao
precisam rodar no PC do host. Local e nuvem desacoplados: feed indisponivel
pausa analise dependente de dados atuais, sem inventar previsoes nem executar.

Pendencias de produto: escolher explicitamente lista de ativos, cadencia, local
de armazenamento, transporte, limite de retencao e comportamento de retomada.
Arquivos locais antigos T41/T100 nao estao automaticamente aprovados por este
plano. Ver `pc-readonly-capture.md` e `arquitetura-nuvem-local.md` para limites
ja conhecidos; requisitos antigos mais amplos nao ampliam a autorizacao atual.

## Escopo candidato da etapa2, para confirmacao apos testeDOM

Nao e "ligado para sempre" como garantia. Sessao expira, PC/rede/site/host
podem cair. Proposta operacional: um processo manual, um simboloR_100,
sem ordens, sem outros ativos, sem modelos locais e sem leitura de dados de
conta. Somente se o teste provar um caminho permitido com campos suficientes.

- Entrada: eventos estruturados permitidos, de preferenciaAPI. DOMsecomprovado
  tem cadencia a definir explicitamente, nunca loop de screenshot. Mudanca de
  simbolo/intervalo/desconexao invalida feed; nao continuar com identidade antiga.
- Alvo de consumo: processo coletor<=150MiBideal/300MiBalvo e CPUtotalmedia<5%.
  Browser e filhos contam no consumo observado do sistema, nao esconder seu custo.
  Guarda ja existente de500MiB/50% sustentada e emergencia do coletor, nao
  promessa de teto instantaneo nem permissao para atrapalhar a empresa.
- Disco proposto: spool50MiB e logs10MiB rotativos, total60MiB de dados do
  coletor. Ao atingir limite, parar ingestao e sinalizar fila cheia, sem apagar
  dado confirmado ou ampliar indefinidamente. Politica de descarte precisa
  decisao explicita; sem exclusoes fora da propria area do projeto.
- Envio: HTTPSoutbound com ACK, autenticao do projeto, lotes pequenos e
  idempotentes. Enviar candle fechado apos validacao; ticks so se necessarios
  a avaliacao e cobertos pelo escopo, com limites proprios antes de ativar.
- Parada: botao/arquivo de controle do projeto, cancelamento cooperativo,
  flushatomico do buffer, timeoutdeencerramento e statusparado. Semataroutros
  processos, sem reinicio pesado emloop, semauto-startWindows.
- Erro/challenge/captchalimitacao: parar imediatamente e relatar. Retomada
  manual depois de corrigir causa. Desconexao nao muda origem/IP/identidade.
- Antes de liberar: verificar rota autentica, medir consumo real noPC e
  confirmar com o dono cadencia, limites, endpoint e periodo inicial de teste.

Campos/proveniencia incompletos significam etapa2bloqueada. Essa proposta nao
solta modelo/agente para criar paper de segundos comOHLCde minuto.
