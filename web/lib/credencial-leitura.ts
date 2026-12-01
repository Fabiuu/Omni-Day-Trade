// Credencial de LEITURA do relay (GET apenas). Service role se existir
// no ambiente (producao, comportamento legado). Sem ela: anon key +
// token do usuario ja validado como dono (preview), e o banco decide
// por RLS. Sem nenhuma das duas = null (rota responde 503). Nunca
// usada para escrita.
export interface CredLeitura { apikey: string; bearer: string; modo: 'service' | 'usuario'; }

export function escolheCredencialLeitura(
  env: { SUPABASE_SERVICE_ROLE_KEY?: string; SUPABASE_ANON_KEY?: string },
  accessToken: string,
): CredLeitura | null {
  const svc = env.SUPABASE_SERVICE_ROLE_KEY || '';
  if (svc) return { apikey: svc, bearer: svc, modo: 'service' };
  const anon = env.SUPABASE_ANON_KEY || '';
  if (anon && accessToken) return { apikey: anon, bearer: accessToken, modo: 'usuario' };
  return null;
}
