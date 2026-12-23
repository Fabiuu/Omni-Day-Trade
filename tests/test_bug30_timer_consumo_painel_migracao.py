"""Bug 30: timer da borda-40 cancelava o consumo e painel sem
motivo durante a migracao de evidencia.

Campo DEMO: janela E-40, deadline de coleta T+28 (= E-12) e
timer de fallback E-12 no mesmo instante; o cancelamento
vencia o fim da onda, o consumo/dispatch dos votos coletados
nunca comecava (pipe cancelado, zero decisoes/votos no banco,
fallback sem orcamento), a evidencia DRY nao fechava, o motor
nao subia e o painel ficava unavailable/sem_dado sem motivo.
Correcao: teto do timer na borda-40 e E-2 desde o inicio (a
coleta segue limitada pelo deadline interno T+28) e o painel
publica migracao_evidencia/estado_robo=migrando_evidencia.
"""
import json
import pathlib

import scripts.aceite_1_live_demo as runner
from engine.storage.continuo_status import read_continuo_status

SRC = pathlib.Path(runner.__file__).read_text(encoding='utf-8')


def test_teto_timer_borda40_e2_com_voto_coletado():
    # Coleta T+28 a partir de E-40 cai em E-12: com voto ja
    # coletado, o timer nao pode ter o mesmo teto, senao
    # cancela o consumo. Sem voto, teto original cancela o
    # pipeline lento (fallback intacto).
    assert runner.DEADLINE_COLETA_BORDA_S == 28.0
    assert 40.0 - runner.DEADLINE_COLETA_BORDA_S == 12.0
    assert runner._teto_timer_borda_s(True, True, 12) == 2.0
    assert runner._teto_timer_borda_s(True, True, 8) == 2.0
    assert runner._teto_timer_borda_s(True, False, 12) == 12.0
    assert runner._teto_timer_borda_s(True, False, 8) == 8.0


def test_teto_timer_legado_intacto():
    assert runner._teto_timer_borda_s(False, True, 12) == 12.0
    assert runner._teto_timer_borda_s(False, False, 8) == 8.0


def test_fase_consumo_liga_no_primeiro_voto_salvo():
    assert "_borda40_fase['consumo'] = True" in SRC
    assert '_borda - _teto_fallback_s() - utc_borda()' in SRC


def _work(tmp_path, migracao=None, ciclo=True):
    if ciclo:
        linhas = [{'symbol': 'frxEURJPY', 'ts_epoch': 1000.0,
                   'gate_reason': 'analise_continua_sem_quorum',
                   't_ciclo_s': 9.0,
                   'timing_etapas_s': {'coleta_s': 10.0}}]
        (tmp_path / 'cycle-log.jsonl').write_text(
            '\n'.join(json.dumps(x) for x in linhas) + '\n',
            encoding='utf-8')
    if migracao is not None:
        (tmp_path / 'migracao-evidencia.json').write_text(
            json.dumps(migracao), encoding='utf-8')
    return tmp_path


def test_painel_migracao_rodando_explica_unavailable(tmp_path):
    work = _work(tmp_path, {'status': 'rodando', 'rc': None,
                            'ts': 900})
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=1020.0)
    assert out['status'] == 'unavailable'
    assert out['linha_simbolo'] is False
    assert out['estado_robo'] == 'migrando_evidencia'
    mig = out['migracao_evidencia']
    assert mig['status'] == 'rodando' and mig['rc'] is None
    assert mig['idade_s'] == 120.0
    assert mig['teto_s'] == 1800.0 and mig['falta_s'] == 1680.0
    assert mig['proxima_borda_em_s'] == 900.0 - (1020.0 % 900.0)
    assert mig['etapa'] == 'gerando_prova'
    assert mig['parada_maior_5min'] is False
    # Ultimo ciclo real segue publicado, sem voto inventado.
    assert out['ultimo_simbolo'] == 'frxEURJPY'
    assert out['ultimo_ciclo_age_s'] == 20.0
    assert all(a['status'] == 'unavailable' for a in out['agents'])


def test_painel_migracao_ok_ou_falhou_sem_estado_migrando(tmp_path):
    for status, rc in (('ok', 0), ('falhou', 1)):
        work = _work(tmp_path, {'status': status, 'rc': rc,
                                'ts': 1000})
        out = read_continuo_status(work, symbol='frxEURUSD',
                                   now_epoch=1020.0)
        assert out['migracao_evidencia']['status'] == status
        assert out.get('estado_robo') != 'migrando_evidencia'


def test_painel_migracao_invalida_omitida(tmp_path):
    for doc in ({'status': 'outro', 'rc': None, 'ts': 900},
                {'status': 'rodando', 'rc': 'x', 'ts': 900},
                ['rodando']):
        work = _work(tmp_path, doc)
        out = read_continuo_status(work, symbol='frxEURUSD',
                                   now_epoch=1020.0)
        assert 'migracao_evidencia' not in out
        assert out.get('estado_robo') != 'migrando_evidencia'


def test_painel_sem_migracao_sem_campo_novo(tmp_path):
    work = _work(tmp_path)
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=1020.0)
    assert 'migracao_evidencia' not in out
    assert 'estado_robo' not in out


def _trial(tmp_path, gates, sinal_epoch):
    import os
    tw = (tmp_path / 'evidencia-dry-1' / 'out' / 'trial_1' / 'work')
    tw.mkdir(parents=True)
    (tw / 'cycle-log.jsonl').write_text(
        '\n'.join(json.dumps({'gate_reason': g}) for g in gates) + '\n',
        encoding='utf-8')
    (tw / 'telemetria.jsonl').write_text('{}\n', encoding='utf-8')
    for nome in ('cycle-log.jsonl', 'telemetria.jsonl'):
        os.utime(tw / nome, (sinal_epoch, sinal_epoch))
    return tw


def test_painel_migracao_etapa_bordas_e_sinal(tmp_path):
    work = _work(tmp_path, {'status': 'rodando', 'rc': None,
                            'ts': 900})
    _trial(tmp_path,
           ['collect_window', 'resumo_ciclo', 'e8_sem_sinal'],
           sinal_epoch=1010.0)
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=1020.0)
    mig = out['migracao_evidencia']
    assert mig['etapa'] == 'aguardando_proxima_borda'
    assert mig['bordas_tentadas'] == 1
    assert mig['ultimo_sinal_idade_s'] == 10.0
    assert mig['parada_maior_5min'] is False
    assert out['estado_robo'] == 'migrando_evidencia'


def test_painel_migracao_parada_maior_5min(tmp_path):
    work = _work(tmp_path, {'status': 'rodando', 'rc': None,
                            'ts': 100})
    _trial(tmp_path, ['collect_window'], sinal_epoch=600.0)
    out = read_continuo_status(work, symbol='frxEURUSD',
                               now_epoch=1020.0)
    mig = out['migracao_evidencia']
    assert mig['etapa'] == 'coletando_borda'
    assert mig['ultimo_sinal_idade_s'] == 420.0
    assert mig['parada_maior_5min'] is True
    assert out['estado_robo'] == 'migracao_parada'
