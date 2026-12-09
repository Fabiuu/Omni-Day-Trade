// item 2 (recortes, #253): 'recortes' dentro de acerto_direcional no
// adaptador relay->painel. Passthrough sanitizado: resumo + 4 cortes
// com baldes validos; deformado = descartado so ele (total+aviso
// seguem); ausente = bloco sem recortes (a UI esconde a secao, nunca
// inventa numero). Como rodar: sh scripts/run_web_tests.sh
// (RELAY_BUILD setado).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require2 = createRequire(import.meta.url);
const lib = require2((process.env.RELAY_BUILD || '/tmp/relay-painel-build') + '/relay-painel.js');

const base = { ts_epoch: 1500, stop_dono: false };
const recortes = {
  schema_version: 1,
  resumo: { operacoes: 4, wins: 3, losses: 1, profit_total: 1.5, win_rate: 0.75, ev: 0.375,
            origens: { real: 3, paper: 1 }, ignoradas: 0, sem_agente: 1 },
  por_par: { frxEURUSD: { n: 3, wins: 2, losses: 1, profit_total: 1, win_rate: 0.6667, ev: 0.3333 },
             frxGBPUSD: { n: 1, wins: 1, losses: 0, profit_total: 0.5, win_rate: 1, ev: 0.5 } },
  por_hora: { '14': { n: 4, wins: 3, losses: 1, profit_total: 1.5, win_rate: 0.75, ev: 0.375 } },
  por_direcao: { CALL: { n: 2, wins: 2, losses: 0, profit_total: 1.2, win_rate: 1, ev: 0.6 },
                 PUT: { n: 2, wins: 1, losses: 1, profit_total: 0.3, win_rate: 0.5, ev: 0.15 } },
  por_agente: { analyst_technical: { n: 2, wins: 2, losses: 0, profit_total: 1.2, win_rate: 1, ev: 0.6 } },
  notas: ['hora = hora UTC do settle/exit; win = profit > 0.'],
};
const bloco = { total: { sinais: 4, n: 4, acertos: 3, taxa: 0.75,
                         wilson95: [0.2, 0.94], nulos: 0, sem_candle: 0 },
                aviso: 'AVISO: nao prova vantagem.', recortes };
const comBloco = (r) => lib.adaptRelayStatus(
  { ...base, acerto_direcional: r }, [], 'frxEURUSD', 1510).acerto_direcional;

test('recortes: bloco valido passa com recortes intactos', () => {
  assert.deepEqual(comBloco(bloco), bloco);
});

test('recortes: ausente = bloco sem recortes (total+aviso intactos)', () => {
  const { recortes: _fora, ...semRec } = bloco;
  const s = comBloco(semRec);
  assert.equal(s.total, bloco.total);
  assert.equal(s.aviso, bloco.aviso);
  assert.equal('recortes' in s, false);
});

test('recortes: deformado = descartado so ele, total+aviso intactos', () => {
  for (const ruim of [
    'x',
    { ...recortes, resumo: { ...recortes.resumo, ev: undefined } },
    { ...recortes, resumo: { ...recortes.resumo, win_rate: 1.2 } },
    { ...recortes, por_hora: 'x' },
    { ...recortes, por_agente: null },
  ]) {
    const s = comBloco({ ...bloco, recortes: ruim });
    assert.equal(s.total, bloco.total);
    assert.equal(s.aviso, bloco.aviso);
    assert.equal('recortes' in s, false);
  }
});

test('recortes: balde invalido cai so ele; notas nao-string sao filtradas', () => {
  const ruim = { ...recortes,
    por_par: { ...recortes.por_par,
      frxGBPUSD: { n: 1, wins: 1, losses: 0, profit_total: 0.5, win_rate: 1.5, ev: 0.5 } },
    notas: ['hora = hora UTC do settle/exit; win = profit > 0.', 42, null] };
  const s = comBloco({ ...bloco, recortes: ruim });
  assert.deepEqual(s.recortes.por_par, { frxEURUSD: recortes.por_par.frxEURUSD });
  assert.deepEqual(s.recortes.notas, ['hora = hora UTC do settle/exit; win = profit > 0.']);
  assert.deepEqual(s.recortes.por_hora, recortes.por_hora);
});

test('recortes: chave extra no balde e descartada', () => {
  const extra = { ...recortes,
    por_hora: { '14': { ...recortes.por_hora['14'], foo: 'bar' } } };
  const s = comBloco({ ...bloco, recortes: extra });
  assert.deepEqual(s.recortes.por_hora, recortes.por_hora);
});

test('recortes: total deformado = bloco null (regra A5 intacta)', () => {
  assert.equal(comBloco({ total: 'x', aviso: 'y', recortes }), null);
});
