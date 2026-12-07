// Item 16 (fase 2): toggle da exposicao por moeda no painel + leitura
// da exposicao atual do relay.
// Como rodar: cd web && bash scripts/run_web_tests.sh
// (compila lib/relay-painel.ts para /tmp/relay-painel-build, como os
// testes do adapter). Sem DOM aqui: o teste do painel le o fonte e
// garante o switch, a chave de preferencia e a leitura fail-closed; o
// teste do adapter chama adaptRelayStatus de verdade.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const require2 = createRequire(import.meta.url);
const lib = require2('/tmp/relay-painel-build/relay-painel.js');

const ler = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');

function flagsSection() {
  const src = ler('../app/config/config-extras.tsx');
  const m = src.match(/export function FlagsSection\(\) \{([\s\S]*?)\n\}\n/);
  assert.ok(m, 'FlagsSection nao encontrada em app/config/config-extras.tsx');
  return m[1];
}

test('toggle da exposicao: switch com aria-label e estado OFF por padrao', () => {
  const sec = flagsSection();
  assert.match(sec, /aria-label="Exposição por moeda"/, 'o switch tem aria-label Exposição por moeda');
  assert.match(sec, /role="switch"/, 'o controle e um switch');
  assert.match(sec, /className=\{'v7-switch' \+ \(exposicao \? ' on' : ''\)\}/, 'o switch usa a classe v7-switch com estado on');
  assert.match(sec, /useState\(false\)/, 'o toggle nasce DESLIGADO por padrao');
  assert.match(sec, /aria-checked=\{exposicao\}/, 'aria-checked reflete o estado');
});

test('toggle da exposicao: grava e le a preferencia local certa', () => {
  const sec = flagsSection();
  assert.match(sec, /localStorage\.getItem\('odt_exposicao_moeda'\) === '1'/, 'le a chave odt_exposicao_moeda (1 = ligado)');
  assert.match(sec, /localStorage\.setItem\('odt_exposicao_moeda', novo \? '1' : '0'\)/, 'grava 1/0 na mesma chave ao alternar');
  assert.match(sec, /'● Ligado'.*'○ Desligado'|○ Desligado/, 'o rotulo mostra Ligado/Desligado');
});

test('tela da exposicao: le o relay e mostra sem dados ou sem exposicao sem inventar numero', () => {
  const sec = flagsSection();
  assert.match(sec, /fetch\('\/api\/forex\/relay\/status'/, 'busca o status do relay');
  assert.match(sec, /adaptRelayStatus\(sj, \[\], 'frxEURUSD'/, 'adapta o status com o adapter do painel');
  assert.match(sec, /v\.exposicao_moeda/, 'le a chave exposicao_moeda do status adaptado');
  assert.match(sec, /sem dados/, 'sem dado do relay mostra sem dados');
  assert.match(sec, /sem exposição aberta/, 'mapa vazio mostra sem exposicao aberta');
});

const statusBase = { ts_epoch: 1500, stop_dono: false };
const trades = [];

test('adapter: repassa o mapa de exposicao valido', () => {
  const s = lib.adaptRelayStatus({ ...statusBase, exposicao_moeda: { EUR: 1, USD: -1 } }, trades, 'frxEURUSD', 1510);
  assert.deepEqual(s.exposicao_moeda, { EUR: 1, USD: -1 });
});

test('adapter: mapa vazio fica {} (sem exposicao, nao null)', () => {
  const s = lib.adaptRelayStatus({ ...statusBase, exposicao_moeda: {} }, trades, 'frxEURUSD', 1510);
  assert.deepEqual(s.exposicao_moeda, {});
});

test('adapter: chave ausente ou invalida vira null', () => {
  const s1 = lib.adaptRelayStatus(statusBase, trades, 'frxEURUSD', 1510);
  assert.equal(s1.exposicao_moeda, null);
  const s2 = lib.adaptRelayStatus({ ...statusBase, exposicao_moeda: 'EUR' }, trades, 'frxEURUSD', 1510);
  assert.equal(s2.exposicao_moeda, null);
});

test('adapter: entradas invalidas sao descartadas, validas passam', () => {
  const s = lib.adaptRelayStatus(
    { ...statusBase, exposicao_moeda: { EUR: 1, eur: 1, USD: 'x', JPY: 1.5, GBP: Number.NaN, CHF: -2 } },
    trades, 'frxEURUSD', 1510);
  assert.deepEqual(s.exposicao_moeda, { EUR: 1, CHF: -2 });
});
