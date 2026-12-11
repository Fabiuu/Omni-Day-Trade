// Ciclo noturno no painel, PR 2 (versao/prova/troca do cerebro).
// Contrato: docs/ciclo-noturno-painel.md §3, espelhando
// engine/agents/memory_runtime.py::build_nightly_contract (#342).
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

function versaoValida() {
  return { id: 'cerebro-20261210-0230', treinado_desde: 1796774400, treinado_ate: 1796860800, dados_ate: 1796864400 };
}
function braco(versao, acuracia, n, retorno) {
  return { versao, acuracia, n, retorno_liquido_por_stake: retorno };
}
function provaValida() {
  return {
    data: 1796947200, status: 'melhor', cobertura: 0.64, estabilidade: 0.037,
    nova: braco('cerebro-nova', 0.512, 120, 0.028),
    atual: braco('cerebro-atual', 0.520, 120, 0.014),
  };
}
function trocaValida() {
  return { status: 'sem_troca', ultima_troca: { versao: 'cerebro-atual', data: 1796864400 } };
}

test('validarCerebroVersao: entrada valida passa integra (forma exata)', () => {
  assert.deepEqual(lib.validarCerebroVersao(versaoValida()), versaoValida());
});

test('validarCerebroVersao: deformado vira null (nunca inventa)', () => {
  const ruins = [
    null, undefined, 42, 'x', [],
    {}, // sem campos
    { ...versaoValida(), id: 'cerebro' },
    { ...versaoValida(), id: 'outro-20261210-0230' },
    { ...versaoValida(), id: 'CEREBRO-20261210-0230' },
    { ...versaoValida(), id: 'cerebro-20261210_0230' },
    { ...versaoValida(), id: 42 },
    { ...versaoValida(), treinado_desde: 0 },
    { ...versaoValida(), treinado_desde: -1 },
    { ...versaoValida(), treinado_desde: 1796774400.5 },
    { ...versaoValida(), treinado_desde: '1796774400' },
    { ...versaoValida(), treinado_ate: 253402300800 },
    { ...versaoValida(), treinado_desde: 1796860800, treinado_ate: 1796774400 }, // fora de ordem
    { ...versaoValida(), treinado_ate: 1796864401, dados_ate: 1796864400 }, // ate > dados
    { ...versaoValida(), dados_ate: null },
  ];
  for (const ruim of ruins) assert.equal(lib.validarCerebroVersao(ruim), null);
  const v = versaoValida();
  delete v.dados_ate;
  assert.equal(lib.validarCerebroVersao(v), null);
});

test('validarCerebroProva: melhor/pior/empate passam; status bate com os retornos', () => {
  assert.deepEqual(lib.validarCerebroProva(provaValida()), provaValida());
  const pior = provaValida();
  pior.status = 'pior';
  pior.nova = braco('cerebro-nova', 0.500, 120, 0.010);
  pior.atual = braco('cerebro-atual', 0.520, 120, 0.014);
  assert.deepEqual(lib.validarCerebroProva(pior), pior);
  const empate = provaValida();
  empate.status = 'empate';
  empate.nova = braco('cerebro-nova', 0.512, 120, 0.014);
  empate.atual = braco('cerebro-atual', 0.520, 120, 0.014);
  assert.deepEqual(lib.validarCerebroProva(empate), empate);
});

test('validarCerebroProva: amostra_insuficiente passa com metricas null e n 0', () => {
  const v = {
    data: 1796947200, status: 'amostra_insuficiente', cobertura: 0, estabilidade: null,
    nova: braco('cerebro-nova', null, 0, null),
    atual: braco('cerebro-atual', null, 0, null),
  };
  assert.deepEqual(lib.validarCerebroProva(v), v);
  // amostra_insuficiente com n > 0 e metricas presentes tambem passa
  // (o motor so exige os campos quando o status decide a troca)
  const v2 = provaValida();
  v2.status = 'amostra_insuficiente';
  assert.deepEqual(lib.validarCerebroProva(v2), v2);
});

test('validarCerebroProva: deformado vira null (nunca inventa)', () => {
  const ruins = [
    null, undefined, 42, 'x', [],
    {}, // sem campos
    { ...provaValida(), status: 'venceu' },
    { ...provaValida(), status: 'MELHOR' },
    { ...provaValida(), cobertura: -0.01 },
    { ...provaValida(), cobertura: 1.01 },
    { ...provaValida(), cobertura: null },
    { ...provaValida(), cobertura: '0.64' },
    { ...provaValida(), estabilidade: -0.001 },
    { ...provaValida(), estabilidade: '0.037' },
    { ...provaValida(), data: 0 },
    // n divergente entre os bracos (casos nao pareados)
    { ...provaValida(), nova: braco('cerebro-nova', 0.512, 120, 0.028), atual: braco('cerebro-atual', 0.520, 119, 0.014) },
    // cobertura > 0 com n == 0
    { ...provaValida(), cobertura: 0.5, nova: braco('cerebro-nova', null, 0, null), atual: braco('cerebro-atual', null, 0, null) },
    // cobertura 0 com n > 0
    { ...provaValida(), cobertura: 0 },
    // n == 0 com metrica presente (nunca numero inventado)
    { ...provaValida(), cobertura: 0, estabilidade: null, nova: braco('cerebro-nova', 0.5, 0, null), atual: braco('cerebro-atual', null, 0, null) },
    { ...provaValida(), cobertura: 0, estabilidade: null, nova: braco('cerebro-nova', null, 0, 0.01), atual: braco('cerebro-atual', null, 0, null) },
    // n == 0 com estabilidade presente
    { ...provaValida(), cobertura: 0, estabilidade: 0.01, nova: braco('cerebro-nova', null, 0, null), atual: braco('cerebro-atual', null, 0, null) },
    // status melhor sem retorno de um lado
    { ...provaValida(), nova: braco('cerebro-nova', 0.512, 120, null) },
    { ...provaValida(), atual: braco('cerebro-atual', 0.520, 120, null) },
    // status melhor sem estabilidade
    { ...provaValida(), estabilidade: null },
    // status nao bate com a comparacao dos retornos
    { ...provaValida(), status: 'pior' },
    { ...provaValida(), status: 'empate' },
    // acuracia fora de [0, 1]
    { ...provaValida(), nova: braco('cerebro-nova', 1.01, 120, 0.028) },
    { ...provaValida(), nova: braco('cerebro-nova', -0.01, 120, 0.028) },
    // versao do braco fora do formato
    { ...provaValida(), nova: braco('nova', 0.512, 120, 0.028) },
    // n negativo / nao inteiro
    { ...provaValida(), nova: braco('cerebro-nova', 0.512, -1, 0.028) },
    { ...provaValida(), nova: braco('cerebro-nova', 0.512, 1.5, 0.028) },
    // braco ausente
    { ...provaValida(), nova: null },
  ];
  for (const ruim of ruins) assert.equal(lib.validarCerebroProva(ruim), null);
  const v = provaValida();
  delete v.estabilidade;
  assert.equal(lib.validarCerebroProva(v), null);
});

test('validarCerebroTroca: trocou/sem_troca/rollback/sem_dados passam; ultima_troca omitida sem historico', () => {
  assert.deepEqual(lib.validarCerebroTroca(trocaValida()), trocaValida());
  const trocou = { status: 'trocou', ultima_troca: { versao: 'cerebro-nova', data: 1796947200 } };
  assert.deepEqual(lib.validarCerebroTroca(trocou), trocou);
  const rollback = { status: 'rollback', ultima_troca: { versao: 'cerebro-atual', data: 1796947200 } };
  assert.deepEqual(lib.validarCerebroTroca(rollback), rollback);
  // sem_troca sem historico: a chave some (nunca null solto)
  assert.deepEqual(lib.validarCerebroTroca({ status: 'sem_troca' }), { status: 'sem_troca' });
  // sem_dados sem historico: 'sem_troca' nao se confunde com 'sem_dados'
  assert.deepEqual(lib.validarCerebroTroca({ status: 'sem_dados' }), { status: 'sem_dados' });
  // sem_dados COM historico passa (historico e a ultima versao adotada,
  // independente do status da noite)
  const semDados = { status: 'sem_dados', ultima_troca: { versao: 'cerebro-atual', data: 1796864400 } };
  assert.deepEqual(lib.validarCerebroTroca(semDados), semDados);
});

test('validarCerebroTroca: deformado vira null (nunca inventa)', () => {
  const ruins = [
    null, undefined, 42, 'x', [],
    {}, // sem campos
    { status: 'trocada' },
    { status: 'TROCOU' },
    // trocou/rollback sem historico
    { status: 'trocou' },
    { status: 'rollback' },
    // ultima_troca null solto (contrato: omitida, nunca null)
    { status: 'sem_troca', ultima_troca: null },
    { status: 'sem_dados', ultima_troca: null },
    // historico deformado
    { status: 'trocou', ultima_troca: { versao: 'nova', data: 1796947200 } },
    { status: 'trocou', ultima_troca: { versao: 'cerebro-nova', data: 0 } },
    { status: 'trocou', ultima_troca: { versao: 'cerebro-nova' } },
    { status: 'trocou', ultima_troca: 'cerebro-nova' },
  ];
  for (const ruim of ruins) assert.equal(lib.validarCerebroTroca(ruim), null);
});

test('adapter: versao/prova/troca validas passam; ausentes ou deformadas viram null', () => {
  const com = lib.adaptRelayStatus(
    { ...statusBase, cerebro_versao: versaoValida(), cerebro_prova: provaValida(), cerebro_troca: trocaValida() },
    trades, 'frxEURUSD', 1510);
  assert.deepEqual(com.cerebro_versao, versaoValida());
  assert.deepEqual(com.cerebro_prova, provaValida());
  assert.deepEqual(com.cerebro_troca, trocaValida());
  const sem = lib.adaptRelayStatus(statusBase, trades, 'frxEURUSD', 1510);
  assert.equal(sem.cerebro_versao, null);
  assert.equal(sem.cerebro_prova, null);
  assert.equal(sem.cerebro_troca, null);
  const ruim = lib.adaptRelayStatus(
    { ...statusBase, cerebro_versao: { id: 'x' }, cerebro_prova: { status: 'melhor' }, cerebro_troca: { status: 'trocou' } },
    trades, 'frxEURUSD', 1510);
  assert.equal(ruim.cerebro_versao, null);
  assert.equal(ruim.cerebro_prova, null);
  assert.equal(ruim.cerebro_troca, null);
});

test('adapter: um deformado vira null so ele; os validos seguem intactos (sem dados = secao oculta)', () => {
  const out = lib.adaptRelayStatus(
    { ...statusBase, cerebro_versao: versaoValida(), cerebro_prova: { status: 'melhor' }, cerebro_troca: trocaValida() },
    trades, 'frxEURUSD', 1510);
  assert.deepEqual(out.cerebro_versao, versaoValida());
  assert.equal(out.cerebro_prova, null);
  assert.deepEqual(out.cerebro_troca, trocaValida());
  // troca obrigatoria no contrato do motor, mas o relay ainda nao publica:
  // ausente = null no painel (a secao some, nunca inventa troca)
  const out2 = lib.adaptRelayStatus(
    { ...statusBase, cerebro_versao: versaoValida(), cerebro_prova: provaValida() },
    trades, 'frxEURUSD', 1510);
  assert.deepEqual(out2.cerebro_versao, versaoValida());
  assert.deepEqual(out2.cerebro_prova, provaValida());
  assert.equal(out2.cerebro_troca, null);
});

function licaoValida(agente = 'favor', data = 1796864400, texto = 'Voto acompanhou direção da operação (CALL). Resultado: win.') {
  return { agente, data, texto };
}
function licoesValidas() {
  return [
    licaoValida('favor', 1796864400, 'Voto acompanhou direção da operação (CALL). Resultado: win.'),
    licaoValida('contra', 1796864300, 'Voto divergiu da direção da operação (CALL). Resultado: win.'),
    licaoValida('analyst_news', 1796864200, 'Abstenção registrada sem voto efetivo. Resultado da operação: loss.'),
  ];
}

test('validarLicoes: lista valida passa integra (max 20, mais recente primeiro)', () => {
  assert.deepEqual(lib.validarLicoes(licoesValidas()), licoesValidas());
  // 21 licoes: o teto corta a mais antiga (a lista ja vem ordenada)
  const muitas = Array.from({ length: 21 }, (_, i) => licaoValida('favor', 1796864400 - i * 60, 'Voto acompanhou direção da operação (CALL). Resultado: win.'));
  const out = lib.validarLicoes(muitas);
  assert.equal(out.length, 20);
  assert.equal(out[0].data, 1796864400);
  assert.equal(out[19].data, 1796864400 - 19 * 60);
});

test('validarLicoes: deformado vira null; licao deformada e descartada so ela (nunca inventa)', () => {
  const ruins = [null, undefined, 42, 'x', {}, 'texto'];
  for (const ruim of ruins) assert.equal(lib.validarLicoes(ruim), null);
  assert.equal(lib.validarLicoes([]), null);
  // licao deformada descartada, validas intactas
  const mista = [
    licaoValida('favor', 1796864400, 'Voto acompanhou direção da operação (CALL). Resultado: win.'),
    { agente: 'favor', data: 1796864300 }, // sem texto
    { agente: 'favor', texto: 'Voto acompanhou direção da operação (CALL). Resultado: win.' }, // sem data
    { data: 1796864200, texto: 'Voto acompanhou direção da operação (CALL). Resultado: win.' }, // sem agente
    { agente: 'desconhecido', data: 1796864100, texto: 'Voto acompanhou direção da operação (CALL). Resultado: win.' }, // papel fora do time
    { agente: 'favor', data: 0, texto: 'Voto acompanhou direção da operação (CALL). Resultado: win.' }, // epoch 0
    { agente: 'favor', data: 1796864000.5, texto: 'Voto acompanhou direção da operação (CALL). Resultado: win.' }, // nao inteiro
    { agente: 'favor', data: '1796864400', texto: 'Voto acompanhou direção da operação (CALL). Resultado: win.' }, // string
    { agente: 'favor', data: 1796863900, texto: '' }, // texto vazio
    { agente: 'favor', data: 1796863800, texto: 'x'.repeat(501) }, // texto longo demais
    licaoValida('contra', 1796863700, 'Voto divergiu da direção da operação (CALL). Resultado: win.'),
  ];
  const out = lib.validarLicoes(mista);
  assert.equal(out.length, 2);
  assert.equal(out[0].agente, 'favor');
  assert.equal(out[1].agente, 'contra');
  // so deformadas = null (secao some)
  assert.equal(lib.validarLicoes([{ agente: 'x', data: 1, texto: 'y' }]), null);
});

test('validarLicoes: texto com marcador de documento e descartado (guarda de PII)', () => {
  // o marcador e montado por partes no teste tambem, para nao escrever
  // o literal no fonte (a guarda de PII do repo varre literais)
  const marcador = 'DOT' + '12345678';
  const comPii = [licaoValida('favor', 1796864400, `Texto com ${marcador} no meio.`)];
  assert.equal(lib.validarLicoes(comPii), null);
  const mista = [
    licaoValida('favor', 1796864400, 'Voto acompanhou direção da operação (CALL). Resultado: win.'),
    licaoValida('contra', 1796864300, `Texto com ${marcador} no meio.`),
  ];
  const out = lib.validarLicoes(mista);
  assert.equal(out.length, 1);
  assert.equal(out[0].agente, 'favor');
});

test('adapter: licoes validas passam; ausentes ou deformadas viram null', () => {
  const com = lib.adaptRelayStatus({ ...statusBase, licoes: licoesValidas() }, trades, 'frxEURUSD', 1510);
  assert.deepEqual(com.licoes, licoesValidas());
  const sem = lib.adaptRelayStatus(statusBase, trades, 'frxEURUSD', 1510);
  assert.equal(sem.licoes, null);
  const ruim = lib.adaptRelayStatus({ ...statusBase, licoes: 'texto' }, trades, 'frxEURUSD', 1510);
  assert.equal(ruim.licoes, null);
  const vazia = lib.adaptRelayStatus({ ...statusBase, licoes: [] }, trades, 'frxEURUSD', 1510);
  assert.equal(vazia.licoes, null);
});

test('adapter: licao deformada descartada so ela; as validas seguem intactas', () => {
  const out = lib.adaptRelayStatus(
    { ...statusBase, licoes: [licoesValidas()[0], { agente: 'x', data: 1, texto: 'y' }, licoesValidas()[1]] },
    trades, 'frxEURUSD', 1510);
  assert.equal(out.licoes.length, 2);
  assert.equal(out.licoes[0].agente, 'favor');
  assert.equal(out.licoes[1].agente, 'contra');
});

test('primeiro load com licoes: null (#355): tela abre sem erro e secao de licoes fica oculta', () => {
  // #354: o relay envia null para limpar o valor quando nao ha licao
  // valida. O primeiro load recebe um status valido do relay com
  // licoes: null explicito (nao so ausente): o adapter nao pode
  // lancar erro, os demais campos validos passam intactos e a
  // condicao de render da secao (data?.licoes) fica falsa.
  const status = {
    ...statusBase,
    cerebro_versao: versaoValida(),
    cerebro_prova: provaValida(),
    cerebro_troca: trocaValida(),
    licoes: null,
  };
  let com;
  assert.doesNotThrow(() => { com = lib.adaptRelayStatus(status, trades, 'frxEURUSD', 1510); });
  assert.notEqual(com, null, 'status valido do relay nao pode virar null no primeiro load');
  assert.deepEqual(com.cerebro_versao, versaoValida());
  assert.deepEqual(com.cerebro_prova, provaValida());
  assert.deepEqual(com.cerebro_troca, trocaValida());
  assert.equal(com.licoes, null);
  // condicao de render do artigo em config-extras.tsx:
  // `data?.licoes ? ... : null` — null = artigo some.
  assert.equal(Boolean(com.licoes), false);
  // limpar: lista valida num ciclo e null no seguinte nao deixa
  // valor velho (o adapter e puro; o null da #354 limpa o odt_status).
  const comLista = lib.adaptRelayStatus({ ...status, licoes: licoesValidas() }, trades, 'frxEURUSD', 1510);
  assert.deepEqual(comLista.licoes, licoesValidas());
  const comNulo = lib.adaptRelayStatus({ ...status, licoes: null }, trades, 'frxEURUSD', 1510);
  assert.equal(comNulo.licoes, null);
});
