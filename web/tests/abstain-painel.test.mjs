import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFileSync} from 'node:fs';
const lib=createRequire(import.meta.url)('/tmp/abstain-painel-build/abstain-painel.js');

const CODIGOS=['abstain','no_fresh_news','collect_timeout','agent_error','abstencao_modelo','no_news_for_synthetic','news_stale','invalid_parse'];

test('ABSTAIN: os 8 codigos canonicos do motor sao abstencao',()=>{
  assert.equal(lib.ABSTAIN_CODES.size,8,'conjunto fechado, sem extra');
  for(const c of CODIGOS) assert.ok(lib.ABSTAIN_CODES.has(c),c+' no conjunto');
  for(const c of CODIGOS) assert.equal(lib.isAbstainReason(c),true,c+' e abstencao');
});

test('ABSTAIN: falha de modelo e ausencia nao viram abstencao',()=>{
  for(const c of ['model_unavailable','invalid_response','unknown','approve','reject','observing','analyzing','missing','timeout','quota_exceeded','not_applicable']) assert.equal(lib.isAbstainReason(c),false,c+' nao e abstencao');
  for(const c of [null,undefined,'',123,{},[],true]) assert.equal(lib.isAbstainReason(c),false,'nao-string nao e abstencao');
});

test('ABSTAIN: rotulo PT curto para cada codigo; desconhecido devolve o proprio codigo',()=>{
  for(const c of CODIGOS){
    const r=lib.rotuloAbstain(c);
    assert.equal(typeof r,'string');
    assert.ok(r.length>0,c+' tem rotulo');
    assert.ok(!r.includes('undefined'),'rotulo sem undefined');
  }
  assert.ok(lib.rotuloAbstain('abstain').includes('evidência'),'abstain = sem evidência');
  assert.ok(lib.rotuloAbstain('no_fresh_news').includes('notícia'),'no_fresh_news em PT');
  assert.equal(lib.rotuloAbstain('codigo_novo_qualquer'),'codigo_novo_qualquer','desconhecido nao esconde dado');
});

test('ABSTAIN: bolha do painel mostra ABSTAIN para votante com motivo, sem tocar voto normal',()=>{
  const src=readFileSync(new URL('../app/ForexStatusPanel.tsx',import.meta.url),'utf8');
  assert.ok(src.includes("if(a.role==='vote'&&observed&&isAbstainReason(a.reason_code))return <span className=\"v7-agente-bolha\">ABSTAIN</span>"),'bolha ABSTAIN com guarda voto + dado vivo');
  assert.ok(src.includes("return <span className=\"v7-agente-bolha\">Indisponível</span>"),'fallback Indisponível intacto');
  assert.ok(src.includes("if(obs&&typeof a.confidence==='number')"),'voto com confiança intacto');
  assert.ok(src.includes("if(obs&&a.direction)"),'voto com direção intacto');
  assert.ok(src.includes("if(a.role==='gate')return <span className=\"v7-agente-bolha\">Filtro</span>"),'gate segue Filtro');
  assert.ok(src.includes("if(a.role==='filter')return <span className=\"v7-agente-bolha\">Filtro</span>"),'filtro segue Filtro');
});

test('ABSTAIN: tooltip do cartao mostra o motivo da abstencao',()=>{
  const src=readFileSync(new URL('../app/ForexStatusPanel.tsx',import.meta.url),'utf8');
  assert.ok(src.includes('`abstain: ${rotuloAbstain(a.reason_code)}`'),'tooltip com abstain + rotulo');
  assert.ok(src.includes("import { isAbstainReason, rotuloAbstain } from '../lib/abstain-painel'"),'lib importada no painel');
});
