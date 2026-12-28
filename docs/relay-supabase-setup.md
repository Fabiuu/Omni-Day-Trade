# Relay Vercel <-> Windows via Supabase (OPCIONAL — painel online)

> Lancamento publico: o relay e opcional e desligado por padrao.
> O app local com SQLite funciona ponta a ponta sem ele. Quem quiser
> o painel online cria o PROPRIO projeto Supabase/Vercel seguindo
> este guia e grava URL/chave/HMAC na engrenagem. Ver
> docs/LANCAMENTO_PUBLICO_PRIMEIRA_ABERTURA.md.

Projeto Supabase NOVO, free, regiao sa-east-1, so para o Omni Day Trade
(NAO reutilizar o projeto antigo). Criado pelo agente Supabase:
ref SEU_PROJETO_REF. PC outbound only: o Windows empurra status,
trades e erros, e faz polling de comandos assinados; nenhuma porta
aberta. O painel le via API da Vercel (nunca direto no browser).

## SQL de schema FINAL (rodar no SQL Editor do projeto)

```sql
-- Status do motor (1 linha por push; o painel le a mais nova).
-- ts_epoch = heartbeat; agentes = votos da ultima borda.
create table if not exists odt_status (
  id              bigint generated always as identity primary key,
  ts_epoch        bigint not null,
  par             text,
  saldo_demo      numeric,
  stop_dono      boolean not null default false,
  agentes         jsonb not null default '{}'::jsonb,
  cycle_log_tail  jsonb not null default '[]'::jsonb,
  erros_recentes  jsonb not null default '[]'::jsonb,
  inserted_at     timestamptz not null default now()
);

-- Entradas DEMO (1 linha por ciclo aprovado; votos + marcas do quorum)
create table if not exists odt_trades (
  id                 bigint generated always as identity primary key,
  ts_epoch           bigint not null,
  symbol             text not null,
  direction          text not null,
  stake              numeric,
  payout             double precision,
  quorum             text not null default 'sim',
  desempate          text,
  payout_abaixo_piso text,
  votos              jsonb not null default '{}'::jsonb,
  resultado          text,
  inserted_at        timestamptz not null default now()
);
-- v22x19 (Driver 08:06 achado 2): dedup por contrato/ciclo e
-- resultado REAL pos-liquidacao. Rodar os 2 alters em bases ja criadas:
alter table odt_trades add column if not exists contract_id bigint;
alter table odt_trades add column if not exists cycle_id text;
-- v22x36d (dono item 4): lucro REAL por trade (curva do saldo
-- DEMO no painel). Rodar este alter em bases ja criadas; sem a coluna o
-- relay segue publicando sem profit (fallback PGRST204, nunca quebra).
alter table odt_trades add column if not exists profit double precision;
create unique index if not exists odt_trades_cycle_uidx
  on odt_trades (cycle_id) where cycle_id is not null;

-- Erros/tracebacks REDIGIDOS (padroes de chave/token -> ***, 500c)
create table if not exists odt_erros (
  id          bigint generated always as identity primary key,
  ts_epoch    bigint not null,
  papel       text,
  modelo      text,
  corpo       text not null,
  inserted_at timestamptz not null default now()
);

-- Fila de comandos assinados (Vercel insere; Windows faz polling,
-- verifica HMAC + janela de 300s + nonce inedito, executa e marca ack)
create table if not exists odt_commands (
  id          bigint generated always as identity primary key,
  ts          bigint not null,
  nonce       text not null,
  kind        text not null check (kind in ('stop','resume','pause','unpause','set_stake','set_limite_diario','set_limite_sessao','backtest')),
  payload     jsonb not null default '{}'::jsonb,
  sig         text not null,
  ack         boolean not null default false,
  ack_result  text,
  inserted_at timestamptz not null default now()
);
create unique index if not exists odt_commands_nonce_uidx on odt_commands (nonce);
create index if not exists odt_commands_ack_idx on odt_commands (ack) where not ack;

-- RLS LIGADO nas 4 tabelas e ZERO policies: so a service_role (que
-- ignora RLS) escreve/le; a chave anon nao acessa nada. O painel le
-- via rotas /api/forex/relay/* da Vercel (service role no servidor).
alter table odt_status enable row level security;
alter table odt_commands enable row level security;
alter table odt_trades enable row level security;
alter table odt_erros enable row level security;
```

## Colunas extras do odt_status

O schema acima e a base. As colunas que o relay publica depois
(latencia, halt_details, licoes, agentes_par, agentes_quorum_dir,
saude_fontes, limites de perda, real_ativo, rede, cerebro, etc.)
estao em `supabase/migrations/` deste repo: rode **todos** os
arquivos de la, em ordem de nome, no SQL Editor do seu projeto.
Sem uma coluna o relay segue publicando sem aquele campo
(fallback PGRST204), mas o painel fica sem o dado.

## Envs a provisionar

Vercel (projeto do PAINEL, server-side, producao; deploy do repo
`web/` na sua conta Vercel):
- SUPABASE_URL = https://seu-projeto.supabase.co
- SUPABASE_SERVICE_ROLE_KEY = a chave **service_role** do seu
  projeto (Settings -> API no Supabase; NUNCA NEXT_PUBLIC_ e NUNCA
  a anon: com RLS ligado e zero policies a anon nao le nada)
- ODT_RELAY_HMAC_SECRET = um segredo forte gerado por voce
  (o mesmo valor vai no card Supabase da Configuracao Inicial)
- PANEL_OWNER_EMAIL = o seu e-mail de login no painel; sem ele o
  painel nega qualquer sessao (nenhum e-mail vem embutido)
- Login do painel: habilite o provedor Google no Supabase Auth do
  seu projeto e use a sua conta; so o PANEL_OWNER_EMAIL entra.

Windows (host; Credential Manager, fora do Git):
- Grave os 3 valores no card **Supabase (relay)** da Configuracao
  Inicial: Project URL, chave **service_role** (nao a anon) e o
  segredo HMAC. Vao para o cofre (servico ODT_CFG_RELAY, usuarios
  supabase_url, supabase_key, hmac_secret; o runner exporta como
  SUPABASE_URL / SUPABASE_RELAY_KEY / ODT_RELAY_HMAC_SECRET)
- Ligar: ODT_RELAY_ENABLED=1 no ambiente do runner (default OFF)

Assinatura: HMAC-SHA256 hex sobre <ts>.<nonce>.<kind>.<payload canonico>
(canonico = json sort_keys recursivo, sem espacos, \uXXXX; verificado
no PC; janela 300s; nonce unico). Comandos v1: stop (grava STOP_dono
persistente, sentinela do DONO). v22x19 (Driver achado 5):
resume NUNCA e executado pelo relay (STOP_dono so o DONO cria/remove)
- o ack registra 'resume_recusado_somente_dono'. Erros na fila sao
REDIGIDOS (sanitizar_erro: padroes de chave/token -> ***, teto 500c;
votos redigidos POR STRING, JSON nunca truncado). Push so conta como
aceito com HTTP 2xx + heartbeat rele o ts_epoch. Entrypoint standalone:
scripts/relay_demo_continuo.py (segredos da env ou do Credential
Manager ODT_CFG_RELAY).
