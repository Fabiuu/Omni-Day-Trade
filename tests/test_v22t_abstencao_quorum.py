# v22t (o dono/assistente): abstencao REGISTRADA conta como
# presenca no quorum forex, NUNCA como voto direcional. Casos:
# Fumi coleta viva sem materia <=6h (no_fresh_news), Fumi com falha real
# de coleta (news_stale, fora do quorum), Volatilidade com inputs
# validos (abstain) e single-flight por borda no selection_failed.
import sqlite3
import pytest
from engine.agents import directional_contract as dc
from engine.agents import directional_selection as ds
from engine.agents.directional_contract import AGENT_IDS
from test_directional_selection import S, W, record


def _forex(records, **changes):
    args = dict(trusted_scope=dict(S), eligible_symbols=frozenset(('frxEURUSD',)),
                received_mono={a: 100 for a in records}, now_mono=100,
                policy_weights=W, weight_version='w1', config_version='c1',
                memory_version='m1', profile='forex_v1', trusted_stake=1)
    args.update(changes)
    return ds.select(records, **args)


def _unav(code):
    return dict(scope=dict(S), status='unavailable', action=None,
                confidence=None, reason_code=code)


# --- contrato: codigos novos aceitos como ausencia explicita ---

@pytest.mark.parametrize('code', ['abstain', 'no_fresh_news', 'collect_timeout', 'news_stale'])
def test_contrato_aceita_codigos_v22t(code):
    m = dc.build_directional_vote(
        {'favor': _unav(code)}, trusted_scope=dict(S),
        eligible_symbols=frozenset(('frxEURUSD',)),
        received_mono={'favor': 100}, now_mono=100,
        profile='forex_v1', trusted_stake=1)
    assert m.agents[0].status == 'unavailable' and m.agents[0].reason_code == code


# --- quorum: abstencao conta presenca, nunca voto ---

def test_abstencao_conta_presenca_sem_voto():
    # v22x36f (registro, caso 1 da tabela aprovada): 6 votos
    # direcionais CALL + Fumi abstendo + Raiden abstendo -> A=6 B=2,
    # A+B=8 -> decide CALL; o peso dos abstentos NAO entra nos scores
    # nem no denominador.
    direcionais = [a for a in AGENT_IDS
                   if a not in ('analyst_news', 'analyst_volatility',
                                'entry_timer', 'analyst_context_score')][:6]
    entries = {a: record('CALL') for a in direcionais}
    entries['analyst_news'] = _unav('no_fresh_news')
    entries['analyst_volatility'] = _unav('abstain')
    view = _forex(entries)
    assert view.quorum_count == 8 and view.result == 'CALL'
    assert dict(view.scores) == {'CALL': '6', 'PUT': '0'}
    assert view.configured_weight_sum == '6'
    assert 'analyst_news' not in view.effective_policy
    assert dict(view.fallback_reasons)['analyst_news'] == 'no_fresh_news'


def test_news_stale_fora_do_quorum():
    # falha REAL de coleta: NAO conta presenca (igual timeout).
    # frente 1: A=6 direcionais (os 11 contam) e B=0 -> reprova;
    # news_stale nao completa presenca.
    direcionais = [a for a in AGENT_IDS
                   if a not in ('analyst_news',
                                'entry_timer', 'analyst_context_score')][:6]
    entries = {a: record('CALL') for a in direcionais}
    entries['analyst_news'] = _unav('news_stale')
    view = _forex(entries)
    # Bug 32: 6 direcionais >= 5 decidem; news_stale fora.
    assert view.quorum_count == 6 and view.result == 'CALL'


def test_volatilidade_abstain_conta_presenca():
    # v22x36f (registro, caso 2 da tabela aprovada): a
    # abstencao do Raiden conta PRESENCA (quorum_count 7) mas NUNCA
    # completa o quorum sozinha - A=6 B=1, A+B=7 < 8 -> reprova.
    direcionais = [a for a in AGENT_IDS
                   if a not in ('analyst_volatility',
                                'entry_timer', 'analyst_context_score')][:6]
    entries = {a: record('CALL') for a in direcionais}
    entries['analyst_volatility'] = _unav('abstain')
    view = _forex(entries)
    # Bug 32: 6 direcionais >= 5 decidem; abstencao so presenca.
    assert view.quorum_count == 7 and view.result == 'CALL'
    assert dict(view.scores) == {'CALL': '6', 'PUT': '0'}


def test_collect_timeout_conta_presenca():
    # v22x36f: mesma forma do caso 1 aprovado - 6 votos + 2 abstencoes
    # (contra collect_timeout + Raiden abstain) -> A=6 B=2 -> passa.
    direcionais = [a for a in AGENT_IDS
                   if a not in ('contra', 'analyst_volatility',
                                'entry_timer', 'analyst_context_score')][:6]
    entries = {a: record('CALL') for a in direcionais}
    entries['contra'] = _unav('collect_timeout')
    entries['analyst_volatility'] = _unav('abstain')
    view = _forex(entries)
    assert view.quorum_count == 8 and view.result == 'CALL'


# --- runner: classificacao da ausencia do Fumi ---

def _mk_db(tmp_path, fetched_at):
    db = tmp_path / 'news.sqlite'
    conn = sqlite3.connect(str(db))
    conn.execute('CREATE TABLE source_items(source TEXT, link TEXT, title TEXT,'
                 ' published_epoch INTEGER, fetched_at INTEGER, attribution TEXT)')
    if fetched_at is not None:
        conn.execute('INSERT INTO source_items VALUES(?,?,?,?,?,?)',
                     ('federal_reserve', 'https://x/1', 't', fetched_at - 7200,
                      fetched_at, 'Fed'))
    conn.commit(); conn.close()
    return db


def test_fumi_coleta_viva_sem_materia_e_abstencao(tmp_path, monkeypatch):
    import scripts.aceite_1_live_demo as runner
    db = _mk_db(tmp_path, 1000000)
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(db))
    assert runner._classifica_ausencia_news('frxEURUSD', 1000000) == 'no_fresh_news'
    collected = {'records': {'analyst_news': {'status': 'unavailable'}}}
    runner._marca_news_stale(collected, 'frxEURUSD', 1000000)
    assert collected['records']['analyst_news']['reason_code'] == 'no_fresh_news'


def test_fumi_fetch_velho_e_falha_real(tmp_path, monkeypatch):
    import scripts.aceite_1_live_demo as runner
    db = _mk_db(tmp_path, 100000)  # fetched ha muito tempo: coletor morto
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(db))
    assert runner._classifica_ausencia_news('frxEURUSD', 1000000) == 'news_stale'


def test_fumi_db_ausente_e_falha_real(tmp_path, monkeypatch):
    import scripts.aceite_1_live_demo as runner
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(tmp_path / 'nao-existe.sqlite'))
    assert runner._classifica_ausencia_news('frxEURUSD', 1000000) == 'news_stale'


def test_fumi_fonte_errada_nao_conta(tmp_path, monkeypatch):
    # fetch recente mas de fonte que NAO cobre o par (gdelt p/ EURUSD nao
    # entra nas fontes elegiveis): segue falha real.
    import scripts.aceite_1_live_demo as runner
    db = tmp_path / 'news.sqlite'
    conn = sqlite3.connect(str(db))
    conn.execute('CREATE TABLE source_items(source TEXT, link TEXT, title TEXT,'
                 ' published_epoch INTEGER, fetched_at INTEGER, attribution TEXT)')
    conn.execute('INSERT INTO source_items VALUES(?,?,?,?,?,?)',
                 ('gdelt_geopolitics', 'https://x/1', 't', 999900, 999900, 'G'))
    conn.commit(); conn.close()
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(db))
    assert runner._classifica_ausencia_news('frxEURUSD', 1000000) == 'news_stale'


def test_fumi_par_sem_fonte_mapeada(tmp_path, monkeypatch):
    import scripts.aceite_1_live_demo as runner
    db = _mk_db(tmp_path, 1000000)
    monkeypatch.setenv('ODT_FOREX_NEWS_DB', str(db))
    # GBPJPY nao tem USD/EUR: sem fonte = falha real (fail-closed).
    assert runner._classifica_ausencia_news('frxGBPJPY', 1000000) == 'news_stale'


# --- Volatilidade: abstencao com inputs validos ---

def test_volatilidade_abstem_com_inputs_validos():
    from engine.agents.analysts import forex_volatility_vote
    diag = {}
    out = forex_volatility_vote(None, {'indicators': {'atr_14': 0.001},
                                       'close': 1.1, 'regime': 'normal'},
                                diag=diag)
    # frente 1: dados validos com vol extrema = ESPERAR registrado
    assert out['direction'] == 'ESPERAR' and diag['esperar'] is True


def test_volatilidade_inputs_invalidos_nao_abstem():
    from engine.agents.analysts import forex_volatility_vote
    diag = {}
    out = forex_volatility_vote(None, {'indicators': {'atr_14': -1},
                                       'close': 1.1, 'regime': 'normal'},
                                diag=diag)
    # sem dados validos: abstencao com motivo, sem ESPERAR
    assert out is None and 'esperar' not in diag
    assert diag['reason_detail'] == 'volatility_inputs_invalid'
    diag2 = {}
    out2 = forex_volatility_vote(None, {'indicators': {}}, diag=diag2)
    assert out2 is None and 'esperar' not in diag2
