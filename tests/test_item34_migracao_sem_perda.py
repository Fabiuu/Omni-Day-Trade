"""Item 34: instalacao final e migracao sem perda (dry A->B + rollback).

Prova em diretorio simulado (Linux, suite): instala a versao A com dados
falsos (agents-memory, pair-memory, recusas, payouts, votos, o banco com
o esquema REAL e a config salva - modo DEMO/REAL e toggles do Ajustes),
atualiza para B pelo caminho real (zip de staging +
aplica_zip, com backup e rollback) e confere byte a byte que os dados
ficaram; depois um update para C com smoke falho prova o rollback
(codigo volta para B, dados intactos). Nada de REAL: so dados falsos,
DEMO, sem rede, sem ordem.

A prova no Windows (dry-windows.yml) roda o MESMO driver
(installer/update_dry.py) contra o diretorio instalado de verdade.
"""
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent


def _carrega(nome, caminho):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    m = importlib.util.module_from_spec(spec)
    sys.modules[nome] = m
    spec.loader.exec_module(m)
    return m


ui = _carrega('update_inplace', RAIZ / 'installer' / 'update_inplace.py')
dry = _carrega('update_dry', RAIZ / 'installer' / 'update_dry.py')

C1 = 'a' * 40
SCHEMA_DIR = RAIZ / 'engine' / 'storage'


def _manifest(app, commit):
    linhas = ['commit: ' + commit]
    for rel, h in sorted(ui.hash_arvore(app).items()):
        if rel != 'MANIFEST.sha256':
            linhas.append('%s  ./%s' % (h, rel))
    (app / 'MANIFEST.sha256').write_text('\n'.join(linhas) + '\n',
                                         encoding='utf-8')


def _versao(raiz, commit, arquivos, ver):
    raiz.mkdir(parents=True, exist_ok=True)
    app = raiz / 'app'
    for rel, txt in arquivos.items():
        p = app / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding='utf-8')
    _manifest(app, commit)
    (raiz / 'painel').mkdir(exist_ok=True)
    (raiz / 'painel' / 'index.html').write_text('p' + ver, encoding='utf-8')
    (raiz / 'COMMIT').write_text(commit, encoding='utf-8')
    (raiz / 'VERSION').write_text(ver, encoding='utf-8')
    (raiz / 'llm-labels.json').write_text('{}', encoding='utf-8')
    (raiz / 'evidence').mkdir(exist_ok=True)
    (raiz / 'evidence' / 'dry-evidence.json').write_text(
        '{"c":"%s"}' % commit, encoding='utf-8')


def _instalacao_a(tmp_path):
    """Versao A instalada (fake) + payload A (fonte do staging B)."""
    inst = tmp_path / 'inst'
    _versao(inst, C1, {'engine/a.py': 'a1', 'scripts/r.py': 'r1'}, '1.0.0')
    payload = tmp_path / 'payload'
    _versao(payload, C1, {'engine/a.py': 'a1', 'scripts/r.py': 'r1'},
            '1.0.0')
    return inst, payload


def test_semeia_dados_falsos_cria_as_6_categorias(tmp_path):
    inst, _payload = _instalacao_a(tmp_path)
    tocados = dry.semeia_dados_falsos(inst, SCHEMA_DIR)
    # agents-memory, pair-memory, recusas, banco (votos/payouts).
    assert 'work/agents-memory/DEMO/agent_weights.json' in tocados
    assert 'work/pair-memory/pair-frxEURUSD.jsonl' in tocados
    assert 'work/refusals/DEMO/refusals.memory.json' in tocados
    assert 'work/refusals/DEMO/dias/2026-12-06.json' in tocados
    assert 'data/omni.db' in tocados
    # Config salva (update por cima preserva modo DEMO/REAL e toggles):
    assert 'work/config/real.json' in tocados
    assert 'work/config-local.json' in tocados
    real = json.loads((inst / 'work' / 'config' / 'real.json').read_text())
    assert real['real_ativo'] is False
    conn = sqlite3.connect(str(inst / 'data' / 'omni.db'))
    try:
        assert conn.execute('SELECT count(*) FROM votes').fetchone()[0] == 4
        assert conn.execute(
            'SELECT count(*) FROM decisions WHERE payout=1.95'
            ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT count(*) FROM order_intents WHERE state='settled'"
            ).fetchone()[0] == 1
        assert conn.execute(
            'SELECT count(*) FROM journal').fetchone()[0] == 3
    finally:
        conn.close()
    # Sem -wal/-shm: o banco esta todo no arquivo principal.
    assert not (inst / 'data' / 'omni.db-wal').exists()
    assert not (inst / 'data' / 'omni.db-shm').exists()


def test_prova_a_b_byte_a_byte_e_rollback(tmp_path):
    inst, payload = _instalacao_a(tmp_path)
    rel = dry.roda_prova(inst, payload, SCHEMA_DIR, ui=ui,
                         smoke=lambda d: True,
                         listar=lambda d: [], log=lambda m: None,
                         agora=1795000000)
    assert rel['status'] == 'ok'
    assert rel['versao_a'] == '1.0.0' and rel['versao_b'] == '1.0.1'
    assert rel['arquivos_dados'] >= 8  # db + 3 memories + 2 pairs + 2 refusas
    # Codigo trocou para B (VERSION + marcador) e o backup existe.
    assert (inst / 'VERSION').read_text(encoding='utf-8') == '1.0.1'
    assert (inst / 'app' / dry.MARCADOR_NOME).read_text(
        encoding='utf-8').strip() == 'B'
    bk = Path(rel['backup'])
    assert bk.parent.name == 'update-backups'
    assert (bk / 'VERSION').read_text(encoding='utf-8') == '1.0.0'
    assert not (bk / 'work').exists() and not (bk / 'data').exists()
    # Dados continuam byte a byte apos o rollback (o relatorio ja provou;
    # aqui confere que as linhas falsas sobreviveram no banco).
    conn = sqlite3.connect(str(inst / 'data' / 'omni.db'))
    try:
        assert conn.execute('SELECT count(*) FROM votes').fetchone()[0] == 4
        assert conn.execute(
            'SELECT payout FROM decisions ORDER BY id').fetchall() == [
                (1.95,), (1.8,)]
    finally:
        conn.close()


def test_update_100_para_110_pasta_nao_padrao(tmp_path):
    """Dica (a) do dono (09/12): update 1.0.0 -> 1.1.0 em pasta NAO padrao
    (com espacos e acentos, como uma pasta escolhida pelo usuario);
    real.json e config-local.json saem byte a byte iguais."""
    inst = tmp_path / 'Pasta Nao Padrao ÇÃO' / 'OmniCustom'
    payload = tmp_path / 'payload'
    _versao(inst, C1, {'engine/a.py': 'a1', 'scripts/r.py': 'r1'}, '1.0.0')
    _versao(payload, C1, {'engine/a.py': 'a1', 'scripts/r.py': 'r1'}, '1.0.0')
    # roda_prova semeia (real.json + config-local.json inclusos), grava o
    # hash de TUDO sob work/+data/ antes e depois do A->B e falha fechado
    # em qualquer divergencia byte a byte.
    rel = dry.roda_prova(inst, payload, SCHEMA_DIR, versao_b='1.1.0', ui=ui,
                         smoke=lambda d: True, listar=lambda d: [],
                         log=lambda m: None, agora=1795000000)
    assert rel['status'] == 'ok'
    assert rel['versao_a'] == '1.0.0' and rel['versao_b'] == '1.1.0'
    assert (inst / 'VERSION').read_text(encoding='utf-8') == '1.1.0'
    # Os dois arquivos nomeados na dica saem com o conteudo semeado exato:
    esperado_real = json.dumps(
        {'real_ativo': False, 'real_stake': None,
         'real_limite_diario': None, 'real_account_pin': None,
         'sem_limite_diario': False, 'ativado_em': None},
        sort_keys=True).encode()
    esperado_local = json.dumps(
        {'demo96_sem_entradas_forcadas': False,
         'demo96_vol_extrema_sombra': True,
         'kelly_gate_ativo': False}, sort_keys=True).encode()
    assert (inst / 'work' / 'config' / 'real.json').read_bytes() == esperado_real
    assert (inst / 'work' / 'config-local.json').read_bytes() == esperado_local


def test_parar_seco_recusa_contrato_aberto(tmp_path):
    inst, _payload = _instalacao_a(tmp_path)
    dry.semeia_dados_falsos(inst, SCHEMA_DIR)
    conn = sqlite3.connect(str(inst / 'data' / 'omni.db'))
    conn.execute(
        "INSERT INTO order_intents (idempotency_key, scope, decision_id,"
        " proposal_id, ask_price, created_ms, state) VALUES ('k-aberto',"
        " 'DEMO', 1, 'p', 1.0, 1, 'bought')")
    conn.commit()
    conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    conn.commit()
    conn.close()
    with pytest.raises(dry.UpdateDryError, match='contratos_abertos:1'):
        dry.parar_seco(inst, inst / 'data' / 'omni.db',
                       listar=lambda d: [])


def test_parar_seco_recusa_processo_do_app(tmp_path):
    inst, _payload = _instalacao_a(tmp_path)
    dry.semeia_dados_falsos(inst, SCHEMA_DIR)
    with pytest.raises(dry.UpdateDryError, match='bot_nao_parado:1'):
        dry.parar_seco(inst, inst / 'data' / 'omni.db',
                       listar=lambda d: [(1234, 'python.exe', 'x')])


def test_monta_staging_versao_valida_manifesto(tmp_path):
    _inst, payload = _instalacao_a(tmp_path)
    stg = dry.monta_staging_versao(payload, tmp_path / 'stg',
                                   versao='1.0.1', marcador='B', ui=ui)
    assert (stg / 'VERSION').read_text(encoding='utf-8') == '1.0.1'
    assert (stg / 'app' / dry.MARCADOR_NOME).read_text(
        encoding='utf-8').strip() == 'B'
    # O manifesto bate com os arquivos (o proprio update validaria).
    assert ui.confere_manifesto_staging(stg) == C1
    stg2 = dry.monta_staging_versao(payload, tmp_path / 'stg2',
                                    versao='9.9.9', marcador=None, ui=ui)
    assert not (stg2 / 'app' / dry.MARCADOR_NOME).exists()
    assert ui.confere_manifesto_staging(stg2) == C1


def test_hash_dados_cobre_work_e_data(tmp_path):
    inst, _payload = _instalacao_a(tmp_path)
    dry.semeia_dados_falsos(inst, SCHEMA_DIR)
    h = dry.hash_dados(inst)
    assert any(k.startswith('work/') for k in h)
    assert any(k.startswith('data/') for k in h)
    assert 'data/omni.db' in h
    assert not any(k.startswith('app/') for k in h)
