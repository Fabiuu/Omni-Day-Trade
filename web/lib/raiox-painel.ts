// Item 22: raio-x da operacao no painel. Le somente o contrato publico
// (/api/forex/relay/trades e /api/forex/relay/status). Funcao pura, sem
// rede, sem segredo. Sem dado: estado vazio/erro honesto, nunca inventa.
export type EstadoRaioX = 'ok' | 'vazio' | 'erro';

export interface OperacaoRaioX {
  par: string;
  direcao: string;
  resultado: string;
  hora: string;
}

export function classificaRaioX(ok: boolean, linhas: unknown): EstadoRaioX {
  if (!ok || !Array.isArray(linhas)) return 'erro';
  return linhas.length === 0 ? 'vazio' : 'ok';
}

export function resumeOperacoes(linhas: unknown): OperacaoRaioX[] {
  if (!Array.isArray(linhas)) return [];
  const out: OperacaoRaioX[] = [];
  for (const l of linhas as Record<string, unknown>[]) {
    if (!l || typeof l !== 'object') continue;
    out.push({
      par: String(l.symbol ?? l.par ?? '-'),
      direcao: String(l.direction ?? l.direcao ?? '-'),
      resultado: String(l.result ?? l.resultado ?? '-'),
      hora: String(l.ts ?? l.hora ?? '-'),
    });
  }
  return out;
}
