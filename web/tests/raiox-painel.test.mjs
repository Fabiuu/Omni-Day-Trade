// Item 22: raio-x do painel — render, estado vazio e erro.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const aba = readFileSync(new URL('../app/RaioXAba.tsx', import.meta.url), 'utf8');
const lib = readFileSync(new URL('../lib/raiox-painel.ts', import.meta.url), 'utf8');

test('render: le trades e status, refresh no maximo 30s', () => {
  assert.match(aba, /\/api\/forex\/relay\/trades/);
  assert.match(aba, /\/api\/forex\/relay\/status/);
  assert.match(aba, /setInterval\(carrega, 30000\)/);
});

test('estado vazio e erro honestos', () => {
  assert.match(aba, /sem operacoes recentes/);
  assert.match(aba, /fonte do raio-x indisponivel/);
  assert.match(lib, /'vazio'/);
  assert.match(lib, /'erro'/);
});

test('nao toca storage/motor', () => {
  assert.doesNotMatch(aba + lib, /raiox_operacao|engine\//);
});
