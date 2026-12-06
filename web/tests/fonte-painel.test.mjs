// Como rodar: cd web && npx tsc lib/fonte-painel.ts --outDir /tmp/fonte-painel-build \
//   --module commonjs --target es2022 --skipLibCheck && node --test tests/fonte-painel.test.mjs
// Decisão registrada (06/12, Quest): com NEXT_PUBLIC_PAINEL_FONTE=relay
// o painel NÃO chama /api/forex/history, /api/forex/candles nem
// /api/backup/status — rotas PC-locais que dão 503/404 esperados na
// Vercel; o relay já entrega histórico/candles no heartbeat. Sem DOM
// aqui: o teste prova a decisão no helper puro e a fiação no fonte
// dos dois componentes (mesmo padrão de config-nav.test.mjs).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const lib = createRequire(import.meta.url)('/tmp/fonte-painel-build/fonte-painel.js');
const ler = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');

test('relay pula as rotas locais; qualquer outra fonte mantém o comportamento atual', () => {
  assert.equal(lib.pulaRotasLocais('relay'), true);
  for (const f of [undefined, null, '', 'local', 'RELAY', 'Relay', ' relay']) {
    assert.equal(lib.pulaRotasLocais(f), false, `fonte ${JSON.stringify(f)} não deve pular rotas locais`);
  }
});

test('a lista de rotas puladas com relay é exatamente history, candles e backup/status', () => {
  assert.deepEqual([...lib.ROTAS_LOCAIS_PULADAS_COM_RELAY], [
    '/api/forex/history',
    '/api/forex/candles',
    '/api/backup/status',
  ]);
});

test('ForexStatusPanel condiciona os 3 fetches locais à fonte', () => {
  const src = ler('../app/ForexStatusPanel.tsx');
  const guardas = src.match(/pulaRotasLocais\(process\.env\.NEXT_PUBLIC_PAINEL_FONTE\)/g) || [];
  assert.equal(guardas.length, 3, `esperava 3 guardas (history, candles, BackupLinha), achei ${guardas.length}`);
  // Cada fetch local é precedido pela guarda no mesmo arquivo
  // (history e backup usam aspas simples; candles usa template literal).
  const fetches = {
    '/api/forex/history': `fetch('/api/forex/history'`,
    '/api/forex/candles': 'fetch(`/api/forex/candles',
    '/api/backup/status': `fetch('/api/backup/status'`,
  };
  for (const [rota, padrao] of Object.entries(fetches)) {
    const iFetch = src.indexOf(padrao);
    assert.ok(iFetch > 0, `fetch de ${rota} não encontrado em ForexStatusPanel.tsx`);
    assert.ok(src.slice(0, iFetch).includes('pulaRotasLocais(process.env.NEXT_PUBLIC_PAINEL_FONTE)'),
      `${rota} tem de ser precedido pela guarda de relay`);
  }
  // O fetch de history vive no ramo else da guarda (relay vai direto pro relay).
  assert.match(src, /if\s*\(pulaRotasLocais\(process\.env\.NEXT_PUBLIC_PAINEL_FONTE\)\)\s*\{await historicoDoRelay\(\);\}\s*else\s*\{try\s*\{/,
    'o fetch de history tem de estar no else da guarda (relay vai direto pro relay)');
  // O efeito de candles retorna antes de qualquer fetch quando a fonte é relay.
  assert.match(src, /if\s*\(pulaRotasLocais\(process\.env\.NEXT_PUBLIC_PAINEL_FONTE\)\)return;\s*\n\s*if\s*\(data\?\.source==='relay'\)return;/,
    'o efeito de candles tem de retornar antes do fetch quando a fonte é relay');
});

test('BackupAviso condiciona o fetch de backup/status à fonte', () => {
  const src = ler('../app/BackupAviso.tsx');
  const guardas = src.match(/pulaRotasLocais\(process\.env\.NEXT_PUBLIC_PAINEL_FONTE\)/g) || [];
  assert.equal(guardas.length, 1, `esperava 1 guarda em BackupAviso.tsx, achei ${guardas.length}`);
  const iFetch = src.indexOf(`fetch('/api/backup/status'`);
  assert.ok(iFetch > 0, 'fetch de /api/backup/status não encontrado em BackupAviso.tsx');
  assert.ok(src.slice(0, iFetch).includes('pulaRotasLocais(process.env.NEXT_PUBLIC_PAINEL_FONTE)'),
    'o fetch de backup/status tem de ser precedido pela guarda de relay');
});
