# Relay da ponte PC-nuvem-celular: especificação (frente F, v1)

Somente texto. Nada foi criado, implantado ou conectado. Nenhuma conta de
Vercel ou Supabase foi inspecionada. Cotas lidas em 08/11/2026 e mudam: revalidar
antes de qualquer deploy.

Fontes:
- https://vercel.com/docs/plans/hobby
- https://supabase.com/pricing
- https://supabase.com/docs/guides/platform/billing-on-supabase
- Plano da ponte (anexo do coordenador, 08/11/2026) para auth, STOP_ALL e acesso privado.

## 1. Papel do relay
Guarda comandos duráveis e o último estado sanitizado. Não executa nada, não fala
com a Deriv, não guarda segredo de provedor de mercado/IA. O PC só faz saída
(PollClient). Celular lê o estado e envia comandos pelo front-end.

## 2. Arquitetura (opção preferida do plano)
- Vercel (Hobby): front-end estático + Functions HTTP curtas e sem estado. SEM
  WebSocket: o PC usa polling, então não depende de beta nem de conexão longa.
- Supabase Free (Postgres): todo o estado durável. Memória de Function nunca
  é fila nem contador.
- Realtime do Supabase não é usado. O painel faz polling do estado.

### Segredos (o que "sem segredo de provedor" cobre)
- PC, celular, repositório, telemetria e JavaScript do navegador NÃO têm
  chave do Supabase, do Vercel nem de provedor de IA/Deriv.
- A credencial do banco existe só como variável de ambiente do servidor Vercel,
  de um papel Postgres restrito às tabelas do relay. Isso não dá para evitar com
  Functions; é o menor segredo possível. Nunca em NEXT_PUBLIC_.
- O PC tem só a chave HMAC do dispositivo (local, fora do git). Pareamento
  presencial, só o dono aprova.

### Risco aberto da v1 (decisão do dono antes da fase 2)
O contrato v1 usa HMAC simétrico: quem assina o comando também pode ser quem o
valida no PC. Se o relay assina, um relay comprometido emite comandos válidos.
Na fase 1 isso é aceitável porque só existem STOP_ALL (falha para o lado seguro)
e READ_STATUS. ANTES de liberar iniciar DEMO ou mudar configuração, a assinatura
do comando tem de ser feita por chave do dono (passkey/Ed25519) e verificada no
PC, com a chave privada fora do relay. Ed25519 não está na stdlib e AGENTS.md
proíbe dependência nova sem decisão: perguntar ao dono.

## 3. Estado durável (Postgres)
- `devices(id, owner, hmac_key_ref, paired_at, revoked_at)`. Chave HMAC não fica
  em texto nas linhas lidas pelo painel; só o servidor a usa.
- `beats(device PK, server_seq bigint)`. A batida usa
  `UPDATE beats SET server_seq = server_seq + 1 WHERE device = $1 RETURNING
  server_seq`: monotônica e atômica, mesmo com várias Functions em paralelo.
  Nunca derivar de relógio nem de memória.
- `commands(id PK, device, command, envelope jsonb, created_at, expires_at,
  state, result jsonb)`. Estados: `queued`, `delivered`, `acked`, `expired`.
  `id` e `nonce` únicos. O envelope é o do contrato (já assinado).
- `batches(device PK, last_seq bigint)` e `snapshots(device PK, seq, received_at,
  snapshot jsonb)` com SÓ o último snapshot. `events(device, seq, ts, event
  jsonb)` curto, apagado por idade e por teto de linhas.
- Retenção: eventos 7 dias, comandos concluídos 7 dias. Meta de uso do banco
  < 100 MB (cota 500 MB, sem backup automático no plano Free).

## 4. Endpoints (HTTPS, corpo limitado, sem log de corpo, sem token em URL)
PC (autenticado por assinatura HMAC do corpo + timestamp, dispositivo não revogado):
- `POST /api/pc/poll`: incrementa `server_seq`, devolve `{beat, commands}` com
  `queued`/`delivered` não expirados (máx. 20), marca `delivered`.
  A batida é assinada com a chave do dispositivo e tem `server_ts`.
- `POST /api/pc/acks`: grava `result` e `acked`. Idempotente por `id`.
- `POST /api/pc/batch`: valida com `verify_batch(batch, key, last_seq)` e
  `validate_snapshot`. Fora de ordem ou repetido: 409. Lacuna: aceita e marca
  `gap` para o painel pedir novo snapshot.
Painel (sessão do dono; Vercel Authentication com 2FA/passkey, sem Shareable Links):
- `GET /api/panel/state`: último snapshot, idade, estado dos comandos.
- `POST /api/panel/command`: só `STOP_ALL` e `READ_STATUS`. O servidor deriva o
  dono da sessão, nunca de campo enviado pelo cliente. Validade <= 300 s.
Nenhum endpoint aceita shell, arquivo, URL de provedor ou comando livre. REAL
não existe no relay nem no motor (demo_guard).

## 5. Estados mostrados ao dono
Enviado (`queued`), recebido pelo PC (`delivered`), executado (`acked` com
`executed`), rejeitado, incerto (`uncertain`). Batida velha (>120 s):
OFFLINE com idade. Nunca "Rodando" congelado. Incerto não tenta de novo sozinho.
PARAR TUDO não confirmado mostra "parada não confirmada".

## 6. Orçamento Vercel Hobby (cálculo, não medição)
Cotas: 1.000.000 invocações, 4 CPU-h de Active CPU, 100 GB Fast Data Transfer,
10 GB Fast Origin Transfer por mês; estourar costuma travar por 30 dias.
Invocações por mês só do polling do PC (30 dias):
- a cada 5 s: 518.400 (52% da cota, sem contar ACK, lotes e painel)
- a cada 15 s: 172.800
- a cada 30 s: 86.400
Recomendação: polling ocioso a cada 15 s; a cada 5 s só por ~2 min após o
painel enviar um comando. Isso limita a latência do PARAR TUDO a ~15 s no pior
caso (e ~5 s logo após o toque no painel); o botão local do PC não depende
disso. Estimativa ilustrativa de CPU: 172.800 chamadas x 20 ms = ~1 h dos 4 h,
com 20 ms ASSUMIDO, não medido. Medir antes de liberar.
Supabase Free: 500 MB banco, 5 GB egress, 2 projetos ativos, API ilimitada,
pausa após 1 semana de inatividade, sem backup automático. Cada resposta de
poll ~1 KB: 172.800 x 1 KB = ~0,17 GB/mês de egress (estimativa). Não verifiquei
se tráfego de API conta como atividade contra a pausa: se o PC ficar >1 semana
desligado o projeto pode pausar e precisa ser reativado manualmente.

## 7. Termos e limites que o dono precisa decidir
- Vercel Hobby é só uso pessoal/não comercial (plano Hobby). O uso é pesquisa
  DEMO pessoal; se virar dinheiro real ou produto, rever. Não assinar Pro.
- Sem cartão nem upgrade automático em nenhum dos dois. Se alguma cota for
  excedida, o relay para (STOP_ALL continua local) em vez de cobrar.
- Supabase: confirmar que a conta nova não pede cartão e ativar 2FA antes do
  pareamento.

## 8. Testes exigidos antes de qualquer deploy
Offline, com relay simulado (já existe em tests/test_bridge_poller.py): replay,
expiração, adulteração, batida repetida/velha, ordem de lote, duas abas,
restart do PC, dispositivo revogado, falha do relay e reconexão. Depois, em
ambiente real: latência ponta a ponta, CPU/RAM do PC (meta <= metade), uso de
invocações e egress por mês com um usuário. Piloto só DEMO, manual, sem
instalar na host antes de liberação específica do dono.

## 9. Fora do escopo
Implementação do relay, front-end do painel, pareamento, rotação de chaves,
assinatura Ed25519, conta ou deploy. Contrato dos campos de telemetria:
docs/F-telemetry-contract.md e engine/bridge/telemetry.py.
