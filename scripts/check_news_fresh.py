"""Check de frescor do pacote de noticias para o DRY (v22q, dono
21:30:49). Falha CLARO, sem travar os outros agentes: imprime JSON com
reason='news_stale' e sai 1 quando o pacote esta velho; sai 0 quando
fresco (mesma janela do LocalSourceContext: fetched_at <= 1h E pelo
menos um item com published <= 6h). --refresh-if-stale dispara UMA
rodada de coleta sincrona antes de re-avaliar (refresh sob demanda).
"""
import argparse
import asyncio
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


FUMI_SOURCES = ('federal_reserve', 'ecb')


def _fresh(db, now, fetched_window_s=3600, published_window_s=6 * 3600,
           sources=FUMI_SOURCES, status_path=None):
    """True so quando uma fonte do FUMI (frxEURUSD: federal_reserve/ecb)
    tem item vivo nas DUAS janelas. Fonte irrelevante (ex.: gdelt) NAO
    abre o check enquanto o Fumi estiver vazio, e timestamps no FUTURO
    (relogio adulterado) nao contam (BETWEEN passado..agora).
    v22w2 (Driver 00:07 item 2): o veto HTTP da ultima coleta vale
    TAMBEM no caminho fresco - publicacao fresca com status 500 da
    fonte que a forneceu NAO abre o check (falha real de coleta e
    indisponivel mesmo com cache fresco).
    """
    uri = 'file:%s?mode=ro' % Path(db)
    conn = sqlite3.connect(uri, uri=True)
    try:
        marks = ','.join('?' for _ in sources)
        rows = conn.execute(
            'SELECT source, COUNT(*) FROM source_items WHERE source IN ('
            + marks + ') AND fetched_at BETWEEN ? AND ? '
            'AND published_epoch BETWEEN ? AND ? GROUP BY source',
            tuple(sources) + (int(now) - fetched_window_s, int(now),
                              int(now) - published_window_s,
                              int(now))).fetchall()
    finally:
        conn.close()
    if not rows:
        return False
    st_sources = {}
    if status_path and Path(status_path).exists():
        try:
            from engine.ops.durable_json import read_text_com_retry
            st_sources = (json.loads(
                read_text_com_retry(status_path, encoding='utf-8')
            ) or {}).get('sources') or {}
        except Exception:
            st_sources = {}
    for src, n in rows:
        if not n:
            continue
        st = st_sources.get(src)
        if type(st) is dict:
            http = st.get('http_status')
            if http is not None and http not in (200, 304):
                continue
        return True
    return False


def _coleta_viva(db, now, status_path=None, fetched_window_s=3600,
                 sources=FUMI_SOURCES):
    """v22w (Driver 23:42, repro 3a04d5df caso 2): True quando AO MENOS
    uma fonte exigida tem coleta VIVA (fetched_at <= 1h, nunca futuro,
    ultima coleta HTTP 200/304 quando o status JSON do NewsRuntime
    existe). Distingue abstencao aprovada (coleta viva sem materia
    fresca) de falha real de coleta. Status ausente/ilegivel = sem veto.
    """
    uri = 'file:%s?mode=ro' % Path(db)
    conn = sqlite3.connect(uri, uri=True)
    try:
        marks = ','.join('?' for _ in sources)
        rows = conn.execute(
            'SELECT source, max(fetched_at) FROM source_items WHERE source IN ('
            + marks + ') GROUP BY source', tuple(sources)).fetchall()
    finally:
        conn.close()
    if not rows:
        return False
    st_sources = {}
    if status_path and Path(status_path).exists():
        try:
            from engine.ops.durable_json import read_text_com_retry
            st_sources = (json.loads(
                read_text_com_retry(status_path, encoding='utf-8')
            ) or {}).get('sources') or {}
        except Exception:
            st_sources = {}
    for src, fetched in rows:
        if fetched is None or fetched > int(now) + 60:
            continue
        st = st_sources.get(src)
        if type(st) is dict:
            http = st.get('http_status')
            if http is not None and http not in (200, 304):
                continue
        if int(now) - fetched <= fetched_window_s:
            return True
    return False


async def _refresh(args):
    from engine.jobs.news_runtime import NewsRuntime
    import httpx
    runtime = NewsRuntime(args.db, args.status, exclusive=False)
    try:
        async with httpx.AsyncClient(
                timeout=httpx.Timeout(20), follow_redirects=False,
                trust_env=False) as client:
            await runtime.collect_round(client)
    finally:
        runtime.close()


def main(argv=None, *, now=time.time, refresh_fn=None):
    p = argparse.ArgumentParser()
    p.add_argument('--root')
    p.add_argument('--db')
    p.add_argument('--status')
    p.add_argument('--refresh-if-stale', action='store_true')
    p.add_argument('--sources', default=','.join(FUMI_SOURCES),
                   help='fontes exigidas, separadas por virgula (default: '
                        'federal_reserve,ecb = Fumi frxEURUSD)')
    args = p.parse_args(argv)
    sources = tuple(s.strip() for s in args.sources.split(',') if s.strip())
    if not sources:
        p.error('--sources vazio')
    root = Path(args.root) if args.root else None
    args.db = args.db or (str(root / 'news' / 'news.sqlite') if root
                          else None)
    args.status = args.status or (str(root / 'news' /
                                      'news_runtime_status.json') if root
                                  else None)
    if not args.db or not Path(args.db).exists():
        print(json.dumps({'status': 'unavailable', 'reason': 'news_stale',
                          'detail': 'db ausente'}, sort_keys=True))
        return 1
    current = now()
    if _fresh(args.db, current, sources=sources,
              status_path=args.status):
        print(json.dumps({'status': 'fresh'}, sort_keys=True))
        return 0
    if args.refresh_if_stale:
        (refresh_fn or (lambda: asyncio.run(_refresh(args))))()
        current = now()
        if _fresh(args.db, current, sources=sources,
                  status_path=args.status):
            print(json.dumps({'status': 'fresh', 'refreshed': True},
                             sort_keys=True))
            return 0
    # v22w (Driver 23:42, caso 2): coleta VIVA sem materia <=6h =
    # abstencao aprovada 'no_fresh_news' (RC0: o DRY segue com o Fumi
    # abstemdo e contando presenca no quorum); news_stale/RC1 fica so
    # para falha REAL de coleta - mesmo contrato do classificador do
    # runner (_classifica_ausencia_news).
    if _coleta_viva(args.db, current, status_path=args.status,
                    sources=sources):
        print(json.dumps({'status': 'no_fresh_news'}, sort_keys=True))
        return 0
    print(json.dumps({'status': 'unavailable', 'reason': 'news_stale'},
                     sort_keys=True))
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
