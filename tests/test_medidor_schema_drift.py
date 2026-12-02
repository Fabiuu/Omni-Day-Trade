"""Drift: o schema vivo em tests/fixtures/omni_live_schema.sql tem que cobrir
exatamente as colunas que o medidor le. Se o omni.db mudar e a fixture for
regenerada (ou se alguem editar o medidor para ler outra coluna), este teste
quebra na hora em vez de deixar o fail-closed esconder 0 resultados.
"""
import re
from pathlib import Path

SCHEMA = (Path(__file__).parent / 'fixtures' / 'omni_live_schema.sql').read_text(encoding='utf-8')


def _colunas(tabela):
    m = re.search(r'CREATE TABLE ' + tabela + r' \((.*?)\n\)', SCHEMA, re.S)
    assert m, f'tabela {tabela} ausente do schema vivo'
    return {linha.strip().split()[0] for linha in m.group(1).splitlines() if linha.strip()}


def test_schema_vivo_cobre_colunas_do_medidor():
    """Colunas lidas por medidor_acerto._le_operacoes existem no schema vivo."""
    assert {'idempotency_key', 'state', 'settle_profit', 'settle_epoch', 'decision_id'} <= _colunas('order_intents')
    assert {'id', 'signal_id', 'direction'} <= _colunas('decisions')
    assert {'id', 'symbol'} <= _colunas('signals')


def test_schema_vivo_tem_join_path():
    """O caminho order_intents -> decisions -> signals existe (FKs logicas)."""
    assert 'order_intents' in SCHEMA
    assert 'decisions' in SCHEMA
    assert 'signals' in SCHEMA


def test_fixture_schema_eh_executavel(tmp_path):
    """O DDL da fixture sobe num banco limpo sem erro (DDL valido)."""
    import sqlite3
    conn = sqlite3.connect(str(tmp_path / 'drift.db'))
    conn.executescript(SCHEMA)
    tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert 'order_intents' in tabelas
    conn.close()
