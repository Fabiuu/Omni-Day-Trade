// Closed vocabulary for friendly text. Never display raw exception
// messages or credentials: an unknown reason is shown ONLY if it is a
// bounded code (same shape the relay enforces in
// engine/storage/halt_status.py and the panel adapter enforces in
// lib/relay-painel.ts: lowercase + underscore, <= 80 chars, or an explicit measured rule). Anything
// else keeps the fallback below and never leaks.
// Ordem 10/12 01:09 EST: alem do rotulo amigavel, o banner mostra o
// motivo CRU do relay (campo `code`) e o horario da ultima publicacao do
// status (campo `hora`, do heartbeat_ts_epoch). O relay nao publica
// timestamp do HALT, entao o horario e a ultima atualizacao do status,
// nunca o inicio do HALT inventado. Ausente/invalido = null (omite, nunca
// quebra). Nada aqui toca rede/rede_desde (PR #312 da Instinct).
export function formatHoraHalt(epochS: unknown): string | null {
  if (typeof epochS !== 'number' || !Number.isFinite(epochS) || epochS <= 0) return null;
  const d = new Date(epochS * 1000);
  if (Number.isNaN(d.getTime())) return null;
  return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
}
const units = new Map<string, string>([
  ['pares_bloqueados_limite', 'pares'],
  ['par_bloqueado_2x_dia', 'bloqueios_no_dia'],
  ['rate_limited', 'quedas_na_janela'],
  ['stake_divergente', 'recusas_consecutivas'],
]);
export function haltReasonCode(reason: unknown, demoDetails = true): string | null {
  return typeof reason === 'string' && ((demoDetails && units.has(reason)) || /^[a-z_]{1,80}$/.test(reason)) ? reason : null;
}
const labels = new Map([
  ['pares', 'pares'], ['bloqueios_no_dia', 'bloqueios no dia'],
  ['quedas_na_janela', 'quedas na janela'], ['recusas_consecutivas', 'recusas consecutivas'],
]);
export type HaltDetails = { unidade: string; valor?: number; limite?: number };
export function validarHaltDetails(reason: unknown, raw: unknown): HaltDetails | null {
  if (typeof reason !== 'string' || raw === null || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const d = raw as Record<string, unknown>;
  const unidade = units.get(reason);
  if (!unidade || d.unidade !== unidade) return null;
  const n = (value: unknown): value is number => typeof value === 'number' &&
    Number.isInteger(value) && value >= 0 && value <= 1000000;
  const valor = n(d.valor) ? d.valor : undefined;
  const limite = n(d.limite) ? d.limite : undefined;
  return valor === undefined && limite === undefined ? null : { unidade, valor, limite };
}
// Revisao segura do HALT (bug 1): lista fechada espelhando
// engine/ops/migracao_update.py. So estes motivos podem ser
// arquivados pela interface local, e so com audit limpo provado no
// servidor; qualquer outro HALT segue sem botao de limpar.
const motivosMigraveis = new Set([
  'terminal_sem_prova', 'gate_evidencia', 'intents_manual_review',
]);
export function haltMigravel(reason: unknown): boolean {
  return typeof reason === 'string' && motivosMigraveis.has(reason);
}
export function haltMeasurement(reason: unknown, raw: unknown) {
  const d = validarHaltDetails(reason, raw);
  const unit = d ? labels.get(d.unidade) : null;
  return {
    observed: d?.valor === undefined ? 'indisponível' : `${d.valor} ${unit}`,
    limit: d?.limite === undefined ? null : `${d.limite} ${unit}`,
  };
}
export function haltView(estado: string | null | undefined, reason: unknown, tsEpoch?: unknown) {
  if (estado !== 'halt') return null;
  const code = haltReasonCode(reason);
  const hora = formatHoraHalt(tsEpoch);
  const known: Record<string, [string, string]> = {
    rc_manual_review: ['Uma operação precisa de conferência.', 'Confira os contratos na corretora e o diário antes de reiniciar.'],
    intents_manual_review: ['Existe uma reserva de operação sem desfecho confirmado.', 'Confira na corretora se houve compra. Só depois resolva a pendência e reinicie.'],
    stop_server_indisponivel: ['O canal local de parada não iniciou.', 'Verifique a porta do canal de parada e reinicie o motor após corrigir.'],
    porta_ocupada: ['Uma porta necessária já está em uso.', 'Confira o processo que usa a porta. Não encerre processos desconhecidos.'],
  };
  const row = typeof reason === 'string' ? Object.hasOwn(known, reason) ? known[reason] : undefined : undefined;
  if (row) return { cause: row[0], next: row[1], code, hora,
    note: 'RETOMAR não limpa HALT. Nenhuma compra nova até a revisão.' };
  // bug 1 do painel: o motivo detalhado (ex.: crash_sem_motivo) chegava
  // do relay em halt_reason mas caia no fallback 'indisponível' por nao
  // estar no vocabulario acima. Codigo valido fora do vocabulario =
  // mostra o proprio codigo, nunca 'indisponível'.
  if (code !== null) {
    return { cause: 'Motivo detalhado: ' + code,
      next: 'Confira os erros do motor. Corrija a causa antes de reiniciar.',
      code, hora,
      note: 'RETOMAR não limpa HALT. Nenhuma compra nova até a revisão.' };
  }
  return { cause: 'O motor parou por segurança. Motivo detalhado indisponível.',
    next: 'Confira os erros do motor. Corrija a causa antes de reiniciar.',
    code, hora,
    note: 'RETOMAR não limpa HALT. Nenhuma compra nova até a revisão.' };
}
