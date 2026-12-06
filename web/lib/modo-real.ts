// ui/modo-real-avisos (decisão registrada): logica PURA da parte visual do
// modo REAL (faixa "REAL ATIVO" + aviso "reiniciou"). Sem fetch, sem DOM,
// sem relogio: o componente decide a ordem das fontes e a persistencia.
// Funcoes totais: entrada ausente/null/malformada = escondido, nunca
// excecao. Nada aqui liga rota nem muda modo.

export type ModoConta = 'DEMO' | 'REAL';

// Campo `reinicio` do status: publicado pelo motor no MESMO payload de
// status que o painel ja le (local e relay). em_epoch em segundos.
export type ReinicioStatus = { em_epoch: number; modo: ModoConta; motivo?: string };

// Chave do localStorage: ultimo em_epoch de reinicio dispensado pelo
// clique no X. Um em_epoch diferente reexibe o aviso.
export const REINICIO_DISPENSADO_CHAVE = 'odt-reinicio-dispensado';

// motivo: texto curto opcional do motor; limite para nao estourar a pilula.
const MOTIVO_MAX = 120;

export function validarReinicio(valor: unknown): ReinicioStatus | null {
  if (valor === null || typeof valor !== 'object' || Array.isArray(valor)) return null;
  const v = valor as Record<string, unknown>;
  const em = v.em_epoch;
  if (typeof em !== 'number' || !Number.isFinite(em) || em <= 0) return null;
  if (v.modo !== 'DEMO' && v.modo !== 'REAL') return null;
  const out: ReinicioStatus = { em_epoch: Math.floor(em), modo: v.modo };
  // motivo errado/malformado nao esconde o aviso: so e descartado
  // (o nucleo do aviso sao em_epoch + modo). Motivo longo e cortado.
  if (typeof v.motivo === 'string') {
    const m = v.motivo.trim();
    if (m.length > 0) out.motivo = m.length > MOTIVO_MAX ? m.slice(0, MOTIVO_MAX) : m;
  }
  return out;
}

export function textoReinicio(r: ReinicioStatus): string {
  return r.modo === 'REAL' ? 'reiniciou em REAL' : 'reiniciou em DEMO';
}

// Faixa "REAL ATIVO": so quando a conta em uso e REAL.
export function mostrarFaixaReal(contaAtual: string | null | undefined): boolean {
  return contaAtual === 'REAL';
}

// Aviso visivel = reinicio valido E em_epoch ainda nao dispensado.
// emEpochDispensado null = nada dispensado.
export function reinicioVisivel(reinicio: unknown, emEpochDispensado: number | null): ReinicioStatus | null {
  const r = validarReinicio(reinicio);
  if (r === null) return null;
  if (emEpochDispensado !== null && emEpochDispensado === r.em_epoch) return null;
  return r;
}

// Armazenamento injetavel (o componente passa window.localStorage);
// leitura tolerante: valor ausente/invalido = nada dispensado.
export function lerEmEpochDispensado(armazenamento: { getItem(chave: string): string | null }): number | null {
  try {
    const raw = armazenamento.getItem(REINICIO_DISPENSADO_CHAVE);
    if (raw === null) return null;
    const n = Number(raw);
    return Number.isFinite(n) && n > 0 ? Math.floor(n) : null;
  } catch {
    return null;
  }
}

// Grava o em_epoch dispensado; nunca lanca (o armazenamento pode negar).
export function dispensarReinicio(emEpoch: number, armazenamento: { setItem(chave: string, valor: string): void }): boolean {
  try {
    armazenamento.setItem(REINICIO_DISPENSADO_CHAVE, String(Math.floor(emEpoch)));
    return true;
  } catch {
    return false;
  }
}
