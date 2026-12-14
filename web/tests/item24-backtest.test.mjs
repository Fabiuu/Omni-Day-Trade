import { test } from 'node:test';
import assert from 'node:assert/strict';
// Item 24: breakeven do payout total 1.95 e 51.3%.
test('breakeven 1.95', () => { assert.ok(Math.abs(1/1.95 - 0.5128) < 0.001); });
test('breakeven piso 1.75', () => { assert.ok(Math.abs(1/1.75 - 0.5714) < 0.001); });
