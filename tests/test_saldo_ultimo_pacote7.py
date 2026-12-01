import json
import pathlib
import time

from engine.application import forex_demo_relay as r
from engine.ops import saldo_json as sj

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _grava(raiz, saldo, ts):
    (raiz / 'saldo.json').write_text(json.dumps({
        'saldo_demo': saldo, 'ts_epoch': ts, 'fonte': 'settle',
        'environment': 'demo', 'currency': 'USD'}), encoding='utf-8')


def test_ultimo_saldo_ignora_idade_mas_le_saldo_nao(tmp_path):
    ts = int(time.time()) - 5000
    _grava(tmp_path, 9978.02, ts)
    assert sj.le_saldo(tmp_path) is None
    assert sj.ultimo_saldo(tmp_path) == (9978.02, ts)


def test_ultimo_saldo_nunca_inventa(tmp_path):
    assert sj.ultimo_saldo(tmp_path) is None
    _grava(tmp_path, 10.0, int(time.time()) + 99999)
    assert sj.ultimo_saldo(tmp_path) is None


def test_relay_flag_off_saldo_velho_e_sem_dado(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_SALDO_JSON', '1')
    monkeypatch.delenv('ODT_SALDO_ULTIMO', raising=False)
    _grava(tmp_path, 9978.02, int(time.time()) - 5000)
    st = r.montar_status(tmp_path)
    assert st['saldo_demo'] is None and 'saldo_demo_ts' not in st


def test_relay_flag_on_mostra_ultimo_com_horario(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_SALDO_JSON', '1')
    monkeypatch.setenv('ODT_SALDO_ULTIMO', '1')
    ts = int(time.time()) - 5000
    _grava(tmp_path, 9978.02, ts)
    st = r.montar_status(tmp_path)
    assert st['saldo_demo'] == 9978.02 and st['saldo_demo_ts'] == ts


def test_relay_flag_on_sem_saldo_anterior_continua_sem_dado(tmp_path,
                                                            monkeypatch):
    monkeypatch.setenv('ODT_SALDO_JSON', '1')
    monkeypatch.setenv('ODT_SALDO_ULTIMO', '1')
    st = r.montar_status(tmp_path)
    assert st['saldo_demo'] is None and 'saldo_demo_ts' not in st


def test_painel_mostra_horario_e_cor_de_antigo_sem_mexer_no_resto():
    src = (RAIZ / 'web' / 'app' / 'ForexStatusPanel.tsx').read_text(
        encoding='utf-8')
    assert "(Date.now()/1000-saldoTs)>600" in src
    assert 'atualizado \u00e0s {saldoHora}' in src
    assert "'sem dado'}</b>{saldo!==null&&saldoHora" in src


def test_migration_do_saldo_ts_e_so_add_column():
    sql = (RAIZ / 'supabase' / 'migrations' /
           '20261130050000_odt_status_saldo_ts.sql').read_text(encoding='utf-8')
    assert 'add column if not exists saldo_demo_ts bigint' in sql
    assert 'drop' not in sql.lower() and 'policy' not in sql.lower()
