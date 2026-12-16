// Atualizacao 1 clique: decisao pura + chamador real na home.
// Como rodar: cd web && bash scripts/run_web_tests.sh
// (o script compila lib/atualizacao.ts para /tmp/atualizacao-build).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const lib = createRequire(import.meta.url)('/tmp/atualizacao-build/atualizacao.js');
const ler = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');

test('mostra o botao so com disponivel exatamente true e versoes validas', () => {
  assert.deepEqual(
    lib.atualizacaoDisponivel({ disponivel: true, versao: '1.2.0', atual: '1.1.0', pode_atualizar: true }),
    { versao: '1.2.0', atual: '1.1.0', podeAtualizar: true });
  assert.equal(lib.atualizacaoDisponivel({ disponivel: 'true', versao: '1.2.0', atual: '1.1.0' }), null);
  assert.equal(lib.atualizacaoDisponivel({ disponivel: false, versao: '1.2.0', atual: '1.1.0' }), null);
  assert.equal(lib.atualizacaoDisponivel({ disponivel: true, versao: 'v1.2', atual: '1.1.0' }), null);
  assert.equal(lib.atualizacaoDisponivel({ disponivel: true, versao: '1.2.0' }), null);
  assert.equal(lib.atualizacaoDisponivel(null), null);
  assert.equal(lib.atualizacaoDisponivel('ok'), null);
});

test('sem layout provado o aviso nao oferece o disparo', () => {
  const info = lib.atualizacaoDisponivel(
    { disponivel: true, versao: '1.2.0', atual: '1.1.0', pode_atualizar: 'true' });
  assert.equal(info.podeAtualizar, false);
});

test('home renderiza o aviso e um clique posta so a confirmacao', () => {
  const home = ler('../app/home-client.tsx');
  assert.match(home, /import AtualizacaoAviso from '\.\/AtualizacaoAviso'/);
  assert.match(home, /<AtualizacaoAviso \/>/);
  const aviso = ler('../app/AtualizacaoAviso.tsx');
  assert.match(aviso, /fetch\('\/config\/atualizacao\/status'/);
  assert.match(aviso, /fetch\('\/config\/atualizacao\/instalar'/);
  assert.match(aviso, /data-testid="atualizacao-aviso"/);
  assert.match(aviso, /Atualizar agora/);
  assert.match(aviso, /confirmar: true/);
  assert.doesNotMatch(aviso, /versao:|modo:|install-dir/);
});
