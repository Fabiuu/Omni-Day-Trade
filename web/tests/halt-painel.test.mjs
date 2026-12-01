import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFileSync} from 'node:fs';
const lib=createRequire(import.meta.url)('/tmp/halt-painel-build/halt-painel.js');
test('HALT has cause and next action, unknown reason does not leak',()=>{
  assert.ok(lib.haltView('halt','rc_manual_review').cause.includes('conferência'));
  assert.ok(lib.haltView('halt','intents_manual_review').next.includes('corretora'));
  assert.ok(!JSON.stringify(lib.haltView('halt','SECRET')).includes('SECRET'));
  assert.equal(lib.haltView('pausado','rc_manual_review'),null);
});
test('HALT text uses correct PT accents (variante aprovada 14:05)',()=>{
  const v=lib.haltView('halt','rc_manual_review');
  assert.ok(v.cause.includes('operação'));
  assert.ok(v.cause.includes('conferência'));
  assert.ok(lib.haltView('halt','porta_ocupada').cause.includes('necessária'));
  assert.ok(lib.haltView('halt',null).note.includes('não limpa HALT'));
});
test('panel hides PAUSAR in HALT and shows Próximo passo (variante aprovada 14:05)',()=>{
  const src=readFileSync(new URL('../app/ForexStatusPanel.tsx',import.meta.url),'utf8');
  assert.ok(src.includes('{!haltInfo&&<button type="button" className="v7-pausa"'),'PAUSAR some em HALT');
  assert.ok(src.includes('Próximo passo:'),'aviso com acento');
  assert.ok(src.includes("haltView(observed?estadoRobo:null,data?.halt_reason)"),'aviso so com estado observado');
});
test('stats bar: 10 blocks, no scroll, label on top, bigger value (variante aprovada 14:05)',()=>{
  const css=readFileSync(new URL('../app/v7.css',import.meta.url),'utf8');
  assert.ok(!/\.v7-stats\{[^}]*overflow-x/.test(css),'sem rolagem na barra');
  assert.ok(css.includes('.v7-stats b{font-size:13px'),'valor maior');
  assert.ok(css.includes('.v7-stats small{display:block;font-size:10px'),'rotulo em cima');
  const tsx=readFileSync(new URL('../app/ForexStatusPanel.tsx',import.meta.url),'utf8');
  const bar=tsx.split('className="v7-stats v7-glass"')[1].split('</div></div>')[0];
  assert.equal((bar.match(/<small>/g)||[]).length,10,'10 blocos de stats');
});
