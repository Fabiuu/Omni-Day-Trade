// ui/modo-real-avisos (decisão registrada): parte VISUAL do modo REAL
// (faixa "REAL ATIVO" + aviso "reiniciou"). Como rodar: igual ao
// halt-painel.test.mjs (tsc para /tmp/modo-real-build e
// /tmp/relay-painel-build, via web/scripts/run_web_tests.sh).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
const require2 = createRequire(import.meta.url);
const lib = require2('/tmp/modo-real-build/modo-real.js');
const relay = require2('/tmp/relay-painel-build/relay-painel.js');
const panel = readFileSync(new URL('../app/ForexStatusPanel.tsx', import.meta.url), 'utf8');
const avisos = readFileSync(new URL('../app/ModoRealAvisos.tsx', import.meta.url), 'utf8');
const css = readFileSync(new URL('../app/v7.css', import.meta.url), 'utf8');

function armazenamentoFake(valorInicial) {
  let v = valorInicial === undefined ? null : valorInicial;
  return {
    getItem: () => v,
    setItem: (_k, nv) => { v = nv; },
    lido: () => v,
  };
}

test('faixa REAL ATIVO: so em REAL, DEMO some', () => {
  assert.equal(lib.mostrarFaixaReal('REAL'), true);
  assert.equal(lib.mostrarFaixaReal('DEMO'), false);
  assert.equal(lib.mostrarFaixaReal(null), false);
  assert.equal(lib.mostrarFaixaReal(undefined), false);
  assert.equal(lib.mostrarFaixaReal('real'), false);
  assert.equal(lib.mostrarFaixaReal(''), false);
});

test('reinicio: valido normaliza (floor + motivo aparado)', () => {
  assert.deepEqual(lib.validarReinicio({ em_epoch: 1700000000.5, modo: 'REAL' }),
    { em_epoch: 1700000000, modo: 'REAL' });
  assert.deepEqual(lib.validarReinicio({ em_epoch: 1700000000, modo: 'DEMO', motivo: '  queda de energia  ' }),
    { em_epoch: 1700000000, modo: 'DEMO', motivo: 'queda de energia' });
  const longo = lib.validarReinicio({ em_epoch: 1700000000, modo: 'REAL', motivo: 'x'.repeat(200) });
  assert.equal(longo.motivo.length, 120);
  // motivo com tipo errado nao esconde o aviso: so e descartado.
  assert.deepEqual(lib.validarReinicio({ em_epoch: 1700000000, modo: 'REAL', motivo: 42 }),
    { em_epoch: 1700000000, modo: 'REAL' });
});

test('reinicio: ausente/null/malformado = escondido', () => {
  for (const ruim of [undefined, null, 'x', 42, [], true,
    {}, { modo: 'REAL' }, { em_epoch: 1700000000 },
    { em_epoch: 0, modo: 'REAL' }, { em_epoch: -5, modo: 'REAL' },
    { em_epoch: NaN, modo: 'REAL' }, { em_epoch: '1700000000', modo: 'REAL' },
    { em_epoch: 1700000000, modo: 'X' }, { em_epoch: 1700000000, modo: 'real' }]) {
    assert.equal(lib.validarReinicio(ruim), null, JSON.stringify(ruim));
  }
});

test('reinicio: texto REAL vs DEMO', () => {
  assert.equal(lib.textoReinicio({ em_epoch: 1, modo: 'REAL' }), 'reiniciou em REAL');
  assert.equal(lib.textoReinicio({ em_epoch: 1, modo: 'DEMO' }), 'reiniciou em DEMO');
});

test('reinicio: fechar vale ate em_epoch novo', () => {
  const r = { em_epoch: 1700000000, modo: 'REAL' };
  assert.deepEqual(lib.reinicioVisivel(r, null), r);
  assert.equal(lib.reinicioVisivel(r, 1700000000), null);
  assert.deepEqual(lib.reinicioVisivel(r, 1699999999), r);
  assert.deepEqual(lib.reinicioVisivel({ em_epoch: 1700000001, modo: 'REAL' }, 1700000000),
    { em_epoch: 1700000001, modo: 'REAL' });
  assert.equal(lib.reinicioVisivel(null, null), null);
  assert.equal(lib.reinicioVisivel({ em_epoch: 0, modo: 'REAL' }, null), null);
});

test('reinicio: dispensa persiste no armazenamento (ida e volta)', () => {
  const arm = armazenamentoFake();
  assert.equal(lib.lerEmEpochDispensado(arm), null);
  assert.equal(lib.dispensarReinicio(1700000000.9, arm), true);
  assert.equal(arm.lido(), '1700000000');
  assert.equal(lib.lerEmEpochDispensado(arm), 1700000000);
  assert.equal(lib.lerEmEpochDispensado(armazenamentoFake('lixo')), null);
  assert.equal(lib.lerEmEpochDispensado(armazenamentoFake('0')), null);
  const quebrado = { getItem: () => { throw new Error('negado'); }, setItem: () => { throw new Error('negado'); } };
  assert.equal(lib.lerEmEpochDispensado(quebrado), null);
  assert.equal(lib.dispensarReinicio(1, quebrado), false);
});

test('relay: reinicio repassado validado, ausente/malformado = null', () => {
  const status = { ts_epoch: 1500, stop_dono: false };
  const a = relay.adaptRelayStatus(
    { ...status, reinicio: { em_epoch: 1700000000, modo: 'REAL', motivo: 'queda' } },
    [], 'frxEURUSD', 1510);
  assert.deepEqual(a.reinicio, { em_epoch: 1700000000, modo: 'REAL', motivo: 'queda' });
  assert.equal(relay.adaptRelayStatus(status, [], 'frxEURUSD', 1510).reinicio, null);
  assert.equal(relay.adaptRelayStatus(
    { ...status, reinicio: { em_epoch: 0, modo: 'REAL' } }, [], 'frxEURUSD', 1510).reinicio, null);
  assert.equal(relay.adaptRelayStatus(
    { ...status, reinicio: 'reiniciou' }, [], 'frxEURUSD', 1510).reinicio, null);
});

test('painel: faixa e aviso renderizados com os dados certos', () => {
  assert.ok(panel.includes('<FaixaRealAtivo conta={contaAtual} />'), 'faixa com a conta em uso');
  assert.ok(panel.includes('<ReinicioAviso reinicio={data?.reinicio} />'), 'aviso com o campo do status');
  assert.ok(panel.includes('reinicio?:ReinicioStatus|null'), 'Status tipa o campo reinicio');
  assert.ok(avisos.includes("if (!mostrarFaixaReal(conta)) return null"), 'faixa some em DEMO no componente');
  assert.ok(avisos.includes('reinicioVisivel(reinicio, dispensado)'), 'aviso passa pelo visivel (dispensado)');
  assert.ok(avisos.includes('localStorage'), 'dispensa guardada no localStorage');
});

test('painel: toggle mostra o modo ativo, clique segue no STUB sem fetch', () => {
  assert.ok(panel.includes("className={contaAtual==='REAL'?'on on-real':''}"), 'REAL ativo em vermelho');
  assert.ok(panel.includes("onClick={()=>onToggleConta('REAL')}"), 'clique chama o gancho');
  assert.ok(panel.includes("export function onToggleConta(conta: 'REAL' | 'DEMO'): 'stub'"), 'gancho segue STUB');
  const corpo = panel.split("export function onToggleConta")[1].split(/^}/m)[0];
  assert.ok(!corpo.includes('fetch('), 'STUB sem fetch');
  assert.ok(corpo.includes("return 'stub'"), 'STUB devolve stub');
  assert.ok(!panel.includes('/api/forex/real-site'), 'painel nao chama rota real-site');
});

test('css: faixa no topo com espaco so em REAL; pilha no canto; toggle vermelho', () => {
  assert.match(css, /\.v7-faixa-real\{[^}]*position:absolute;top:0;left:0;right:0/);
  assert.match(css, /\.v7-faixa-real\{[^}]*rgba\(179,18,31/);
  assert.ok(css.includes('.v7-screen:has(> .v7-faixa-real){padding-top:30px}'), 'espaco so com a faixa');
  assert.match(css, /\.v7-pilha-aviso\{[^}]*position:fixed;right:8px;bottom:36px/);
  assert.match(css, /\.v7-pilha-aviso-forte\{[^}]*rgba\(179,18,31/);
  assert.match(css, /\.v7-toggle-conta button\.on-real\{[^}]*#8f1d2c/);
});
