# Limites, fonteR_100 e versao daAPI

Initial documentation checkpoint: 2026-11-07 16:33 BRT. Subsequent approved
one-shot results are recorded chronologically below. The 19:00 wake was canceled;
there is no scheduled API retry or active stream.

## Limites e bloqueio

https://developers.deriv.com/docs/websockets
https://developers.deriv.com/docs/frequently-asked-questions
Limites de requests podem mudar; documentos recomendam server_status e campo
api_call_limits para valor atual. Nao foi consultado neste checkpoint. Nao foi
encontrado limite numerico estatico verificavel para handshakes/conexoes porIP.
Ausencia de numero na pagina NAO equivale a ilimitado ou riscozero.

https://trade.deriv.com/terms-and-conditions/trading-terms
Secao5.2 permite bloqueioIP, desconexao e suspensao por excesso de recursos,
trafego e redistribuicao dofeed. HTTP520naoprova que esse bloqueio ocorreu,
nem prova rate-limit; nao atribuir causa sem evidencia.

Sessao fecha apos2min de inatividade segundo docslegadas. Exemplo ping30s
mantem conexao aberta; nao e limite permitido para repetirhandshake. Preferir
assinatura persistente e backofflimitado/circuitbreaker quando escopo aprovado,
nao tentativascontinuas. Challenge/rate-limitpara, semproxiesoumudancaIP.

## Atualizacao de interface oficial

https://developers.deriv.com/docs/examples/
Exemploatual conecta publico a:
wss://api.derivws.com/trading/v1/options/ws/public

https://developers.deriv.com/docs/workflows
Publico dispensa autenticacao para dados de mercado; autenticado utiliza URL
OTP de ambienteDEMO/real. AppIDslegados nao funcionam com as novasAPIs.
Isso nao significa que o520legado foi causado porAppID, nem autoriza criar
conta/AppID/token/pedirscopeTrade ou tentar endpoints em sequencia.

O projeto e a pagina/websockets ainda referenciam v3legado; a documentacao
contém geracoes diferentes. Selecionar explicitamente interface e validar
schemas antes de integrar. Token nao corrige handshake publico. Nao migrar
protocolocompra/authorizev3 para novaAPI por troca de URLapenas.

## Alternativas de fonte

https://trade.deriv.com/markets/derived-indices/synthetic-indices
R_100 e instrumento da familia sintetica exclusivaDeriv, geradaalgoritmicamente.
Nao foi encontrada fonte independente gratuita com permissao/proveniencia
esse ativo. DTrader/SmartTrader/CSV sao superficies da mesmaorigem, nao fontes
independentes. Sitebotterceiro nao foi aprovado como dado permitido/confiavel.

DOMdografico realnaoexpoeOHLC: teste do host ja refutou DOM-only. Reservabrowser
nao transformaCanvas em API. OCRsomenteauditoria. Dadosfabricados so testamcodigo.

## T124: uma tentativa autorizada AGORA,07/11,16:35

O dono antecipou o teste para agora. Wake 19h foi cancelado antesdaacao.
Endpointpublicoatual wss://api.derivws.com/trading/v1/options/ws/public obteve
HTTP101em0.402s,UTC19:35:06.645561. UMhandshake,proxyNone,semapp_id/token,
nenhumpayload/ping/retry/fallback/ordem. Servercloudflare,CF-Ray
 a56ec77b4a0a6c9a-SEA. Conexao fechada limpa aposdiagnostico.

Isso prova handshake desseendpointnestaorigem/horario, NAO dadosR_100/coletorPC,
APIlegadaconsertada,ausenciaderatelimit,stream24/7ouordensprontas. A leitura
publica minima aguarda escopo da nova conexao, pois essahandshakejaencerrou.
Nao alegar que chamada futura seria a mesma tentativa. Semnovoportunidades
repetidas automaticas. Diagnosticoisoladomais3testesoffline,semalterarclientlegado.

## Pedido publico unico,16:38:16BRT: schema contraditorio

Nova conexao/pedido autorizados especificamente pelo operador. Uma conexao
HTTP101,umpedido,count3,R_100,granularity60,stylecandles,endlatest,req_id1,
subscribe0,adjust_start_time0,semtoken/proxy/ping/retry.0.424s. APIrespondeu
InputValidationFailed:adjust_start_time,subscribe. Semcandles;parou semreenviar.

Fonte lida antes:
https://developers.deriv.com/migration/ticks-history/
Diz explicitamente0aceito nosdoiscampos. Outra paginaoficial:
https://developers.deriv.com/comparison/ticks-history/
Mantem exemploscom1/dizsomentecontagemdefaultmudou. A resposta real recusou0.
Nao insistirbaseadonaautoridadedapagina. Prepararrequestminimalistaomitindo
ambos opcionais (subscriptiondefaultdesligadaaverificar), comtesteoffline;
qualquernovaleiturarealprecisadeescopoespecifico,nao"retrydecorrecao"automatico.

Endpointatualfunciona parahandshake,protocolorequestaindanaovalidado. Nenhum
collectorWindowsfoialterado/ativado; manterintegracaoaindaNAOprontanosstatus.

## Current public read confirmed, 2026-11-07 19:42:33 UTC

A separately approved connection and single minimal request succeeded:
`{"ticks_history":"R_100","count":3,"end":"latest","style":"candles","granularity":60,"req_id":1}`.
The connection was closed after that one response. Total elapsed: 0.474 seconds;
this is not a measured continuous-feed latency. No token, order, retry or legacy
fallback was used. The previously rejected optional flags were omitted.

Response fields: `msg_type=candles`, `req_id=1`, matching `echo_req`,
`pip_size=2.0`, and three OHLC records with integer UTC opening epochs.
Two records were closed; the 19:42 UTC candle was still open and is excluded.
Public source evidence is retained in
`tests/fixtures/public_market/r100_current_public_20261107.json`.
It contains no account information or credentials.

`engine/data/current_public_contract.py` preserves the current endpoint and
bounded request independently from the legacy trading client. It validates
correlation, all request fields in the required echo, shape, size, timestamps and OHLC before
returning closed candles. It performs no network operation and is not activated
by the runtime or PC collector. Offline fixture replay does not contact Deriv.

These candles support historical features and explicitly labeled OHLC proxy
analysis. They do not establish continuous streaming, tick-level entry/expiry,
contract availability, payout, broker settlement, model calibration or profit.
The existing strict paper Rise/Fall evaluator still requires exact spot evidence;
closed OHLC is not substituted for entry or expiration. Any streaming activation
needs its own bounded operational scope and permission. No automatic reconnect
policy or periodic polling was added.


Independent review T127 identified incomplete echo checks. Hardened the parser to
require an echo and match every request field with exact types. Missing echo is
rejected rather than attributing symbol by correlation alone. Other suggestions
were declined: configuration already locks endpoint and granularity; settlement
must remain false, never derived from an untrusted hypothetical response field.
