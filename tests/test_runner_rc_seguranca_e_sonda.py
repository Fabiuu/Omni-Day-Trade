"""Substitui, sem tocar neles, 2 testes antigos defasados do harness:
- test_v22w_runner_watchdog::test_runner_real_rc_de_seguranca_nao_relanca
  assumia mercado aberto; o runner real checa mercado ANTES das credenciais
  (ordem pinada no teste v15), entao fora do pregao sai rc 0 market_closed.
- test_v22x37zz4_marcas_payout_log::test_chamadas_no_runner_sao_so_expressao_apos_a_sonda
  contava 2 chamadas; o laco de sonda em rodizio (v22x37zz28) tem a 3a."""
import ast
import json
import subprocess
import sys
from argparse import Namespace
from pathlib import Path

from scripts import runner_watchdog
from scripts import aceite_1_live_demo as a1

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = str(RAIZ / 'scripts' / 'aceite_1_live_demo.py')


def test_credencial_faltando_e_rc_de_seguranca_2():
    st, campos = a1._valida_credenciais(Namespace(
        service=None, username=None, pin=None,
        llm_service=None, llm_username=None))
    assert st == 'session_config_missing'
    assert campos == ['service', 'username', 'pin']
    assert a1.SAFE_STATUS['session_config_missing'] == 2


def test_watchdog_rc_2_do_filho_nao_relanca_e_escala_3(tmp_path):
    chamadas = []

    def _run(cmd):
        chamadas.append(1)
        return subprocess.CompletedProcess(cmd, 2, b'', b'')

    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--max-relaunches', '9', '--', 'x'],
        sleep=lambda s: None, run=_run)
    assert rc == 3 and len(chamadas) == 1
    ev = [json.loads(l)['event'] for l in log.read_text().splitlines() if l]
    assert ev[-1] == 'escalate_manual_review'


def test_runner_real_sem_credencial_nunca_envia_ordem(tmp_path):
    # Real: com mercado aberto sai rc 2 (session_config_missing); fora do
    # pregao sai rc 0 market_closed. Em ambos, 0 ordens e nunca rc de ordem.
    p = subprocess.run([sys.executable, SCRIPT, '--aceite1-live-demo'],
                       capture_output=True, timeout=120)
    assert p.returncode in (0, 2)
    if p.returncode == 0:
        assert b'"market_closed"' in p.stdout
        assert b'"orders_sent": 0' in p.stdout


def test_payout_log_append_so_como_expressao():
    fonte = Path(a1.__file__).read_text(encoding='utf-8')
    arv = ast.parse(fonte)
    expr = 0
    total = 0
    for no in ast.walk(arv):
        if isinstance(no, ast.Call) and getattr(no.func, 'id', '') == '_payout_log_append':
            total += 1
    for no in ast.walk(arv):
        if isinstance(no, ast.Expr) and isinstance(no.value, ast.Call) \
                and getattr(no.value.func, 'id', '') == '_payout_log_append':
            expr += 1
    # toda chamada tem o resultado descartado (nao decide nada); hoje 3
    assert total == expr == 3
