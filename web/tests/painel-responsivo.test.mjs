// Painel Vercel full-bleed responsivo retrato e paisagem.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const css = readFileSync(new URL('../app/v7.css', import.meta.url), 'utf8');
test('full-bleed sem borda branca', () => {
  assert.match(css, /html,body\{margin:0;padding:0/);
});
test('retrato reorganiza, paisagem mantem palco', () => {
  assert.match(css, /@media \(orientation:portrait\)/);
  assert.match(css, /\.v7-stage\{position:absolute/);
});
