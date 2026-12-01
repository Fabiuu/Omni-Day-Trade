// Closed vocabulary. Never display raw exception messages or credentials.
export function haltView(estado: string | null | undefined, reason: unknown) {
  if (estado !== 'halt') return null;
  const known: Record<string, [string, string]> = {
    rc_manual_review: ['Uma operação precisa de conferência.', 'Confira os contratos na corretora e o diário antes de reiniciar.'],
    intents_manual_review: ['Existe uma reserva de operação sem desfecho confirmado.', 'Confira na corretora se houve compra. Só depois resolva a pendência e reinicie.'],
    stop_server_indisponivel: ['O canal local de parada não iniciou.', 'Verifique a porta do canal de parada e reinicie o motor após corrigir.'],
    porta_ocupada: ['Uma porta necessária já está em uso.', 'Confira o processo que usa a porta. Não encerre processos desconhecidos.'],
  };
  const row = typeof reason === 'string' ? known[reason] : undefined;
  return { cause: row?.[0] || 'O motor parou por segurança. Motivo detalhado indisponível.',
    next: row?.[1] || 'Confira os erros do motor. Corrija a causa antes de reiniciar.',
    note: 'RETOMAR não limpa HALT. Nenhuma compra nova até a revisão.' };
}
