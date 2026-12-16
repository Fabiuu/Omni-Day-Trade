// i18n (etapa 2): PT default / EN / ES no painel web e no app do PC
// (mesmo front). Prova troca de idioma, fallback PT, persistencia e
// cobertura: todo texto JSX e atributo visivel de web/app tem chave
// nos 3 idiomas (PT e a chave; EN/ES sem faltar nem sobrar).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const lib = createRequire(import.meta.url)('/tmp/i18n-build/i18n.js');
const appDir = fileURLToPath(new URL('../app', import.meta.url));

function tsxFiles(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? tsxFiles(join(dir, e.name))
      : e.name.endsWith('.tsx') ? [join(dir, e.name)] : []);
}

function textosVisiveis() {
  const achados = new Set();
  const decode = (s) => s.replace(/&apos;/g, "'")
    .replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/&bull;/g, '•').replace(/&amp;/g, '&');
  for (const f of tsxFiles(appDir)) {
    const src = readFileSync(f, 'utf8');
    for (const m of src.matchAll(/>([^<>{}]+)</g)) {
      const t = decode(m[1]).replace(/\s+/g, ' ').trim();
      if (!/[A-Za-zÀ-ÿ]{2,}/.test(t)) continue;
      if (/;|=>|const |useState|return|===|&&|\|\||\/\//.test(t)) continue;
      if (/^[():?.,]/.test(t)) continue;
      achados.add(t);
    }
    for (const m of src.matchAll(/(?:aria-label|title|placeholder|alt|titulo|descricao|label)="([^"]+)"/g)) {
      if (/[A-Za-zÀ-ÿ]{2,}/.test(m[1])) achados.add(decode(m[1]));
    }
  }
  return achados;
}

test('cobertura: todo texto visivel de web/app tem EN e ES', () => {
  const faltando = [...textosVisiveis()].filter((t) => !(t in lib.MESSAGES));
  assert.deepEqual(faltando, [], `sem traducao: ${faltando.join(' | ')}`);
});

test('paridade de chaves EN/ES, sem valor vazio', () => {
  assert.deepEqual(Object.keys(lib.EN).sort(), Object.keys(lib.ES).sort());
  assert.ok(Object.keys(lib.MESSAGES).length >= 600, 'dicionario cobre a UI inteira');
  for (const [k, [en, es]] of Object.entries(lib.MESSAGES)) {
    assert.ok(en.trim() && es.trim(), `valor vazio em ${k}`);
  }
});

test('troca de idioma PT -> EN -> ES e volta ao PT', () => {
  assert.equal(lib.translate('pt', 'Configurações'), 'Configurações');
  assert.equal(lib.translate('en', 'Configurações'), 'Settings');
  assert.equal(lib.translate('es', 'Configurações'), 'Configuración');
  assert.equal(lib.translate('en', '■ PARAR TUDO'), '■ STOP EVERYTHING');
  assert.equal(lib.translate('es', '■ PARAR TUDO'), '■ PARAR TODO');
  assert.equal(lib.translate('en', '  Painel '), '  Panel ');
});

test('fallback PT: texto sem chave e idioma invalido ficam em PT', () => {
  assert.equal(lib.translate('en', 'texto do motor sem chave'), 'texto do motor sem chave');
  assert.equal(lib.normalizeLang('fr'), 'pt');
  assert.equal(lib.normalizeLang(null), 'pt');
  assert.equal(lib.normalizeLang('en-US'), 'en');
  assert.equal(lib.normalizeLang('es'), 'es');
});

test('texto composto com dado no meio traduz o fragmento da UI', () => {
  assert.equal(lib.translate('en', 'Erros do motor: 3'), 'Engine errors: 3');
  assert.equal(lib.translate('es', 'Erros do motor: 3'), 'Errores del motor: 3');
  assert.match(lib.translate('en', 'Backup ok há 2h'), /^Backup ok 2h$/);
});

test('persistencia da escolha e lang do html', () => {
  const dados = new Map();
  const storage = {
    getItem: (k) => dados.get(k) ?? null,
    setItem: (k, v) => dados.set(k, v),
  };
  assert.equal(lib.loadLang(storage), 'pt', 'default PT sem escolha salva');
  lib.saveLang(storage, 'es');
  assert.equal(lib.loadLang(storage), 'es');
  assert.equal(dados.get(lib.STORAGE_KEY), 'es');
  assert.deepEqual(lib.HTML_LANG, { pt: 'pt-BR', en: 'en', es: 'es' });
  assert.deepEqual(lib.LANGS, ['pt', 'en', 'es']);
});

test('seletor visivel e acessivel no layout global', () => {
  const provider = readFileSync(join(appDir, 'I18nProvider.tsx'), 'utf8');
  assert.match(provider, /role="group"/);
  assert.match(provider, /aria-pressed=\{lang === l\}/);
  assert.match(provider, /aria-label=\{ROTULO\[l\]\}/);
  assert.match(provider, /loadLang\(window\.localStorage\)/);
  assert.match(provider, /saveLang\(window\.localStorage, l\)/);
  assert.match(provider, /document\.documentElement\.lang = HTML_LANG\[lang\]/);
  const layout = readFileSync(join(appDir, 'layout.tsx'), 'utf8');
  assert.match(layout, /<I18nProvider>\{children\}<\/I18nProvider>/);
  const css = readFileSync(join(appDir, 'v7.css'), 'utf8');
  assert.match(css, /\.v7-lang\{position:fixed/);
  assert.match(css, /\.v7-lang button:focus-visible/);
});
