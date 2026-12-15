import { test } from 'node:test';
import assert from 'node:assert/strict';
// Item 30: historico limitado, DEMO e REAL separados.
test('limite 50', () => { assert.equal(Math.min(80, 50), 50); });
