"""T240: referências de método apontam para arquivos que existem.

Trava o achado do inventário: as 3 refs de reflection usavam o prefixo
tradingagents/agents/ (inexistente) em vez de tradingagents/memory/.
Não ativa reflexão nem muda lógica de memória; só existência + integridade.
"""
from hashlib import sha256
from pathlib import Path

from engine.agents.knowledge import ROLE_KNOWLEDGE
from engine.agents.evidence_context import reference_records

ROOT = Path(__file__).parents[1]


def test_every_referenced_file_exists_and_counts_stay_pinned():
    paths = {src for record in ROLE_KNOWLEDGE.values() for src in record.sources}
    assert len(ROLE_KNOWLEDGE) == 12
    assert len(paths) == 23
    missing = [p for p in sorted(paths) if not (ROOT / p).is_file()]
    assert missing == []


def test_reflection_returns_excerpts_with_matching_hashes():
    rows = reference_records(ROOT, 'reflection', symbol='R_100',
                             asset_class='synthetic_index', now=1800000060)
    assert len(rows) == 3
    for row in rows:
        relative = row['source_ref'].removeprefix('repo:')
        data = (ROOT / relative).read_bytes()
        assert row['payload']['content_sha256'] == sha256(data).hexdigest()
        assert row['payload']['excerpt'] == data.decode('utf-8')[:1200]
        assert row['research_only'] is True


def test_all_roles_return_at_least_one_excerpt():
    for role in ROLE_KNOWLEDGE:
        rows = reference_records(ROOT, role, symbol='R_100',
                                 asset_class='synthetic_index', now=1800000060)
        assert rows, role
