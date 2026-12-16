-- PENDING: apply before deploying this relay payload.
-- Warming-up por par ({par: 'n/50'} velas M1 fechadas, somente log/
-- exibicao) com ODT_WARMING_UP_ESTADO ligado no perfil de fabrica.
-- Antes desta migracao o relay refaz o upsert sem a chave aditiva
-- (PGRST204) e volta sozinho depois que a coluna existe.
alter table public.odt_status add column if not exists warming_up jsonb;
notify pgrst, 'reload schema';
-- Rollback: deploy previous relay first, then drop column warming_up.
