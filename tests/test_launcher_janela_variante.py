"""Janela/teto por variante do launcher continuo (opt-in): sem corte o
comportamento e o de antes; com corte nenhuma borda alvo depois dele
spawna, o --max-minutes do episodio nunca passa do corte, contrato
aberto alem de alvo+900+300 vira ANOMALIA visivel sem matar nada, e o
perfil de feed (feed-fallback-par) e logado na partida."""
import json
import threading
import time

import pytest

from scripts.launcher_demo_continuo import (
    _ANOMALIA_ARQ, _vigia_espera, max_minutes_do_episodio, perfil_feed,
    resolve_corte)
from tests.test_launcher_demo_continuo import (Relogio, SpawnFalso, _cfg,
                                               _loop)


def _eventos(work):
    arq = work / 'launcher-continuo.jsonl'
    return [json.loads(x) for x in arq.read_text().splitlines()]


def test_resolve_corte_min_e_fuso_obrigatorio():
    assert resolve_corte(1000.0, None, None) is None
    assert resolve_corte(1000.0, 10, None) == 1600.0
    assert resolve_corte(1000.0, 10, 1200.0) == 1200.0
    iso = '2026-11-30T01:00:00-03:00'
    assert resolve_corte(0.0, None, iso) == 1796011200.0
    with pytest.raises(ValueError):
        resolve_corte(0.0, None, '2026-11-30T01:00:00')
    with pytest.raises(ValueError):
        resolve_corte(0.0, 0, None)
    with pytest.raises(ValueError):
        resolve_corte(0.0, 1441, None)


def test_max_minutes_do_episodio_limitado_pelo_corte(tmp_path):
    cfg = _cfg(tmp_path)
    assert max_minutes_do_episodio(cfg, None, 0.0) == 30
    # floor((600-120)/60) = 8 (folga de bootstrap, arredonda p/ baixo)
    assert max_minutes_do_episodio(cfg, 600.0, 0.0) == 8
    # faltando 1 s ou menos que 1 min + folga: nao spawna (None)
    assert max_minutes_do_episodio(cfg, 1.0, 0.0) is None
    assert max_minutes_do_episodio(cfg, 179.0, 0.0) is None
    assert max_minutes_do_episodio(cfg, 180.0, 0.0) == 1
    assert max_minutes_do_episodio(cfg, 99999.0, 0.0) == 30


def test_sem_corte_nao_loga_corte_e_nao_limita(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    vistos = []

    def spawn(c, borda):
        vistos.append(c.max_minutes)
        if len(vistos) >= 2:
            (work / 'STOP_DONO').touch()
        return type('RC', (), {'returncode': 0})()
    d, _ = _loop(cfg, rel, spawn)
    assert d == 'stop' and vistos == [30, 30]
    ev = _eventos(work)
    pf = [e for e in ev if e['evento'] == 'perfil_feed'][0]
    assert pf['corte_epoch'] is None and pf['feed_fallback_par'] is True


def test_corte_bloqueia_borda_alvo_depois_do_corte(tmp_path):
    t0 = 1_000_000.0
    corte_min = 40  # cabe a borda +1 e +2, nao a +3
    cfg = _cfg(tmp_path, janela_variante_min=corte_min)
    work = tmp_path / 'work'
    rel = Relogio(t0)
    spawn = SpawnFalso(rel)
    d, det = _loop(cfg, rel, spawn)
    assert (d, det) == ('corte_variante', [])
    corte = t0 + corte_min * 60
    assert spawn.chamadas
    assert all(b <= corte for b, _ in spawn.chamadas)
    ev = _eventos(work)
    ult = ev[-1]
    assert ult['evento'] == 'corte_variante' and ult['borda_alvo'] > corte


def test_episodio_ativo_recebe_max_minutes_ate_o_corte(tmp_path):
    t0 = 1_000_000.0
    cfg = _cfg(tmp_path, janela_variante_min=40)
    rel = Relogio(t0)
    vistos = []

    def spawn(c, borda):
        vistos.append((c.max_minutes, borda))
        return type('RC', (), {'returncode': 0})()
    _loop(cfg, rel, spawn)
    corte = t0 + 40 * 60
    for mm, _b in vistos:
        assert 1 <= mm <= 30
    assert vistos and vistos[0][0] <= 30
    assert cfg.max_minutes == 30  # cfg original intacto


def test_deadline_abs_epoch_vale_e_default_none(tmp_path):
    t0 = 1_000_000.0
    cfg = _cfg(tmp_path, deadline_abs_epoch=t0 + 100.0)
    rel = Relogio(t0)
    spawn = SpawnFalso(rel)
    d, _ = _loop(cfg, rel, spawn)
    assert d == 'corte_variante' and spawn.chamadas == []


def test_vigia_registra_anomalia_sem_matar(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    t = [100.0]
    fim, _disp = _vigia_espera(cfg, 150.0, lambda: t[0], passo_s=0.01)
    time.sleep(0.05)
    assert not (work / _ANOMALIA_ARQ).exists()
    t[0] = 151.0
    for _ in range(100):
        if (work / _ANOMALIA_ARQ).exists():
            break
        time.sleep(0.02)
    fim.set()
    assert (work / _ANOMALIA_ARQ).exists()
    assert _eventos(work)[-1]['evento'] == 'anomalia_espera_contrato'


def test_vigia_cancelado_nao_registra(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    t = [100.0]
    fim, _disp = _vigia_espera(cfg, 150.0, lambda: t[0], passo_s=0.01)
    fim.set()
    t[0] = 999.0
    time.sleep(0.1)
    assert not (work / _ANOMALIA_ARQ).exists()


def test_perfil_feed_loga_feed_fallback_par_e_sem_segredo(tmp_path):
    cfg = _cfg(tmp_path)
    pf = perfil_feed(cfg)
    assert pf['feed_fallback_par'] is True
    assert pf['universo_forex_25'] is True
    assert 'pin' not in json.dumps(pf).lower()
    assert cfg.pin not in json.dumps(pf)


def test_borda_exatamente_no_corte_nao_spawna(tmp_path):
    t0 = 1_000_000.0
    alvo = (int(t0 // 900) + 1) * 900
    cfg = _cfg(tmp_path, deadline_abs_epoch=float(alvo))
    rel = Relogio(t0)
    spawn = SpawnFalso(rel)
    d, _ = _loop(cfg, rel, spawn)
    assert d == 'corte_variante' and spawn.chamadas == []


def test_sem_minuto_viavel_nao_spawna(tmp_path):
    t0 = 1_000_000.0
    alvo = (int(t0 // 900) + 1) * 900
    cfg = _cfg(tmp_path, deadline_abs_epoch=float(alvo) + 1.0)
    rel = Relogio(alvo - 60.0)
    spawn = SpawnFalso(rel)
    d, _ = _loop(cfg, rel, spawn)
    assert d == 'corte_variante' and spawn.chamadas == []
    assert _eventos(tmp_path / 'work')[-1].get('motivo') == \
        'sem_minuto_viavel'


def test_spawn_recebe_corte_epoch_e_max_minutes_floor(tmp_path):
    t0 = 1_000_000.0
    cfg = _cfg(tmp_path, janela_variante_min=600)
    rel = Relogio(t0)
    vistos = []

    def spawn(c, borda):
        vistos.append((c.max_minutes, c.corte_epoch))
        return type('RC', (), {'returncode': 0})()
    _loop(cfg, rel, spawn)
    assert vistos and all(mm == 30 for mm, _ in vistos[:1])
    assert all(ce == t0 + 600 * 60 for _, ce in vistos)
    assert cfg.corte_epoch is None


def test_anomalia_encerra_sem_novo_spawn(tmp_path, monkeypatch):
    import scripts.launcher_demo_continuo as L
    monkeypatch.setattr(L, '_PASSO_VIGIA_S', 0.01)
    t0 = 1_000_000.0
    cfg = _cfg(tmp_path, janela_variante_min=600)
    rel = Relogio(t0)
    chamadas = []

    def spawn(c, borda):
        chamadas.append(borda)
        rel.t[0] = t0 + 600 * 60 + 900 + 300 + 5
        for _ in range(1000):
            if (tmp_path / 'work' / _ANOMALIA_ARQ).exists():
                break
            time.sleep(0.02)
        return type('RC', (), {'returncode': 0})()
    d, _ = _loop(cfg, rel, spawn)
    assert d == 'anomalia_espera_contrato' and len(chamadas) == 1
    assert (tmp_path / 'work' / _ANOMALIA_ARQ).exists()


def test_vigia_por_posicao_dispara_antes_do_global(tmp_path):
    cfg = _cfg(tmp_path)
    t = [100.0]
    fim, disp = _vigia_espera(cfg, 10_000.0, lambda: t[0], passo_s=0.01,
                              posicoes=lambda: [150.0])
    time.sleep(0.05)
    assert not disp.is_set()
    t[0] = 151.0
    for _ in range(200):
        if disp.is_set():
            break
        time.sleep(0.02)
    fim.set()
    assert disp.is_set()
    # a thread do vigia sinaliza ANTES de gravar a trilha (disparou.set() ->
    # _registra): espera limitada pela linha em vez de ler no mesmo instante
    # (flake sob xdist: FileNotFoundError/IndexError no worker em carga)
    for _ in range(200):
        try:
            ev = _eventos(tmp_path / 'work')
        except FileNotFoundError:
            ev = []
        if ev:
            break
        time.sleep(0.02)
    assert _eventos(tmp_path / 'work')[-1]['por_posicao'] is True


def test_posicao_dentro_do_prazo_nao_dispara(tmp_path):
    cfg = _cfg(tmp_path)
    t = [100.0]
    fim, disp = _vigia_espera(cfg, 10_000.0, lambda: t[0], passo_s=0.01,
                              posicoes=lambda: [100.0 + 1200.0])
    t[0] = 1000.0  # >1o episodio+1200 mas < prazo da 2a posicao
    time.sleep(0.1)
    fim.set()
    assert not disp.is_set()


def test_prazos_posicoes_abertas_le_db_somente_leitura(tmp_path):
    import sqlite3
    from scripts.launcher_demo_continuo import prazos_posicoes_abertas
    db = tmp_path / 'p.sqlite'
    c = sqlite3.connect(str(db))
    c.execute('CREATE TABLE order_intents (state TEXT, contract_id TEXT,'
              ' created_ms INTEGER)')
    c.executemany('INSERT INTO order_intents VALUES (?,?,?)', [
        ('bought_unrecorded', 'c1', 1_000_000_000),
        ('bought_unrecorded', 'c2', 1_000_500_000),
        ('settled', 'c3', 1_000_100_000),
        ('bought_unrecorded', None, 1_000_200_000),
        ('bought_unrecorded', 'c0', 900_000_000)])
    c.commit()
    c.close()
    assert prazos_posicoes_abertas(str(db), 1_000_000) == [
        1_000_000.0 + 1200.0, 1_000_500.0 + 1200.0]
    assert prazos_posicoes_abertas(str(tmp_path / 'nao.sqlite'), 0) == []
