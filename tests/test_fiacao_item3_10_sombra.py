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
    assert sorted(ordem_on) == sorted(ordem_off)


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
