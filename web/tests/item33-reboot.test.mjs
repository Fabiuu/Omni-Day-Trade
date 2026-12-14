import { test } from 'node:test';
import assert from 'node:assert/strict';
// Item 33: modo corrompido cai em DEMO, nunca troca sozinho.
const modo = v => (v === 'REAL' || v === 'DEMO') ? v : 'DEMO';
test('fail-safe DEMO', () => { assert.equal(modo('x'), 'DEMO'); assert.equal(modo('REAL'), 'REAL'); });
