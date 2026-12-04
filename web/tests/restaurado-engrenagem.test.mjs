// ui/painel-novo (restaura v7-pets): o motivo (reason_code) por agente
// chega do relay na coluna ADITIVA 'agentes_motivos' e o adapter tem
// que repassa-lo (junto com peso, token da conta e estado do robo)
// para a engrenagem (/config) renderizar — sem endpoint novo.
// Como rodar: sh scripts/run_web_tests.sh (ou: cd web && npx tsc
//   lib/relay-painel.ts --outDir /tmp/relay-painel-build --module
//   commonjs --target es2022 --skipLibCheck && node --test
//   tests/restaurado-engrenagem.test.mjs)
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require2 = createRequire(import.meta.url);
const lib = require2('/tmp/relay-painel-build/relay-painel.js');

const votos = {
  favor: { action: 'CALL', confidence: 0.8 },
  contra: { action: null, confidence: null },
  analyst_technical: { action: 'CALL', confidence: 0.7 },
};
const trades = [
  { cycle_id: 'frxEURUSD:1:2', symbol: 'frxEURUSD', direction: 'CALL',
    contract_id: 21551855399, resultado: 'loss', stake: 1.0, payout: 1.72,
    ts_epoch: 1000, votos },
];
const status = {
  ts_epoch: 1500,
  estado_robo: 'operando',
  conta_demo_autenticada: true,
  agentes_motivos: { favor: 'call', contra: 'abstencao_modelo', analyst_technical: 'call' },
  agentes_pesos: { favor: 1.5, analyst_technical: 0.75 },
};

test('(1) motivo por agente: agentes_motivos chega em reason_code, inclusive sem voto', () => {
  const s = lib.adaptRelayStatus(status, trades, 'frxEURUSD', 1510);
  const byId = Object.fromEntries(s.agents.map(a => [a.id, a]));
  assert.equal(byId.favor.reason_code, 'call');
  assert.equal(byId.analyst_technical.reason_code, 'call');
  // sem voto observado o motivo continua disponivel (nao some com o voto)
  assert.equal(byId.contra.status, 'unavailable');
  assert.equal(byId.contra.reason_code, 'abstencao_modelo');
});

test('(1) peso por agente continua no adapter', () => {
  const s = lib.adaptRelayStatus(status, trades, 'frxEURUSD', 1510);
  const byId = Object.fromEntries(s.agents.map(a => [a.id, a]));
  assert.equal(byId.favor.peso, 1.5);
  assert.equal(byId.analyst_technical.peso, 0.75);
  assert.equal(byId.contra.peso, null);
});

test('(1) motivo invalido nao vaza: nao-string ou longo demais vira null', () => {
  const s = lib.adaptRelayStatus(
    { ...status, agentes_motivos: { favor: 42, analyst_technical: 'x'.repeat(65) } },
    trades, 'frxEURUSD', 1510);
  const byId = Object.fromEntries(s.agents.map(a => [a.id, a]));
  assert.equal(byId.favor.reason_code, null);
  assert.equal(byId.analyst_technical.reason_code, null);
});

test('(2) token da conta: conta_demo_autenticada repassada', () => {
  const ok = lib.adaptRelayStatus(status, trades, 'frxEURUSD', 1510);
  assert.equal(ok.conta_demo_autenticada, true);
  const sem = lib.adaptRelayStatus(
    { ...status, conta_demo_autenticada: false }, trades, 'frxEURUSD', 1510);
  assert.equal(sem.conta_demo_autenticada, false);
  const ausente = lib.adaptRelayStatus(
    { ...status, conta_demo_autenticada: undefined }, trades, 'frxEURUSD', 1510);
  assert.equal(ausente.conta_demo_autenticada, null);
});

test('(3) estado do robo: estado_robo repassado para o rodape do grafico', () => {
  const s = lib.adaptRelayStatus(status, trades, 'frxEURUSD', 1510);
  assert.equal(s.estado_robo, 'operando');
  const halt = lib.adaptRelayStatus(
    { ...status, estado_robo: 'halt' }, trades, 'frxEURUSD', 1510);
  assert.equal(halt.estado_robo, 'halt');
});
