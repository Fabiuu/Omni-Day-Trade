import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const css=readFileSync(new URL('../app/v7.css',import.meta.url),'utf8');
const panel=readFileSync(new URL('../app/ForexStatusPanel.tsx',import.meta.url),'utf8');
const config=readFileSync(new URL('../app/config/page.tsx',import.meta.url),'utf8');
test('fundo anime removido: nenhuma referencia a personagem (regra registrada)',()=>{
  for(const [nome,src] of [['v7.css',css],['ForexStatusPanel.tsx',panel],['config/page.tsx',config]]){
    assert.ok(!src.includes('personagem'),nome+' sem personagem');
    assert.ok(!src.includes('art-left')&&!src.includes('art-right'),nome+' sem art-left/right');
  }
});
test('fundo gradiente do palco preservado (.v7-art continua, sem imgs)',()=>{
  assert.ok(css.includes('.v7-art{position:absolute;inset:0'),'container do gradiente preservado');
  assert.ok(css.includes('.v7-art::before'),'brilho de fundo preservado');
  assert.ok(!css.includes('.v7-art img'),'regra de img do fundo removida');
  assert.ok(panel.includes('<div className="v7-art" aria-hidden="true"/>'),'palco sem imgs no painel');
  assert.ok(config.includes('<div className="v7-art" aria-hidden="true"/>'),'palco sem imgs no config');
});
