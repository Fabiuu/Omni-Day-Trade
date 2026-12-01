"""Equivalente de test_runner_rc_seguranca_e_sonda.py::test_watchdog_rc_2_do_filho_nao_relanca_e_escala_3
com fake que aceita **kwargs (no Windows o watchdog passa creationflags/startupinfo do
spawn oculto). Afirma que o spawn oculto chega ao run no Windows e que fora dele nao
ha kwargs. O teste antigo fica deselecionado so no Windows (windows_gate_deselect.txt)."""
import json
import os
import subprocess

from scripts import runner_watchdog


def test_watchdog_rc_2_do_filho_nao_relanca_e_escala_3_com_kwargs(tmp_path):
    chamadas = []

    def _run(cmd, **kw):
        chamadas.append(kw)
        return subprocess.CompletedProcess(cmd, 2, b'', b'')

    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--max-relaunches', '9', '--', 'x'],
        sleep=lambda s: None, run=_run)
    assert rc == 3 and len(chamadas) == 1
    ev = [json.loads(l)['event'] for l in log.read_text().splitlines() if l]
    assert ev[-1] == 'escalate_manual_review'
    kw = chamadas[0]
    if os.name == 'nt':
        assert kw['creationflags'] == subprocess.CREATE_NO_WINDOW
        assert kw['startupinfo'].wShowWindow == 0
    else:
        assert kw == {}
