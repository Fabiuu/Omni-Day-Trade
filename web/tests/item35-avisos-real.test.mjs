// Item 35: protecoes/recusas REAL e controles de sessao no painel.
// Completa cobertura sem duplicar: recusas vazio/erro nao renderiza,
// faixa REAL so em REAL, limites de sessao na engrenagem.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const recusas = readFileSync(new URL('../app/RecusasAviso.tsx', import.meta.url), 'utf8');
const real = readFileSync(new URL('../app/ModoRealAvisos.tsx', import.meta.url), 'utf8');
const extras = readFileSync(new URL('../app/config/config-extras.tsx', import.meta.url), 'utf8');

test('recusas: vazio/erro nao renderiza, poll leve', () => {
  assert.match(recusas, /rec\.total === 0\) return null/);
  assert.match(recusas, /catch \{ if \(vivo\) setRec\(null\)/);
  assert.match(recusas, /POLL_RECUSAS_MS = 60 \* 1000/);
});

test('faixa REAL ATIVO so em REAL', () => {
  assert.match(real, /REAL ATIVO/);
  assert.match(real, /mostrarFaixaReal\(conta\)/);
});

test('controles de sessao: limite de perda na engrenagem', () => {
  assert.match(extras, /set_limite_sessao/);
  assert.match(extras, /set_limite_diario/);
});
