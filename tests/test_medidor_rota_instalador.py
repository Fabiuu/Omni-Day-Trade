"""Cobertura de apoio da issue 347 (NAO e o aceite do launcher): GET
/continuo/medidor-acerto responde HTTP 200 com a API subida pelo mesmo
entrypoint/argv e envs que o launcher do painel prepara
(engine.api.painel_readonly_main --host 127.0.0.1 --port <ApiPorta>,
OMNIDAYT_DB + OMNIDAYT_FOREX_ROOT de trial).

O aceite oficial da issue e a sonda do Windows dry
(installer/sonda_medidor_aceite.ps1), que sobe a API pelo LAUNCHER real
(ops/painel/iniciar-painel.ps1) no pacote instalado. Este pytest e a
regressao rapida multi-plataforma do mesmo contrato: processo real (nao
TestClient), a rota existe, responde 200 e devolve JSON (nunca o 404
HTML do painel visto na coleta da issue). Roda na CI, nunca no PC de
operacao.
"""
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCHEMA_VIVO = Path(__file__).parent / 'fixtures' / 'omni_live_schema.sql'


def _db_trial(tmp_path):
    """DB de trial a partir do DDL VIVO do omni.db, no padrao dos testes
    do medidor: schema real + tabela propria do medidor + poucos casos
    settled (drift de schema quebra o teste na hora)."""
    from datetime import datetime, timezone
    from engine.storage.medidor_acerto import MEDIDOR_ACERTOS_DDL
    db = tmp_path / 'omni.db'
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA_VIVO.read_text(encoding='utf-8'))
    conn.execute(MEDIDOR_ACERTOS_DDL)

    def _epoch(hora):
        return int(datetime(2023, 11, 14, hora, 0,
                            tzinfo=timezone.utc).timestamp())

    dados = [('win1', 'frxEURUSD', 'CALL', '1.50', _epoch(9)),
             ('loss1', 'frxEURUSD', 'PUT', '1.48', _epoch(10))]
    for intent_id, par, direcao, preco, epoch in dados:
        cur = conn.execute(
            'INSERT INTO signals (symbol, epoch, regime, indicators, conta)'
            ' VALUES (?, ?, ?, ?, ?)',
            (par, epoch, 'teste', '{}', 'DEMO'))
        signal_id = cur.lastrowid
        cur = conn.execute(
            'INSERT INTO decisions (signal_id, direction, payout, duration_s,'
            ' approved, stake, reasons, conta) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (signal_id, direcao, 0.95, 300, 1, 1.0, '[]', 'DEMO'))
        decision_id = cur.lastrowid
        conn.execute(
            'INSERT INTO order_intents (idempotency_key, scope, decision_id,'
            ' proposal_id, ask_price, created_ms, state, settle_profit,'
            ' settle_epoch) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (intent_id, 'demo', decision_id, 'test', float(preco),
             int(epoch * 1000), 'settled',
             '1.0' if 'win' in intent_id else '-1.0', int(epoch)))
    conn.commit()
    conn.close()
    return db


def _porta_livre():
    import socket
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def _get(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.status, resp.headers.get('Content-Type', ''), resp.read()


def test_rota_medidor_200_com_lancador_do_instalador(tmp_path):
    db = _db_trial(tmp_path)
    work = tmp_path / 'work'
    work.mkdir()
    porta = _porta_livre()
    env = dict(os.environ)
    # Exatamente as envs que o iniciar-painel.ps1 prepara para a API:
    # OMNIDAYT_DB (-ApiLeituraDb) e OMNIDAYT_FOREX_ROOT (-ApiLeituraRoot).
    env['OMNIDAYT_DB'] = str(db)
    env['OMNIDAYT_FOREX_ROOT'] = str(work)
    # Mesmo modulo/argv do launcher canonico do pacote instalado.
    cmd = [sys.executable, '-m', 'engine.api.painel_readonly_main',
           '--host', '127.0.0.1', '--port', str(porta)]
    proc = subprocess.Popen(cmd, cwd=str(REPO), env=env,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    base = 'http://127.0.0.1:%d' % porta
    try:
        vivo = False
        fim = time.monotonic() + 60
        while time.monotonic() < fim and not vivo:
            if proc.poll() is not None:
                raise AssertionError(
                    'painel_readonly_main morreu rc=%s (log em %s)' % (
                        proc.returncode, work / 'painel-api.log'))
            try:
                status, _, _ = _get(base + '/health', timeout=2)
                vivo = status == 200
            except OSError:
                time.sleep(0.5)
        assert vivo, 'API nao respondeu /health em 60 s'
        status, ctype, corpo = _get(base + '/continuo/medidor-acerto',
                                    timeout=10)
        assert status == 200, 'esperava 200, veio %s: %r' % (status, corpo[:200])
        assert 'text/html' not in ctype  # nunca o 404 HTML do painel
        saida = json.loads(corpo.decode('utf-8'))
        assert 'recortes' in saida
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
