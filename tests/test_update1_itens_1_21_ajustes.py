"""Itens 1/21 (ordens registradas 03/12): toggles DEMO 96 do Ajustes.

- config_local aceita os toggles como preferencias tipadas e
  rejeita tipo errado; padrao de fabrica DESLIGADO (frentes 5/6:
  sem forcadas e gate Kelly sao opt-in na engrenagem);
- painel_readonly_main recusa host fora de loopback (fail-closed);
- ajustes_demo.le_toggles: ausente/invalido = padrao de fabrica
  (fail-closed), nunca levanta;
- diff_toggles: so o que mudou, para o journal de quem/quando;
- faixa de volatilidade extrema = a MESMA do Raiden (fonte unica).
"""
import json

import pytest

from engine.api import painel_readonly_main
from engine.data.agent_learning import VOL_ALTA_LIMIAR, banda_vol_alta
from engine.storage.ajustes_demo import (
    CHAVES, PADRAO, diff_toggles, le_toggles)


def test_toggles_ausentes_caem_off(tmp_path):
    # Ausente = padrao de fabrica: tudo OFF (frentes 5/6).
    assert le_toggles(tmp_path) == PADRAO
    assert PADRAO['demo96_sem_entradas_forcadas'] is True  # bug 32
    assert PADRAO['kelly_gate_ativo'] is False


def test_toggles_json_invalido_cai_off(tmp_path):
    (tmp_path / 'config-local.json').write_text('{invalido', encoding='utf-8')
    assert le_toggles(tmp_path) == PADRAO


def test_toggles_tipo_errado_cai_off_no_item(tmp_path):
    (tmp_path / 'config-local.json').write_text(json.dumps({
        'demo96_sem_entradas_forcadas': 'sim',
        'demo96_vol_extrema_sombra': True}), encoding='utf-8')
    # Tipo errado na chave = padrao de fabrica dela (DESLIGADO).
    assert le_toggles(tmp_path) == {
        'demo96_sem_entradas_forcadas': True,
        'demo96_vol_extrema_sombra': True,
        'regra20_sombra_confianca_fraca': False,
        'kelly_gate_ativo': False}


def test_toggles_ligados(tmp_path):
    (tmp_path / 'config-local.json').write_text(json.dumps({
        'demo96_sem_entradas_forcadas': True,
        'demo96_vol_extrema_sombra': True,
        'regra20_sombra_confianca_fraca': True,
        'kelly_gate_ativo': True}), encoding='utf-8')
    assert le_toggles(tmp_path) == {chave: True for chave in CHAVES}


def test_diff_toggles_so_o_que_mudou():
    anterior = {chave: False for chave in CHAVES}
    atual = dict(anterior, demo96_vol_extrema_sombra=True)
    assert diff_toggles(anterior, atual) == {
        'demo96_vol_extrema_sombra': (False, True)}


def test_painel_recusa_host_fora_de_loopback():
    with pytest.raises(SystemExit):
        painel_readonly_main.main(['--host', '0.0.0.0', '--port', '8100'])


def test_config_local_recusa_host_fora_de_loopback():
    from engine.api import config_local
    from fastapi import FastAPI
    with pytest.raises(ValueError, match='host_fora_de_loopback'):
        config_local.add_rotas(FastAPI(), host='0.0.0.0')


def test_config_local_host_obrigatorio_sem_default():
    # Ordem registrada 03/12: sem default loopback - chamar sem host
    # NAO pode validar (TypeError de assinatura).
    from engine.api import config_local
    from fastapi import FastAPI
    with pytest.raises(TypeError):
        config_local.add_rotas(FastAPI())


def test_entry_recusa_0000_pelo_caminho_do_painel(monkeypatch):
    # Ordem registrada 03/12: o caminho REAL do entry (BIND_HOST do
    # painel -> create_app -> add_rotas) recusa 0.0.0.0.
    from engine.api import painel_readonly
    monkeypatch.setenv('OMNIDAYT_CONFIG_LOCAL', '1')
    monkeypatch.setattr(painel_readonly, 'BIND_HOST', '0.0.0.0')
    with pytest.raises(ValueError, match='host_fora_de_loopback'):
        painel_readonly.create_app()


def test_config_local_host_loopback_ok():
    from engine.api import config_local
    assert config_local.host_loopback('127.0.0.1') is True
    assert config_local.host_loopback('localhost') is True
    assert config_local.host_loopback('::1') is True
    assert config_local.host_loopback('0.0.0.0') is False
    assert config_local.host_loopback('192.168.0.10') is False


def test_faixa_vol_extrema_e_a_do_raiden():
    import math
    # Alias = limiar na granularidade do motor (M1), fonte unica
    # calibrada no percentil 99,9 real M15 (0,0022 em 900s).
    assert VOL_ALTA_LIMIAR == 0.0022 * math.sqrt(60 / 900)
    assert banda_vol_alta('volatile', None) is True
    assert banda_vol_alta(None, 0.0006) is True
    assert banda_vol_alta(None, 0.0005) is False
    assert banda_vol_alta(None, 0.0023, 900) is True
    assert banda_vol_alta(None, 0.0021, 900) is False
    assert banda_vol_alta(None, None) is False


def test_runner_journal_registra_mudanca_de_toggle(tmp_path):
    import sqlite3
    import scripts.aceite_1_live_demo as runner
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE journal (ts INTEGER, kind TEXT, payload TEXT)')
    runner._TOGGLES96_ESTADO['atual'] = None
    (tmp_path / 'config-local.json').write_text(json.dumps({
        'demo96_sem_entradas_forcadas': False,
        'demo96_vol_extrema_sombra': False}), encoding='utf-8')
    assert runner._toggles96_ciclo(conn, tmp_path, 100) == {
        **{chave: False for chave in CHAVES},
        'demo96_sem_entradas_forcadas': True}
    assert conn.execute('SELECT COUNT(*) FROM journal').fetchone()[0] == 0
    (tmp_path / 'config-local.json').write_text(json.dumps({
        'demo96_sem_entradas_forcadas': False,
        'demo96_vol_extrema_sombra': True}), encoding='utf-8')
    assert runner._toggles96_ciclo(conn, tmp_path, 200)[
        'demo96_vol_extrema_sombra'] is True
    rows = conn.execute(
        "SELECT kind, payload FROM journal").fetchall()
    assert len(rows) == 1
    assert rows[0][0] == 'ajustes_demo_toggle'
    payload = json.loads(rows[0][1])
    assert payload['quem'] == 'ajustes-local'
    assert payload['epoch'] == 200
    assert payload['de_para'] == {'demo96_vol_extrema_sombra': [False, True]}
    runner._TOGGLES96_ESTADO['atual'] = None


def test_runner_journal_falha_nunca_derruba(tmp_path):
    import sqlite3
    import scripts.aceite_1_live_demo as runner
    runner._TOGGLES96_ESTADO['atual'] = None
    (tmp_path / 'config-local.json').write_text(json.dumps({
        'demo96_sem_entradas_forcadas': True,
        'demo96_vol_extrema_sombra': True}), encoding='utf-8')
    runner._toggles96_ciclo(sqlite3.connect(':memory:'), tmp_path, 1)
    (tmp_path / 'config-local.json').write_text(json.dumps({
        'demo96_sem_entradas_forcadas': False,
        'demo96_vol_extrema_sombra': False}), encoding='utf-8')
    # conn sem a tabela journal: falha de registro NAO derruba o ciclo.
    # Bug 32: sem_forcadas segue True mesmo com False gravado.
    assert runner._toggles96_ciclo(
        sqlite3.connect(':memory:'), tmp_path, 2)[
        'demo96_sem_entradas_forcadas'] is True
    runner._TOGGLES96_ESTADO['atual'] = None


def test_runner_banda96_vol_extrai_do_contexts():
    import scripts.aceite_1_live_demo as runner
    assert runner._banda96_vol(None) is False
    assert runner._banda96_vol({}) is False
    assert runner._banda96_vol({'p': {'regime': 'volatile'}}) is True
    assert runner._banda96_vol(
        {'p': {'indicators': {'atr_14': 0.05}, 'close': 10.0}}) is True
    assert runner._banda96_vol(
        {'p': {'indicators': {'atr_14': 0.005}, 'close': 10.0}}) is False
    assert runner._banda96_vol(
        {'p': {'indicators': {'atr_14': 0.006}, 'close': 10.0}}) is True
    # Context M15 usa o limiar M15, nao o do M1.
    assert runner._banda96_vol(
        {'p': {'indicators': {'atr_14': 0.006}, 'close': 10.0,
               'granularity_s': 900}}) is False
    assert runner._banda96_vol({'p': {'regime': 'calm'}}) is False


def test_preferencias_aceitam_os_2_toggles():
    from engine.api import config_local
    assert config_local._CHAVES_PREFS[
        'demo96_sem_entradas_forcadas'] is bool
    assert config_local._CHAVES_PREFS['demo96_vol_extrema_sombra'] is bool
    assert config_local._PREFS_PADRAO[
        'demo96_sem_entradas_forcadas'] is True
    assert config_local._PREFS_PADRAO['demo96_vol_extrema_sombra'] is False
    assert config_local._CHAVES_PREFS['kelly_gate_ativo'] is bool
    assert config_local._PREFS_PADRAO['kelly_gate_ativo'] is False


def test_toggles_invalidos_avisa_sem_vazar_valor_bruto(tmp_path, caplog):
    fixture_privada = 'fixture-private-value'
    p = tmp_path / 'config-local.json'
    p.write_text(json.dumps({'demo96_sem_entradas_forcadas': fixture_privada,
                             'demo96_vol_extrema_sombra': True}), encoding='utf-8')
    assert le_toggles(tmp_path) == {'demo96_sem_entradas_forcadas': True,
                                    'demo96_vol_extrema_sombra': True,
                                    'regra20_sombra_confianca_fraca': False,
                                    'kelly_gate_ativo': False}
    assert 'demo96_sem_entradas_forcadas' in caplog.text
    assert fixture_privada not in caplog.text


def test_toggles_arquivo_ausente_silencioso_e_json_invalido_avisa(tmp_path, caplog):
    assert le_toggles(tmp_path) == PADRAO
    assert not caplog.records
    (tmp_path / 'config-local.json').write_text('{fixture-private-value', encoding='utf-8')
    assert le_toggles(tmp_path) == PADRAO
    assert 'json_invalido' in caplog.text
    assert 'fixture-private-value' not in caplog.text



def test_flag_de_diagnostico_off_nao_altera_toggles(tmp_path, caplog, monkeypatch):
    p = tmp_path / 'config-local.json'
    p.write_text(json.dumps({'demo96_sem_entradas_forcadas': 'invalido',
                             'demo96_vol_extrema_sombra': True,
                             'chave-externa-ignorada': 'dado-privado'}), encoding='utf-8')
    esperado = {'demo96_sem_entradas_forcadas': True,
                'demo96_vol_extrema_sombra': True,
                'regra20_sombra_confianca_fraca': False,
                'kelly_gate_ativo': False}
    monkeypatch.setenv('ODT_FLAG_ITEM21_TOGGLE_DIAG', '0')
    assert le_toggles(tmp_path) == esperado
    assert not caplog.records
    monkeypatch.delenv('ODT_FLAG_ITEM21_TOGGLE_DIAG')
    assert le_toggles(tmp_path) == esperado
    assert [r.getMessage() for r in caplog.records] == [
        'ajustes_demo: booleano_invalido chave=demo96_sem_entradas_forcadas']
