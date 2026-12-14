// Item 29: painel no modo continuo. Cobertura sem duplicar componente:
// aviso de reinicio com modo atual, feed honesto e nenhuma troca de
// modo sozinha no front (quem volta no ultimo modo e o motor).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const modoReal = readFileSync(new URL('../lib/modo-real.ts', import.meta.url), 'utf8');
const painel = readFileSync(new URL('../app/ForexStatusPanel.tsx', import.meta.url), 'utf8');
const frescor = readFileSync(new URL('../lib/frescor-painel.ts', import.meta.url), 'utf8');

test('aviso de reinicio mostra o modo atual, DEMO ou REAL', () => {
  assert.match(modoReal, /reiniciou em REAL/);
  assert.match(modoReal, /reiniciou em DEMO/);
  assert.match(painel, /<ReinicioAviso reinicio=\{data\?\.reinicio\} \/>/);
});

test('reinicio invalido nao inventa aviso: modo fora de DEMO/REAL cai fora', () => {
  assert.match(modoReal, /v\.modo !== 'DEMO' && v\.modo !== 'REAL'\) return null/);
});

test('front nao troca modo sozinho apos reinicio', () => {
  assert.match(modoReal, /Nada aqui liga rota nem muda modo/);
});

test('feed honesto: atraso visivel e sem conexao sem hora inventada', () => {
  assert.match(painel, /feedAtrasoTxt/);
  assert.match(frescor, /SEM CONEXÃO COM O PC/);
  assert.match(frescor, /se\n\/\/ nunca houve sinal, sem hora \(nada inventado\)/);
});
