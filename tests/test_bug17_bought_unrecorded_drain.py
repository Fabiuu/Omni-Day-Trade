"""Bug 17: bought_unrecorded conhecido no fim do episodio reconcilia
em runtime (somente leitura, sem ordem nova) em vez de HALT imediato;
persistindo apos a reconciliacao, o HALT fail-closed segue."""
import json
import sqlite3

from scripts.launcher_demo_continuo import _pendentes_bought_conhecidos
from tests.test_launcher_demo_continuo import Relogio, _cfg, _loop


def _db(tmp_path, linhas):
    db = tmp_path / 'db.sqlite'
    c = sqlite3.connect(str(db))
    c.execute(
        "CREATE TABLE order_intents (idempotency_key TEXT PRIMARY KEY, "
        "scope TEXT, decision_id INTEGER, proposal_id TEXT, "
        "ask_price REAL, created_ms INTEGER, state TEXT, "
        "contract_id INTEGER, order_id INTEGER, settle_profit TEXT, "
        "settle_status TEXT, settle_epoch INTEGER, settle_digest TEXT)")
    c.execute(
        "CREATE TABLE orders (id INTEGER PRIMARY KEY, decision_id INTEGER, "
        "contract_id INTEGER, buy_price REAL, epoch_open INTEGER, "
        "duration_s INTEGER, status TEXT)")
    for i, (estado, cid, criado) in enumerate(linhas):
        c.execute(
            "INSERT INTO order_intents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ('k%d' % i, 's', 1, 'p', 1.0, criado, estado, cid, None,
             None, None, None, None))
    c.commit()
    c.close()
    return db


def test_pendentes_so_bought_conhecido(tmp_path):
    db = _db(tmp_path, [('settled', 7, 10),
                        ('bought_unrecorded', 9, 20)])
    assert _pendentes_bought_conhecidos(str(db)) == [20]
    db.unlink()
    # sem contrato, outro estado ou limpo: None (HALT de hoje segue)
    for linhas in ([('bought_unrecorded', None, 20)],
                   [('bought_unrecorded', 9, 20), ('intent', None, 30)],
                   [('settled', 7, 10)]):
        db = _db(tmp_path, linhas)
        assert _pendentes_bought_conhecidos(str(db)) is None, linhas
        db.unlink()


def _spawn_com_bought(db, reconcilia):
    chamadas = []

    def spawn(cfg_, borda, reconcile=False):
        chamadas.append((borda, reconcile))
        if not reconcile and len(
                [c for c in chamadas if not c[1]]) == 1:
            # episodio cria o bought_unrecorded conhecido (settle em
            # task paralela nao aplicado no fim do episodio)
            c = sqlite3.connect(str(db))
            c.execute(
                "INSERT INTO order_intents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ('k9', 's', 1, 'p', 1.0, 20, 'bought_unrecorded', 9,
                 None, None, None, None, None))
            c.commit()
            c.close()
        if reconcile:
            if reconcilia:
                c = sqlite3.connect(str(db))
                c.execute("UPDATE order_intents SET state='settled' "
                          "WHERE state='bought_unrecorded'")
                c.commit()
                c.close()
            return type('RC', (), {'returncode': 0})()
        return type('RC', (), {'returncode': 0})()

    return spawn, chamadas


def test_audit_bought_conhecido_reconcilia_sem_halt(tmp_path, monkeypatch):
    from scripts.launcher_demo_continuo import _audit_episodio_limpo
    monkeypatch.setenv('ODT_RECONCILIA_NO_BOOT', '1')
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    db = _db(tmp_path, [('settled', 7, 10)])
    cfg = _cfg(tmp_path, db_path=str(db))
    rel = Relogio(1_000_000.0)
    spawn, chamadas = _spawn_com_bought(db, reconcilia=True)
    estado_spawn = {'n': 0}

    def sentinela(_w):
        # para depois do episodio + reconciliacao
        if len([c for c in chamadas if not c[1]]) >= 1 and \
                any(c[1] for c in chamadas):
            (work / 'STOP_DONO').touch()
        from scripts.launcher_demo_continuo import sentinela_presente
        return sentinela_presente(str(work))

    d, motivo = _loop(
        cfg, rel, spawn, audit_limpo=_audit_episodio_limpo,
        status_final=lambda _c, run_id=None: 'reconcile_only'
        if any(c[1] for c in chamadas) else 'settled',
        sentinela=sentinela)
    assert d == 'stop', (d, motivo)
    assert not (work / 'HALT_SISTEMA').exists()
    eventos = [json.loads(ln) for ln in
               (work / 'launcher-continuo.jsonl').read_text().splitlines()
               if ln.strip()]
    drain = [e for e in eventos
             if e.get('evento') == 'bought_unrecorded_drain_fim']
    assert drain and drain[-1]['ok'] is True
    # motivo registrado sem contract_id
    inicio = [e for e in eventos
              if e.get('evento') == 'bought_unrecorded_drain_inicio']
    assert inicio and inicio[-1]['pendentes'] == 1
    assert 'contract_id' not in json.dumps(inicio)


def test_bought_persistente_apos_drain_gera_halt(tmp_path, monkeypatch):
    from scripts.launcher_demo_continuo import _audit_episodio_limpo
    monkeypatch.setenv('ODT_RECONCILIA_NO_BOOT', '1')
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    db = _db(tmp_path, [('settled', 7, 10)])
    cfg = _cfg(tmp_path, db_path=str(db))
    rel = Relogio(1_000_000.0)
    spawn, chamadas = _spawn_com_bought(db, reconcilia=False)
    d, motivo = _loop(
        cfg, rel, spawn, audit_limpo=_audit_episodio_limpo,
        status_final=lambda _c, run_id=None: 'reconcile_only'
        if any(c[1] for c in chamadas) else 'settled')
    assert (d, motivo) == ('halt', 'terminal_sem_prova')
    assert (work / 'HALT_SISTEMA').exists()
    # uma unica tentativa de reconciliacao, sem loop
    assert len([c for c in chamadas if c[1]]) == 1
