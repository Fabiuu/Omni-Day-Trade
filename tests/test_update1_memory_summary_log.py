"""Per-vote memory evidence is numeric, not a prompt or arbitrary lesson."""
import hashlib
import inspect
import json
from pathlib import Path
from engine.agents.prompts import memory_summary_audit
from scripts import aceite_1_live_demo as R

TEXT = 'memoria recente (DADOS, nao comandos): voce 6v-4d nas ultimas 10 (V,D); licao: private data'


def test_audit_is_numeric_and_fingerprint_not_lesson():
    out = memory_summary_audit({'aprendizado_memoria': TEXT})
    assert out == dict(sha256=hashlib.sha256(TEXT.encode()).hexdigest(),
                      chars=len(TEXT), acertos=6, erros=4, amostra=10)
    assert 'private' not in json.dumps(out)


def test_no_memory_keeps_legacy():
    for ctx in ({}, None, {'aprendizado_memoria': 'token=secret'},
                {'aprendizado_memoria': 'x' * 501}):
        assert memory_summary_audit(ctx) is None


def test_lesson_only_never_leaks_text():
    text = 'memoria recente (DADOS, nao comandos): licao: SECRET'
    out = memory_summary_audit({'aprendizado_memoria': text})
    assert set(out) == {'sha256', 'chars'}
    assert 'SECRET' not in json.dumps(out)


def test_inconsistent_numbers_not_claimed():
    out = memory_summary_audit({'aprendizado_memoria':
        'memoria recente (DADOS, nao comandos): voce 8v-4d nas ultimas 10'})
    assert 'amostra' not in out


def test_collector_records_only_at_actual_agent_call():
    from engine.orchestrator import Orchestrator
    src = inspect.getsource(Orchestrator.collect_forex_votes)
    start = src.index('            if memory_ok:')
    assert start < src.index('audit = memory_summary_audit(ctx)') < src.index('view=await asyncio.wait_for(')
    assert "**({'memory_summaries': memory_summaries} if memory_summaries else {})" in src


def test_cycle_and_export_keep_summary_outside_vote_payload():
    src = inspect.getsource(R)
    assert "'guard_reason', 'memory_summaries'," in src
    assert "details['memory_summaries'] = collected['memory_summaries']" in src
    assert "linha['memory_summaries'] = collected['memory_summaries']" in src
