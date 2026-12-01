"""Janela DRY sem par operado (sem sinal) nao pode virar SYMBOL_OPERADO_FALHOU:
o controlador cai no checker --post --dry, que audita e devolve rc 2. Falha
real (ordem ou rc diferente de 2 com resolve falho) continua FAIL."""
import importlib.util
import json
import re
import sqlite3
from pathlib import Path

import scripts.check_ensaio1_live_demo as chk

RAIZ = Path(__file__).resolve().parents[1]
PS1 = RAIZ / 'ops' / 'host' / 'controlador-ensaio1-live-demo.ps1'


def _helpers():
    spec = importlib.util.spec_from_file_location(
        '_t_ensaio1_checker', RAIZ / 'tests' / 'test_ensaio1_checker.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_ps1_dry_tolera_resolve_falho_so_com_rc2():
    t = PS1.read_text(encoding='utf-8')
    i = t.index('$symResolveFalhou=$false')
    j = t.index('Resolve-SymbolOperado $cfg.PythonExe $script:CheckerPath $dryWork')
    assert i < j
    assert "$symbolDry=$Symbol" in t[j:j + 400]
    k = t.index("if($symResolveFalhou -and $rcDryPost -ne 2){throw 'SYMBOL_OPERADO_FALHOU'}")
    assert t.index('$rcDryPost=$LASTEXITCODE') < k
    # so o catch do proprio erro; outro erro e relancado
    assert re.search(r"-eq 'SYMBOL_OPERADO_FALHOU'\)\{.*?\}else\{throw\}", t, re.S)


def test_ps1_buy_continua_estrito():
    t = PS1.read_text(encoding='utf-8')
    assert "$symbolBuy=Resolve-SymbolOperado $cfg.PythonExe $script:CheckerPath $trialWork" in t
    # BUY nao ganhou try/catch
    i = t.index('$symbolBuy=Resolve-SymbolOperado')
    assert 'try{' not in t[i - 40:i]


def test_janela_sem_sinal_resolve_falha_mas_post_dry_e_rc2(tmp_path):
    h = _helpers()
    work, db, out = h._fixture_dry_sem_sinal(tmp_path, 'no_signal_documented')
    (work / 'cycle-log.jsonl').write_text('{}\n', encoding='utf-8')
    status, det = chk.resolve_symbol(work)
    assert status == 'failed' and det == ['dispatch_validated_ausente']
    rc = chk.main(['--post', '--dry', '--work-root', str(work), '--db-path',
                   str(db), '--stdout-json', str(out)])
    assert rc == 2


def test_com_ordem_e_sem_par_continua_fail(tmp_path):
    h = _helpers()
    work, db, out = h._fixture_dry_sem_sinal(tmp_path, 'no_signal_documented')
    (work / 'cycle-log.jsonl').write_text('{}\n', encoding='utf-8')
    conn = sqlite3.connect(db)
    conn.execute('INSERT INTO orders(decision_id,contract_id,buy_price,'
                 "epoch_open,duration_s,status) VALUES(1,9001,1.0,1000,"
                 "900,'won')")
    conn.commit()
    conn.close()
    assert chk.resolve_symbol(work)[0] == 'failed'
    rc = chk.main(['--post', '--dry', '--work-root', str(work), '--db-path',
                   str(db), '--stdout-json', str(out)])
    assert rc == 1


def test_ps1_sem_sinal_na_janela_rc0_e_falha_real_rc1():
    t = PS1.read_text(encoding='utf-8')
    # so no_signal_documented vira SEM_SINAL_NA_JANELA, dentro do ramo rc 2
    i2 = t.index('if($rcDryPost -eq 2){')
    iss = t.index("'SEM_SINAL_NA_JANELA'", i2)
    ielse = t.index("elseif($rcDryPost -ne 0){throw 'ENSAIO1_DRY_REPROVADO'}")
    assert i2 < iss < ielse
    assert "$stDry -eq 'no_signal_documented'" in t[i2:ielse]
    # market_closed etc. seguem INCONCLUSIVO (rc 2): o ramo padrao e mantido
    assert "$script:Resultado='ENSAIO1_INCONCLUSIVO'" in t[i2:iss]
    # saida: SEM_SINAL_NA_JANELA = exit 0; INCONCLUSIVO = 2; resto = 1
    assert re.search(r"-eq 'SEM_SINAL_NA_JANELA'\)\{exit 0\}", t)
    assert "elseif($script:Resultado -eq 'ENSAIO1_INCONCLUSIVO'){exit 2}" in t
    assert t.rstrip().endswith('else{exit 1}')
    # o catch nao rebaixa SEM_SINAL_NA_JANELA para REPROVADO
    assert "-ne 'SEM_SINAL_NA_JANELA'){$script:Resultado='ENSAIO1_REPROVADO'}" in t


def test_ordem_sem_par_continua_rc1_no_checker(tmp_path):
    # falha real de execucao: ordem registrada + sem par = checker rc 1
    h = _helpers()
    work, db, out = h._fixture_dry_sem_sinal(tmp_path, 'no_signal_documented')
    conn = sqlite3.connect(db)
    conn.execute('INSERT INTO orders(decision_id,contract_id,buy_price,'
                 "epoch_open,duration_s,status) VALUES(1,9002,1.0,1000,"
                 "900,'won')")
    conn.commit()
    conn.close()
    rc = chk.main(['--post', '--dry', '--work-root', str(work), '--db-path',
                   str(db), '--stdout-json', str(out)])
    assert rc == 1


def test_ps1_rc2_grava_motivo_no_diag_sem_retry():
    t = PS1.read_text(encoding='utf-8')
    i2 = t.index('if($rcDryPost -eq 2){')
    ielse = t.index("elseif($rcDryPost -ne 0){throw 'ENSAIO1_DRY_REPROVADO'}")
    ramo = t[i2:ielse]
    assert '$script:Diag.motivo_inconclusivo=$stDry' in ramo
    assert "action='dry_inconclusivo';motivo=$stDry" in ramo
    # o ramo rc2 so registra: nao relanca runner/supervisor nem repete o post
    for proibido in ('Invoke-SupervisorProducao', 'Start-Process', 'Gate-AntesDeRelancar'):
        assert proibido not in ramo


def test_gate_de_relancamento_so_aceita_no_signal_documented():
    t = PS1.read_text(encoding='utf-8')
    i = t.index('function Gate-AntesDeRelancar')
    corpo = t[i:i + 1500]
    assert "if($status -ne 'no_signal_documented'){" in corpo
    assert "throw ('GATE_RELAUNCH:status_anterior='+$status)" in corpo
    assert '--audit-empty' in corpo
