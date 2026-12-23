"""Bug 28: painel divergente do ciclo - par sem linha parecia motor
parado e os tempos de coleta/deadline nao apareciam. Agora publica
ultimo ciclo real (simbolo/idade) sem atribuir voto de outro par e os
timing_etapas_s numericos da mesma linha escolhida."""
import json
import time

from engine.storage.continuo_status import read_continuo_status
from test_continuo_readonly import _linha, _work


def test_par_sem_linha_mostra_ultimo_ciclo_real(tmp_path):
    agora = time.time()
    linha = _linha(symbol='frxUSDJPY', ts=None, ts_epoch=agora - 30)
    work = _work(tmp_path, [linha])
    out = read_continuo_status(work, symbol='frxEURUSD', now_epoch=agora)
    assert out['status'] == 'unavailable'
    assert out['linha_simbolo'] is False
    assert out['ultimo_simbolo'] == 'frxUSDJPY'
    assert 29 <= out['ultimo_ciclo_age_s'] <= 31
    assert all(a['status'] == 'unavailable' for a in out['agents'])


def test_tempos_do_ciclo_da_mesma_linha(tmp_path):
    agora = time.time()
    linha = _linha(ts=None, ts_epoch=agora - 10,
                   timing_etapas_s={'coleta_s': 12.5,
                                    'especialistas_s': 6.0,
                                    'lixo': 'x', 'negativo': -1},
                   deadline_estourado=False)
    work = _work(tmp_path, [linha])
    out = read_continuo_status(work, symbol='frxEURUSD', now_epoch=agora)
    assert out['status'] == 'observed'
    assert out['timing_etapas_s'] == {'coleta_s': 12.5,
                                      'especialistas_s': 6.0}
    assert out['deadline_estourado'] is False
