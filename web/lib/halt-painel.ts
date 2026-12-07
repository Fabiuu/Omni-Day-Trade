// Closed vocabulary for friendly text. Never display raw exception
// messages or credentials: an unknown reason is shown ONLY if it is a
// bounded code (same shape the relay enforces in
// engine/storage/halt_status.py and the panel adapter enforces in
// lib/relay-painel.ts: lowercase + underscore, <= 80 chars). Anything
// else keeps the fallback below and never leaks.
export function haltView(estado: string | null | undefined, reason: unknown) {
  if (estado !== 'halt') return null;
  const known: Record<string, [string, string]> = {
    rc_manual_review: ['Uma operação precisa de conferência.', 'Confira os contratos na corretora e o diário antes de reiniciar.'],
    intents_manual_review: ['Existe uma reserva de operação sem desfecho confirmado.', 'Confira na corretora se houve compra. Só depois resolva a pendência e reinicie.'],
    stop_server_indisponivel: ['O canal local de parada não iniciou.', 'Verifique a porta do canal de parada e reinicie o motor após corrigir.'],
    porta_ocupada: ['Uma porta necessária já está em uso.', 'Confira o processo que usa a porta. Não encerre processos desconhecidos.'],
  };
  const row = typeof reason === 'string' ? known[reason] : undefined;
  if (row) return { cause: row[0], next: row[1],
    note: 'RETOMAR não limpa HALT. Nenhuma compra nova até a revisão.' };
  // bug 1 do painel: o motivo detalhado (ex.: crash_sem_motivo) chegava
  // do relay em halt_reason mas caia no fallback 'indisponível' por nao
  // estar no vocabulario acima. Codigo valido fora do vocabulario =
  // mostra o proprio codigo, nunca 'indisponível'.
  if (typeof reason === 'string' && /^[a-z_]{1,80}$/.test(reason)) {
    return { cause: 'Motivo detalhado: ' + reason,
      next: 'Confira os erros do motor. Corrija a causa antes de reiniciar.',
      note: 'RETOMAR não limpa HALT. Nenhuma compra nova até a revisão.' };
  }
  return { cause: 'O motor parou por segurança. Motivo detalhado indisponível.',
    next: 'Confira os erros do motor. Corrija a causa antes de reiniciar.',
    note: 'RETOMAR não limpa HALT. Nenhuma compra nova até a revisão.' };
}
