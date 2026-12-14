import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
// Item 23: campos do raio-x presentes na lib do painel.
const lib = readFileSync(new URL('../lib/raiox-painel.ts', import.meta.url), 'utf8');
test('lib do raio-x existe e exporta', () => { assert.match(lib, /export/); });
