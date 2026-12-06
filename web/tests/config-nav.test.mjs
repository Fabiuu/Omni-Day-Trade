// Como rodar: cd web && node --test tests/config-nav.test.mjs
// Guarda: a engrenagem leva a /config e a navegacao de /config volta
// ao painel (Início/Painel sao links para /). Bug de producao 06/12:
// as abas eram <span> sem link — depois da engrenagem nao havia volta
// clicavel ao painel. Sem DOM aqui: o teste le o fonte e garante que
// as abas sao âncoras com os destinos certos.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const ler = (rel) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');

function linksDoNav() {
  const src = ler('../app/config/page.tsx');
  const m = src.match(/<nav className="v7-navtabs"[^>]*>([\s\S]*?)<\/nav>/);
  assert.ok(m, 'nav v7-navtabs nao encontrada em app/config/page.tsx');
  return [...m[1].matchAll(/<a([^>]*)>([\s\S]*?)<\/a>/g)]
    .map((x) => ({ attrs: x[1], texto: x[2] }));
}

test('engrenagem do painel leva a /config', () => {
  const painel = ler('../app/ForexStatusPanel.tsx');
  assert.match(painel, /<a className="v7-gear" href="\/config"/,
    'a engrenagem tem de ser um link para /config');
});

test('Início e Painel voltam ao painel (links para /)', () => {
  const links = linksDoNav();
  const voltas = links.filter((l) => /href="\/"/.test(l.attrs));
  assert.equal(voltas.length, 2, `esperava 2 links para /, achei ${voltas.length}`);
  assert.ok(voltas.some((l) => l.texto.includes('Início')), 'falta o link Início');
  assert.ok(voltas.some((l) => l.texto.includes('Painel')), 'falta o link Painel');
});

test('Configurações marca a página atual', () => {
  const links = linksDoNav();
  const cfg = links.find((l) => /href="\/config"/.test(l.attrs));
  assert.ok(cfg, 'falta o link Configurações para /config');
  assert.match(cfg.attrs, /aria-current="page"/, 'Configurações tem de marcar aria-current="page"');
  assert.ok(cfg.texto.includes('Configurações'));
  assert.match(cfg.attrs, /\bon\b/, 'Configurações tem de carregar a classe on (aba ativa)');
});
