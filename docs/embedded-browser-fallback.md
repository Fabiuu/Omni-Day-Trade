# Navegador interno de reserva, nao ativado

07/11/2026. API continua principal. Modulo de reserva e requisito de produto,
nao garantia de acesso permitido nem correcao do520. Nao foi criada GUI/login,
instalado runtime ou aberto navegador por este trabalho. Ordens permanecem fora.

## Fronteira implementada offline (T117)

`engine/relay/browser_fallback_guard.py` valida apenas snapshots de mercado
normalizados, com schema fechado. Desabilitado por padrao; layout e limites de
idade exigem parametros explicitos. SimboloR_100/60s, contaDEMO declarada pelo
adaptador, OHLC/epoch/tempo da fonte/recebimento/local coerentes e finitos.
Mudanca de formato/ativo, dado velho/futuro, relogio voltando ou challenge
bloqueiam, removem amostra anterior e travam recuperacao silenciosa.

Esse guard NAO autentica a conta sozinho. `account_mode=demo` recebido e dado
para validacao, nao prova de identidade. O adaptador real ainda precisa
verificar a origem oficial e identidade de conta de forma suportada, sem
confiar em texto arbitrario ou rotular conta real comoDEMO. Nem token de
sessao nem DOMbruto entram no guard, fila ou log. Nenhum metodo de ordem/login
/restart e exposto. Testes usam somentefixtures sem rede.

Tempo da fonte e obrigatorio: relogio da captura/heartbeat sozinho nao torna
preco antigo fresco. Preco igual ao anterior nao prova congelamento (pode ser
um tick legitimo). Sem timestamp verificavel da fonte, nao dizer "ao vivo".
Candleaberto e marcado separado, nunca publicado como fechado prematuramente.

## Arquitetura de reserva futura

- Casca desktopWindows com navegador mantido pelo fornecedor. Escolha: WebView2Evergreen, uma unica superficie, reusando runtime existente
  quando presente; nao declarar disponibilidade noPC sem verificar. Nao puxar
  runtime/pacote pesado ou escolherengine por suposicao. BuildWindows e medida
  de consumo ainda pendentes. Navegador deve ser atualizavel e sem plugins extras.
- Login pertence a pagina oficialHTTPSdentro da janela do app. O usuario digita
  diretamente ali; nao fazer formulario nosso, interceptar teclas, copiar senha,
  requestbody, cookies ou headers. Sem registrar URLcomtoken ou capturatelalogin.
- Sessao em perfil dedicado do projeto com protecao doOS, separada do navegador
  de trabalho. Armazenamento/limpeza seguro precisa implementacao e teste; nao
  prometer criptografia ou seguranca antes de provar. Nada de copiar perfil
  geral ou ler cofre do navegador.
- Originallowlist oficial, navegações externas/challenges param o modoautomatico.
  MFA/CAPTCHA/login exp irado ficam com usuario na janela visivel, nunca resolucao
  oculta. "Invisivel" so apos sessao pronta e permissao clara, nao bypass.
- Adaptador somente-leitura separado da GUI, com contrato versionado e testes
  antes de habilitar. Mudou o layout? Parar e alertar. Nao autoescolher seletor
  parecido, novo simbolo ou campo de preco para tentar continuar.
- APIe navegador nao publicam duas fontes como uma so. Deduplicar por origem,
  classe/produto/ativo/intervalo/epoch e comparar explicitamente. Divergencia
  bloqueia, nao escolher silenciosamente a fonte conveniente.

## Resiliencia e retomada

Mitigavel: detectar esquema/seletores/campos ausentes, conta/ativo incorretos,
feed atrasado, gaps, reinicio e desconexao. Manterultimoestado com data clara,
alerta sanitizado e fila limitada. Motorpaper/execucao dependente para quando
feedestiverindisponivel. Nao existe garantia "nao cai/nunca atrasa/nunca quebra".
Nao mitigavel por contrato local: mudanca incompatível daDeriv, perda da rede,
site fora do ar, PCdesligado, expiracao da sessao, challenge ou restricao de uso.

Reconexao/reinicioautomatico e plano futuro, nao comportamento desteguard.
Somente falha transitoria conhecida pode motivar retomada limitada combackoff,
com contador/circuitbreaker e orcamento de recursos. Proposta para aprovacao:
no maximo3retomadas em5min, sem novaordem, sem repeticaologin. Mudancalayout,
conta naoDEMO, challenge ou falta de fonte temporal exigem revisao humana e
ficam travadas, nao provocam restart emloop. Toda retomada reinicia verificacoes
antesdeaceitar dado. Nao copiar cookie nem trocar rede/IP/endpoints.

## Testes e gates de entrega

Fixturesoffline: campos faltando/extra, tokens extrasrejeitados,formatomudado,
R_100vs1HZ100V/forex,60vs300,bool/NaN/Inf/precoOHLCinvalido,UTCexplicito,
fontefutura/velha/foraordem,relogiolocalvoltando,candleaberto,parada/challenge.

Ainda faltamGUIreal,inspecaovisual,paginaautentica,loginpelousuario,engineWindows,
perfil/segredos,medicaoCPU/RAMbrowser+filhos,tratamentoinvisivel/visivel,retomada
limitada/alerta e adaptercontratado permitido. Ordensbrowser nao implementadas;
travasDEMO/risco/kill-switch/aviso e permissao especifica sao gates separados.

A aceitacao de riscos pelo dono nao licencia violar restricao tecnica ou
contratual. Sem contornar controles e sem contatarDeriv como solicitado.
Referencias: `live-ingestion-options.md`, `continuous-readonly-collector-plan.md`.


FontesMicrosoftlidas para escolhaWebView2Evergreen:
- https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/evergreen-vs-fixed-version
- https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution
- https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/performance

Evergreencompartilha runtime e recebe atualizacoesautomaticas, semempacotar
Chromiumcompleto conosco. Ainda usaengineEdge/Chromiummultiprocesso; DTrader
continua tendo custo de renderizacao. Se runtimeausente, parar e pedir aprovacao,
nao instalar automaticamente. Perfil dedicado, nunca compartilhar user-datafolder
com navegador de trabalho mesmo se isso pudesse economizar memoria.

## Coleta e envio no proprio aplicativo,16:23

WebView2 e somente a casca. O modulo de coleta do app, fila local limitada e
transporteHTTPSoutbound devem ser separados da tela e usar o contrato de mercado
validado, sem acesso a senha/sessao. Envio automatico e objetivo de produto,
nao funcionalidade ja ligada. Nao pedir ao dono que copie CSV no fluxo continuo.

O site embutido pode continuar desenhando emCanvas e sem expor OHLC/UTC emDOM.
Por isso a simples escolhaWebView2 nao prova acesso estruturado nem baixo delay.
Adapterpermitido e gate: sem ele, marcar indisponivel e parar, nao cair emOCR
silenciosamente. A provaDOMdo host ainda nao foi entregue neste checkpoint.
Nao transformarautorizacao de desenhar/app em ativacao do feed ou ordens.

Conta real pode ser capacidade futura, nunca ativa por este escopo. Estado
real/naoverificado continua bloqueado. Remover travas exigiria pedido claro
futuro do dono e gate separado, nao apenas "software deve suportar real".
