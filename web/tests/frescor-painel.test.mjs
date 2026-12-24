// Como rodar: cd web && npx tsc lib/frescor-painel.ts --outDir /tmp/frescor-build \
//   --module commonjs --target es2022 --skipLibCheck && node --test tests/frescor-painel.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
const lib = createRequire(import.meta.url)('/tmp/frescor-build/frescor-painel.js');

test('sem dado nunca mostra PAUSADO, com hora quando houve sinal', () => {
  const r = lib.rotuloRobo({ temDado: false, ehRelay: false, vivo: false, estado: null, execucaoPermitida: false, ultimoSinalEpoch: 1796018400 });
  assert.equal(r.semConexao, true);
  assert.match(r.texto, /^SEM CONEXÃO COM O PC \(último sinal \d\d:\d\d\)$/);
  assert.ok(!r.texto.includes('PAUSADO'));
});
test('nunca houve sinal: sem hora inventada', () => {
  const r = lib.rotuloRobo({ temDado: false, ehRelay: true, vivo: false, estado: null, ultimoSinalEpoch: null });
  assert.equal(r.texto, 'SEM CONEXÃO COM O PC');
});
test('relay com heartbeat velho nao mostra HALT', () => {
  const r = lib.rotuloRobo({ temDado: true, ehRelay: true, vivo: false, estado: 'halt', ultimoSinalEpoch: 1796018400 });
  assert.equal(r.semConexao, true);
  assert.ok(!r.texto.includes('HALT'));
});
test('relay vivo mostra o estado real', () => {
  assert.equal(lib.rotuloRobo({ temDado: true, ehRelay: true, vivo: true, estado: 'halt', ultimoSinalEpoch: 1 }).texto, 'ROBÔ · HALT');
  assert.equal(lib.rotuloRobo({ temDado: true, ehRelay: true, vivo: true, estado: null, ultimoSinalEpoch: 1 }).texto, 'ROBÔ · AGUARDANDO DADOS');
});
test('hora em BRT (UTC-3)', () => {
  assert.equal(lib.horaBRT(1796018400), '03:00'); // 2026-11-30T06:00:00Z
  assert.equal(lib.horaBRT(0), null);
});

// Contrato para a implementação de produção: aplicaPoll(estadoAnterior, { sucesso, dado })
// retorna { dado, reconectando }; falha preserva o dado e sucesso o substitui.
test('heartbeat recente permanece vivo', () => {
  const agora = 1_800_000_000;
  for (const atraso of [5, 60, 899]) {
    const real = lib.heartbeatVivo(agora - atraso, agora);
    assert.equal(real, true, `heartbeat com atraso ${atraso}: esperado true, recebido ${real}`);
  }
});

test('heartbeat no limite ou antigo está caído', () => {
  const agora = 1_800_000_000;
  for (const atraso of [900, 1200]) {
    const real = lib.heartbeatVivo(agora - atraso, agora);
    assert.equal(real, false, `heartbeat com atraso ${atraso}: esperado false, recebido ${real}`);
  }
});

test('heartbeat ausente está caído', () => {
  const agora = 1_800_000_000;
  for (const ts of [null, undefined]) {
    const real = lib.heartbeatVivo(ts, agora);
    assert.equal(real, false, `heartbeat ${String(ts)}: esperado false, recebido ${real}`);
  }
});

test('poll falho preserva dado bom e sucesso posterior atualiza', () => {
  const anterior = { dado: { preco: 123.45 }, reconectando: false };
  const aposFalha = lib.aplicaPoll(anterior, { sucesso: false, dado: null });
  assert.deepEqual(aposFalha.dado, anterior.dado,
    `poll falho deve preservar dado anterior; recebido ${JSON.stringify(aposFalha.dado)}`);
  assert.equal(aposFalha.reconectando, true,
    `poll falho deve ligar reconectando; recebido ${aposFalha.reconectando}`);

  const novoDado = { preco: 124.00 };
  const aposSucesso = lib.aplicaPoll(aposFalha, { sucesso: true, dado: novoDado });
  assert.deepEqual(aposSucesso.dado, novoDado,
    `poll sucesso deve substituir dado; recebido ${JSON.stringify(aposSucesso.dado)}`);
  assert.equal(aposSucesso.reconectando, false,
    `poll sucesso deve desligar reconectando; recebido ${aposSucesso.reconectando}`);
});

// diagnóstico Disk IO Supabase 06/12: sem status (painel
// desconectado), o polling usa o intervalo longo até o status voltar;
// com dado, o intervalo base não muda.
test('poll sem dado usa intervalo longo; com dado usa o base', () => {
  assert.equal(lib.POLL_DESCONECTADO_MS, 30000);
  assert.equal(lib.intervaloPoll(true, 5000), 5000);
  assert.equal(lib.intervaloPoll(false, 5000), 30000);
  assert.equal(lib.intervaloPoll(true, 10000), 10000);
  assert.equal(lib.intervaloPoll(false, 10000), 30000);
});

// Heartbeat no futuro alem do skew de relogio e dado corrompido: nao
// pode mostrar o robo operando para sempre. Skew pequeno segue vivo.
test('heartbeat no futuro alem do skew esta caido', () => {
  const agora = 1_800_000_000;
  assert.equal(lib.heartbeatVivo(agora + 365 * 86400, agora), false);
  assert.equal(lib.heartbeatVivo(agora + lib.SKEW_FUTURO_S + 1, agora), false);
  const r = lib.rotuloRobo({ temDado: true, ehRelay: true, vivo: lib.heartbeatVivo(agora + 86400, agora), estado: 'operando', ultimoSinalEpoch: agora + 86400 });
  assert.equal(r.semConexao, true);
  assert.ok(!r.texto.includes('OPERANDO'));
});

test('heartbeat com skew pequeno de relogio segue vivo', () => {
  const agora = 1_800_000_000;
  assert.equal(lib.heartbeatVivo(agora + 30, agora), true);
  assert.equal(lib.heartbeatVivo(agora + lib.SKEW_FUTURO_S, agora), true);
  assert.equal(lib.heartbeatVivo(0, 100), false);
  assert.equal(lib.heartbeatVivo(agora, NaN), false);
});

test('pill nunca mostra operando junto com HALT observado', () => {
  const p = lib.pillRobo({ semConexao: false, textoSemConexao: 'SEM CONEXÃO COM O PC', halt: true, pausado: false, observado: true });
  assert.equal(p.texto, 'Robô em HALT · Forex 15 min');
  assert.ok(!p.texto.includes('operando'));
  assert.equal(p.dot, 'v7-pill-dot ambar');
});
test('pill sem conexao nao mostra HALT velho; pausado e operando intactos', () => {
  assert.equal(lib.pillRobo({ semConexao: true, textoSemConexao: 'SEM CONEXÃO COM O PC', halt: true, pausado: false, observado: false }).texto, 'SEM CONEXÃO COM O PC');
  assert.equal(lib.pillRobo({ semConexao: false, textoSemConexao: '', halt: false, pausado: true, observado: true }).texto, 'Robô pausado · Forex 15 min');
  assert.equal(lib.pillRobo({ semConexao: false, textoSemConexao: '', halt: false, pausado: false, observado: true }).texto, 'Robô operando · Forex 15 min');
});

test('select de idioma da primeira abertura chama setLang e grava preferencia', () => {
  const src = readFileSync(new URL('../app/config/config-extras.tsx', import.meta.url), 'utf8');
  assert.ok(src.includes('const { lang, setLang } = useI18n();'));
  assert.ok(src.includes('value={lang}'));
  assert.ok(src.includes('setLang(idioma); gravar({ idioma })'));
});

// Parciais bugs 8/9: base unavailable nao sobrescreve votos.
test('aceitaStatusLocal descarta base sem linha/votos e aceita voto real', () => {
  const agents = Array.from({length: 11}, () => ({status: 'unavailable', direction: null, confidence: null, reason_code: null}));
  const base = {schema_version: 1, symbol: 'frxEURUSD', conta: null, status: 'unavailable', linha_simbolo: false, agents};
  assert.equal(lib.aceitaStatusLocal(base, 'frxEURUSD'), false);
  const comVoto = {...base, conta: 'DEMO', status: 'observed', linha_simbolo: true, age_s: 60,
    agents: agents.map((a, i) => i === 0 ? {...a, status: 'observed', direction: 'CALL', confidence: 0.6} : a)};
  assert.equal(lib.aceitaStatusLocal(comVoto, 'frxEURUSD'), true);
  assert.equal(lib.aceitaStatusLocal({...comVoto, age_s: 3600}, 'frxEURUSD'), false);
  assert.equal(lib.aceitaStatusLocal(comVoto, 'frxGBPUSD'), false);
});

test('bug 9: sem par escolhido painel pede ancora do backend e aceita 3/5', () => {
  const agents = Array.from({length: 11}, () => ({status: 'unavailable', direction: null, confidence: null, reason_code: null}));
  const ancorado = {schema_version: 1, symbol: 'frxGBPAUD', conta: 'DEMO', status: 'observed', linha_simbolo: true, age_s: 60, quorum_dir: 3,
    agents: agents.map((a, i) => i === 0 ? {...a, status: 'observed', direction: 'CALL', confidence: 0.6} : a)};
  assert.equal(lib.urlStatusContinuo('frxEURUSD', true), '/api/continuo/status');
  assert.equal(lib.urlStatusContinuo('frxEURUSD', false), '/api/continuo/status?symbol=frxEURUSD');
  assert.equal(lib.aceitaStatusLocal(ancorado, null), true);
  assert.equal(lib.aceitaStatusLocal(ancorado, 'frxEURUSD'), false);
});

test('preservaVotos mantem votos recentes quando o poll novo vem vazio', () => {
  const comVoto = [{status: 'observed', direction: 'CALL', confidence: 0.6}];
  const vazio = [{status: 'unavailable', direction: null, confidence: null, reason_code: null}];
  const anterior = {symbol: 'frxEURUSD', agents: comVoto, heartbeat_ts_epoch: 1000, atlas: {confidence: 0.6}};
  const novo = {symbol: 'frxEURUSD', agents: vazio, heartbeat_ts_epoch: 1100, atlas: {confidence: null}, saldo_demo: 10};
  const out = lib.preservaVotos(anterior, novo, 1200);
  assert.equal(out.agents, comVoto);
  assert.equal(out.atlas.confidence, 0.6);
  assert.equal(out.saldo_demo, 10);
  // voto velho nao e preservado para sempre
  assert.equal(lib.preservaVotos(anterior, novo, 1000 + 1801).agents, vazio);
  // outro par nao herda voto
  assert.equal(lib.preservaVotos(anterior, {...novo, symbol: 'frxGBPUSD'}, 1200).agents, vazio);
});
