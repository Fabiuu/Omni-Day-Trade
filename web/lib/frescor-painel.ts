// assistente 30/11 (decisão registrada): topo sem conexao nunca mostra estado do
// robo. Texto pedido: 'SEM CONEXAO COM O PC (ultimo sinal hh:mm)'; se
// nunca houve sinal, sem hora (nada inventado). Puro, sem React.
export const LIMITE_VIVO_S = 900;

export function horaBRT(epochS: number | null | undefined): string | null {
  if (typeof epochS !== 'number' || !Number.isFinite(epochS) || epochS <= 0) return null;
  return new Intl.DateTimeFormat('pt-BR', {
    hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'America/Sao_Paulo',
  }).format(new Date(epochS * 1000));
}

export interface EntradaRotuloRobo {
  temDado: boolean;
  ehRelay: boolean;
  vivo: boolean;
  estado: string | null;
  execucaoPermitida?: boolean;
  ultimoSinalEpoch: number | null;
}

export interface RotuloRobo { texto: string; semConexao: boolean }

export function rotuloRobo(e: EntradaRotuloRobo): RotuloRobo {
  if (!e.temDado || (e.ehRelay && !e.vivo)) {
    const hora = horaBRT(e.ultimoSinalEpoch);
    return { texto: hora ? `SEM CONEXÃO COM O PC (último sinal ${hora})` : 'SEM CONEXÃO COM O PC', semConexao: true };
  }
  if (e.ehRelay) {
    const t = e.estado === 'operando' ? 'OPERANDO' : e.estado === 'pausado' ? 'PAUSADO' : e.estado === 'halt' ? 'HALT' : 'AGUARDANDO DADOS';
    return { texto: `ROBÔ · ${t}`, semConexao: false };
  }
  return { texto: `ROBÔ · ${e.execucaoPermitida ? 'LIGADO' : 'PAUSADO'}`, semConexao: false };
}

// Heartbeat no futuro alem do skew de relogio (PC x navegador) e dado
// corrompido, nao sinal vivo: sem o teto, ts futuro mostrava o robo
// operando para sempre. Skew pequeno segue vivo (relogio adiantado).
export const SKEW_FUTURO_S = 120;
export function heartbeatVivo(ts: number | null | undefined, agora: number, limite = 900): boolean {
  if (typeof ts !== 'number' || !Number.isFinite(ts) || ts <= 0) return false;
  if (typeof agora !== 'number' || !Number.isFinite(agora)) return false;
  const idade = agora - ts;
  return idade >= -SKEW_FUTURO_S && idade < limite;
}

export interface EstadoPoll<T> { dado: T | null; reconectando: boolean }
export function aplicaPoll<T>(estadoAnterior: EstadoPoll<T>, resultado: { sucesso: boolean; dado: T | null }): EstadoPoll<T> {
  return resultado.sucesso
    ? { dado: resultado.dado, reconectando: false }
    : { dado: estadoAnterior.dado, reconectando: true };
}

// diagnóstico Disk IO Supabase 06/12: com o painel desconectado (sem
// status), o polling repete leituras em tabelas vazias a cada 5 s; o
// intervalo longo reduz essas leituras até o status voltar. Com dado,
// o intervalo base não muda.
export const POLL_DESCONECTADO_MS = 30000;
export function intervaloPoll(temDado: boolean, baseMs: number): number {
  return temDado ? baseMs : POLL_DESCONECTADO_MS;
}

// Pill do topo: HALT observado vence qualquer rotulo de operacao.
// Sem conexao continua vencendo estado velho (nunca mostra HALT velho).
export interface EntradaPillRobo {
  semConexao: boolean;
  textoSemConexao: string;
  halt: boolean;
  pausado: boolean;
  observado: boolean;
}

export interface PillRobo { texto: string; dot: string }

export function pillRobo(e: EntradaPillRobo): PillRobo {
  if (e.semConexao) return { texto: e.textoSemConexao, dot: 'v7-pill-dot ambar' };
  if (e.halt) return { texto: 'Robô em HALT · Forex 15 min', dot: 'v7-pill-dot ambar' };
  if (e.pausado) return { texto: 'Robô pausado · Forex 15 min', dot: 'v7-pill-dot ambar' };
  if (e.observado) return { texto: 'Robô operando · Forex 15 min', dot: 'v7-pill-dot' };
  return { texto: 'Robô · Forex 15 min', dot: 'v7-pill-dot' };
}

// Parciais bugs 8/9 (campo build 603): a base 'unavailable' do
// continuo/forex local (sem linha do par, 200 marcado) era aceita
// pelo front e sobrescrevia os votos do relay; no poll seguinte os
// votos voltavam - oscilacao. Status local so vale com linha do par,
// status observed, idade de ate 2 bordas e algum agente observado
// ou com motivo real (abstencao). Sem isso, o painel cai para o
// relay ou preserva o ultimo dado.
export function temVotoObservado(agents: unknown): boolean {
  if (!Array.isArray(agents)) return false;
  return agents.some((a) => {
    if (!a || typeof a !== 'object') return false;
    const r = a as Record<string, unknown>;
    if (r.status === 'observed') return true;
    return typeof r.reason_code === 'string' && r.reason_code.length > 0;
  });
}

// Bug 9: sem par escolhido na engrenagem, o painel nao pode forcar
// um simbolo fixo. Sem query, o backend ancora no ultimo ciclo com
// votos e devolve symbol+quorum_dir da mesma linha; com escolha
// explicita, o simbolo pedido continua obrigatorio.
export function urlStatusContinuo(symbol: string, automatico: boolean): string {
  return automatico
    ? '/api/continuo/status'
    : `/api/continuo/status?symbol=${encodeURIComponent(symbol)}`;
}

export function aceitaStatusLocal(v: unknown, symbol: string | null): boolean {
  if (!v || typeof v !== 'object') return false;
  const r = v as Record<string, unknown>;
  if (r.schema_version !== 1 || typeof r.symbol !== 'string'
      || (symbol !== null && r.symbol !== symbol)) return false;
  if (!Array.isArray(r.agents) || r.agents.length !== 11) return false;
  if (r.conta !== null && r.conta !== 'DEMO') return false;
  if (r.linha_simbolo === false) return false;
  if (r.status !== 'observed') return false;
  if (typeof r.age_s === 'number' && Number.isFinite(r.age_s)
      && r.age_s > 1800) return false;
  return temVotoObservado(r.agents);
}

// Poll novo sem nenhum voto (relay com agentes={} transitorio entre
// bordas) nao apaga os votos da borda anterior do mesmo par enquanto
// eles forem recentes (<= 2 bordas pelo heartbeat anterior). O resto
// do status novo (saldo, estado, candles) segue valendo.
export function preservaVotos<T extends Record<string, any>>(
  anterior: T | null, novo: T, agoraS: number,
): T {
  if (!anterior || anterior.symbol !== novo.symbol) return novo;
  if (temVotoObservado(novo.agents)) return novo;
  if (!temVotoObservado(anterior.agents)) return novo;
  const hb = anterior.heartbeat_ts_epoch;
  if (typeof hb === 'number' && Number.isFinite(hb)
      && agoraS - hb > 1800) return novo;
  const out: Record<string, any> = { ...novo, agents: anterior.agents };
  if ((novo.atlas?.confidence === null
        || novo.atlas?.confidence === undefined)
      && anterior.atlas) out.atlas = anterior.atlas;
  return out as T;
}
