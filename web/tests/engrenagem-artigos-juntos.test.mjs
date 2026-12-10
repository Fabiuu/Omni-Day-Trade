// Engrenagem (config): os artigos de telemetria convivem juntos — um merge
// não pode apagar o outro em silêncio (dica Fabin 20:10, após o conflito
// aditivo #301 x #305 em relay-painel.ts/config-extras.tsx).
// Hoje cobre calibracao_estabilidade (item 12) + saude_fontes (item 36);
// a #302 (volatilidade extrema, item 21) estende ESTE arquivo com o 3o
// assert ao entrar — se o merge dela apagar calibracao ou saude, quebra aqui.
// Como rodar: cd web && bash scripts/run_web_tests.sh
// (o script compila lib/relay-painel.ts para /tmp/relay-painel-build,
// caminho que os testes .mjs usam).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
const require2 = createRequire(import.meta.url);
const lib = require2('/tmp/relay-painel-build/relay-painel.js');

const ler = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');

const trades = [];
const statusBase = { ts_epoch: 1500, stop_dono: false };

function calibracaoValida() {
  return { estavel: true, desvio_split_half: 0.04, desvio_medidor: 0.06, n: 250 };
}
function saudeValida() {
  return {
    feed: { estado: 'OK', idade_s: 12.3, erro: null, ultimo_ok: 1700000000 },
    news: { estado: 'ATENCAO', idade_s: 300.5, erro: 'timeout 5s', ultimo_ok: 1699999000 },
  };
}

test('adapter: calibracao e saude JUNTOS passam sanitizados no mesmo status', () => {
  const com = lib.adaptRelayStatus(
    { ...statusBase, calibracao_estabilidade: calibracaoValida(), saude_fontes: saudeValida() },
    trades, 'frxEURUSD', 1600);
  assert.deepEqual(com.calibracao_estabilidade, calibracaoValida(), 'calibracao sumiu com saude presente');
  assert.deepEqual(com.saude_fontes, saudeValida(), 'saude sumiu com calibracao presente');
});

test('adapter: um deformado vira null so ele; o valido segue intacto', () => {
  const out = lib.adaptRelayStatus(
    { ...statusBase, calibracao_estabilidade: { estavel: true }, saude_fontes: saudeValida() },
    trades, 'frxEURUSD', 1600);
  assert.equal(out.calibracao_estabilidade, null);
  assert.deepEqual(out.saude_fontes, saudeValida());
  const out2 = lib.adaptRelayStatus(
    { ...statusBase, calibracao_estabilidade: calibracaoValida(), saude_fontes: 'texto' },
    trades, 'frxEURUSD', 1600);
  assert.deepEqual(out2.calibracao_estabilidade, calibracaoValida());
  assert.equal(out2.saude_fontes, null);
});

test('adapter: sem as chaves (ausente = sem registro), ambos null', () => {
  const sem = lib.adaptRelayStatus(statusBase, trades, 'frxEURUSD', 1600);
  assert.equal(sem.calibracao_estabilidade, null);
  assert.equal(sem.saude_fontes, null);
});

test('fonte: os artigos dos dois itens estao juntos na engrenagem', () => {
  const src = ler('../app/config/config-extras.tsx');
  assert.match(src, /CALIBRAÇÃO · ESTABILIDADE/, 'artigo da calibracao (item 12) sumiu da engrenagem');
  assert.match(src, /SAÚDE DAS FONTES/, 'artigo da saude das fontes (item 36) sumiu da engrenagem');
  assert.match(src, /data\?\.calibracao_estabilidade/, 'render da calibracao sumiu');
  assert.match(src, /data\?\.saude_fontes/, 'render da saude sumiu');
});
