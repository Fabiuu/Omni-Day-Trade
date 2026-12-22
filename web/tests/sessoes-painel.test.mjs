// Como rodar: cd web && npx tsc lib/sessoes-painel.ts --outDir /tmp/sessoes-painel-build \
//   --module commonjs --target es2022 --skipLibCheck && node --test tests/sessoes-painel.test.mjs
// bug 13: sessoes NY/LDN/TKY com estado e horario reais por praca.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const lib = createRequire(import.meta.url)('/tmp/sessoes-painel-build/sessoes-painel.js');
const porId = (ms) => Object.fromEntries(lib.sessoesPainel(ms).map((s) => [s.id, s]));

test('quarta 14:00 UTC no inverno: LDN e NY abertas, TKY fechada', () => {
  // 2026-12-23 e quarta; 14:00 UTC = 14:00 Londres, 09:00 NY, 23:00 Toquio
  const s = porId(Date.UTC(2026, 11, 23, 14, 0));
  assert.equal(s.LDN.aberta, true);
  assert.equal(s.NY.aberta, true);
  assert.equal(s.TKY.aberta, false);
  assert.equal(s.NY.horaLocal, '09:00');
  assert.equal(s.TKY.horario, '09-18');
});

test('madrugada UTC: so Toquio aberta', () => {
  // 2026-12-23 02:00 UTC = 11:00 Toquio, 02:00 Londres, 21:00 NY (terca)
  const s = porId(Date.UTC(2026, 11, 23, 2, 0));
  assert.equal(s.TKY.aberta, true);
  assert.equal(s.LDN.aberta, false);
  assert.equal(s.NY.aberta, false);
});

test('sabado: todas fechadas', () => {
  // 2026-12-26 e sabado
  const s = porId(Date.UTC(2026, 11, 26, 14, 0));
  assert.deepEqual([s.NY.aberta, s.LDN.aberta, s.TKY.aberta],
    [false, false, false]);
});

test('horario de verao de NY e Londres e respeitado', () => {
  // 2026-07-01 (quarta) 12:30 UTC = 08:30 NY (EDT), 13:30 Londres (BST)
  const s = porId(Date.UTC(2026, 6, 1, 12, 30));
  assert.equal(s.NY.horaLocal, '08:30');
  assert.equal(s.NY.aberta, true);
  assert.equal(s.LDN.horaLocal, '13:30');
  assert.match(lib.rotuloSessoes(Date.UTC(2026, 6, 1, 12, 30)),
    /NY aberta 08-17/);
});
