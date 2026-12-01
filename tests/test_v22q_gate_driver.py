# v22q2: bloqueios do gate do Driver (21:58/21:59) no commit 9e4a2180.
# Arquivo NOVO (testes antigos byte-identicos).
import asyncio
import json
import logging
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest

from engine.jobs import news_runtime as nr
from scripts import check_news_fresh, news_runtime_service
import scripts.aceite_1_live_demo as runner

NOW = 1_800_000_000


def _db(tmp_path, rows=()):
    path = tmp_path / 'news.db'
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE source_items(source TEXT,link TEXT,title TEXT,'
                 'published_epoch INTEGER,fetched_at INTEGER,attribution TEXT,'
                 'PRIMARY KEY(source,link))')
    conn.executemany('INSERT INTO source_items VALUES(?,?,?,?,?,?)', rows)
    conn.commit()
    conn.close()
    return path


# --- 1) checker exige fonte do Fumi, janelas, sem futuro (repro Driver) ---

def test_checker_fonte_irrelevante_nao_abre(tmp_path, capsys):
    # Repro do Driver: so gdelt fresco => checker DEVE falhar (Fumi vazio).
    path = _db(tmp_path, [('gdelt_geopolitics', 'https://example.test/',
                           'test', NOW, NOW, 'test')])
    assert check_news_fresh.main(['--db', str(path)], now=lambda: NOW) == 1
    out = json.loads(capsys.readouterr().out)
    assert out['reason'] == 'news_stale'


def test_checker_fonte_fumi_fresca_abre(tmp_path):
    path = _db(tmp_path, [('ecb', 'https://example.test/1', 't',
                           NOW - 60, NOW - 30, 'ECB')])
    assert check_news_fresh._fresh(path, NOW) is True


def test_checker_timestamp_futuro_nao_conta(tmp_path, capsys):
    path = _db(tmp_path, [('federal_reserve', 'https://example.test/2',
                           't', NOW + 9999, NOW + 9999, 'FRB')])
    assert check_news_fresh.main(['--db', str(path)], now=lambda: NOW) == 1
    out = json.loads(capsys.readouterr().out)
    assert out['reason'] == 'news_stale'


# --- 2) servico sobrevive >3h simuladas (loop real, instancia por rodada) ---

RSS = (b'<rss><channel><item><title>Official release</title>'
       b'<link>https://example.test/release</link>'
       b'<pubDate>@@PUB@@</pubDate></item></channel></rss>')


class _Resp:
    def __init__(self, code=200, body=b'', headers=None):
        self.status_code = code
        self.body = body
        self.headers = headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def aiter_bytes(self):
        yield self.body


class _Client:
    """200 com ETag na 1a por fonte; 304 quando o request ja traz validador."""

    def __init__(self, body):
        self.body = body

    def stream(self, *a, **kw):
        headers = kw.get('headers') or {}
        if headers.get('If-None-Match'):
            return _Resp(304)
        return _Resp(200, self.body, {'ETag': '"v1"'})

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass


@pytest.mark.asyncio
async def test_servico_loop_real_mais_de_3h_fumi_available(tmp_path):
    from email.utils import formatdate
    from engine.data.local_source_context import LocalSourceContext
    body = RSS.replace(b'@@PUB@@', formatdate(NOW, usegmt=True).encode())
    mono = [1000.0]
    wall = [NOW]
    stop = tmp_path / 'STOP'

    async def sleep_fake(s):
        mono[0] += s
        wall[0] += s
        if wall[0] >= NOW + 3 * 3600 + 600:
            stop.touch()

    args = SimpleNamespace(
        db=str(tmp_path / 'news.sqlite'), status=str(tmp_path / 'status.json'),
        include_reviewed_batch_two=False, include_geopolitics=False,
        context_output=None, stop_file=str(stop), rss_kb=lambda: 100)
    log = logging.getLogger('t_v22q2')
    log.addHandler(logging.NullHandler())
    reason = await news_runtime_service._serve(
        args, log, now=lambda: wall[0], monotonic=lambda: mono[0],
        sleep=sleep_fake, client_factory=lambda: _Client(body))
    assert reason == 'stop_requested'
    # o loop passou de 3h simuladas (muito alem do guard de 2h por instancia)
    assert mono[0] - 1000.0 >= 3 * 3600
    items = LocalSourceContext(tmp_path / 'news.sqlite',
                               asset_class='forex').recent_items(int(wall[0]))
    assert items, 'Fumi ficaria unavailable no fim das 3h simuladas'


# --- 3) import sem 'resource' (Windows) + fallback do medidor RSS ---

def test_import_smoke_runner_e_launcher_sem_resource():
    # Simula Python Windows: modulos Unix bloqueados no sys.modules
    # (resource/fcntl/termios). O runner (via local_source_context ->
    # news_runtime), o launcher e o checker TEM que importar mesmo assim.
    code = (
        "import sys;"
        "[sys.modules.__setitem__(m, None) for m in "
        " ('resource', 'fcntl', 'termios')];"
        "import scripts.aceite_1_live_demo,"
        "scripts.news_runtime_service,scripts.check_news_fresh,"
        "engine.jobs.news_runtime,engine.data.local_source_context;"
        "print('ok')")
    root = str(Path(runner.__file__).resolve().parents[1])
    out = subprocess.run([sys.executable, '-B', '-c', code],
                         capture_output=True, text=True, timeout=120,
                         cwd=root)
    assert out.returncode == 0 and out.stdout.strip() == 'ok', out.stderr


def test_rss_default_cai_para_windows_sem_resource(monkeypatch):
    monkeypatch.setattr(nr, 'resource', None)
    monkeypatch.setattr(nr, '_rss_kb_windows', lambda: 12345)
    assert nr._rss_kb_default() == 12345


# --- 4) Fumi vota unavailable com motivo exato news_stale ---

def test_fumi_news_stale_motivo_exato(monkeypatch):
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', '/qualquer/db.sqlite')
    collected = {'records': {'analyst_news': {
        'status': 'unavailable',
        'diag': {'reason_detail': 'missing_source'}}}}
    runner._marca_news_stale(collected, 'frxEURUSD')
    assert collected['records']['analyst_news']['reason_code'] == 'news_stale'


def test_fumi_available_nao_e_marcado(monkeypatch):
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', '/qualquer/db.sqlite')
    collected = {'records': {'analyst_news': {'status': 'available'}}}
    runner._marca_news_stale(collected, 'frxEURUSD')
    assert 'reason_code' not in collected['records']['analyst_news']


def test_sintetico_nunca_news_stale(monkeypatch):
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', '/qualquer/db.sqlite')
    collected = {'records': {'analyst_news': {'status': 'unavailable'}}}
    runner._marca_news_stale(collected, sorted(runner.SYNTHETIC_SYMBOLS)[0])
    assert 'reason_code' not in collected['records']['analyst_news']


def test_sem_env_legado_intacto(monkeypatch):
    monkeypatch.delenv('ODT_FOREX_NEWS_DB', raising=False)
    collected = {'records': {'analyst_news': {'status': 'unavailable'}}}
    runner._marca_news_stale(collected, 'frxEURUSD')
    assert 'reason_code' not in collected['records']['analyst_news']


# --- Driver gate f140fbf: medidor RSS Windows com assinaturas ctypes ---
def _windll_fake(fail=False):
    import ctypes
    calls = {}

    class _Func:
        def __init__(self, name):
            self.name = name
            self.restype = None
            self.argtypes = None

        def __call__(self, *a):
            calls[self.name] = dict(restyp=self.restype, argtypes=self.argtypes,
                                    args=a)
            if self.name == 'GetCurrentProcess':
                # pseudo-handle 64 bits: truncaria para -1 como int 32
                return 0xFFFFFFFFFFFFFFFF
            if fail:
                return 0
            # GetProcessMemoryInfo: preenche a struct como o Windows faz
            pmc = a[1]._obj
            pmc.PeakWorkingSetSize = 8 * 1024 * 1024
            return 1

    k32 = type('K', (), {'GetCurrentProcess': _Func('GetCurrentProcess')})()
    psapi = type('P', (), {'GetProcessMemoryInfo': _Func('GetProcessMemoryInfo')})()
    return type('W', (), {'kernel32': k32, 'psapi': psapi})(), calls


def test_rss_windows_assinaturas_e_fluxo_real(monkeypatch):
    import ctypes
    from ctypes import wintypes
    from engine.jobs import news_runtime as nr
    fake, calls = _windll_fake()
    monkeypatch.setattr(ctypes, 'windll', fake, raising=False)
    got = nr._rss_kb_windows()
    assert got == 8 * 1024  # 8 MiB em KiB
    # o ponto do bug: HANDLE 64 bits preservado nas assinaturas
    assert calls['GetCurrentProcess']['restyp'] is wintypes.HANDLE
    assert calls['GetCurrentProcess']['argtypes'] == []
    assert calls['GetProcessMemoryInfo']['restyp'] is wintypes.BOOL
    at = calls['GetProcessMemoryInfo']['argtypes']
    assert at[0] is wintypes.HANDLE and at[2] is wintypes.DWORD
    # o handle devolvido entra inteiro na segunda chamada (sem truncagem)
    assert calls['GetProcessMemoryInfo']['args'][0] == 0xFFFFFFFFFFFFFFFF


def test_rss_windows_falha_levanta_oserror(monkeypatch):
    import ctypes
    from engine.jobs import news_runtime as nr
    fake, calls = _windll_fake(fail=True)
    monkeypatch.setattr(ctypes, 'windll', fake, raising=False)
    import pytest
    with pytest.raises(OSError):
        nr._rss_kb_windows()
    # mesmo na falha as assinaturas foram configuradas antes da chamada
    assert calls['GetProcessMemoryInfo']['restyp'] is not None


def test_rss_default_medidor_falha_segue_sem_derrubar(monkeypatch):
    # decisão registrada: medidor quebrado loga e segue (0), nunca derruba.
    from engine.jobs import news_runtime as nr
    monkeypatch.setattr(nr, 'resource', None)
    monkeypatch.setattr(nr, '_rss_kb_windows',
                        lambda: (_ for _ in ()).throw(OSError('x')))
    seen = []
    assert nr._rss_kb_default(log=seen.append) == 0
    assert seen == ['rss_meter_unavailable']
    # sem log tambem nao levanta
    assert nr._rss_kb_default() == 0
