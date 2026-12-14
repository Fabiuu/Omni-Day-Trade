import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const aba = readFileSync(new URL('../app/RaioXAba.tsx', import.meta.url), 'utf8');
test('aba raio-x le relay', () => { assert.match(aba, /relay/); });
