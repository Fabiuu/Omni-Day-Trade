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
test('bug 1 do painel: motivo valido fora do vocabulario aparece, nao vira indisponivel',()=>{
  const v=lib.haltView('halt','crash_sem_motivo');
  assert.ok(v.cause.includes('crash_sem_motivo'),'mostra o codigo do relay');
  assert.ok(!v.cause.includes('indisponível'),'nao esconde motivo presente');
  assert.ok(v.cause.includes('Motivo detalhado'),'rotulo do motivo');
  assert.ok(v.next.includes('erros do motor'));
  assert.ok(lib.haltView('halt','session_failed').cause.includes('session_failed'));
});
test('bug 1 do painel: sem motivo mantem o fallback, sem inventar; texto livre nao vaza',()=>{
  assert.ok(lib.haltView('halt',null).cause.includes('Motivo detalhado indisponível'));
  assert.ok(lib.haltView('halt',undefined).cause.includes('Motivo detalhado indisponível'));
  assert.ok(lib.haltView('halt','').cause.includes('Motivo detalhado indisponível'));
  const inj=lib.haltView('halt','crash_sem_motivo; rm -rf /');
  assert.ok(inj.cause.includes('Motivo detalhado indisponível'),'texto livre fora do padrao nao vaza');
  assert.ok(!JSON.stringify(inj).includes('rm -rf'));
  assert.ok(lib.haltView('halt',123).cause.includes('Motivo detalhado indisponível'));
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
  assert.ok(src.includes("haltView(observed?estadoRobo:null,data?.halt_reason,data?.heartbeat_ts_epoch)"),'aviso so com estado observado, com horario do heartbeat');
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

// Ordem 10/12 01:09 EST: motivo CRU do relay + rotulo amigavel +
// horario. O bug 1 (#220) ja mostrava o codigo para motivos fora do
// vocabulario, mas o codigo cru ficava escondido nos 4 rotulos conhecidos
// e nao havia horario nenhum. RED antes do fix.
test('HALT motivo: codigo cru do relay exposto junto do rotulo amigavel',()=>{
  const v=lib.haltView('halt','rc_manual_review');
  assert.equal(v.code,'rc_manual_review');
  assert.ok(v.cause.includes('conferência'),'rotulo amigavel mantido');
  assert.equal(lib.haltView('halt','porta_ocupada').code,'porta_ocupada');
  assert.equal(lib.haltView('halt','intents_manual_review').code,'intents_manual_review');
  assert.equal(lib.haltView('halt','stop_server_indisponivel').code,'stop_server_indisponivel');
});
test('HALT motivo: codigo cru exposto para codigo valido fora do vocabulario; null sem codigo',()=>{
  assert.equal(lib.haltView('halt','session_failed').code,'session_failed');
  assert.equal(lib.haltView('halt','crash_sem_motivo').code,'crash_sem_motivo');
  assert.equal(lib.haltView('halt',null).code,null);
  assert.equal(lib.haltView('halt',undefined).code,null);
  assert.equal(lib.haltView('halt','').code,null);
  assert.equal(lib.haltView('halt',123).code,null);
  assert.equal(lib.haltView('halt','rm -rf /').code,null);
});
test('HALT motivo: horario do heartbeat (HH:MM) ou null sem timestamp valido',()=>{
  const epoch=1765320000;
  const d=new Date(epoch*1000);
  const esperado=String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0');
  assert.equal(lib.formatHoraHalt(epoch),esperado);
  assert.equal(lib.haltView('halt','rc_manual_review',epoch).hora,esperado);
  assert.ok(/^\d{2}:\d{2}$/.test(lib.formatHoraHalt(epoch)));
  assert.equal(lib.haltView('halt','rc_manual_review',null).hora,null);
  assert.equal(lib.haltView('halt','rc_manual_review',undefined).hora,null);
  assert.equal(lib.haltView('halt','rc_manual_review',0).hora,null);
  assert.equal(lib.haltView('halt','rc_manual_review',-1).hora,null);
  assert.equal(lib.haltView('halt','rc_manual_review',NaN).hora,null);
  assert.equal(lib.haltView('halt','rc_manual_review','x').hora,null);
  assert.equal(lib.formatHoraHalt(null),null);
  assert.equal(lib.formatHoraHalt(0),null);
});
test('HALT banner: mostra codigo cru e horario, sem duplicar codigo ja no motivo',()=>{
  const src=readFileSync(new URL('../app/ForexStatusPanel.tsx',import.meta.url),'utf8');
  assert.ok(src.includes('Motivo: {haltInfo.code}'),'banner mostra codigo cru');
  assert.ok(src.includes('Atualizado às {haltInfo.hora}'),'banner mostra horario');
  assert.ok(src.includes('haltView(observed?estadoRobo:null,data?.halt_reason,data?.heartbeat_ts_epoch)'),'haltView recebe heartbeat');
});

test('HALT measurement uses the observed value, unit and limit, never free-form details',()=>{
  assert.deepEqual(lib.haltMeasurement('rate_limited', {valor:6,limite:5,unidade:'quedas_na_janela'}),
    {observed:'6 quedas na janela',limit:'5 quedas na janela'});
  assert.deepEqual(lib.haltMeasurement('rate_limited', {valor:'SECRET',limite:5,unidade:'quedas_na_janela'}),
    {observed:'indisponível',limit:'5 quedas na janela'});
  assert.deepEqual(lib.haltMeasurement('rate_limited', {valor:6,limite:5,unidade:'SECRET'}),
    {observed:'indisponível',limit:null});
  assert.equal(lib.haltMeasurement('unknown', null).observed,'indisponível');
});

test('revisao HALT: so motivo migravel tem botao, servidor reprova o resto',()=>{
  assert.equal(lib.haltMigravel('terminal_sem_prova'),true);
  assert.equal(lib.haltMigravel('gate_evidencia'),true);
  assert.equal(lib.haltMigravel('intents_manual_review'),true);
  assert.equal(lib.haltMigravel('rate_limited'),false);
  assert.equal(lib.haltMigravel('rc_manual_review'),false);
  assert.equal(lib.haltMigravel(null),false);
  const src=readFileSync(new URL('../app/ForexStatusPanel.tsx',import.meta.url),'utf8');
  assert.ok(src.includes("fetch('/config/halt/revisao'"),'le revisao local');
  assert.ok(src.includes("fetch('/config/halt/revisar'"),'confirma com hash');
  assert.ok(src.includes('haltMigravel(haltInfo.code)'),'botao so migravel');
  assert.ok(src.includes("data?.conta!=='REAL'"),'sem botao em REAL');
});
