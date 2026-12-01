# API nova DEMO: guarda somente leitura sobre o Session existente

Preparação 20/11/2026. Reutiliza os validadores puros de demo_common.py recebidos sanitizados e o fluxo do Session do host: CredentialManager → RESTaccounts → conta únicaDEMO/USD/active+pin → OTP → URLWSDEMO exata → requests correlacionadas. Não é o guardVRTC legado e não converteDOT emVRTC. Não cria conta/reseta saldo/compra. O coletor público12h/BOUNDED_COMPLETE é outro processo, não evidência deste executor.

## O que foi preservado e restringido

- `engine/data/deriv_demo_common.py`: choose/decode/demo_url/number/pairs/require da fonte sanitizada, sem alterações funcionais. Sem ler credencial.
- `engine/data/deriv_demo_readonly.py`: adaptação do mesmo Session, sem método público recall/buy/ws, allowlist privada só saldo e proposta de USD1/RiseFall15m/paresForex. Payload usa underlying_symbol, nunca symbol legado.
- Mesmo hostREST/headers/AppID/limites/semredirect/semproxy/retries0/TLS. PAT por callback privado; smoke usa diretamente WindowsCredentialManager. Não exporta PAT para arquivo ou mensagem. OTPURL não sai em logs/resultado. Token e auth são limpos após criação deOTP.
- Conta confirmada pela respostaREST, pin obrigatório e sem classificação conflitante. Nenhuma alegação de is_virtual/VRTC noWS. Cada reconnect invalida geração e repete credentialcallback/accounts/OTP; não herda prova anterior. STOP invalida geração; depois de STOP não há rearm automático.
- Antes/depois de awaits, confere geração e socketOPEN da mesma instância. Reresponse req_id inteiro/msg_type/echo exatos. Parser recusa duplicata/nonfinite/error/errors. Erro aborta e fecha, apenas códigos fixos. Não copia handler genérico que imprimia diagnóstico deAPI.
- O adapter não tenta reconectar automaticamente dentro de uma proposta/saldo. Mock de supervisor read-only limitado demonstra reconexão controlada; smoke faz uma sessão e uma proposta, sem retry.

## Evidência e limite de schema

Saldo oficial novo: https://developers.deriv.com/migration/balance/ e https://developers.deriv.com/comparison/balance/ . Request balance1; resultado objeto balance com balance/currency. Loginid não é parâmetro nem provaVRTC. FluxoOTP: https://developers.deriv.com/docs/options/websocket/ . Conteúdo disponível em busca, fetch direto indisponível na verificação; sem resposta balance real previamente observada no pacote do host.

Adapter aceita números int/float/string finitos via Decimal(str), exigeUSD. Smoke retorna nomes/tipos de balance/currency/loginid/account_id conhecidos, SEM valor de identificador, e id/ask_price/payout de proposta em schema sanitizado. PropostaID bruta nunca sai; só ask/payout/símbolo/lado/duração. Isso fecha a observação de tipos no smoke sem inventar campos ou alegar validação de schema inteiro. Campo inesperado nunca é copiado para relatório/log.

## Comando exato do smoke para o Driver

Somente após orientação explícita, no PC do host, checkout e processo temporários separados do executor/coletor que já rodam, mesmas dependências Python aprovadas já presentes. Não instalar, atualizar ou parar processo existente sem decisão separada. Usar versão/commit informado no relatório.

```
python scripts/deriv_new_demo_readonly_smoke.py
```

O script solicita APENAS três identificadores locais não secretos: rótulo service e user da entrada já existente no CredentialManager, e pin do account_idDEMO já conhecido pelo Driver. Esses identificadores não devem ser enviados por chat ou incluídos em relatório. Não colar PAT em nenhum prompt. Não há flag para token, arquivo de token, endpoint alternativo, modoREAL ou compra. Reutiliza AppID não secreto34YSM5ltRRCowl5WA0J7w do cliente existente.

Ordem fixa: connect_and_verify → balance → uma proposal(fr xEURUSD sem espaço, CALL) → close em finally. O código usa exatamente `frxEURUSD`. Sem authorize legado, a autenticação éOTP noWSDEMO. Saída somenteJSON sanitizado com status, saldo virtual, ask/payout, tipos conhecidos, timestamps e can_buyFalse/orders_sent0. No erro: código fixo, sem traceback/payload/URL/token. Não redirecionar stdout de bibliotecas privadas de autenticação. O wrapper usa loggerWS silencioso e nenhuma impressãoREST.

Enviar à coordenação apenasJSON sanitizado, hash do pacote, horário e indicação de que processos existentes permaneceram intactos. O teste não é aceite1: não faz sinal, compra, settlement nem execução11papéis. Se conta/pin/URL/moeda/correlação divergirem, abortar sem fallback. Nenhuma solicitação de segredo para resolver a falha.
