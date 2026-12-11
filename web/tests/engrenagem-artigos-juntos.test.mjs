// Engrenagem (config): os artigos de telemetria convivem juntos — um merge
// não pode apagar o outro em silêncio (trava contra conflito aditivo mal
// resolvido em relay-painel.ts/config-extras.tsx).
// Cobre calibracao_estabilidade (item 12) + saude_fontes (item 36) +
// volatilidade extrema na sombra (item 21) + ciclo noturno (PR 2:
// versao/prova/troca do cerebro; PR 3: licoes): se um merge apagar
// qualquer um deles, quebra aqui.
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

test('fonte: artigo do ciclo noturno (PR 2) junto, atras da engrenagem, nada na tela principal', () => {
  const src = ler('../app/config/config-extras.tsx');
  assert.match(src, /CICLO NOTURNO · CÉREBRO/, 'artigo do ciclo noturno sumiu da engrenagem');
  assert.match(src, /v7-ciclo-noturno v7-glass/, 'classe do artigo do ciclo noturno sumiu');
  assert.match(src, /data\?\.cerebro_versao/, 'render da versao do cerebro sumiu');
  assert.match(src, /data\?\.cerebro_prova/, 'render da prova do cerebro sumiu');
  assert.match(src, /data\?\.cerebro_troca/, 'render da troca do cerebro sumiu');
  // fail-closed: sem os tres, o artigo some (nunca mostra numero inventado)
  assert.match(src, /data\?\.(cerebro_versao \|\| data\?\.cerebro_prova \|\| data\?\.cerebro_troca)/, 'condicao de ocultar o artigo sem dados sumiu');
  const painel = ler('../app/ForexStatusPanel.tsx');
  assert.doesNotMatch(painel, /CICLO NOTURNO/, 'ciclo noturno nao pode estar na tela principal');
  assert.doesNotMatch(painel, /cerebro_versao/, 'cerebro_versao nao pode estar na tela principal');
});

test('fonte: switch da volatilidade extrema (item 21) junto, nasce OFF, nada na tela principal', () => {
  const src = ler('../app/config/config-extras.tsx');
  assert.match(src, /aria-label="Volatilidade extrema na sombra"/, 'switch da vol extrema sumiu da engrenagem');
  assert.match(src, /role="switch"/, 'falta role="switch" no switch da vol extrema');
  assert.match(src, /const \[volExtrema, setVolExtrema\] = useState\(false\)/, 'o switch da vol extrema tem de nascer OFF');
  assert.match(src, /Desligado por padrão/, 'falta o texto de OFF por padrao na vol extrema');
  // os 2 artigos de telemetria seguem presentes no mesmo arquivo
  assert.match(src, /CALIBRAÇÃO · ESTABILIDADE/, 'artigo da calibracao sumiu ao lado da vol extrema');
  assert.match(src, /SAÚDE DAS FONTES/, 'artigo da saude sumiu ao lado da vol extrema');
  const painel = ler('../app/ForexStatusPanel.tsx');
  assert.doesNotMatch(painel, /Volatilidade extrema/, 'vol extrema nao pode estar na tela principal');
});

test('fonte: artigo das licoes do ciclo noturno (PR 3) junto, atras da engrenagem, nada na tela principal', () => {
  const src = ler('../app/config/config-extras.tsx');
  assert.match(src, /LIÇÕES DO CICLO NOTURNO/, 'artigo das licoes do ciclo noturno sumiu da engrenagem');
  assert.match(src, /v7-ciclo-noturno-licoes v7-glass/, 'classe do artigo das licoes sumiu');
  assert.match(src, /data\?\.licoes/, 'render das licoes sumiu');
  // fail-closed: sem licoes, o artigo some (nunca mostra texto inventado)
  assert.match(src, /data\?\.licoes \?/, 'condicao de ocultar o artigo sem licoes sumiu');
  const painel = ler('../app/ForexStatusPanel.tsx');
  assert.doesNotMatch(painel, /LIÇÕES DO CICLO NOTURNO/, 'licoes nao podem estar na tela principal');
  assert.doesNotMatch(painel, /licoes/, 'licoes nao podem estar na tela principal');
});
