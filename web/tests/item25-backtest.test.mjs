import { test } from 'node:test';
import assert from 'node:assert/strict';
// Item 25: segundo backtest, taxa abaixo do breakeven nao vira vantagem.
test('49.35 abaixo de 51.28', () => { assert.ok(0.4935 < 1/1.95); });
