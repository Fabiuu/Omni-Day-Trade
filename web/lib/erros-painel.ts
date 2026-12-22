// assistente 30/11: aba "Erros". Le linhas de odt_erros (papel = codigo do erro,
// modelo = modulo, corpo = "classe: msg || SOLUCAO: texto") e agrupa por
// modulo+codigo com contagem. Funcao pura, sem rede, sem segredo.
export interface ErroLinha {
  ts_epoch?: number;
  papel?: string;
  modelo?: string;
  corpo?: string;
}
export interface ErroAgrupado {
  codigo: string;
  modulo: string;
  classe: string;
  mensagem: string;
  solucao: string;
  contagem: number;
  ultimo_ts: number | null;
}

export const SOLUCAO_GENERICA =
  'Erro sem solucao catalogada: copie este codigo e a hora, reinicie o Omni; se repetir, envie este registro ao suporte.';

export function parseCorpo(corpo: unknown): { classe: string; mensagem: string; solucao: string } {
  const txt = typeof corpo === 'string' ? corpo : '';
  const partes = txt.split('|| SOLUCAO:');
  const cab = (partes[0] || '').trim();
  const solucao = partes.length > 1 ? partes.slice(1).join('|| SOLUCAO:').trim() : '';
  const i = cab.indexOf(': ');
  const classe = i > 0 ? cab.slice(0, i) : '';
  const mensagem = i > 0 ? cab.slice(i + 2) : cab;
  return { classe, mensagem, solucao: solucao || SOLUCAO_GENERICA };
}

export function agrupaErros(linhas: unknown): ErroAgrupado[] {
  if (!Array.isArray(linhas)) return [];
  const mapa = new Map<string, ErroAgrupado>();
  for (const l of linhas as ErroLinha[]) {
    if (!l || typeof l !== 'object') continue;
    const codigo = String(l.papel || 'DESCONHECIDO');
    const modulo = String(l.modelo || '-');
    const chave = modulo + '|' + codigo;
    const ts = typeof l.ts_epoch === 'number' ? l.ts_epoch : null;
    const p = parseCorpo(l.corpo);
    const atual = mapa.get(chave);
    if (!atual) {
      mapa.set(chave, { codigo, modulo, classe: p.classe, mensagem: p.mensagem, solucao: p.solucao, contagem: 1, ultimo_ts: ts });
    } else {
      atual.contagem += 1;
      if (ts !== null && (atual.ultimo_ts === null || ts > atual.ultimo_ts)) {
        atual.ultimo_ts = ts;
        atual.classe = p.classe;
        atual.mensagem = p.mensagem;
        atual.solucao = p.solucao;
      }
    }
  }
  return Array.from(mapa.values()).sort((a, b) => (b.ultimo_ts || 0) - (a.ultimo_ts || 0));
}

// Estado da fonte de erros. Lista vazia lida com credencial de usuario
// (sem service role) NAO prova ausencia de erros: o banco pode estar
// devolvendo vazio por falta de acesso. So a leitura 'service' vazia
// vale como "sem erros".
export type EstadoErros = 'indisponivel' | 'sem_erros' | 'vazio_nao_confirmado' | 'dados';
export const AVISO_VAZIO_NAO_CONFIRMADO =
  'nenhum erro visivel para esta conta; isso nao confirma que o motor esta sem erros';

export function classificaErros(ok: boolean, modo: string | null, linhas: unknown): EstadoErros {
  if (!ok || !Array.isArray(linhas)) return 'indisponivel';
  if (linhas.length > 0) return 'dados';
  // bug 8: leitura local (arquivo do PC) vazia tambem confirma.
  return modo === 'service' || modo === 'local' ? 'sem_erros' : 'vazio_nao_confirmado';
}
