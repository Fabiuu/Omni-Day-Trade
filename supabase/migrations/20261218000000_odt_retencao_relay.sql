-- #133: retencao do relay com resumo historico antes de qualquer delete.
-- NAO aplicar/apagar sem backup exportado e OK explicito do dono.
-- A funcao nasce em dry-run: p_apagar=false (default) so resume e conta.

create table if not exists public.odt_status_resumo_diario (
  dia date not null,
  total bigint not null check (total >= 0),
  criado_em timestamptz not null default now(),
  primary key (dia)
);

create table if not exists public.odt_erros_resumo_diario (
  dia date not null,
  papel text not null default '',
  total bigint not null check (total >= 0),
  criado_em timestamptz not null default now(),
  primary key (dia, papel)
);

create or replace function public.odt_retencao_relay(
  p_dias integer default 90,
  p_apagar boolean default false,
  p_lote integer default 1000
)
returns table (tabela text, elegiveis bigint, apagadas bigint)
language plpgsql
security invoker
set search_path = public
as $$
declare
  corte_epoch bigint;
  corte_ts timestamptz;
  n_status bigint;
  n_erros bigint;
  d_status bigint := 0;
  d_erros bigint := 0;
begin
  if p_dias is null or p_dias < 30 then
    raise exception 'retencao_minima_30_dias';
  end if;
  if p_lote is null or p_lote < 1 or p_lote > 5000 then
    raise exception 'lote_fora_1_5000';
  end if;
  corte_ts := now() - make_interval(days => p_dias);
  corte_epoch := extract(epoch from corte_ts)::bigint;

  select count(*) into n_status
    from public.odt_status where ts_epoch < corte_epoch;
  select count(*) into n_erros
    from public.odt_erros where inserted_at < corte_ts;

  -- Resumo SEMPRE antes do delete, na mesma transacao.
  insert into public.odt_status_resumo_diario (dia, total)
  select (to_timestamp(ts_epoch) at time zone 'UTC')::date, count(*)
    from public.odt_status where ts_epoch < corte_epoch
   group by 1
  on conflict (dia) do update
    set total = greatest(public.odt_status_resumo_diario.total, excluded.total);

  insert into public.odt_erros_resumo_diario (dia, papel, total)
  select (inserted_at at time zone 'UTC')::date, coalesce(papel, ''), count(*)
    from public.odt_erros where inserted_at < corte_ts
   group by 1, 2
  on conflict (dia, papel) do update
    set total = greatest(public.odt_erros_resumo_diario.total, excluded.total);

  if coalesce(p_apagar, false) then
    -- Nunca apaga a linha mais recente de odt_status (status atual).
    delete from public.odt_status
     where id in (
       select id from public.odt_status
        where ts_epoch < corte_epoch
          and id <> (select id from public.odt_status
                      order by ts_epoch desc, id desc limit 1)
        order by ts_epoch asc, id asc
        limit p_lote
     );
    get diagnostics d_status = row_count;

    delete from public.odt_erros
     where id in (
       select id from public.odt_erros
        where inserted_at < corte_ts
        order by inserted_at asc, id asc
        limit p_lote
     );
    get diagnostics d_erros = row_count;
  end if;

  return query values
    ('odt_status'::text, n_status, d_status),
    ('odt_erros'::text, n_erros, d_erros);
end;
$$;

revoke all on function public.odt_retencao_relay(integer, boolean, integer) from public;
-- Rollback: drop function if exists public.odt_retencao_relay(integer, boolean, integer);
-- As tabelas de resumo ficam (historico agregado, sem dado bruto).
