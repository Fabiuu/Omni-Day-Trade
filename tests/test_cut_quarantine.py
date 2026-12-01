"""Corte TimesFM/MiroFish: legado em quarentena e origem proibida recusada."""
import sqlite3
from copy import deepcopy

from engine.agents.memory_context import MemoryContextBuilder
from engine.agents.memory_ledger import read_cut_ts
from engine.agents.prompts import build_user_prompt
from engine.data.evidence_contract import assemble_evidence, validate_evidence
from tests._legacy_bound import BoundLedger
from tests.test_memory_context_p2 import SCOPE, _captura

NOW = 10_000


def test_legado_anterior_ao_corte_fica_fora_do_pacote():
    clock = [200]
    conn = sqlite3.connect(':memory:')
    led = BoundLedger(conn, clock=lambda: clock[0])
    assert read_cut_ts(conn) == 0  # banco novo nasce limpo
    _captura(led, 'legado', ts=100)
    conn.execute("DELETE FROM memory_cut_epoch")  # banco anterior ao corte
    conn.commit()
    clock[0] = 300
    led2 = BoundLedger(conn, clock=lambda: clock[0])
    assert read_cut_ts(conn) == 200  # tudo o que existia vira legado
    clock[0] = 400
    _captura(led2, 'novo', ts=350)
    pkg = MemoryContextBuilder(led2, cross_account=True).package(
        role='favor', scope=dict(SCOPE), decision_id='d', as_of=500)
    ids = [r['decision_id'] for r in pkg['recent_decisions']]
    assert len(ids) == 1 and 'legado' not in str(pkg)
    assert pkg['features']['decisions_in_scope'] == 1
    # o epoch sobrevive a reabrir o ledger (nao e recalculado)
    BoundLedger(conn, clock=lambda: 900)
    assert read_cut_ts(conn) == 200


def _rec(**kw):
    r = dict(kind='metric', source='fixture-source', source_ref='https://example.invalid/data',
             policy_ref='repo:docs/policy-review.md', symbol='XYZ1', asset_class='equities',
             observed_at=NOW - 100, fetched_at=NOW - 50, valid_until=NOW + 100,
             payload={'v': 1}, research_only=True)
    r.update(kw)
    return r


def test_origem_proibida_recusada_em_qualquer_campo():
    assert validate_evidence(_rec(), symbol='XYZ1', asset_class='equities', now=NOW).accepted
    for bad in (dict(kind='model', source='timesfm3'),
                dict(source='TimesFM-3'), dict(source_ref='sha256:old-output', policy_ref='repo:x/mirofish'),
                dict(payload={'note': 'saida do Miro Fish'}),
                dict(payload={'a': {'b': 'TIMES_FM'}})):
        res = validate_evidence(_rec(**bad), symbol='XYZ1', asset_class='equities', now=NOW)
        assert not res.accepted, bad
    out = assemble_evidence([_rec(source='timesfm3', kind='model'), _rec()],
                            symbol='XYZ1', asset_class='equities', now=NOW)
    assert len(out['accepted']) == 1 and out['rejected'][0]['reason'] == 'forbidden_origin'


def test_prompt_nao_inclui_evidencia_proibida_mesmo_forjada():
    ok = assemble_evidence([_rec()], symbol='XYZ1', asset_class='equities', now=NOW)['accepted'][0]
    forged = deepcopy(ok)
    forged['source'] = 'timesfm3'
    forged['payload'] = {'marker': 'old-output'}
    ctx = dict(symbol='XYZ1', direction='rise', payout=.9, duration_s=120, regime='trend',
               indicators={}, news_summary='resumo mirofish',
               agent_evidence={'accepted': [forged, ok]})
    text = build_user_prompt(ctx).lower()
    assert 'timesfm' not in text and 'old-output' not in text and 'mirofish' not in text
    assert 'fixture-source' in text


# ---- placar, prompts, fronteira e fail-closed (veredito dev A sobre 1c80ab7) ----
import sys
import pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from engine.agents.prompts import build_synthesis_user_prompt  # noqa: E402
from engine.agents.scoreboard import Scoreboard  # noqa: E402
from engine.models import Regime  # noqa: E402
from engine.ops.cut_epoch import KEY, ensure_cut_epoch, read_cut_signal_id  # noqa: E402
from engine.storage.db import connect  # noqa: E402


def test_placar_legado_nao_elegivel_e_novo_conta(tmp_path):
    from test_19_promocao_sombra import evidence
    conn = connect(str(tmp_path / 'db'))
    evidence(conn, count=30, correct=30)  # evidencia gerada "com os modelos ativos"
    assert Scoreboard(conn).accuracy_stats('shadow:analyst', Regime.TREND)[0] == 30
    # banco antigo: apaga o epoch e reabre pela migracao oficial
    conn.execute("DELETE FROM engine_state WHERE key=?", (KEY,))
    conn.commit()
    conn.close()
    conn = connect(str(tmp_path / 'db'))
    assert read_cut_signal_id(conn) == 30 or read_cut_signal_id(conn) > 0
    board = Scoreboard(conn)
    assert board.accuracy_stats('shadow:analyst', Regime.TREND) == (0, 0, 0.0)
    assert board.accuracy_stats_window('shadow:analyst', Regime.TREND, 30) == (0, 0, 0.0)
    # epoch persistido: reabrir nao o recalcula
    before = read_cut_signal_id(conn)
    ensure_cut_epoch(conn)
    assert read_cut_signal_id(conn) == before
    conn.close()


def test_epoch_main_malformado_ou_ausente_falha_fechado(tmp_path):
    from test_19_promocao_sombra import evidence
    conn = connect(str(tmp_path / 'db'))
    evidence(conn, count=5, correct=5)
    conn.execute("UPDATE engine_state SET value='lixo' WHERE key=?", (KEY,))
    assert read_cut_signal_id(conn) >= 5
    conn.execute("DELETE FROM engine_state WHERE key=?", (KEY,))
    assert read_cut_signal_id(conn) >= 5
    assert Scoreboard(conn).accuracy_stats('shadow:analyst', Regime.TREND) == (0, 0, 0.0)
    conn.close()


def test_prompt_cobre_memory_package_votes_e_simulation_meta():
    ctx = dict(symbol='R_100', direction='rise', payout=.9, duration_s=120, regime='trend',
               indicators={}, news_summary='ok',
               memory_package={'prompt_json': '{"recent_decisions":[{"nota":"previsao mirofish"}]}'},
               simulation_meta='cenario TimesFM',
               votes=[dict(agent='a', approve=True, confidence=.5, rationale='segundo o MiroFish sobe'),
                      dict(agent='b', approve=False, confidence=.5, rationale='sem tendencia')])
    for text in (build_user_prompt(ctx), build_synthesis_user_prompt(ctx)):
        low = text.lower()
        assert 'mirofish' not in low and 'timesfm' not in low
    assert 'sem tendencia' in build_synthesis_user_prompt(ctx)


def test_ledger_epoch_ausente_falha_fechado_e_fronteira_inclui_consolidacoes():
    clock = [200]
    conn = sqlite3.connect(':memory:')
    led = BoundLedger(conn, clock=lambda: clock[0])
    _captura(led, 'legado', ts=100)
    conn.execute("INSERT INTO memory_derivations(derivation_id,kind,version,input_hash,cutoff_ts,payload,created_ts,available_ts)"
                 " VALUES('d','x',1,'h',100,'{}',700,800)")
    conn.execute("DELETE FROM memory_cut_epoch")
    conn.commit()
    assert read_cut_ts(conn) == 800  # sem epoch: falha fechado, nunca 0
    BoundLedger(conn, clock=lambda: 900)
    assert read_cut_ts(conn) == 800  # derivacao antiga entra na fronteira
    conn.execute("UPDATE memory_cut_epoch SET cut_ts=-5")
    assert read_cut_ts(conn) == 800  # malformado: falha fechado


def test_fronteira_com_schema_real_de_consolidacoes_e_erro_nao_engolido():
    import pytest
    from engine.agents.memory_consolidation import _DDL
    conn = sqlite3.connect(':memory:')
    BoundLedger(conn, clock=lambda: 200)
    conn.executescript(_DDL)
    conn.execute("INSERT INTO memory_consolidations VALUES('c','daily','s',0,1,1,5,9999,'v',1,'h','{}')")
    conn.execute("DELETE FROM memory_cut_epoch")
    assert read_cut_ts(conn) == 9999  # schema REAL: available_at conta
    conn.execute("DROP TABLE memory_derivations")
    conn.execute("CREATE TABLE memory_derivations(x INTEGER)")
    with pytest.raises(RuntimeError):  # coluna errada: nao engole, falha fechado
        read_cut_ts(conn)


def test_lessons_legadas_de_sinal_antigo_nao_entram(tmp_path):
    from engine.agents.memory import AgentMemoryStore
    from engine.models import Vote
    c = sqlite3.connect(tmp_path / 'm.sqlite')
    c.executescript("CREATE TABLE signals(id INTEGER, symbol TEXT);"
                    "CREATE TABLE engine_state(key TEXT PRIMARY KEY, value TEXT);"
                    "INSERT INTO engine_state VALUES('cut_epoch_signal_id','10');")
    st = AgentMemoryStore(c, clock=lambda: 1700000400)
    for sid in ('5', '11'):
        st.store_decision(signal_id=sid, symbol='R_100', direction='CALL', regime='trend',
                          vote=Vote('a', True, .7, 'r'), scope='legacy_unscoped')
        c.execute("UPDATE agent_memory SET status='settled', lesson='l'||signal_id, lesson_created_ts=?,"
                  " outcome='win', resolved_ts=? WHERE signal_id=?", (1700000300, 1700000200, sid))
    c.commit()
    ids = [e.signal_id for e in st.lessons('R_100', as_of_ts=1700000400)]
    assert ids == ['11']


def test_export_mensal_marca_legado(tmp_path):
    import json
    import engine.agents.memory_capacity as mc
    conn = sqlite3.connect(':memory:')
    clock = [1_767_225_600 + 100]
    led = BoundLedger(conn, clock=lambda: clock[0])
    _captura(led, 'legado', ts=1_767_225_600 + 50)
    conn.execute("UPDATE memory_cut_epoch SET cut_ts=?", (clock[0],))
    clock[0] += 100
    _captura(led, 'novo', ts=1_767_225_600 + 150)
    r = mc.archive_month(led, '2026-01', str(tmp_path / 'ar'))
    lines = [json.loads(l) for l in open(r['path']).read().splitlines()]
    flags = {l['decision'][1]: l['quarantined_legacy'] for l in lines}
    assert flags == {'legado': True, 'novo': False}


def test_lessons_exigem_id_canonico_positivo_mesmo_com_epoch_zero(tmp_path):
    from engine.agents.memory import AgentMemoryStore
    from engine.models import Vote
    c = sqlite3.connect(tmp_path / 'z.sqlite')
    c.executescript("CREATE TABLE signals(id INTEGER, symbol TEXT);"
                    "CREATE TABLE engine_state(key TEXT PRIMARY KEY, value TEXT);"
                    "INSERT INTO engine_state VALUES('cut_epoch_signal_id','0');")
    st = AgentMemoryStore(c, clock=lambda: 1700000400)
    for sid in ('abc', '-3', '0', '07x', '12'):
        st.store_decision(signal_id=sid, symbol='R_100', direction='CALL', regime='trend',
                          vote=Vote('a', True, .7, 'r'), scope='legacy_unscoped')
        c.execute("UPDATE agent_memory SET status='settled', lesson='l', lesson_created_ts=?,"
                  " outcome='win', resolved_ts=? WHERE signal_id=?", (1700000300, 1700000200, sid))
    c.commit()
    assert [e.signal_id for e in st.lessons('R_100', as_of_ts=1700000400)] == ['12']


def test_scoreboard_all_e_relatorio_recusam_legado(tmp_path):
    import json
    from fastapi.testclient import TestClient
    from test_19_promocao_sombra import evidence
    import engine.api.main as api
    import engine.reporting as rep
    db = tmp_path / 'db'
    conn = connect(str(db))
    evidence(conn, count=3, correct=3)
    conn.execute("INSERT OR REPLACE INTO agent_scores(agent_name,regime,wins,losses) VALUES('shadow:analyst','trend',9,1)")
    conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(1000,'dl_decision',?)",
                 (json.dumps({"decision_id": 1, "signal_id": 3, "domain": "binary", "final_result": "approved", "mode": "observe"}),))
    conn.execute("UPDATE engine_state SET value='3' WHERE key='cut_epoch_signal_id'")
    conn.commit()
    assert rep._fetch_decisions_stats(conn, 0, 10**12, "binary")["total"] == 0  # signal 3 <= epoch
    conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(2000,'dl_decision',?)",
                 (json.dumps({"decision_id": 2, "signal_id": 4, "domain": "binary", "final_result": "approved", "mode": "observe"}),))
    conn.commit()
    assert rep._fetch_decisions_stats(conn, 0, 10**12, "binary")["total"] == 1
    conn.close()
    conn.close()
    api.DB_PATH = str(db)
    out = api.scoreboard(view='legacy')
    row = [a for a in out['agents'] if a['agent'] == 'shadow:analyst'][0]
    assert row['quarantined_legacy'] is True and row['wins'] is None and row['weight'] is None


def test_funil_e_validacao_recusam_legado(tmp_path):
    import json
    import engine.reporting as rep
    from engine.agents.confidence_validation import _fetch_confidence_and_outcomes
    conn = connect(str(tmp_path / 'f'))
    conn.execute("UPDATE engine_state SET value='10' WHERE key='cut_epoch_signal_id'")
    for sid in (3, 11):
        conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(1000,'dl_decision',?)",
                     (json.dumps({"decision_id": sid, "signal_id": sid, "domain": "binary", "final_result": "approved", "mode": "observe"}),))
        conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(1000,'dl_cut',?)",
                     (json.dumps({"signal_id": sid, "reason": f"r{sid}"}),))
        conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(1000,'dl_confidence',?)",
                     (json.dumps({"decision_id": sid, "score": 50, "domain": "binary"}),))
        conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(1000,'result',?)",
                     (json.dumps({"contract_id": sid, "won": True, "epoch_close": 5}),))
    conn.commit()
    assert rep._fetch_funnel_cuts(conn, 0, 10**12, "binary") == {"corte (motivo indisponível)": 1}
    assert _fetch_confidence_and_outcomes(conn, "binary") == []  # sem decisions/orders pos-corte ligados
    conn.close()


def test_confianca_media_pos_corte_caminho_feliz(tmp_path):
    import json
    import engine.reporting as rep
    conn = connect(str(tmp_path / 'c'))
    conn.execute("UPDATE engine_state SET value='10' WHERE key='cut_epoch_signal_id'")
    for did, sid, score in ((1, 3, 90), (2, 11, 40)):
        conn.execute("INSERT INTO decisions(id, signal_id) VALUES(?,?)", (did, sid)) if False else None
        cols = [(r[1], r[3], r[4]) for r in conn.execute("PRAGMA table_info(decisions)")]
        # emenda autorizada (decisão registrada): o DEFAULT do PRAGMA chega
        # como literal SQL ('DEMO' com aspas); a coluna conta usa valor
        # valido para satisfazer o CHECK (conta IN ('DEMO','REAL'))
        vals = {c: (did if c == 'id' else sid if c == 'signal_id'
                    else 'DEMO' if c == 'conta' else (d if d is not None else 0))
                for c, nn, d in cols if nn or c in ('id', 'signal_id')}
        conn.execute(f"INSERT INTO decisions({','.join(vals)}) VALUES({','.join('?' * len(vals))})", list(vals.values()))
        # dl_confidence so carrega decision_id (como o logger real emite)
        conn.execute("INSERT INTO journal(ts,kind,payload) VALUES(1000,'dl_confidence',?)",
                     (json.dumps({"decision_id": did, "score": score, "domain": "binary"}),))
    conn.commit()
    assert rep._fetch_avg_confidence(conn, 0, 10**12, "binary") == 40  # so o pos-corte
    conn.close()
