import json
import sqlite3
from pathlib import Path

import pytest

from scripts import pin_dpapi as pd
from scripts.pin_dpapi import PinDpapiFalhou

PIN = 'VRTC1234567'


def _prot(b):
    return b'ENC' + b[::-1]


def _unprot(b):
    if not b.startswith(b'ENC'):
        raise PinDpapiFalhou('dpapi_unprotect_falhou')
    return b[3:][::-1]


def _ok(pin):
    if not pin.startswith('VRTC'):
        raise ValueError('x')


def test_migra_cria_blob_e_backup_cifrado_sem_tocar_texto(tmp_path):
    t = tmp_path / 'wrapper.txt'
    t.write_text('set X=1\nPIN=%s\n' % PIN, encoding='utf-8')
    antes = t.read_bytes()
    r = pd.migra(t, tmp_path / 'b.blob', tmp_path / 'b.bkp',
                 padrao=r'PIN=(\S+)', protect=_prot, unprotect=_unprot,
                 valida=_ok)
    assert r == 'migrado'
    assert t.read_bytes() == antes
    assert PIN.encode() not in (tmp_path / 'b.bkp').read_bytes()
    assert PIN.encode() not in (tmp_path / 'b.blob').read_bytes()
    assert pd.le_pin_dpapi(tmp_path / 'b.blob', unprotect=_unprot) == PIN


def test_migra_recusa_nao_demo_e_destino_existente(tmp_path):
    t = tmp_path / 'w.txt'
    t.write_text('REAL999', encoding='utf-8')
    with pytest.raises(PinDpapiFalhou) as e:
        pd.migra(t, tmp_path / 'a', tmp_path / 'b', protect=_prot,
                 unprotect=_unprot, valida=_ok)
    assert e.value.args[0] == 'pin_nao_demo'
    t.write_text(PIN, encoding='utf-8')
    (tmp_path / 'a').write_bytes(b'x')
    with pytest.raises(PinDpapiFalhou) as e:
        pd.migra(t, tmp_path / 'a', tmp_path / 'b', protect=_prot,
                 unprotect=_unprot, valida=_ok)
    assert e.value.args[0] == 'destino_ja_existe'


def test_remove_texto_exige_confirmacao_e_blob_igual(tmp_path):
    t = tmp_path / 'w.txt'
    t.write_text('PIN=%s\nresto' % PIN, encoding='utf-8')
    pd.migra(t, tmp_path / 'a', tmp_path / 'b', padrao=r'PIN=(\S+)',
             protect=_prot, unprotect=_unprot, valida=_ok)
    with pytest.raises(PinDpapiFalhou) as e:
        pd.remove_texto(t, tmp_path / 'a', padrao=r'PIN=(\S+)',
                        unprotect=_unprot)
    assert e.value.args[0] == 'sem_confirmacao'
    assert PIN in t.read_text(encoding='utf-8')
    r = pd.remove_texto(t, tmp_path / 'a', padrao=r'PIN=(\S+)',
                        confirmo=True, unprotect=_unprot)
    assert r == 'removido'
    txt = t.read_text(encoding='utf-8')
    assert PIN not in txt and pd.MARCADOR in txt and 'resto' in txt


def test_rollback_restaura_original_byte_a_byte(tmp_path):
    t = tmp_path / 'w.txt'
    t.write_text('PIN=%s\nresto' % PIN, encoding='utf-8')
    original = t.read_bytes()
    pd.migra(t, tmp_path / 'a', tmp_path / 'b', padrao=r'PIN=(\S+)',
             protect=_prot, unprotect=_unprot, valida=_ok)
    pd.remove_texto(t, tmp_path / 'a', padrao=r'PIN=(\S+)', confirmo=True,
                    unprotect=_unprot)
    assert t.read_bytes() != original
    assert pd.rollback(t, tmp_path / 'b', unprotect=_unprot) == 'restaurado'
    assert t.read_bytes() == original


def test_falha_de_leitura_nao_vaza_pin_nem_tenta_outro_caminho(tmp_path):
    with pytest.raises(PinDpapiFalhou) as e:
        pd.le_pin_dpapi(tmp_path / 'nao_existe', unprotect=_unprot)
    assert e.value.args[0] == 'blob_ilegivel'
    (tmp_path / 'ruim').write_bytes(b'lixo')
    with pytest.raises(PinDpapiFalhou):
        pd.le_pin_dpapi(tmp_path / 'ruim', unprotect=_unprot)
    (tmp_path / 'boom').write_bytes(b'ENCx')

    def boom(b):
        raise RuntimeError(PIN)
    with pytest.raises(PinDpapiFalhou) as e:
        pd.le_pin_dpapi(tmp_path / 'boom', unprotect=boom)
    assert PIN not in repr(e.value) and e.value.__cause__ is None


def test_launcher_pin_e_pin_dpapi_exclusivos(tmp_path):
    from scripts.launcher_demo_continuo import main
    base = ['--runner-root', 'r', '--runner-commit', 'a' * 40,
            '--work-root', str(tmp_path), '--db-path', str(tmp_path / 'd'),
            '--evidence', 'e']
    assert main(base) == 'config_invalid'
    assert main(base + ['--pin', 'VRTC1', '--pin-dpapi', 'x']) == 'config_invalid'
    assert main(base + ['--pin-dpapi', str(tmp_path / 'nada')]) == 'pin_dpapi_falhou'


def _db(tmp_path, linhas, orders=()):
    p = tmp_path / 't.db'
    c = sqlite3.connect(p)
    c.execute('CREATE TABLE order_intents(state TEXT, contract_id INTEGER)')
    c.execute('CREATE TABLE orders(status TEXT)')
    c.executemany('INSERT INTO order_intents VALUES(?,?)', linhas)
    c.executemany('INSERT INTO orders VALUES(?)', [(o,) for o in orders])
    c.commit()
    c.close()
    return str(p)


def test_classifica_pendencias(tmp_path):
    from scripts.launcher_demo_continuo import classifica_pendencias as k
    assert k(_db(tmp_path / '.', [('settled', 1)])) == 'limpo'


def test_classifica_matriz(tmp_path):
    from scripts.launcher_demo_continuo import classifica_pendencias as k
    d = tmp_path
    for i, (linhas, ords, esp) in enumerate([
            ([('bought_unrecorded', 9)], (), 'reconciliavel'),
            ([('bought_unrecorded', None)], (), 'bloqueado'),
            ([('unknown', 9)], (), 'bloqueado'),
            ([('uncertain', None)], (), 'bloqueado'),
            ([('reserved', 9)], (), 'bloqueado'),
            ([('bought_unrecorded', 9), ('unknown', 1)], (), 'bloqueado'),
            ([('bought_unrecorded', 9)], ('open',), 'bloqueado')]):
        sub = d / str(i)
        sub.mkdir()
        assert k(_db(sub, linhas, ords)) == esp
    assert k(str(d / 'nao_existe.db')) == 'bloqueado'


class _Cfg:
    db_path = 'x'
    work_root = '.'


def test_reconcilia_no_boot_opt_in_e_resultados(monkeypatch, tmp_path):
    import scripts.launcher_demo_continuo as L
    monkeypatch.setattr(L, '_registra', lambda cfg, rec: None)
    chamadas = []

    class R:
        returncode = 0
        odt_run_id = 'ep-1-a1-l1'

    def spawn(cfg, b, reconcile=False):
        chamadas.append(reconcile)
        return R()
    kw = dict(agora=lambda: 100, spawn=spawn,
              status_final=lambda cfg, run_id=None: 'reconcile_only',
              audit_limpo=lambda db: True,
              classifica=lambda db: 'reconciliavel')
    assert L.reconcilia_no_boot(_Cfg, environ={}, **kw) == (False, 'reconcilia_desligado')
    assert chamadas == []
    e = {'ODT_RECONCILIA_NO_BOOT': '1'}
    assert L.reconcilia_no_boot(_Cfg, environ=e, **kw) == (True, None)
    assert chamadas == [True]
    k2 = dict(kw, classifica=lambda db: 'bloqueado')
    assert L.reconcilia_no_boot(_Cfg, environ=e, **k2)[1] == 'pendencia_nao_reconciliavel'
    k3 = dict(kw, status_final=lambda cfg, run_id=None: 'error')
    assert L.reconcilia_no_boot(_Cfg, environ=e, **k3)[1] == 'reconcilia_falhou'
    k4 = dict(kw, audit_limpo=lambda db: False)
    assert L.reconcilia_no_boot(_Cfg, environ=e, **k4)[1] == 'reconcilia_audit_sujo'
    R.returncode = 3
    assert L.reconcilia_no_boot(_Cfg, environ=e, **kw)[1] == 'reconcilia_falhou'


def test_drain_handler_nunca_levanta_e_nao_vaza_mensagem(tmp_path):
    from scripts.aceite_1_live_demo import _drain_registra_excecao
    try:
        raise ValueError('segredo-VRTC999')
    except ValueError as exc:
        # work_root inexistente dentro de um ARQUIVO (mkdir falha)
        arq = tmp_path / 'arquivo'
        arq.write_text('x')
        out = _drain_registra_excecao(arq / 'sub', exc)
        assert out['drain_exc_class'] == 'ValueError'
        assert 'test_v22x37zz28s_boot_dpapi.py:' in out['drain_exc_site']
        assert 'segredo' not in json.dumps(out)
        out2 = _drain_registra_excecao(tmp_path / 'ok', exc)
        assert (tmp_path / 'ok' / 'diag' / 'drain_tb.txt').exists()
        assert out2['drain_exc_class'] == 'ValueError'
