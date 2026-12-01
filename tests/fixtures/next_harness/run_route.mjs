// Executa UM route.ts real com reenv/fetch simulados e imprime o
// desfecho em JSON. Uso:
//   node --experimental-strip-types run_route.mjs <route.ts> <metodo> \
//        <url> <envJSON> <cenarioFetchJSON>
// cenarioFetchJSON: {"kind":"ok","body":...} | {"kind":"status","status":N}
//   | {"kind":"throw"} | {"kind":"texto"}
// Registra TODAS as chamadas de fetch (url, method) p/ paridade de alvo.
import { pathToFileURL } from 'node:url';
import path from 'node:path';

const [routePath, metodo, url, envJson, cenarioJson] = process.argv.slice(2);
const env = JSON.parse(envJson);
for (const k of ['OMNIDAYT_API_URL', 'OMNIDAYT_PAINEL_READONLY',
                 'OMNIDAYT_DEMO_STOP_BRIDGE', 'OMNIDAYT_DEMO_STOP_URL']) {
  delete process.env[k];
  if (k in env) process.env[k] = env[k];
}
const cenario = JSON.parse(cenarioJson);
const fetchCalls = [];
globalThis.fetch = async (u, opts = {}) => {
  fetchCalls.push({ url: String(u), method: opts.method ?? 'GET' });
  if (cenario.kind === 'throw') throw new Error('rede');
  if (cenario.kind === 'texto') {
    return { ok: true, json: async () => { throw new Error('nao json'); } };
  }
  if (cenario.kind === 'status') {
    return { ok: false, status: cenario.status,
             json: async () => ({ detail: 'upstream' }) };
  }
  return { ok: true, status: 200, json: async () => cenario.body };
};
const u = new URL(url);
const request = {
  method: metodo,
  nextUrl: { pathname: u.pathname, search: u.search,
             searchParams: u.searchParams },
};
const mod = await import(pathToFileURL(path.resolve(routePath)).href);
const fn = mod[metodo];
let out;
if (typeof fn !== 'function') {
  // route.ts sem o metodo exportado: o Next devolve 405 de framework
  out = { framework405: true };
} else {
  const r = await fn(request);
  out = { status: r.status, body: r.body, headers: r.headers };
}
console.log(JSON.stringify({ resultado: out, fetch_calls: fetchCalls }));
