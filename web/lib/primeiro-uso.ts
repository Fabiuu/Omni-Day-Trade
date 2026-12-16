// Assistente de primeira vez visivel na tela principal: a decisao de
// mostrar vem do GET /config/primeiro-uso/status do painel local
// (montado sem chave escondida; escrita segue gated no app instalado).
// Sem resposta valida, nao mostra nada: nenhum estado e inventado e
// nenhum segredo trafega aqui (o status so traz presente/ausente).
export type StatusPrimeiroUso = {
  mostrar_assistente?: unknown;
  rota_assistente?: unknown;
  modo_padrao?: unknown;
};

export function mostrarAssistente(status: unknown): boolean {
  if (!status || typeof status !== 'object') return false;
  return (status as StatusPrimeiroUso).mostrar_assistente === true;
}

// Rota do assistente: so aceita caminho local conhecido; qualquer
// outra coisa cai para /config (nunca URL externa vinda do payload).
export function rotaAssistente(status: unknown): string {
  if (status && typeof status === 'object'
      && (status as StatusPrimeiroUso).rota_assistente === '/config') {
    return '/config';
  }
  return '/config';
}
