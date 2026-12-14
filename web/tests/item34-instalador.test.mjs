import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
// Item 34: front do instalador, painel nasce DEMO e versao no rodape.
const panel = readFileSync(new URL('../app/ForexStatusPanel.tsx', import.meta.url), 'utf8');
test('seletor DEMO|REAL presente', () => { assert.match(panel, /DEMO/); assert.match(panel, /REAL/); });
test('rodape com versao e modo', () => { assert.match(panel, /v7-footer/); });
