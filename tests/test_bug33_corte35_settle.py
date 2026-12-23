"""Bug 33: corte de 35s, relogio Deriv e settle background.

Ciclo fecha em 35s (janela E-35, coleta T+23, consumo 12s),
launcher liga --clock-sync, painel publica corte/quorum/offset,
settle background tem limite de espera de 35s no fim do episodio
e grava resultado com borda e horario, sem IDs.
"""
import json
import pathlib

import scripts.aceite_1_live_demo as runner
import scripts.launcher_demo_continuo as launcher
from engine.application.ciclo_deadline import DEADLINE_CICLO_S
from engine.storage.continuo_status import read_continuo_status

SRC = pathlib.Path(runner.__file__).read_text(encoding='utf-8')
LSRC = pathlib.Path(launcher.__file__).read_text(encoding='utf-8')


def test_corte35_constantes_fecham():
    assert DEADLINE_CICLO_S == runner.DEADLINE_CICLO_S == 35.0
    assert runner.DEADLINE_COLETA_BORDA_S == 23.0
    assert runner.RESERVA_CONSUMO_DISPATCH_S == 12.0
    assert (runner.DEADLINE_COLETA_BORDA_S
            + runner.RESERVA_CONSUMO_DISPATCH_S) == 35.0
    assert sum(runner.ORCAMENTO_FASES_VOTACAO_S.values()) == 27
    assert runner.TETO_COLETA_VOTACAO_S == 27.0
    assert '35 if _borda40_ativo' in SRC


def test_launcher_liga_relogio_deriv():
    assert "'--clock-sync'" in LSRC
    assert "details['relogio_deriv_offset_s']" in SRC
    assert "details['corte_ciclo_s'] = DEADLINE_CICLO_S" in SRC


def test_painel_publica_corte_quorum_offset(tmp_path):
    linhas = [{'symbol': 'frxEURUSD', 'ts_epoch': 1000.0,
               'gate_reason': 'no_quorum', 't_ciclo_s': 20.0,
               'corte_ciclo_s': 35.0, 'quorum_limiar_dir': 5,
               'quorum_dir': 4, 'relogio_deriv_offset_s': 0.42}]
    (tmp_path / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in linhas) + '\n',
        encoding='utf-8')
    out = read_continuo_status(
        tmp_path, symbol='frxGBPUSD', now_epoch=1010.0)
    assert out['corte_ciclo_s'] == 35.0
    assert out['quorum_limiar_dir'] == 5.0
    assert out['quorum_dir'] == 4.0
    assert out['relogio_deriv_offset_s'] == 0.42


def test_settle_background_limite_e_resultado_borda_horario():
    assert runner.SETTLE_ESPERA_FIM_S == 35.0
    assert "gate_reason='settle_resultado'" in SRC
    assert 'borda_epoch=(int(entry_s)' in SRC
    assert 'settled_at_epoch=int(res.sell_time)' in SRC
    assert "gate_reason='settle_background_pendente'" in SRC
    assert '_t_limite_settle = monotonic() + SETTLE_ESPERA_FIM_S' in SRC
    # Sem IDs no registro do resultado.
    trecho = SRC.split("gate_reason='settle_resultado'")[1][:400]
    assert 'contract_id' not in trecho
