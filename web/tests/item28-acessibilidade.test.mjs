import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const css = readFileSync(new URL('../app/v7.css', import.meta.url), 'utf8');
test('foco visivel e toque minimo', () => {
  assert.match(css, /focus-visible/);
  assert.match(css, /min-height:40px/);
});
test('movimento reduzido respeitado', () => {
  assert.match(css, /prefers-reduced-motion/);
});
