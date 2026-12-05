// v22x37zd (decisão registrada): REAL pelo site. O site manda SO intencao +
// confirmacao dupla + stake + limite, assinados (HMAC) na fila. O PIN
// NAO existe aqui: fica no cofre do PC. Default OFF (OMNIDAYT_REAL_SITE).
import { createHmac, randomUUID, timingSafeEqual } from 'crypto';

export const CONFIRMACAO = 'LIGAR REAL';
export const FORMATO = /^[0-9]{1,6}(\.[0-9]{1,2})?$/;
export const INTENCAO_MIN_S = 3;
export const INTENCAO_MAX_S = 100;

function asc(s: string): string {
  return JSON.stringify(s).replace(/[\u007f-\uffff]/g, (c) =>
    '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'));
}
export function canon(v: unknown): string {
  if (v === null || v === undefined) return 'null';
  if (Array.isArray(v)) return '[' + v.map(canon).join(',') + ']';
  if (typeof v === 'object') {
    const o = v as Record<string, unknown>;
    return '{' + Object.keys(o).sort()
      .map((k) => asc(k) + ':' + canon(o[k])).join(',') + '}';
  }
  if (typeof v === 'string') return asc(v);
  if (typeof v === 'boolean') return v ? 'true' : 'false';
  return String(v);
}

export function tokenIntencao(segredo: string, ts: number, stake: string, limite: string): string {
  return createHmac('sha256', segredo)
    .update(`real-intent.${ts}.${stake}.${limite}`).digest('hex');
}

export function tokenOk(segredo: string, ts: number, stake: string, limite: string, token: string): boolean {
  const esperado = Buffer.from(tokenIntencao(segredo, ts, stake, limite));
  const dado = Buffer.from(String(token || ''));
  return esperado.length === dado.length && timingSafeEqual(esperado, dado);
}

export function parametrosValidos(stake: unknown, limite: unknown): boolean {
  return typeof stake === 'string' && typeof limite === 'string'
    && FORMATO.test(stake) && FORMATO.test(limite)
    && Number(stake) > 0 && Number(limite) > 0;
}

export function habilitado(): boolean {
  return process.env.OMNIDAYT_REAL_SITE === '1';
}

export function envRelay() {
  const url = (process.env.SUPABASE_URL || '').replace(/\/+$/, '');
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY || '';
  const segredo = process.env.ODT_RELAY_HMAC_SECRET || '';
  return url && key && segredo.trim() ? { url, key, segredo } : null;
}

export async function enfileirar(env: {url: string; key: string; segredo: string},
                                 kind: string, payload: Record<string, unknown>) {
  const ts = Math.floor(Date.now() / 1000);
  const nonce = randomUUID();
  const sig = createHmac('sha256', env.segredo)
    .update(`${ts}.${nonce}.${kind}.${canon(payload)}`).digest('hex');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const r = await fetch(`${env.url}/rest/v1/odt_commands`, {
      method: 'POST',
      headers: {apikey: env.key, Authorization: `Bearer ${env.key}`,
                'Content-Type': 'application/json', Prefer: 'return=minimal'},
      body: JSON.stringify({ts, nonce, kind, payload, sig, ack: false}),
      signal: controller.signal});
    return r.ok;
  } catch { return false; } finally { clearTimeout(timer); }
}
