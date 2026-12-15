import { test } from 'node:test';
import assert from 'node:assert/strict';
// Item 32: toggle default desligado, ausente ou invalido vira desligado.
const ligado = v => v === true;
test('default desligado', () => { assert.equal(ligado(undefined), false); assert.equal(ligado('sim'), false); assert.equal(ligado(true), true); });
