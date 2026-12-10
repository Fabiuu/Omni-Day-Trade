// Saude das fontes de dados/noticias no painel (item 36, registro).
// Como rodar: cd web && bash scripts/run_web_tests.sh
// (o script compila lib/relay-painel.ts para /tmp/relay-painel-build,
// caminho que os testes .mjs usam).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require2 = createRequire(import.meta.url);
const lib = require2('/tmp/relay-painel-build/relay-painel.js');

const trades = [];
const statusBase = { ts_epoch: 1500, stop_dono: false };

function fonteValida() {
  return {
    estado: 'OK',
    idade_s: 12.3,
    erro: null,
    ultimo_ok: 1700000000,
  };
}
function saudeValida() {
  return {
    feed: fonteValida(),
    news: { estado: 'ATENCAO', idade_s: 300.5, erro: 'timeout 5s', ultimo_ok: 1699999000 },
    cot: { estado: 'FALHA', idade_s: 3600, erro: 'http 500', ultimo_ok: null },
    gdelt_doc: { estado: 'SEM_REGISTRO', idade_s: null, erro: null, ultimo_ok: null },
  };
}

test('validarSaudeFontes: payload valido passa intacto', () => {
  assert.deepEqual(lib.validarSaudeFontes(saudeValida()), saudeValida());
});

test('validarSaudeFontes: ausente ou deformado vira null', () => {
  for (const v of [undefined, null, 'x', 42, [], true]) assert.equal(lib.validarSaudeFontes(v), null);
  assert.equal(lib.validarSaudeFontes({}), null);
});

test('validarSaudeFontes: fonte com estado invalido e descartada, validas seguem', () => {
  const v = saudeValida();
  v.news = { estado: 'VIVA', idade_s: 1, erro: null, ultimo_ok: 1 };
  v.cot = 'texto';
  const out = lib.validarSaudeFontes(v);
  assert.deepEqual(Object.keys(out).sort(), ['feed', 'gdelt_doc']);
});

test('validarSaudeFontes: campo deformado vira null, fonte segue', () => {
  const v = saudeValida();
  v.feed = { estado: 'OK', idade_s: -5, erro: 123, ultimo_ok: 0 };
  const out = lib.validarSaudeFontes(v);
  assert.deepEqual(out.feed, { estado: 'OK', idade_s: null, erro: null, ultimo_ok: null });
});

test('validarSaudeFontes: erro maior que 64 e truncado, chave invalida descartada', () => {
  const v = saudeValida();
  v.feed = { estado: 'OK', idade_s: 1, erro: 'e'.repeat(100), ultimo_ok: 1 };
  v['Fonte Invalida'] = fonteValida();
  v['F'.repeat(40)] = fonteValida();
  const out = lib.validarSaudeFontes(v);
  assert.equal(out.feed.erro.length, 64);
  assert.equal(out['Fonte Invalida'], undefined);
  assert.equal(out['F'.repeat(40)], undefined);
});

test('validarSaudeFontes: sem fonte valida vira null', () => {
  assert.equal(lib.validarSaudeFontes({ a: { estado: 'X' } }), null);
  assert.equal(lib.validarSaudeFontes({ a: 1, b: 'x' }), null);
});

test('adaptRelayStatus: saude_fontes passa sanitizada; ausente vira null', () => {
  const com = lib.adaptRelayStatus({ ...statusBase, saude_fontes: saudeValida() }, trades, 'frxEURUSD', 1600);
  assert.deepEqual(com.saude_fontes, saudeValida());
  const sem = lib.adaptRelayStatus(statusBase, trades, 'frxEURUSD', 1600);
  assert.equal(sem.saude_fontes, null);
  const ruim = lib.adaptRelayStatus({ ...statusBase, saude_fontes: 'texto' }, trades, 'frxEURUSD', 1600);
  assert.equal(ruim.saude_fontes, null);
});
