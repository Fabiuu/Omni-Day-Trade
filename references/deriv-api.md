# API da Deriv — referência completa para o motor

**Verificado em 2026-11-05** contra a documentação oficial (https://developers.deriv.com/docs/) e os esquemas JSON oficiais de cada chamada (repositório deriv-com/deriv-api-docs, pasta `config/v3/`).
Observação de conectividade: um teste de conexão ao vivo feito de um datacenter em 2026-11-05 foi recusado pelo Cloudflare da Deriv (HTTP 520). Do PC residencial do dono a expectativa é funcionar; a tarefa 01 inclui autoteste. Não mude o endpoint por causa disso.

## 1. Conexão

- **Endpoint:** `wss://ws.derivws.com/websockets/v3?app_id=SEU_APP_ID` (sempre `wss://`, nunca `ws://`).
- **app_id de testes:** `1089` (público, usado na própria documentação oficial). Para uso contínuo, o dono pode registrar um app próprio: dashboard.deriv.com → aba "Register application" (exige token com escopo Admin só para esse cadastro no site; o robô em si NÃO usa escopo Admin).
- **Formato:** JSON em texto, um objeto por mensagem, nos dois sentidos.
- **Uma conexão só** para tudo (ticks, candles, calendário, ordens). Reconectar com backoff exponencial (1s, 2s, ..., teto 60s).
- **Keep-alive:** envie `{"ping": 1}` a cada 30 s sem tráfego.

## 2. Token da conta demo (autenticação)

1. Criar conta em deriv.com (grátis) e abrir a **conta demo** (virtual, saldo fictício).
2. Em dashboard.deriv.com → aba de gerenciamento de tokens → criar token com escopos **Read** e **Trade** apenas. Nunca Admin no robô. Nunca token da conta real.
3. O token vai no `.env` (`DERIV_API_TOKEN`), nunca no código.
4. A autorização é por conexão: depois de `authorize`, todas as chamadas seguintes daquela conexão agem como o usuário.
5. **Trava de segurança do projeto:** após `authorize`, exigir `is_virtual == 1` na resposta; se for 0 (conta real), abortar com erro (ver `DerivClient.authorize`).

## 3. Envelope das mensagens

Requisição:
```json
{"<nome_da_chamada>": 1, "...parametros": "...", "req_id": 7, "passthrough": {}}
```
- `req_id` (opcional, inteiro): espelhado na resposta — use para casar pedido e resposta.
- `passthrough` (opcional): objeto devolvido intacto na resposta.

Resposta:
```json
{"echo_req": {...pedido original...}, "msg_type": "<nome_da_chamada>", "req_id": 7, "<nome_da_chamada>": {...dados...}}
```
Erro:
```json
{"echo_req": {...}, "msg_type": "<nome>", "req_id": 7, "error": {"code": "InputValidationFailed", "message": "..."}}
```
Assinaturas: chamadas com `subscribe: 1` passam a enviar mensagens contínuas; a resposta traz `subscription.id`. Cancele com `forget` (um id) ou `forget_all` (por tipo).

## 4. Chamadas usadas pelo motor

Marcações: auth = precisa de `authorize` antes; escopo = escopo mínimo do token.

### ping — testar/manter conexão (auth: não)
- Pedido: `{"ping": 1}` → Resposta: `{"ping": "pong", ...}`

### time — hora do servidor (auth: não)
- Pedido: `{"time": 1}` → Resposta: `{"time": 1760900000}` (epoch UTC). Use para medir atraso do relógio local.

### ticks — preço em tempo real (auth: não, assinatura)
- Pedido: `{"ticks": "R_100", "subscribe": 1}`
- A primeira resposta já traz um tick; depois chega até 1 tick por segundo.
- Campos de `tick`: `ask`, `bid`, `epoch` (int, UTC), `id` (id da assinatura, para `forget`), `pip_size`, `quote` (preço), `symbol`.
- Símbolos sintéticos 24/7: `R_10`, `R_25`, `R_50`, `R_75`, `R_100` (e variantes `1HZ100V` etc. — catálogo em `active_symbols`).

### ticks_history — histórico e candles (auth: não)
- Pedido (candles): `{"ticks_history": "R_100", "adjust_start_time": 1, "count": 5000, "end": "latest", "granularity": 300, "style": "candles"}`
  - `granularity` em segundos (60, 120, 300, 600, 900, ...). `count` máximo 5000. `end` aceita `"latest"` ou epoch.
- Resposta: `candles: [{open, high, low, close, epoch}]` + `pip_size`.
- Com `"style": "ticks"` a resposta vem em `history: {prices: [...], times: [...]}`.
- Com `subscribe: 1`, após o histórico chegam atualizações `msg_type: "ohlc"` a cada novo candle.

### active_symbols — catálogo de ativos (auth: não)
- Pedido: `{"active_symbols": "brief", "product_type": "basic"}`
- Resposta: `active_symbols: [{symbol, display_name, market, exchange_is_open, is_trading_suspended, pip, ...}]`.

### authorize — autenticar a conexão (pedido com token)
- Pedido: `{"authorize": "TOKEN_DA_DEMO"}`
- Resposta `authorize`: `balance`, `currency`, `email`, `fullname`, `is_virtual` (1 = demo), `loginid`, `scopes`, `user_id`, ...

### balance — saldo (auth: sim, escopo read; assinatura opcional)
- Pedido: `{"balance": 1, "subscribe": 1}` → `balance: {balance, currency, loginid, ...}`.

### proposal — cotação do contrato (auth: sim na prática; escopo trade para comprar depois)
- Pedido (binária rise/fall por tempo):
```json
{"proposal": 1, "amount": 1.0, "basis": "stake", "contract_type": "CALL",
 "currency": "USD", "duration": 5, "duration_unit": "m", "symbol": "R_100"}
```
  - `contract_type`: `CALL` (sobe) ou `PUT` (desce). Sem `barrier` para rise/fall simples.
  - `basis`: `"stake"` (amount é o valor apostado) ou `"payout"`. O projeto usa `stake`.
  - `duration_unit`: `"m"` minutos, `"s"` segundos, `"h"` horas, `"d"` dias, `"t"` ticks.
- Resposta `proposal`: `id` (use no `buy`), `ask_price` (preço cobrado), `payout` (pagamento em caso de acerto), `spot`, `spot_time`, `longcode` (descrição legível), `min_stake`, `max_stake`.
  - **Taxa de pagamento do projeto:** `payout_rate = (payout - ask_price) / ask_price`. Ex.: ask 1.00, payout 1.90 → 0.90 (90%).

### buy — comprar o contrato (auth: sim, escopo trade)
- Pedido: `{"buy": "<proposal.id>", "price": <ask_price>}`
  - `price` é o MÁXIMO que aceita pagar; se o preço mudou além disso, a compra falha (bom: protege de slippage).
- Resposta `buy`: `contract_id`, `buy_price`, `payout`, `purchase_time`, `start_time`, `balance_after`, `transaction_id`, `shortcode`.
- **Nunca reenviar `buy` em loop após erro/timeout** — risco de compra dupla. Consulte `portfolio` antes de qualquer nova tentativa.

### proposal_open_contract — acompanhar o contrato (auth: sim, escopo read; assinatura)
- Pedido: `{"proposal_open_contract": 1, "contract_id": 11111111, "subscribe": 1}`
- Campos úteis: `status` (`open`, `won`, `lost`, `sold`), `is_sold`, `is_expired`, `profit`, `profit_percentage`, `current_spot`, `entry_tick`, `exit_tick`, `sell_price`, `is_valid_to_sell`.
- Fim do contrato: `is_sold == 1` ou `status` em `won/lost/sold`. `profit > 0` = ganhou.

### sell — vender antes do vencimento (auth: sim, escopo trade)
- Pedido: `{"sell": <contract_id>, "price": <mínimo aceito>}`
- Resposta `sell`: `sold_for`, `transaction_id`, `balance_after`.
- Nem todo contrato permite venda antecipada (`is_valid_to_sell`). Contratos curtos de rise/fall normalmente expiram sozinhos; trate o erro e deixe expirar.

### portfolio — contratos abertos (auth: sim, escopo read)
- Pedido: `{"portfolio": 1}` → `portfolio: {contracts: [{contract_id, symbol, contract_type, buy_price, ...}]}`. Base da recuperação após reinício.

### profit_table — histórico de resultados (auth: sim, escopo read)
- Pedido: `{"profit_table": 1, "limit": 50, "offset": 0, "sort": "DESC"}` → lista com `sell_price`, `buy_price`, `profit/loss` por contrato.

### economic_calendar — calendário econômico (auth: não)
- Pedido: `{"economic_calendar": 1, "currency": "USD", "start_date": 1469491200, "end_date": 1471996799}` (moeda e datas opcionais; sem moeda, vem de todas).
- Resposta `economic_calendar.events[]`: `release_date` (epoch), `currency`, `event_name`, `impact` (1 a 5; o projeto bloqueia em `impact >= 4`), `forecast.display_value`, `previous.display_value`, `actual.display_value`.

### forget / forget_all — cancelar assinaturas (auth: não)
- `{"forget": "<subscription.id>"}` / `{"forget_all": "ticks"}`.

## 5. Erros e limites de taxa

- Toda resposta pode vir com `error: {code, message}`. Trate `error` antes de ler dados.
- Códigos vistos na documentação: `InputValidationFailed` (pedido malformado — corrija, não repita), `AuthorizationRequired` (faltou `authorize`), `InvalidToken` (token errado/revogado — peça um novo ao dono), erros de rate limit (excesso de chamadas — backoff exponencial e reduza a frequência).
- **A Deriv não publica números oficiais de rate limit** (verificado em 2026-11-05). Regras do projeto: uma conexão só; `subscribe` em vez de polling; chamadas avulsas no máximo 1 por segundo; ping a cada 30 s; backoff exponencial em erro.
- `buy` nunca entra em retry automático (ver seção buy).

## 6. Fontes oficiais

- Documentação: https://developers.deriv.com/docs/ (websockets, auth, anatomia das chamadas)
- Explorador interativo de todas as chamadas: https://developers.deriv.com/api-explorer
- Esquemas JSON oficiais por chamada: https://github.com/deriv-com/deriv-api-docs (`config/v3/<chamada>/{send,receive,example}.json`)
- Dashboard (token e app): https://dashboard.deriv.com
- Termos: a API é gratuita e sujeita aos termos da Deriv (https://deriv.com/terms-and-conditions); automação em conta demo é permitida.
