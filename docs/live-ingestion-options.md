# Historico e ingestao ao vivo: opcoes e primeiro teste proposto

Pesquisa07/11/2026. Desenho, nao autorizacao de executar. Nenhuma instalacao,
captura de frames, OCR continuo ou nova tentativa de handshake nesta etapa.
Nao contactar suporte, conforme escolha do dono.

## Resposta e recomendacao

O software pode tecnicamente consumir dados estruturados de um navegador, mas
site aberto nao garante interface de dados exportavel, latencia ou permissao.
A menor latencia esperada vem de eventos estruturados da fonte, nao OCR. Ordem
preferida: API oficial suportada; se os termos cobrirem, eventos de mercado ja
recebidos pelo navegador; valores expostos no DOM; tela/OCR apenas auditoria.
Nao prometer "zero delay" nem igualar latencia a frequencia do tick. Medir.

CSV entrega historico/contexto. Feed ao vivo entrega eventos novos, atualiza um
candle aberto e publica candle fechado apos fronteira temporal confirmada. Sao
entradas separadas, com proveniencia distinta e reconciliacao de gaps. Nao
consultar o CSV repetidamente como se virasse cotacao ao vivo.

## Opcoes por fidelidade, com limites

| Opcao | Fidelidade e atraso esperados, ainda nao medidos | Risco e uso |
| --- | --- | --- |
| API oficial documentada | Melhor contrato de dados e timestamps; assinatura push em vez de polling | Preferida quando disponivel. Hoje dois diagnosticos520; nova tentativa unica so com aprovacao especifica, nao loop |
| Mensagens de mercado recebidas no navegador | Dados estruturados antes da renderizacao, potencialmente baixo atraso adicional | Condicionada aos termos e permissoes do navegador. Nao copiar cookies/tokens, nao enviar frames, nao trocar endpoints para contornar520, nao inspecionar trafego de outros sites |
| DOM/valores do grafico | Texto de preco/OHLC/timestamp pode existir; renderizacao e UI adicionam atraso e fragilidade | Verificar que os campos realmente estao expostos. Canvas desenhado nao e DOM de candles. Estado interno React nao e API publica |
| Tela/OCR | Pode confirmar o que a pessoa ve, mas perde precisao, ticks e timestamps | Mais CPU, erros de decimal e candle selecionado, zoom/foco/minimizacao. Nao usar para liquidacao/treino confiavel sem validacao independente |
| Aplicativo oficial | Nao e fonte separada por si so | DTrader e oficialmente web; nao precisa app. MT5/cTrader sao produtosCFD, nao substitutos da cotacao/resultadoOptions Rise/Fall. Nao instalar para resolver problema errado |

SmartCharts oficial recebe getQuotes/subscribeQuotes do aplicativo hospedeiro;
o proprio grafico nao garante endpoint externo publico ou exportador continuo.
Nao extrair ou modificar codigo interno da sessao para fabricar uma interface.

## Termos e privacidade: pendencia material

Termos gerais16.3.1-16.3.4 restringem engenharia reversa (excecao para codigo
aberto), copiar/modificar material e contornar limitacoes.16.5/16.6 tratam
copia/distribuicao. Tradingterms5.2 inclui redistribuicao do feed e uso excessivo
entre causas de suspensao/bloqueio. A API e oferecida oficialmente para apps
customizados; isso nao e permissao geral para extrair sessoes autenticadas.

Nao encontrei autorizacao expressa para capturar e reaproveitar frames do site
como feed deste software. Acesso ao codigo aberto nao licencia automaticamente
o feed. Uso privado do dono para seu motor e diferente de redistribuir a
terceiros, mas nao foi possivel concluir o enquadramento juridico desta captura.
Aceitar um risco nao elimina restricao contratual ou autoriza contornar controle.
Por isso nao iniciar essa variante enquanto a base permitida estiver incerta.

O protocolo de diagnostico do Chrome expoe mensagens recebidas, mas pode expor
dados privados da conta na mesma conexao. Nao salvar HAR/trace completo, headers,
frames enviados, authorize, token, cookies, saldo ou detalhes pessoais. Se um
observador nao conseguir filtrar na origem e manter apenas schema de cotacao
permitida, abortar. Nenhuma porta de depuracao exposta na rede da empresa.

## Primeiro teste minimo proposto, aguardando confirmacao

1. Uma aba oficial DTraderDEMO, R_100/1m/candle, sem ordem e sem app adicional.
   Inspecao manual/DOM da propria pagina primeiro: confirmar simbolo, UTC e
   se OHLC existe em texto para um candle ja fechado. Sem globals internos,
   hooks, extensao, requests adicionais ou mudanca do fluxo do site.
2. Observar uma transicao de minuto por ate120segundos, somente se esse escopo
   e a frequencia forem confirmados. Nao chamar captura repetida rapida de
   "sem risco": pode gerar carga/alertas; parar em challenge/throttling.
3. Anotar somente dados publicos permitidos: campos disponiveis, UTC da fonte,
   hora local de observacao e se houve congelamento. Sem gravar tela da empresa.
   Resultado pode ser "DOM insuficiente". Nao improvisar OCR ou interceptacao.
4. So se houver base permitida para eventos estruturados, propor um segundo
   teste passivo de ate120s, sem nova assinatura, sem replay e sem envio de
   frames. Reduzir imediatamente a schema allowlist de mercadoR_100. Conferir
   ao menos dois candles fechados e comparar com exportacao/valores oficiais.
5. Publicar relatorio de completude/precisao/atraso e consumoWindows. Sem
   promessa de subsegundo antes da medicao. Browser/CDP timestamp e monotonic,
   nao UTC: calibrar contra relogio local e manter os dois; nao comparar direto.

Esse teste nao cobre estabilidade24/7, suspensao doPC, sessoes expiradas ou
mudanca de grafico. Nao ativa coletor continuo. Se a restricao dos termos
continuar sem solucao, ficar em exportacao historica e preparar API oficial,
sem contorno e sem suporte nao solicitado.

## Entrega segura do PC ao motor

Desenho futuro: fila local limitada, dados normalizados somente de mercado,
identidade fonte/classe/produto/simbolo/granularidade/epoch; conexao HTTPS de
saida autenticada com credencial propria do projeto. Nunca credencialDeriv,
cookie ou sessao de navegador. Credenciais sao guardadas no cofre, nao no repo.
Servidor valida schema, tamanho, ordem, duplicata e replay, responde ACK;
retomada idempotente, logs curtos e sem dados da conta. Nenhuma porta inbound
na empresa. Codespace pode dormir/ser migrado: buffer limitado + estado stale,
nao perda silenciosa ou crescimento infinito. Endpoint, identidade, custos e
retencao ainda precisam de verificacao antes de deploy. Nenhum tunel ativado.

## Fontes lidas

- https://trade.deriv.com/terms-and-conditions/general-terms-of-use
- https://trade.deriv.com/terms-and-conditions/trading-terms
- https://trade.deriv.com/trading-platforms/deriv-trader
- https://github.com/deriv-com/deriv-smartcharts
- https://api.deriv.com/docs/guides/about-the-deriv-api/
- https://developers.deriv.com/docs/frequently-asked-questions
- https://raw.githubusercontent.com/ChromeDevTools/devtools-protocol/master/json/browser_protocol.json
  Network.webSocketFrameReceived: mensagem recebida; timestampMonotonicTime;
  payloadDataUTF8 paraopcode1, base64 para binario. Capacidade nao e permissao.

## Produto final: autonomia sem janela do site, requisito07/11,16:11

Caminho principal e API oficial suportada, com conexao persistente do processo
local/servico, nao DTrader aberto. O usuario conecta a conta pelo fluxo oficial;
segredo/token fica no cofre, com privilegio minimo e verificacao de contaDEMO.
A escolha futura de auto-start e distinta de operar sem janela: ate alteracao
explicita, o requisito local continua inicio manual do programa.

O motor recebe feed validado, roda produtores/agentes fora doPCleve e executa
somente quando gates de dados/risco/identidade/produto e autorizacao estiverem
satisfeitos. Esta arquitetura nao liga executor nem solicita token agora.
OAuth/token e mecanismo de autenticacao, nao conserto de HTTP520 anterior ao
handshake. Nao criar credencial mais poderosa para tentar resolver conectividade.

Navegador embutido NAO e requisito da arquiteturaAPI e nao resolve520por si so.
Uma reserva de navegador seria opcional, desativada e somente se tecnicamente
suportada e permitida: ainda precisa sessao/renderizacao/recursos e manutencao;
"janela invisivel" nao transforma scraping em API. Nao automatizar credenciais,
CAPTCHA, identidade ou contornar controles. Sem caminho oficial verificavel,
nao prometer funcionamento24/7 sem supervisao nem construir essa reserva agora.

Se520persistir: motor permanece observacaooffline/paperhistorico, marca feed
indisponivel/stale, nao executa, nao reusa candleantigocomofresco. Guardar apenas
diagnostico sanitizado. Nova tentativa unica so nos limites autorizados; nada de
loop, mudanca de rede/IP/app_id ou endpoints para evitar bloqueios. A decisao de
nao contatar suporte e respeitada. Gate aberto continua gateaberto, nao aceite
silencioso de uma tecnica fragil para declarar produto pronto.

## Resultado do teste real do host,07/11,19:23-19:26GMT

Relato recebido pela coordenacao: DEMO/R_100/1m, observacao passiva. DOMexpoe
simbolo,tipo,intervalo,rotuloDemo e relogioGMT da pagina, mas NAO precoatual,
OHLC ou timestampsdecandle; grafico eCanvas e tooltip tambem nao e textoDOM.
Foi observada virada de minuto. Uma amostra visual de candlefechado:
19:18:00GMT,O542.07,H542.21,L541.81,C541.84. Isso e observacao visual isolada,
nao dataset importado nem feed estruturado validado.

CSV foi descrito com rotulos14:41-16:00 aparentando horario local, mas arquivo
original ainda nao foi entregue a este fluxo. Nao inferir offset comparando
faixas diferentes. GMTparaSaoPaulo(-03) corresponde a3horas, nao4. Diferença
relatada de aproximadamente4horas permanece inconsistente/naoconcluida.
Exigir mesmo candle emambasfontes,timezone/metadados e arquivo antesdeconverter.

Conclusao: rejeitar DOM-onlycomoentrada de OHLC. WebView2 nao muda esse fato:
embutir o mesmoCanvas nao cria campos. OCRsomenteauditoria, nao capturarcontrato
ou alimentar paper de segundos. CSVperiodico e historico emlotes, nao cumpre
objetivo de tempo-realbaixo-delay e nao devevirarloop semescopo.

Recomendacao: manterAPIWebSocketoficial como rota suportada a resolver com
novoescopo explicito e diagnostico limitado, nao repetir chamadas agora. Se
nenhum caminho oficialpermitido funcionar, declarar tempo-realbloqueado e
continuaroffline. Nao partir automaticamente para interceptacaoframes/hook,
engenhariareversa, mudanca deIP/endpointou token maispoderoso. Reservabrowser
continua desabilitada e nao deve ser vendida como conserto desteCanvas.
