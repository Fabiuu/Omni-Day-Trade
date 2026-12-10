-- PENDING: apply before deploying this relay payload.
-- Estado de rede do launcher (follow-up da #295): rede = texto exato do backoff
-- ('sem rede, tentando de novo') ou NULL; rede_desde = epoch do inicio do backoff
-- ou NULL. Ausente = NULL, nunca inventado. Colunas nullable, sem default.
alter table public.odt_status add column if not exists rede text;
alter table public.odt_status add column if not exists rede_desde bigint;
notify pgrst, 'reload schema';
-- Rollback: deploy previous relay first, then:
-- alter table public.odt_status drop column if exists rede;
-- alter table public.odt_status drop column if exists rede_desde;
