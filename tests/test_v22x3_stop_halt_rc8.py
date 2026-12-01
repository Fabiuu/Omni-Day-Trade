"""v22x3 (decisão registrada): rc 8 dedicado a no_signal_documented (fim
de janela auditado, benigno) e separacao STOP_DONO x HALT_SISTEMA."""
import json

import pytest

import scripts.aceite_1_live_demo as runner
from scripts import runner_watchdog


class _Proc:
    def __init__(self, rc):
        self.returncode = rc


def _run_fake(resultados, chamadas):
    def run(cmd):
        chamadas.append(list(cmd))
        return _Proc(resultados[min(len(chamadas) - 1, len(resultados) - 1)])
    return run


def _le_log(path):
    return [json.loads(l) for l in
            path.read_text(encoding='utf-8').splitlines()]


def test_rc8_no_signal_sai_limpo_sem_relancamento(tmp_path):
    chamadas = []
    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([8], chamadas))
    assert rc == 8 and len(chamadas) == 1
    assert [e['event'] for e in _le_log(log)] == ['window_end_no_signal']


def test_rc2_config_drain_segue_escalando(tmp_path):
    chamadas = []
    log = tmp_path / 'w.jsonl'
    rc = runner_watchdog.main(
        ['--log', str(log), '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([2], chamadas))
    assert rc == 3 and len(chamadas) == 1
    assert _le_log(log)[-1]['event'] == 'escalate_manual_review'


def test_halt_sistema_antes_do_launch_nao_lanca(tmp_path):
    chamadas = []
    log = tmp_path / 'w.jsonl'
    halt = tmp_path / 'HALT_SISTEMA'
    halt.write_text(json.dumps(dict(motivo='diag', origem='teste')))
    rc = runner_watchdog.main(
        ['--log', str(log), '--halt-file', str(halt), '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([0], chamadas))
    assert rc == 0 and len(chamadas) == 0
    assert _le_log(log)[-1]['event'] == 'halt_sistema'


def test_halt_sistema_no_backoff_impede_relancamento(tmp_path):
    chamadas = []
    log = tmp_path / 'w.jsonl'
    halt = tmp_path / 'HALT_SISTEMA'

    def sleep_cria(s):
        halt.write_text(json.dumps(dict(motivo='diag', origem='teste')))

    rc = runner_watchdog.main(
        ['--log', str(log), '--halt-file', str(halt), '--', 'runner'],
        sleep=sleep_cria, run=_run_fake([1, 0], chamadas))
    assert rc == 0 and len(chamadas) == 1
    eventos = [e['event'] for e in _le_log(log)]
    assert eventos == ['crash', 'relaunch', 'halt_sistema']


@pytest.mark.parametrize('nome', ['STOP_DONO', 'STOP', 'HALT_SISTEMA'])
def test_parada_solicitada_reconhece_os_tres_arquivos(tmp_path, nome):
    assert runner._parada_solicitada(tmp_path) is None
    (tmp_path / nome).write_text('')
    assert runner._parada_solicitada(tmp_path) == nome


def test_parada_solicitada_prioriza_stop_dono(tmp_path):
    (tmp_path / 'HALT_SISTEMA').write_text('')
    (tmp_path / 'STOP_DONO').write_text('')
    assert runner._parada_solicitada(tmp_path) == 'STOP_DONO'


def test_stop_dono_antes_do_launch_nao_lanca(tmp_path):
    """v22x4 (gate registrado): STOP_DONO checado
    antes de CADA launch."""
    chamadas = []
    log = tmp_path / 'w.jsonl'
    dono = tmp_path / 'STOP_DONO'
    dono.write_text('')
    rc = runner_watchdog.main(
        ['--log', str(log), '--stop-dono-file', str(dono), '--', 'runner'],
        sleep=lambda s: None, run=_run_fake([0], chamadas))
    assert rc == 0 and len(chamadas) == 0
    assert _le_log(log)[-1]['event'] == 'stop_dono_file'


def test_stop_dono_durante_backoff_impede_relancamento(tmp_path):
    """Repro do incidente registrado: STOP_DONO criado DURANTE o backoff com
    os args reais do supervisor — antes: 2 launches; agora: 1."""
    chamadas = []
    log = tmp_path / 'w.jsonl'
    dono = tmp_path / 'STOP_DONO'
    halt = tmp_path / 'HALT_SISTEMA'
    stop = tmp_path / 'STOP'

    def sleep_cria(s):
        dono.write_text('')

    rc = runner_watchdog.main(
        ['--log', str(log), '--stop-file', str(stop),
         '--stop-dono-file', str(dono), '--halt-file', str(halt),
         '--', 'runner'],
        sleep=sleep_cria, run=_run_fake([1, 0], chamadas))
    assert rc == 0 and len(chamadas) == 1
    eventos = [e['event'] for e in _le_log(log)]
    assert eventos == ['crash', 'relaunch', 'stop_dono_file']
