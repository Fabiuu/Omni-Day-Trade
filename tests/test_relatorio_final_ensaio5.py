"""Relatorio final do ensaio 5 (13:32:48): p50, janelas 0-15/15+ e
reconexoes pelos FEED_RESUBSCRIBE no checker; script de analise das
reconexoes com a trilha/close_code do diag."""
import csv
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import check_recursos_ensaio5 as chk  # noqa: E402
import analisa_reconexoes_feed as arf  # noqa: E402


def test_p50_entra_no_agregado():
    agg = chk._agrega([1.0, 2.0, 3.0, 4.0], [1.0] * 4, 100.0)
    assert agg['p50'] == 2.5
    assert agg['p95'] is not None and agg['pico'] == 4.0


def test_p50_mib_no_com_mib():
    agg = chk._com_mib(chk._agrega([chk.MIB, 2 * chk.MIB], [1.0, 1.0],
                                   100 * chk.MIB))
    assert agg['p50_mib'] == 1.5


def _csv_amostras(path, *, fim_s=1800, passo_s=5, rss=100 * 1024 * 1024):
    header = ('ts_epoch', 'pid', 'cpu_total_s', 'rss_bytes', 'cpu_pct',
              'monotonic_s')
    with open(path, 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh)
        w.writerow(header)
        t0 = 1_800_000
        for i, d in enumerate(range(0, fim_s, passo_s)):
            w.writerow((t0 + d, 4321, 1.0 + d, rss, '', float(d)))


def _diag(path):
    path.write_text(json.dumps(dict(cpus_logicas=8)), encoding='utf-8')


def _processos(path):
    path.write_text('pid,creation_date,path,papel\n'
                    '4321,"2026-11-22T00:00:00",C:/venv/pythonw.exe,engine\n',
                    encoding='utf-8')


def _work_root(tmp_path):
    wr = tmp_path / 'wr'
    wr.mkdir()
    sondas = [dict(type='TOKEN_PROBE', probe_epoch=1_800_000 + d,
                   result='ok', run_id='r1')
              for d in (0, 600, 1200, 1790)]
    with open(wr / 'token-probe.jsonl', 'w', encoding='utf-8') as fh:
        for s in sondas:
            fh.write(json.dumps(s) + '\n')
    return wr


def _db(tmp_path):
    from engine.storage.db import connect
    db = tmp_path / 'b.db'
    conn = connect(str(db))
    conn.execute('CREATE TABLE IF NOT EXISTS order_intents'
                 ' (id INTEGER PRIMARY KEY)')
    conn.execute('CREATE TABLE IF NOT EXISTS forex_demo_terminal_outbox'
                 ' (intent_key TEXT PRIMARY KEY)')
    conn.commit()
    conn.close()
    return db


def _roda_checker(tmp_path, feed_log=None):
    csvp = tmp_path / 'amostras.csv'
    _csv_amostras(csvp)
    diag = tmp_path / 'diag.json'
    _diag(diag)
    proc = tmp_path / 'processos.csv'
    _processos(proc)
    wr = _work_root(tmp_path)
    db = _db(tmp_path)
    argv = ['--csv', str(csvp), '--db-path', str(db), '--work-root',
            str(wr), '--diag', str(diag), '--processos-csv', str(proc),
            '--painel', 'ausente', '--min-cobertura-s', '60.0']
    if feed_log is not None:
        argv += ['--feed-log', str(feed_log)]
    return argv


def test_janelas_0_15_e_15_mais(tmp_path, capsys):
    rc = chk.main(_roda_checker(tmp_path))
    out = json.loads(capsys.readouterr().out)
    j = out['desempenho']['janelas']
    assert j['aquecimento_0_15']['amostras'] == 180  # 0..895 de 5 em 5s
    assert j['estavel_15_mais']['amostras'] == 180
    assert j['aquecimento_0_15']['ram']['p50_mib'] == 100.0
    assert out['desempenho']['ram_total']['p50'] is not None


def test_reconexoes_feed_pelo_resubscribe(tmp_path, capsys):
    fl = tmp_path / 'feed.jsonl'
    with open(fl, 'w', encoding='utf-8') as fh:
        for i, m in enumerate((100.0, 400.0, 700.0)):
            fh.write(json.dumps(dict(type='FEED_RESUBSCRIBE',
                                     symbol='frxEURUSD', conn_seq=i + 2,
                                     monotonic_s=m)) + '\n')
        fh.write(json.dumps(dict(type='FEED_RECONNECT', attempt=2,
                                 episodio=1, monotonic_s=100.0)) + '\n')
        fh.write('lixo nao json\n')
    rc = chk.main(_roda_checker(tmp_path, feed_log=fl))
    out = json.loads(capsys.readouterr().out)
    rf = out['reconexoes_feed']
    assert rf['total'] == 3
    assert rf['por_symbol'] == {'frxEURUSD': 3}
    assert rf['intervalo_p50_s'] == 300.0
    assert rf['intervalo_min_s'] == 300.0
    assert rf['intervalo_max_s'] == 300.0


def test_sem_feed_log_campo_none(tmp_path, capsys):
    rc = chk.main(_roda_checker(tmp_path))
    out = json.loads(capsys.readouterr().out)
    assert out['reconexoes_feed'] is None


def test_feed_log_ausente_e_dados_invalidos(tmp_path, capsys):
    rc = chk.main(_roda_checker(tmp_path,
                                feed_log=tmp_path / 'nao-existe.jsonl'))
    out = json.loads(capsys.readouterr().out)
    assert rc == 4 and out['motivo'] == 'feed_log_ausente'


def _escreve_feed_log(path):
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(json.dumps(dict(type='FEED_TICK', symbol='frxEURUSD',
                                 tick_epoch=1)) + '\n')
        for i, m in enumerate((120.0, 480.0, 840.0)):
            fh.write(json.dumps(dict(type='FEED_RESUBSCRIBE',
                                     symbol='frxEURUSD', conn_seq=i + 2,
                                     monotonic_s=m)) + '\n')
        fh.write(json.dumps(dict(type='FEED_RECONNECT', attempt=2,
                                 episodio=0, monotonic_s=120.0)) + '\n')


def test_analise_resumem_resubscribes_e_subcontagem(tmp_path, capsys):
    fl = tmp_path / 'feed.jsonl'
    _escreve_feed_log(fl)
    rc = arf.main(['--feed-log', str(fl)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out['resubscribes']['total'] == 3
    assert out['resubscribes']['intervalo_p50_s'] == 360.0
    assert out['subcontagem_do_contador'] == 2  # 3 resubs - 1 reconnect


def test_analise_com_diag_traz_trilha_e_close_code(tmp_path, capsys):
    fl = tmp_path / 'feed.jsonl'
    _escreve_feed_log(fl)
    dg = tmp_path / 'diag.json'
    dg.write_text(json.dumps(dict(
        reconnect_attempts=[
            dict(attempt=1, error_class='_FeedTickSilence',
                 phase='feed_pump', wait_s=5.0),
            dict(attempt=2, error_class='ConnectionClosed',
                 phase='feed_pump', wait_s=10.0)],
        episode_resets=[dict(evento='episode_reset', episodio=0)],
        close_code=1006, ws_close_codigo=1006)), encoding='utf-8')
    rc = arf.main(['--feed-log', str(fl), '--feed-diag', str(dg)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out['diag']['tentativas'] == 2
    assert out['diag']['error_classes'] == {'_FeedTickSilence': 1,
                                            'ConnectionClosed': 1}
    assert out['diag']['close_code'] == 1006
    assert out['diag']['episode_resets'] == 1


def test_analise_feed_log_ausente(tmp_path, capsys):
    rc = arf.main(['--feed-log', str(tmp_path / 'nada.jsonl')])
    out = json.loads(capsys.readouterr().out)
    assert rc == 4 and out['motivo'] == 'feed_log_ausente'


# fix do validador (decisão registrada): a engine tem que estar viva em
# todas as amostras de 0 ate o fim planejado (min_cobertura_s), com
# gap maximo X; com o controlador em fim_normal, amostras DEPOIS do
# fim planejado podem estar sem engine. Sem a marca, a regra antiga
# (cobertura ate o fim do eixo) segue intacta.
T0_FIX = 1_900_000


def _csv_papeis(path, *, fim_engine, fim_painel, passo_s=5):
    rss = 100 * 1024 * 1024
    with open(path, 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh)
        w.writerow(('ts_epoch', 'pid', 'cpu_total_s', 'rss_bytes',
                    'cpu_pct', 'monotonic_s'))
        for d in range(0, fim_engine, passo_s):
            w.writerow((T0_FIX + d, 4321, 1.0 + d * 0.1, rss, '', float(d)))
        for d in range(0, fim_painel, passo_s):
            w.writerow((T0_FIX + d, 7777, 1.0 + d * 0.1, rss, '', float(d)))


def _proc_papeis(path):
    path.write_text(
        'pid,creation_date,path,papel\n'
        '4321,"2026-11-22T00:00:00",C:/venv/pythonw.exe,engine\n'
        '7777,"2026-11-22T00:00:01",C:/venv/pythonw.exe,painel\n',
        encoding='utf-8')


def _diag_fases(path, *, fim_normal):
    diag = dict(cpus_logicas=8)
    if fim_normal:
        diag['phases'] = [dict(action='start', at='2026-11-22T00:00:00'),
                          dict(action='fim_normal_ensaio',
                               at='2026-11-22T00:20:00')]
    path.write_text(json.dumps(diag), encoding='utf-8')


def _wr_fix(tmp_path):
    wr = tmp_path / 'wr'
    wr.mkdir()
    with open(wr / 'token-probe.jsonl', 'w', encoding='utf-8') as fh:
        for d in (0, 500, 1000, 1490):
            fh.write(json.dumps(dict(type='TOKEN_PROBE',
                                     probe_epoch=T0_FIX + d,
                                     result='ok', run_id='r1')) + '\n')
    return wr


def _roda_fix(tmp_path, *, fim_engine, fim_painel=1500, fim_normal=True,
              min_cobertura='1200.0'):
    csvp = tmp_path / 'amostras.csv'
    _csv_papeis(csvp, fim_engine=fim_engine, fim_painel=fim_painel)
    diag = tmp_path / 'diag.json'
    _diag_fases(diag, fim_normal=fim_normal)
    proc = tmp_path / 'processos.csv'
    _proc_papeis(proc)
    return ['--csv', str(csvp), '--db-path', str(_db(tmp_path)),
            '--work-root', str(_wr_fix(tmp_path)), '--diag', str(diag),
            '--processos-csv', str(proc), '--painel', 'presente',
            '--min-cobertura-s', min_cobertura]


def test_engine_morre_antes_do_fim_planejado_reprova(tmp_path, capsys):
    # fim planejado 1200; ultima amostra da engine em 1100 (morre ~100s
    # antes) -> reprova, MESMO com fim_normal.
    rc = chk.main(_roda_fix(tmp_path, fim_engine=1105))
    out = json.loads(capsys.readouterr().out)
    assert rc == 5 and out['motivo'] == 'engine_sumiu'


def test_engine_some_depois_do_fim_planejado_com_fim_normal_passa(
        tmp_path, capsys):
    # fim planejado 1200; engine amostrada ate exatamente 1200 e o eixo
    # segue ate 1495 pelo painel -> passa com fim_normal.
    rc = chk.main(_roda_fix(tmp_path, fim_engine=1205))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0, out


def test_engine_some_em_7190_reprova_mesmo_com_fim_normal(
        tmp_path, capsys):
    # aderencia literal (Driver 14:13): engine com ultima amostra 10s
    # ANTES do fim planejado (1190 de 1200; o 7190s de 7200s) reprova
    # mesmo com fim_normal - o gap de 15s vale so para gaps internos.
    rc = chk.main(_roda_fix(tmp_path, fim_engine=1195))
    out = json.loads(capsys.readouterr().out)
    assert rc == 5 and out['motivo'] == 'engine_sumiu'


def test_sem_fim_normal_regra_antiga_segue_reprovando(tmp_path, capsys):
    # engine viva ate o fim planejado (1200), mas o diag NAO tem a
    # marca: cobertura exigida ate o fim do eixo (1495) -> reprova.
    rc = chk.main(_roda_fix(tmp_path, fim_engine=1205, fim_normal=False))
    out = json.loads(capsys.readouterr().out)
    assert rc == 5 and out['motivo'] == 'engine_sumiu'
