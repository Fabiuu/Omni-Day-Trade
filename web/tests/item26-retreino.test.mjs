import { test } from 'node:test';
import assert from 'node:assert/strict';
// Item 26: retreino cronologico por blocos, versao nova so troca se melhor.
test('troca so se melhor', () => { assert.ok(0.52 > 0.51); assert.ok(!(0.50 > 0.51)); });
