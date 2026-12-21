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

// Ajustes DEMO 96 (item 21): toggle 'Volatilidade extrema na sombra'.
// Segunda chave DEMO 96 (config_local, preferencias tipadas, default
// False), mesmo canal POST /config/preferencias do item 32; o runner le a
// cada ciclo (vale a partir da proxima borda, sem reiniciar). OFF por
// padrao: False = volatilidade extrema segue no fluxo normal (regra
// vigente); True = sinais em volatilidade extrema vao para a sombra.
// Fail-closed: ausente, nao-booleano ou corpo invalido = OFF, nunca
// inventa um estado.
export const CHAVE_VOL_EXTREMA_SOMBRA = 'demo96_vol_extrema_sombra';

// Le o estado do toggle de um corpo de preferencias (GET /config/preferencias
// devolve o dict direto; POST devolve { ok, preferencias }). So `true`
// booleano liga; qualquer outra coisa (ausente, string, numero) = OFF.
export function lerVolExtremaSombra(prefs: unknown): boolean {
  if (!prefs || typeof prefs !== 'object') return false;
  const v = (prefs as Record<string, unknown>)[CHAVE_VOL_EXTREMA_SOMBRA];
  return v === true;
}

// Diz se o corpo de preferencias TRAZ a chave (mesmo com valor false).
// Diferente de lerVolExtremaSombra (fail-closed: ausente = OFF), este
// helper so diz se a chave existe — usado no mount para nao sobrescrever
// o espelho local com OFF quando o motor nunca gravou a chave.
export function temVolExtremaSombra(prefs: unknown): boolean {
  if (!prefs || typeof prefs !== 'object') return false;
  return Object.prototype.hasOwnProperty.call(prefs, CHAVE_VOL_EXTREMA_SOMBRA);
}

// Corpo do POST /config/preferencias para gravar o toggle. A chave e o
// valor booleano sao os unicos campos enviados (o endpoint ignora chaves
// fora da allowlist e rejeita 422 se o tipo nao for booleano).
export function corpoVolExtremaSombra(valor: boolean): {
  demo96_vol_extrema_sombra: boolean;
} {
  return { [CHAVE_VOL_EXTREMA_SOMBRA]: valor };
}

// Regra 20: toggle 'Filtro sombra de confianca fraca'.
// Chave regra20_sombra_confianca_fraca (config_local, preferencias
// tipadas, default False), mesmo canal POST /config/preferencias; o
// runner le a cada borda (vale a partir da proxima, sem reiniciar).
// DESLIGADO por padrao (fabrica/instalador/DEMO): confianca fraca
// compra no tier metade; ligado: conf<0.55 e 0.55-0.65 lateral vao
// para a sombra (so registro). Fail-closed: ausente/nao-booleano = OFF.
export const CHAVE_REGRA20_SOMBRA = 'regra20_sombra_confianca_fraca';

export function lerRegra20Sombra(prefs: unknown): boolean {
  if (!prefs || typeof prefs !== 'object') return false;
  const v = (prefs as Record<string, unknown>)[CHAVE_REGRA20_SOMBRA];
  return v === true;
}

export function temRegra20Sombra(prefs: unknown): boolean {
  if (!prefs || typeof prefs !== 'object') return false;
  return Object.prototype.hasOwnProperty.call(prefs, CHAVE_REGRA20_SOMBRA);
}

export function corpoRegra20Sombra(valor: boolean): {
  regra20_sombra_confianca_fraca: boolean;
} {
  return { [CHAVE_REGRA20_SOMBRA]: valor };
}

// Frente 6: toggle 'Gate Kelly' (kelly_gate_ativo). Mesmo canal
// POST /config/preferencias; o runner le a cada borda. DESLIGADO por
// padrao (fabrica/instalador/DEMO): stake base fixa; ligado: o gate
// Kelly do runner pode liberar a base por saldo, ainda exigindo o
// historico minimo de operacoes liquidadas (fail-closed no motor).
// Fail-closed: ausente/nao-booleano = OFF.
export const CHAVE_KELLY_GATE = 'kelly_gate_ativo';

export function lerKellyGate(prefs: unknown): boolean {
  if (!prefs || typeof prefs !== 'object') return false;
  const v = (prefs as Record<string, unknown>)[CHAVE_KELLY_GATE];
  return v === true;
}

export function temKellyGate(prefs: unknown): boolean {
  if (!prefs || typeof prefs !== 'object') return false;
  return Object.prototype.hasOwnProperty.call(prefs, CHAVE_KELLY_GATE);
}

export function corpoKellyGate(valor: boolean): {
  kelly_gate_ativo: boolean;
} {
  return { [CHAVE_KELLY_GATE]: valor };
}
