// v22x22 (o dono): adaptador relay->contratos do painel.
// Como rodar: cd web && npx tsc lib/relay-painel.ts --outDir \
//   /tmp/relay-painel-build --module commonjs --target es2022 \
//   --skipLibCheck && node --test tests/relay-painel.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require2 = createRequire(import.meta.url);
const lib = require2('/tmp/relay-painel-build/relay-painel.js');

const votos = {
  favor: { action: 'CALL', confidence: 0.8, rationale: 'tendencia' },
  contra: { action: null, confidence: null },
  analyst_technical: { action: 'CALL', confidence: 0.7 },
  timemachine: { action: 'PUT', confidence: 0.6 },
};
const trades = [
  { cycle_id: 'frxEURUSD:1:2', symbol: 'frxEURUSD', direction: 'CALL',
    contract_id: 21551855399, resultado: 'loss', stake: 1.0, payout: 1.72,
    ts_epoch: 1000, votos },
  { cycle_id: 'frxEURUSD:3:4', symbol: 'frxEURUSD', direction: 'PUT',
    contract_id: null, resultado: null, stake: null, payout: null,
    ts_epoch: 2000, votos },
];
const status = { ts_epoch: 1500, stop_dono: false };

test('status adaptado: 11 agentes, votos reais, controles indisponiveis', () => {
  const s = lib.adaptRelayStatus(status, trades, 'frxEURUSD', 1510);
  assert.equal(s.schema_version, 1);
  assert.equal(s.status, 'observed');
  assert.equal(s.age_s, 10);
  assert.equal(s.execution_allowed, false);
  assert.equal(s.source, 'relay');
  assert.equal(s.agents.length, 11);
  const byId = Object.fromEntries(s.agents.map(a => [a.id, a]));
  assert.equal(byId.favor.status, 'observed');
  assert.equal(byId.favor.direction, 'CALL');
  assert.equal(byId.favor.confidence, 0.8);
  assert.equal(byId.contra.status, 'unavailable'); // sem acao nem confianca = nao inventado
  assert.equal(byId.entry_timer.status, 'unavailable');
  assert.equal(byId.tokei === undefined, true);
  assert.equal(s.tokei.status, 'unavailable');
  assert.equal(s.atlas.status, 'unavailable');
});

test('status stale quando heartbeat antigo', () => {
  const s = lib.adaptRelayStatus(status, trades, 'frxEURUSD', 1510 + 901);
  assert.equal(s.status, 'stale');
});

test('status invalido sem heartbeat numerico', () => {
  assert.equal(lib.adaptRelayStatus({}, trades, 'frxEURUSD', 1), null);
  assert.equal(lib.adaptRelayStatus(status, null, 'frxEURUSD', 1), null);
});

test('trades adaptados: resultado real vira operacao, pendente sem resultado', () => {
  const h = lib.adaptRelayTrades(trades, 'frxEURUSD');
  assert.equal(h.schema_version, 1);
  assert.equal(h.operations.length, 1);
  assert.equal(h.pending.length, 1);
  const op = h.operations[0];
  assert.equal(op.result, 'loss');
  assert.equal(op.stake, 1.0);
  assert.equal(op.payout, 1.72);
  assert.equal(op.profit, null); // lucro nao trafega: nunca estimado
  assert.equal(op.operation_id, 'op:21551855399');
  const pd = h.pending[0];
  assert.equal(pd.expiry_ms, null); // sem countdown inventado
  const outro = lib.adaptRelayTrades(trades, 'frxGBPUSD');
  assert.equal(outro.operations.length, 0);
  assert.equal(lib.adaptRelayTrades(null, 'frxEURUSD'), null);
});

test('v22x23: heartbeat rico vira campos de rotulo; ausente = null', () => {
  const rico = { ts_epoch: 1500, stop_dono: false, estado_robo: 'operando',
    conta: 'DEMO', conta_demo_autenticada: true,
    contrato_aberto: { contract_id: 21558133279, symbol: 'frxEURUSD',
      direction: 'CALL', stake: 1.0, payout: 1.72, vencimento: 1795431660 },
    ultimo_buy: { contract_id: 21558133279, purchase_time: 1795431600 } };
  const s = lib.adaptRelayStatus(rico, trades, 'frxEURUSD', 1510);
  assert.equal(s.estado_robo, 'operando');
  assert.equal(s.conta_demo_autenticada, true);
  assert.equal(s.contrato_aberto.contract_id, 21558133279);
  assert.equal(s.contrato_aberto.stake, 1.0);
  assert.equal(s.ultimo_buy.contract_id, 21558133279);
  // heartbeat antigo (sem os campos novos): null, NUNCA bloqueado
  const s2 = lib.adaptRelayStatus(status, trades, 'frxEURUSD', 1510);
  assert.equal(s2.estado_robo, null);
  assert.equal(s2.conta_demo_autenticada, null);
  assert.equal(s2.contrato_aberto, null);
  assert.equal(s2.ultimo_buy, null);
  // estado fora do vocabulario nao e inventado
  const estranho = lib.adaptRelayStatus({ ts_epoch: 1500, estado_robo: 'voando' }, trades, 'frxEURUSD', 1510);
  assert.equal(estranho.estado_robo, null);
});

// v22x28 (escopo UI v7): candles/stats do heartbeat - ausente = null,
// invalido filtrado, NADA sintetizado.
test('candles adaptados: tuplas validas do simbolo, stats repassados', () => {
  const row = { ts_epoch: 1500,
    candles: { frxEURUSD: [[1000, 1.1, 1.2, 1.0, 1.15], [1900, 1.15, 1.18, 1.12, 1.17], ['lixo'], [2000, 1, 1, 1]],
      frxGBPUSD: [[1000, 2.1, 2.2, 2.0, 2.15]] },
    stats_dia: { resultado_dia: -3.5, trades_dia: 2, limite_diario: null, parada_automatica: null } };
  const c = lib.adaptRelayCandles(row, 'frxEURUSD');
  assert.equal(c.schema_version, 1);
  assert.equal(c.granularity_s, 900);
  assert.deepEqual(c.candles, [[1000, 1.1, 1.2, 1.0, 1.15], [1900, 1.15, 1.18, 1.12, 1.17]]);
  assert.deepEqual(c.stats_dia, { resultado_dia: -3.5, trades_dia: 2, limite_diario: null, parada_automatica: null });
});

test('bug 10: candles com gap de horas/dias so expoem o trecho contiguo', () => {
  const row = { candles: { frxEURUSD: [
    [1000, 1.1, 1.2, 1.0, 1.15], [1900, 1.1, 1.2, 1.0, 1.15],
    [1900 + 3 * 86400, 1.1, 1.2, 1.0, 1.15],
    [1900 + 3 * 86400 + 900, 1.1, 1.2, 1.0, 1.15],
  ] } };
  const c = lib.adaptRelayCandles(row, 'frxEURUSD');
  assert.deepEqual(c.candles.map((v) => v[0]),
    [1900 + 3 * 86400, 1900 + 3 * 86400 + 900]);
});

test('candles: sem colunas = null (sem dado), nunca inventado', () => {
  assert.equal(lib.adaptRelayCandles({ ts_epoch: 1500 }, 'frxEURUSD'), null);
  assert.equal(lib.adaptRelayCandles(null, 'frxEURUSD'), null);
  const soStats = lib.adaptRelayCandles({ stats_dia: { resultado_dia: 'x', trades_dia: 1 } }, 'frxEURUSD');
  assert.deepEqual(soStats.stats_dia, { resultado_dia: null, trades_dia: 1, limite_diario: null, parada_automatica: null });
  assert.deepEqual(soStats.candles, []);
});

test('saldo_demo do heartbeat: numero passa, ausente vira null', () => {
  const com = lib.adaptRelayStatus({ ts_epoch: 1500, saldo_demo: 9988.72 }, [], 'frxEURUSD', 1510);
  assert.equal(com.saldo_demo, 9988.72);
  const sem = lib.adaptRelayStatus({ ts_epoch: 1500 }, [], 'frxEURUSD', 1510);
  assert.equal(sem.saldo_demo, null);
});

test("v22x36f: bloco 'o que aprendeu' sanitizado; ausente = null (o dono)", () => {
  const base = { ts_epoch: 1500 };
  assert.equal(lib.adaptRelayStatus(base, [], 'frxEURUSD', 1510).aprendizado, null);
  const com = lib.adaptRelayStatus({
    ts_epoch: 1500,
    aprendizado: {
      features: { rsi_extreme: 1.2, ruim: 'x', nan: NaN },
      priors_base: { frxEURUSD: { rsi_extreme: 0.7 }, frxLIXO: { a: 'b' } },
      vol_fatores: { frxEURUSD: 0.62 },
    },
  }, [], 'frxEURUSD', 1510);
  assert.deepEqual(com.aprendizado.features, { rsi_extreme: 1.2 });
  assert.deepEqual(com.aprendizado.priors_base, { frxEURUSD: { rsi_extreme: 0.7 } });
  assert.deepEqual(com.aprendizado.vol_fatores, { frxEURUSD: 0.62 });
  const vazio = lib.adaptRelayStatus(
    { ts_epoch: 1500, aprendizado: { features: {}, priors_base: {}, vol_fatores: {} } },
    [], 'frxEURUSD', 1510);
  assert.equal(vazio.aprendizado, null);
  const lixo = lib.adaptRelayStatus(
    { ts_epoch: 1500, aprendizado: 'texto' }, [], 'frxEURUSD', 1510);
  assert.equal(lixo.aprendizado, null);
});

test('placar breakeven: acerto vs alvo da corretora, honesto sem dados', async () => {
  // o dono: sem RELAY_BUILD o teste FALHA alto (nunca pula/undefined)
  assert.ok(process.env.RELAY_BUILD, 'RELAY_BUILD nao definido: use scripts/run_web_tests.sh');
  const { placarBreakeven } = await import(process.env.RELAY_BUILD + '/relay-painel.js');
  // convencao odt_trades: payout = retorno TOTAL do contrato; razao =
  // payout/stake; 3 win + 2 loss com stake 1.00 e payout 1.75 ->
  // breakeven 1/1.75 = 57.1%
  const ops = [
    { result: 'win', payout: 1.75, stake: 1.0 }, { result: 'win', payout: 1.75, stake: 1.0 },
    { result: 'win', payout: 1.75, stake: 1.0 }, { result: 'loss', payout: 1.75, stake: 1.0 },
    { result: 'loss', payout: 1.75, stake: 1.0 }, { result: 'neutral', payout: null, stake: null },
  ];
  const r = placarBreakeven(ops);
  assert.equal(r.wins, 3); assert.equal(r.losses, 2); assert.equal(r.neutros, 1);
  assert.ok(Math.abs(r.winrate - 0.6) < 1e-9);
  assert.ok(Math.abs(r.payout_medio - 1.75) < 1e-9);
  assert.ok(Math.abs(r.breakeven - 1 / 1.75) < 1e-9);
  assert.ok(Math.abs(r.edge - (0.6 - 1 / 1.75)) < 1e-9);
  // linhas brutas do odt_trades ('resultado') tambem contam
  const rBruto = placarBreakeven([{ resultado: 'win', payout: 1.75, stake: 1.0 }]);
  assert.equal(rBruto.wins, 1); assert.ok(Math.abs(rBruto.breakeven - 1 / 1.75) < 1e-9);
  // sem stake/payout numericos = sem breakeven (nunca inventado)
  const r2 = placarBreakeven([{ result: 'win', payout: null, stake: null }]);
  assert.equal(r2.breakeven, null); assert.equal(r2.edge, null);
  assert.equal(r2.winrate, 1);
  // vazio = tudo null
  const r3 = placarBreakeven([]);
  assert.equal(r3.winrate, null); assert.equal(r3.breakeven, null);
});

test('atlas observado: telemetria real do relay com timestamp (update1 passo 3)', () => {
  const s = lib.adaptRelayStatus({ ...status, atlas: { available: true, adjustment: -0.05, adjusted_confidence: 0.65, reason: 'usd_proxy_alinhado', calibrated: false, ts_epoch: 1490 } }, trades, 'frxEURUSD', 1510);
  assert.equal(s.atlas.status, 'observed');
  assert.equal(s.atlas.adjustment, -0.05);
  assert.equal(s.atlas.confidence, 0.65);
  assert.equal(s.atlas.calibrated, false);
  assert.equal(s.atlas.ts_epoch, 1490);
});

test('atlas ausente/invalido: aguardando leitura, nunca fabricado', () => {
  const s0 = lib.adaptRelayStatus(status, trades, 'frxEURUSD', 1510);
  assert.equal(s0.atlas.status, 'unavailable');
  assert.equal(s0.atlas.adjustment, null);
  assert.equal(s0.atlas.ts_epoch, null);
  const s1 = lib.adaptRelayStatus({ ...status, atlas: { adjustment: 'x', adjusted_confidence: NaN, calibrated: 'sim' } }, trades, 'frxEURUSD', 1510);
  assert.equal(s1.atlas.status, 'observed');
  assert.equal(s1.atlas.adjustment, null);
  assert.equal(s1.atlas.confidence, null);
  assert.equal(s1.atlas.calibrated, false);
});


test('relay validates typed HALT details and does not expose them outside DEMO HALT',()=>{
  const base = { ts_epoch: 1500, estado_robo: 'halt', halt_reason: 'rate_limited',
                 halt_details: {valor:6,limite:5,unidade:'quedas_na_janela', private:'SECRET'} };
  const adapt = x => lib.adaptRelayStatus(x, [], 'frxEURUSD', 1510).halt_details;
  assert.deepEqual(adapt(base), {valor:6,limite:5,unidade:'quedas_na_janela'});
  assert.equal(adapt({...base, estado_robo:'operando'}), null);
  assert.equal(adapt({...base, real_somente_leitura:true}), null);
  assert.equal(adapt({...base, halt_reason:'rc_manual_review'}), null);
});

test('legacy HALT relay heartbeat keeps the rule and renders unavailable measurement',()=>{
  const legacy = {ts_epoch:1500, estado_robo:'halt', halt_reason:'rate_limited'};
  const render = require2('/tmp/relay-painel-build/halt-painel.js');
  for (const payload of [legacy, {...legacy, halt_details:null}]) {
    const status = lib.adaptRelayStatus(payload, [], 'frxEURUSD', 1510);
    assert.equal(status.estado_robo, 'halt');
    assert.equal(status.halt_reason, 'rate_limited');
    assert.deepEqual(render.haltMeasurement(status.halt_reason, status.halt_details),
      {observed:'indisponível',limit:null});
  }
});

test('measured daily rule reaches the banner; unknown numeric codes are rejected',()=>{
  const render = require2('/tmp/relay-painel-build/halt-painel.js');
  const payload = {ts_epoch:1500, estado_robo:'halt', halt_reason:'par_bloqueado_2x_dia',
    halt_details:{valor:2,limite:2,unidade:'bloqueios_no_dia'}};
  const adapt = row => lib.adaptRelayStatus(row, [], 'frxEURUSD', 1510);
  const status = adapt(payload);
  assert.equal(render.haltView(status.estado_robo, status.halt_reason).code,payload.halt_reason);
  assert.deepEqual(render.haltMeasurement(status.halt_reason, status.halt_details),
    {observed:'2 bloqueios no dia',limit:'2 bloqueios no dia'});
  assert.equal(adapt({...payload, halt_reason:'outro_2x'}).halt_reason,null);
});

test('REAL account and read-only relay retain legacy HALT presentation',()=>{
  const render = require2('/tmp/relay-painel-build/halt-painel.js');
  const base = {ts_epoch:1500, estado_robo:'halt',
    halt_details:{valor:2,limite:2,unidade:'bloqueios_no_dia'}};
  for (const scope of [{conta:'REAL'}, {real_somente_leitura:true}]) {
    const adapt = halt_reason => lib.adaptRelayStatus({...base,...scope,halt_reason}, [], 'frxEURUSD', 1510);
    const daily = adapt('par_bloqueado_2x_dia');
    assert.equal(daily.halt_reason,null);
    assert.equal(daily.halt_details,null);
    assert.deepEqual(render.haltView(daily.estado_robo,daily.halt_reason,daily.heartbeat_ts_epoch),
      render.haltView('halt',null,1500));
    assert.equal(adapt('rate_limited').halt_reason,'rate_limited');
  }
});

test('status stale quando heartbeat esta no futuro alem do skew', () => {
  const futuro = { ts_epoch: 1500 + 86400, stop_dono: false };
  const s = lib.adaptRelayStatus(futuro, trades, 'frxEURUSD', 1510);
  assert.equal(s.status, 'stale');
  const skew = { ts_epoch: 1540, stop_dono: false };
  assert.equal(lib.adaptRelayStatus(skew, trades, 'frxEURUSD', 1510).status, 'observed');
});

// Parcial bug 9: voto do heartbeat de outro par nao e atribuido ao
// par exibido; cai para os votos do ultimo trade deste par.
test('agentes_par diferente do par exibido nao atribui voto alheio', () => {
  const st = {ts_epoch: 1500, agentes_par: 'frxAUDCAD', par: 'frxAUDCAD',
    agentes: {favor: {action: 'PUT', confidence: 0.9}}};
  const s = lib.adaptRelayStatus(st, trades, 'frxEURUSD', 1510);
  const byId = Object.fromEntries(s.agents.map(a => [a.id, a]));
  // votos do trade frxEURUSD (favor CALL 0.8), nao o PUT do AUDCAD
  assert.equal(byId.favor.direction, 'CALL');
  assert.equal(byId.favor.confidence, 0.8);
  const mesmo = lib.adaptRelayStatus({...st, agentes_par: 'frxEURUSD', par: 'frxEURUSD'}, trades, 'frxEURUSD', 1510);
  assert.equal(Object.fromEntries(mesmo.agents.map(a => [a.id, a])).favor.direction, 'PUT');
});

// Bug 9 reaberto: ESPERAR deliberado (sem confianca) e voto observado,
// nao 'Indisponivel'; ausencia de infra segue indisponivel.
test('ESPERAR do heartbeat vira agente observado sem direcao', () => {
  const st = {ts_epoch: 1500, agentes_par: 'frxEURUSD', par: 'frxEURUSD',
    agentes: {favor: 'ESPERAR', analyst_technical: {action: 'ESPERAR'},
      analyst_news: {action: null}},
    agentes_motivos: {favor: 'esperar', analyst_news: 'model_unavailable'}};
  const s = lib.adaptRelayStatus(st, [], 'frxEURUSD', 1510);
  const byId = Object.fromEntries(s.agents.map(a => [a.id, a]));
  assert.equal(byId.favor.status, 'observed');
  assert.equal(byId.favor.direction, 'ESPERAR');
  assert.equal(byId.analyst_technical.status, 'observed');
  assert.equal(byId.analyst_technical.direction, 'ESPERAR');
  assert.equal(byId.analyst_news.status, 'unavailable');
});

test('bug 9: quorum_dir do backend acompanha votos do mesmo par', () => {
  const hb = { ts_epoch: 1500, agentes_par: 'frxEURUSD',
    agentes: votos, agentes_quorum_dir: 4 };
  const s = lib.adaptRelayStatus(hb, trades, 'frxEURUSD', 1510);
  assert.equal(s.quorum_dir, 4);
  const outro = lib.adaptRelayStatus(
    { ...hb, agentes_par: 'frxGBPUSD' }, trades, 'frxEURUSD', 1510);
  assert.equal(outro.quorum_dir, null);
});
