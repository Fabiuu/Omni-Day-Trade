import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, statSync } from 'node:fs';
// Item 31: CSS do painel leve, sem animacao pesada.
const css = readFileSync(new URL('../app/v7.css', import.meta.url), 'utf8');
test('css enxuto', () => { assert.ok(css.length < 300000); });
test('sem keyframes pesados', () => { assert.ok((css.match(/@keyframes/g) || []).length < 10); });
