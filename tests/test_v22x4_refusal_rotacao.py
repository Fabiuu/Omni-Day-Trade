"""v22x4 (decisão registrada): rotacao do refusal log — sem ValueError no
teto 4096, arquivos diarios com guarda de 30 dias, round-trip grande."""
import json
from pathlib import Path

import pytest

from engine.application.forex_demo_refusal_log import (
    _dia_menos, create_demo_refusal_log)


def test_fold_preserva_summary_e_total_sem_erro():
    log = create_demo_refusal_log(enabled=True)
    log.record_batch(reason='payout_below_min', times=4096)
    log.record_batch(reason='no_quorum', times=4096)
    log.record_batch(reason='no_quorum', times=904)  # cruza o teto
    assert log.summary() == {'no_quorum': 5000, 'payout_below_min': 4096}
    assert log.total() == 9096


def test_rotacao_diaria_grava_e_poda_30_dias(tmp_path):
    dias = {'hoje': '2026-11-23'}
    log = create_demo_refusal_log(enabled=True, persist_directory=tmp_path,
                                  dia_func=lambda: dias['hoje'])
    log.record(reason='feed_reconnect')
    d = tmp_path / 'DEMO' / 'dias'
    assert json.loads((d / '2026-11-23.json').read_text())['reasons'] == {
        'feed_reconnect': 1}
    # planta um arquivo velho e vira o dia: poda dispara na proxima persist
    velho = _dia_menos('2026-11-24', 31)
    (d / (velho + '.json')).write_text('{}')
    recente = _dia_menos('2026-11-24', 29)
    (d / (recente + '.json')).write_text('{}')
    dias['hoje'] = '2026-11-24'
    log.record(reason='feed_reconnect')
    nomes = sorted(p.name for p in d.glob('*.json'))
    assert (velho + '.json') not in nomes
    assert (recente + '.json') in nomes
    assert '2026-11-24.json' in nomes
    assert '2026-11-23.json' in nomes


def test_dia_func_exige_persist_e_callable(tmp_path):
    with pytest.raises(ValueError):
        create_demo_refusal_log(enabled=True, dia_func=lambda: '2026-11-23')
    with pytest.raises(ValueError):
        create_demo_refusal_log(enabled=True, persist_directory=tmp_path,
                                dia_func='2026-11-23')


def test_roundtrip_snapshot_com_totais_acima_do_teto(tmp_path):
    log = create_demo_refusal_log(enabled=True, persist_directory=tmp_path)
    log.record_batch(reason='no_quorum', times=4096)
    log.record_batch(reason='no_quorum', times=3000)
    assert log.total() == 7096
    relog = create_demo_refusal_log(enabled=True, persist_directory=tmp_path)
    assert relog.summary() == {'no_quorum': 7096}
    assert relog.total() == 7096
    # e segue registrando sem erro
    relog.record(reason='owner_stop')
    assert relog.summary()['owner_stop'] == 1


@pytest.mark.asyncio
async def test_runner_producao_liga_rotacao_diaria(tmp_path, monkeypatch,
                                                   capsys):
    """Caminho de producao (runner real no harness): o arquivo diario
    DEMO/dias/YYYY-MM-DD.json e gravado no work_root ao recusar."""
    import tests.test_aceite1_live_dry_run as f
    from tests.test_v22x3_piso_demo import _roda
    from datetime import datetime, timezone

    code, linhas, work, db = await _roda(tmp_path, monkeypatch, capsys,
                                         1.69, [], 1)
    assert code == 8  # no_signal_documented (rc 8, v22x3)
    assert any(l.get('gate_reason') == 'payout_below_min' for l in linhas)
    dia = datetime.fromtimestamp(1000770.0, timezone.utc).strftime('%Y-%m-%d')
    diario = (work / 'refusals' / 'DEMO' / 'dias'
              / (dia + '.json'))
    assert diario.exists(), 'rotacao diaria nao ligada no caminho do runner'
    dados = json.loads(diario.read_text())
    assert dados['dia'] == dia and sum(dados['reasons'].values()) >= 1
