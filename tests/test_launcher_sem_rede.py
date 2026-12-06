import json

from test_launcher_demo_continuo import (
    Relogio,
    SpawnFalso,
    _cfg,
    _loop,
    _para_apos,
)


def _cycle_log_gate(work, gate):
    (work / 'cycle-log.jsonl').write_text(
        json.dumps({'gate_reason': gate}) + '\n', encoding='utf-8'
    )


def _eventos(work, nome):
    linhas = (work / 'launcher-continuo.jsonl').read_text(
        encoding='utf-8'
    ).splitlines()
    registros = [json.loads(linha) for linha in linhas]
    return [r for r in registros if r.get('evento') == nome]


def test_rede_falhando_20x_nao_gera_halt_e_backoff_chega_ao_teto(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_gate(work, 'session_failed_rede')
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1] * 20 + [0])
    d, _ = _loop(cfg, rel, spawn, sentinela=_para_apos(21, spawn, work))
    assert d == 'stop'
    assert len(spawn.chamadas) == 21
    esperas = [e['espera_s'] for e in _eventos(work, 'sem_rede')]
    assert esperas == [30.0, 60.0, 120.0, 240.0] + [300.0] * 16
    assert not (work / 'HALT_SISTEMA').exists()
