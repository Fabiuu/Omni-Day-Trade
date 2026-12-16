// Assistente de primeira vez visivel: decisao pura + chamador real na
// home. Como rodar: cd web && bash scripts/run_web_tests.sh
// (o script compila lib/primeiro-uso.ts para /tmp/primeiro-uso-build).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const lib = createRequire(import.meta.url)('/tmp/primeiro-uso-build/primeiro-uso.js');
const ler = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');

test('mostra o assistente so com mostrar_assistente exatamente true', () => {
  assert.equal(lib.mostrarAssistente({ mostrar_assistente: true }), true);
  assert.equal(lib.mostrarAssistente({ mostrar_assistente: false }), false);
  assert.equal(lib.mostrarAssistente({ mostrar_assistente: 'true' }), false);
  assert.equal(lib.mostrarAssistente({}), false);
  assert.equal(lib.mostrarAssistente(null), false);
  assert.equal(lib.mostrarAssistente('ok'), false);
});

test('rota do assistente nunca sai do caminho local conhecido', () => {
  assert.equal(lib.rotaAssistente({ rota_assistente: '/config' }), '/config');
  assert.equal(lib.rotaAssistente({ rota_assistente: 'https://exemplo.invalid' }), '/config');
  assert.equal(lib.rotaAssistente(null), '/config');
});

test('home renderiza o aviso e o aviso le o status do primeiro uso', () => {
  const home = ler('../app/home-client.tsx');
  assert.match(home, /import PrimeiroUsoAviso from '\.\/PrimeiroUsoAviso'/);
  assert.match(home, /<PrimeiroUsoAviso \/>/);
  const aviso = ler('../app/PrimeiroUsoAviso.tsx');
  assert.match(aviso, /fetch\('\/config\/primeiro-uso\/status'/);
  assert.match(aviso, /data-testid="primeiro-uso-aviso"/);
  assert.match(aviso, /Primeira vez no Omni\?/);
  assert.match(aviso, /Abrir assistente de configuração/);
});
