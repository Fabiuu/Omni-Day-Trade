// Decisão registrada (06/12, Quest): com NEXT_PUBLIC_PAINEL_FONTE=relay
// o painel NÃO chama as rotas PC-locais /api/forex/history,
// /api/forex/candles e /api/backup/status — na Vercel elas dão 503/404
// esperados (history proxya o motor local, candles lê o state.json do
// launcher no PC, backup/status nem existe no repo) e o relay já
// entrega histórico/candles no heartbeat. Sem a env (painel local do
// PC) o comportamento é o de sempre.
// bug 8 (auditoria): /api/saude e /api/recusas tambem sao so do PC
// local e os avisos faziam polling 404 continuo na Vercel.
export const ROTAS_LOCAIS_PULADAS_COM_RELAY = [
  '/api/forex/history',
  '/api/forex/candles',
  '/api/backup/status',
  '/api/saude',
  '/api/recusas',
] as const;

// True só com a fonte exatamente 'relay' (fail-closed: qualquer outro
// valor — ausente, vazio, 'local', caixa diferente — mantém o fetch).
export function pulaRotasLocais(fonte?: string | null): boolean {
  return fonte === 'relay';
}
