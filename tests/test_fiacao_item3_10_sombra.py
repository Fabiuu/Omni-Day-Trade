import ast
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import scripts.aceite_1_live_demo as runner

AGORA = 1_764_600_000


def _candidatos(symbols, feeds, *, utc, monotonic):
    return [{'symbol': s, 'payout': Decimal('1.9'), 'feed_ok': True}
            for s in symbols]


def _ops(par, n_loss, n_win):
    base = {'decided_at': AGORA, 'symbol': par, 'direction': 'CALL',
            'confidence': 0.7, 'conta': 'demo', 'origem': 'normal'}
    return ([dict(base, result='loss', profit=-1.0)] * n_loss
            + [dict(base, result='win', profit=0.82)] * n_win)


def _chama(tmp_path, monkeypatch, flag):
    if flag:
        monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    else:
        monkeypatch.delenv('ODT_APRENDIZADO_LLM', raising=False)
    monkeypatch.setattr(runner, '_candidatos_universo', _candidatos)
    import engine.data.journal_ops as journal_ops
    chamadas = []

    def ops_falso(conn):
        chamadas.append(conn)
        return _ops('frxEURUSD', 25, 5)

    monkeypatch.setattr(journal_ops, 'ops_liquidadas', ops_falso)
    logs = []
    ordem = runner._ordem_pares_com_fallback(
        ['frxAUDJPY', 'frxEURUSD'], {}, utc=lambda: float(AGORA),
        monotonic=lambda: 0.0, work_root=str(tmp_path),
        log_cycle=lambda **kw: logs.append(kw), conn='CONN')
    return ordem, logs, chamadas


def test_sombra_ligada_marca_e_loga_sem_reordenar_nem_recusar(
        tmp_path, monkeypatch):
    ordem_off, _, _ = _chama(tmp_path / 'off', monkeypatch, False)
    ordem_on, logs, chamadas = _chama(tmp_path / 'on', monkeypatch, True)
    assert chamadas == ['CONN']
    marcados = [l['par_hora_sombra_marcados'] for l in logs
                if 'par_hora_sombra_marcados' in l]
    assert marcados == [1], logs
    estado = json.loads((tmp_path / 'on' / 'sombra' / 'estado.json')
                        .read_text(encoding='utf-8'))
    assert any('frxEURUSD' in chave for chave in json.dumps(estado).split('"'))
    assert ordem_on == ordem_off


def test_sombra_desligada_nao_chama_journal_nem_grava_estado(
        tmp_path, monkeypatch):
    ordem, logs, chamadas = _chama(tmp_path, monkeypatch, False)
    assert chamadas == []
    assert not (tmp_path / 'sombra').exists()
    assert all('par_hora_sombra_marcados' not in l for l in logs), logs


def test_ranking_ligado_passa_pair_stats_pelo_historico_com_amostra_minima(
        tmp_path, monkeypatch):
    import engine.data.forex_pair_ranking as ranking
    import engine.data.pair_memory as pair_memory
    stats = {'trades': 1, 'wins': 0, 'losses': 1, 'hit_rate': 0.0}
    recebidos = []
    original = ranking.historico_com_amostra_minima

    def espia(s, *args, **kwargs):
        recebidos.append(s)
        return original(s, *args, **kwargs)

    monkeypatch.setattr(pair_memory, 'pair_stats', lambda pasta, par: stats)
    monkeypatch.setattr(ranking, 'historico_com_amostra_minima', espia)
    _chama(tmp_path, monkeypatch, True)
    assert recebidos, recebidos
    assert all(r is stats for r in recebidos), recebidos


def test_sombra_ligada_sem_conn_nao_chama_journal_nem_grava_estado(
        tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    monkeypatch.setattr(runner, '_candidatos_universo', _candidatos)
    import engine.data.journal_ops as journal_ops
    chamadas = []
    monkeypatch.setattr(journal_ops, 'ops_liquidadas',
                        lambda conn: chamadas.append(conn) or [])
    runner._ordem_pares_com_fallback(
        ['frxAUDJPY', 'frxEURUSD'], {}, utc=lambda: float(AGORA),
        monotonic=lambda: 0.0, work_root=str(tmp_path),
        log_cycle=lambda **kw: None, conn=None)
    assert chamadas == []
    assert not (tmp_path / 'sombra').exists()


def test_ordem_borda_ciclo_repassa_conn_ao_fallback_de_pares(monkeypatch):
    recebidos = []

    def falso(symbols, feeds, **kw):
        recebidos.append(kw.get('conn'))
        return list(symbols)

    monkeypatch.setattr(runner, '_ordem_pares_com_fallback', falso)

    class Args:
        par_validado_dry = None
        feed_fallback_par = True
        perfil_demo_96 = False

    runner._ordem_borda_ciclo(
        Args(), ['frxAUDJPY'], {}, utc=lambda: 0.0, monotonic=lambda: 0.0,
        work_root=None, log_cycle=None, conn='CONN')
    assert recebidos == ['CONN']


def test_run_passa_conn_e_allowlist_do_log_cycle_tem_a_chave_da_sombra():
    arvore = ast.parse(Path(runner.__file__).read_text(encoding='utf-8'))
    run = next(n for n in arvore.body
               if isinstance(n, ast.AsyncFunctionDef) and n.name == 'run')
    chamadas = [n for n in ast.walk(run)
                if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name)
                and n.func.id == '_ordem_borda_ciclo']
    assert len(chamadas) == 1, chamadas
    conn_kw = [k for k in chamadas[0].keywords if k.arg == 'conn']
    assert len(conn_kw) == 1
    assert isinstance(conn_kw[0].value, ast.Name)
    assert conn_kw[0].value.id == 'conn'
    listas = [n for n in ast.walk(run)
              if isinstance(n, (ast.Tuple, ast.List, ast.Set))
              and 'segundos_aguardando_settle' in [
                  e.value for e in n.elts if isinstance(e, ast.Constant)]]
    assert len(listas) == 1, listas
    chaves = [e.value for e in listas[0].elts if isinstance(e, ast.Constant)]
    assert 'par_hora_sombra_marcados' in chaves


def test_ranking_ligado_par_com_1_derrota_fica_na_mesma_posicao_do_sem_historico(
        tmp_path, monkeypatch):
    import engine.data.pair_memory as pair_memory
    stats = {
        'frxEURUSD': {'trades': 1, 'wins': 0, 'losses': 1, 'hit_rate': 0.0},
    }
    vazio = {'trades': 0, 'wins': 0, 'losses': 0, 'hit_rate': None}
    monkeypatch.setattr(pair_memory, 'pair_stats',
                        lambda pasta, par: stats.get(par, vazio))
    monkeypatch.setenv('ODT_APRENDIZADO_LLM', '1')
    monkeypatch.setattr(runner, '_candidatos_universo', _candidatos)
    ordem = runner._ordem_pares_com_fallback(
        ['frxAUDJPY', 'frxEURUSD', 'frxGBPUSD'], {},
        utc=lambda: float(AGORA), monotonic=lambda: 0.0,
        work_root=str(tmp_path), log_cycle=lambda **kw: None, conn=None)
    assert ordem == ['frxAUDJPY', 'frxEURUSD', 'frxGBPUSD'], ordem
