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
