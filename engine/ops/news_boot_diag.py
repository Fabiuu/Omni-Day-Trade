"""Diagnostico de boot das noticias (so leitura, atras de ODT_NEWS_BOOT_DIAG).

Devolve UMA linha de dict com os caminhos efetivos de ODT_FOREX_NEWS_DB,
ODT_FOREX_NEWS_STATUS e ODT_FXNEWSBIAS_JSON, se existem, tamanho, e por fonte
count e max(fetched_at) de source_items (sqlite aberto mode=ro). Nunca grava,
nunca cria pasta, nunca levanta: erro vira nome da classe e contador.
"""
import os
from pathlib import Path
import sqlite3

FLAG = 'ODT_NEWS_BOOT_DIAG'
CAMINHOS = ('ODT_FOREX_NEWS_DB', 'ODT_FOREX_NEWS_STATUS',
            'ODT_FXNEWSBIAS_JSON')
FALHAS = 0


def _arquivo(env, nome):
    bruto = (env.get(nome) or '').strip()
    out = dict(path=bruto or None, exists=False, size=None)
    if not bruto:
        return out
    try:
        p = Path(bruto)
        if p.is_file():
            out['exists'] = True
            out['size'] = p.stat().st_size
    except OSError as exc:
        global FALHAS
        FALHAS += 1
        out['error'] = type(exc).__name__
    return out


def _por_fonte(db_path):
    global FALHAS
    try:
        uri = 'file:%s?mode=ro' % Path(db_path).as_posix()
        conn = sqlite3.connect(uri, uri=True, timeout=2)
        try:
            rows = conn.execute(
                'SELECT source, count(*), max(fetched_at) FROM source_items '
                'GROUP BY source ORDER BY source').fetchall()
        finally:
            conn.close()
        return {str(s): dict(rows=int(n), max_fetched_at=m)
                for s, n, m in rows}
    except (sqlite3.Error, OSError, ValueError, TypeError) as exc:
        FALHAS += 1
        return dict(error=type(exc).__name__)


def _commit(raiz):
    """Commit do pacote: arquivo VERSION (gravado no build) ou .git (so leitura, sem subprocesso)."""
    global FALHAS
    try:
        ver = Path(raiz) / 'VERSION'
        if ver.is_file():
            v = ver.read_text(encoding='ascii').strip()[:40]
            if len(v) == 40 and all(c in '0123456789abcdef' for c in v):
                return v
        git = Path(raiz) / '.git'
        head = (git / 'HEAD').read_text(encoding='ascii').strip()
        if not head.startswith('ref: '):
            return head[:40]
        ref = head[5:]
        alvo = git / ref
        if alvo.is_file():
            return alvo.read_text(encoding='ascii').strip()[:40]
        for ln in (git / 'packed-refs').read_text(encoding='ascii').splitlines():
            if ln.endswith(' ' + ref):
                return ln.split(' ', 1)[0][:40]
        return None
    except (OSError, UnicodeDecodeError):
        FALHAS += 1
        return None


def diagnostico(env=None, raiz=None):
    env = os.environ if env is None else env
    raiz = raiz or Path(__file__).resolve().parents[2]
    out = {'news_boot_diag': 1, 'pid': os.getpid(), 'commit': _commit(raiz)}
    for nome in CAMINHOS:
        out[nome] = _arquivo(env, nome)
    db = out['ODT_FOREX_NEWS_DB']
    if db['exists']:
        out['sources'] = _por_fonte(db['path'])
    out['falhas'] = FALHAS
    return out
