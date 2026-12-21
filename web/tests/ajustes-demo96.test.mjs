// Toggle 'Remover entradas forçadas' (item 32, OFF por padrão).
// Como rodar: cd web && bash scripts/run_web_tests.sh
// (o script compila lib/ajustes-demo96.ts para /tmp/ajustes-demo96-build,
// caminho que este teste usa).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
const require2 = createRequire(import.meta.url);
const lib = require2('/tmp/ajustes-demo96-build/ajustes-demo96.js');

const ler = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');

function secaoOperacao() {
  const src = ler('../app/config/config-extras.tsx');
  const ini = src.indexOf('export function OperacaoSection()');
  assert.ok(ini >= 0, 'OperacaoSection nao encontrada em app/config/config-extras.tsx');
  const fim = src.indexOf('export function StakeSection()', ini);
  assert.ok(fim > ini, 'StakeSection nao encontrada apos OperacaoSection');
  return src.slice(ini, fim);
}

function efeitoMontagem() {
  const secao = secaoOperacao();
  const ini = secao.indexOf('useEffect(() => {');
  assert.ok(ini >= 0, 'useEffect de montagem nao encontrado');
  const fim = secao.indexOf('}, []);', ini);
  assert.ok(fim > ini, 'fim do useEffect nao encontrado');
  return secao.slice(ini, fim);
}

function alternarVolExtremaSrc() {
  const secao = secaoOperacao();
  const ini = secao.indexOf('async function alternarVolExtrema()');
  assert.ok(ini >= 0, 'alternarVolExtrema nao encontrada em OperacaoSection');
  const fim = secao.indexOf('function trocarPar(', ini);
  assert.ok(fim > ini, 'trocarPar nao encontrada apos alternarVolExtrema');
  return secao.slice(ini, fim);
}

test('lerRemoverEntradasForcadas: so true booleano liga; resto = OFF (fail-closed)', () => {
  assert.equal(lib.lerRemoverEntradasForcadas({ demo96_sem_entradas_forcadas: true }), true);
  assert.equal(lib.lerRemoverEntradasForcadas({ demo96_sem_entradas_forcadas: false }), false);
  assert.equal(lib.lerRemoverEntradasForcadas({}), false);
  assert.equal(lib.lerRemoverEntradasForcadas(null), false);
  assert.equal(lib.lerRemoverEntradasForcadas(undefined), false);
  // valor nao-booleano nunca liga (o endpoint rejeita 422, mas a leitura
  // tambem nao confia: 'sim'/'1'/1 nao viram true)
  for (const ruim of ['sim', 'true', '1', 1, 0]) {
    assert.equal(lib.lerRemoverEntradasForcadas({ demo96_sem_entradas_forcadas: ruim }), false);
  }
});

test('corpoRemoverEntradasForcadas: escreve a chave com o valor certo, so ela', () => {
  assert.deepEqual(lib.corpoRemoverEntradasForcadas(true), { demo96_sem_entradas_forcadas: true });
  assert.deepEqual(lib.corpoRemoverEntradasForcadas(false), { demo96_sem_entradas_forcadas: false });
  assert.equal(lib.CHAVE_REMOVER_ENTRADAS_FORCADAS, 'demo96_sem_entradas_forcadas');
});

test('toggle renderiza na engrenagem, nasce OFF, nada na tela principal', () => {
  const secao = secaoOperacao();
  assert.match(secao, /aria-label="Remover entradas forçadas"/, 'falta o switch com o rotulo');
  assert.match(secao, /role="switch"/, 'falta role="switch"');
  assert.match(secao, /const \[remover, setRemover\] = useState\(false\)/, 'o toggle tem de nascer OFF');
  assert.match(secao, /Desligado por padrão/, 'falta o texto de OFF por padrao');
  const painel = ler('../app/ForexStatusPanel.tsx');
  assert.doesNotMatch(painel, /Remover entradas forçadas/, 'o toggle nao pode estar na tela principal');
});

test('ao ligar, o toggle POSTa a chave no motor (/config/preferencias)', () => {
  const secao = secaoOperacao();
  assert.match(secao, /fetch\('\/config\/preferencias', \{ method: 'POST'/,
    'o toggle tem de POSTar em /config/preferencias');
  assert.match(secao, /corpoRemoverEntradasForcadas\(novo\)/,
    'o POST tem de levar o corpo com demo96_sem_entradas_forcadas');
  assert.match(secao, /lerRemoverEntradasForcadas\(j\.preferencias\)/,
    'a resposta do POST tem de sincronizar o estado pela chave gravada');
  assert.doesNotMatch(secao, /STUB \(item 32\)/, 'o STUB do item 32 saiu: o canal existe');
});

test('ao montar, o toggle le o estado do motor e cai para o espelho local', () => {
  const secao = secaoOperacao();
  assert.match(secao, /fetch\('\/config\/preferencias', \{ cache: 'no-store' \}\)/,
    'o toggle tem de ler /config/preferencias ao montar');
  assert.match(secao, /lerRemoverEntradasForcadas\(j\)/,
    'a leitura do GET tem de passar pela chave do motor');
  assert.match(secao, /odt_remover_entradas_forcadas/,
    'o espelho local continua como fallback sem servidor local');
  assert.match(secao, /Sem conexão com o motor — preferência só local\./,
    'falha no POST tem de avisar que ficou so local');
});

// Toggle 'Volatilidade extrema na sombra' (item 21, OFF por padrão).
// Segunda chave DEMO 96 (config_local, default False), mesmo canal POST
// /config/preferencias do item 32; o runner le a cada ciclo.
test('lerVolExtremaSombra: so true booleano liga; resto = OFF (fail-closed)', () => {
  assert.equal(lib.lerVolExtremaSombra({ demo96_vol_extrema_sombra: true }), true);
  assert.equal(lib.lerVolExtremaSombra({ demo96_vol_extrema_sombra: false }), false);
  assert.equal(lib.lerVolExtremaSombra({}), false);
  assert.equal(lib.lerVolExtremaSombra(null), false);
  assert.equal(lib.lerVolExtremaSombra(undefined), false);
  for (const ruim of ['sim', 'true', '1', 1, 0]) {
    assert.equal(lib.lerVolExtremaSombra({ demo96_vol_extrema_sombra: ruim }), false);
  }
});

test('corpoVolExtremaSombra: escreve a chave com o valor certo, so ela', () => {
  assert.deepEqual(lib.corpoVolExtremaSombra(true), { demo96_vol_extrema_sombra: true });
  assert.deepEqual(lib.corpoVolExtremaSombra(false), { demo96_vol_extrema_sombra: false });
  assert.equal(lib.CHAVE_VOL_EXTREMA_SOMBRA, 'demo96_vol_extrema_sombra');
});

test('toggle vol extrema renderiza na engrenagem, nasce OFF, nada na tela principal', () => {
  const secao = secaoOperacao();
  assert.match(secao, /aria-label="Volatilidade extrema na sombra"/, 'falta o switch com o rotulo');
  assert.match(secao, /const \[volExtrema, setVolExtrema\] = useState\(false\)/, 'o toggle tem de nascer OFF');
  assert.match(secao, /Desligado por padrão/, 'falta o texto de OFF por padrao');
  const painel = ler('../app/ForexStatusPanel.tsx');
  assert.doesNotMatch(painel, /Volatilidade extrema na sombra/, 'o toggle nao pode estar na tela principal');
});

test('ao ligar, o toggle vol extrema POSTa a chave no motor (/config/preferencias)', () => {
  const secao = secaoOperacao();
  assert.match(secao, /corpoVolExtremaSombra\(novo\)/,
    'o POST tem de levar o corpo com demo96_vol_extrema_sombra');
  assert.match(secao, /lerVolExtremaSombra\(j\.preferencias\)/,
    'a resposta do POST tem de sincronizar o estado pela chave gravada');
});

test('ao montar, o toggle vol extrema le o estado do motor e cai para o espelho local', () => {
  const secao = secaoOperacao();
  assert.match(secao, /lerVolExtremaSombra\(j\)/,
    'a leitura do GET tem de passar pela chave do motor');
  assert.match(secao, /odt_vol_extrema_sombra/,
    'o espelho local continua como fallback sem servidor local');
});

// Fail-safe de mount (item 21): temVolExtremaSombra diz se o motor TROUXE
// a chave, mesmo com valor false. Diferente de lerVolExtremaSombra
// (fail-closed: ausente = OFF), usado para nao sobrescrever o espelho
// local com OFF quando o motor nunca gravou a chave.
test('temVolExtremaSombra: true se a chave existe (qualquer valor); false se ausente', () => {
  assert.equal(lib.temVolExtremaSombra({ demo96_vol_extrema_sombra: true }), true);
  assert.equal(lib.temVolExtremaSombra({ demo96_vol_extrema_sombra: false }), true);
  assert.equal(lib.temVolExtremaSombra({}), false);
  assert.equal(lib.temVolExtremaSombra({ demo96_sem_entradas_forcadas: true }), false);
  assert.equal(lib.temVolExtremaSombra(null), false);
  assert.equal(lib.temVolExtremaSombra(undefined), false);
  assert.equal(lib.temVolExtremaSombra('x'), false);
});

test('ao montar, o GET so sobrescreve volExtrema se o motor trouxer a chave (fail-safe, sem piscar OFF)', () => {
  const efeito = efeitoMontagem();
  // o espelho local e lido antes do GET (vale se o motor nao trouxer a chave)
  assert.match(efeito, /window\.localStorage\.getItem\('odt_vol_extrema_sombra'\) === '1'/,
    'o espelho local tem de ser lido antes do GET');
  // o sync do GET e guardado pela presenca da chave
  assert.match(efeito, /if \(temVolExtremaSombra\(j\)\) setVolExtrema\(lerVolExtremaSombra\(j\)\)/,
    'o GET so pode sobrescrever volExtrema se a resposta trouxer a chave');
  // falha de rede (catch) nao toca no estado: mantem o espelho local
  const iniCatch = efeito.indexOf('.catch(() =>');
  assert.ok(iniCatch >= 0, 'falta o catch do GET de montagem');
  const trechoCatch = efeito.slice(iniCatch, efeito.indexOf('});', iniCatch) + 3);
  assert.doesNotMatch(trechoCatch, /setVolExtrema/, 'o catch do GET nao pode sobrescrever volExtrema');
});

test('ao clicar, o toggle vol extrema atualiza na hora e volta se o motor recusar (rollback), sem rollback sem servidor', () => {
  const fn = alternarVolExtremaSrc();
  // otimista: a UI muda antes do POST, a partir do anterior guardado
  assert.match(fn, /const anterior = volExtrema/, 'tem de guardar o estado anterior para o rollback');
  assert.match(fn, /const novo = !anterior/, 'o novo estado parte do anterior guardado');
  assert.match(fn, /setVolExtrema\(novo\)/, 'a UI tem de atualizar na hora (otimista)');
  // o POST leva o corpo com a chave
  assert.match(fn, /corpoVolExtremaSombra\(novo\)/, 'o POST tem de levar o corpo com demo96_vol_extrema_sombra');
  // motor recusou (r.ok false): rollback ao anterior (UI + espelho local)
  assert.match(fn, /setVolExtrema\(anterior\)/, 'recusa do motor tem de voltar ao estado anterior');
  assert.match(fn, /localStorage\.setItem\('odt_vol_extrema_sombra', anterior \? '1' : '0'\)/,
    'o rollback tem de restaurar o espelho local');
  // sem servidor (catch do fetch): mantem o otimista (espelho local), sem rollback
  const iniCatch = fn.lastIndexOf('} catch {');
  assert.ok(iniCatch >= 0, 'falta o catch de rede do POST');
  const trechoCatch = fn.slice(iniCatch);
  assert.doesNotMatch(trechoCatch, /setVolExtrema\(anterior\)/, 'sem servidor nao pode haver rollback (vale o espelho local)');
  assert.match(trechoCatch, /Sem conexão com o motor — preferência só local\./, 'sem servidor tem de avisar que ficou so local');
});

test('regra 20: chave, leitura fail-closed OFF e corpo do POST', () => {
  assert.equal(lib.CHAVE_REGRA20_SOMBRA, 'regra20_sombra_confianca_fraca');
  assert.equal(lib.lerRegra20Sombra({ regra20_sombra_confianca_fraca: true }), true);
  assert.equal(lib.lerRegra20Sombra({ regra20_sombra_confianca_fraca: false }), false);
  assert.equal(lib.lerRegra20Sombra({}), false);
  assert.equal(lib.lerRegra20Sombra({ regra20_sombra_confianca_fraca: 'sim' }), false);
  assert.equal(lib.lerRegra20Sombra(null), false);
  assert.deepEqual(lib.corpoRegra20Sombra(true), { regra20_sombra_confianca_fraca: true });
  assert.deepEqual(lib.corpoRegra20Sombra(false), { regra20_sombra_confianca_fraca: false });
  assert.equal(lib.temRegra20Sombra({ regra20_sombra_confianca_fraca: false }), true);
  assert.equal(lib.temRegra20Sombra({}), false);
});

test('regra 20: switch na engrenagem, padrao desligado, POST com a chave', () => {
  const secao = secaoOperacao();
  assert.match(secao, /useState\(false\)/, 'toggle nasce desligado');
  assert.match(secao, /Filtrar sinais fracos \(só observar\)/);
  assert.match(secao, /corpoRegra20Sombra\(novo\)/);
  assert.match(secao, /if \(temRegra20Sombra\(j\)\) setRegra20\(lerRegra20Sombra\(j\)\)/);
});

test('kelly gate: chave, leitura fail-closed e corpo do POST', () => {
  assert.equal(lib.CHAVE_KELLY_GATE, 'kelly_gate_ativo');
  assert.equal(lib.lerKellyGate({ kelly_gate_ativo: true }), true);
  assert.equal(lib.lerKellyGate({ kelly_gate_ativo: false }), false);
  assert.equal(lib.lerKellyGate({ kelly_gate_ativo: 'sim' }), false);
  assert.equal(lib.lerKellyGate({}), false);
  assert.equal(lib.lerKellyGate(null), false);
  assert.equal(lib.temKellyGate({ kelly_gate_ativo: false }), true);
  assert.equal(lib.temKellyGate({}), false);
  assert.deepEqual(lib.corpoKellyGate(true), { kelly_gate_ativo: true });
  assert.deepEqual(lib.corpoKellyGate(false), { kelly_gate_ativo: false });
});
