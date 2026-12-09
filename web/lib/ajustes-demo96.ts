// Ajustes DEMO 96 (item 32): toggle 'Remover entradas forçadas'.
// A chave vive em config-local.json, escrita por POST /config/preferencias
// (config_local, preferencias tipadas, default False) e lida pelo runner a
// cada ciclo (vale a partir da proxima borda, sem reiniciar). OFF por
// padrao: False = entradas forcadas permitidas (regra vigente).
// Fail-closed: ausente, nao-booleano ou corpo invalido = OFF, nunca
// inventa um estado.
export const CHAVE_REMOVER_ENTRADAS_FORCADAS =
  'demo96_sem_entradas_forcadas';

// Le o estado do toggle de um corpo de preferencias (GET /config/preferencias
// devolve o dict direto; POST devolve { ok, preferencias }). So `true`
// booleano liga; qualquer outra coisa (ausente, string, numero) = OFF.
export function lerRemoverEntradasForcadas(prefs: unknown): boolean {
  if (!prefs || typeof prefs !== 'object') return false;
  const v = (prefs as Record<string, unknown>)[
    CHAVE_REMOVER_ENTRADAS_FORCADAS
  ];
  return v === true;
}

// Corpo do POST /config/preferencias para gravar o toggle. A chave e o
// valor booleano sao os unicos campos enviados (o endpoint ignora chaves
// fora da allowlist e rejeita 422 se o tipo nao for booleano).
export function corpoRemoverEntradasForcadas(valor: boolean): {
  demo96_sem_entradas_forcadas: boolean;
} {
  return { [CHAVE_REMOVER_ENTRADAS_FORCADAS]: valor };
}
