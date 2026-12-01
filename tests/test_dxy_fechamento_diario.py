"""DXY diario primario (fechamento do DXY aprox do feed) no score risk-on/off:
corte fim do dia UTC, persistencia, fail-closed e fallback FRED < 3 dias."""
import datetime as dt
import json

from engine.data import stooq_fng as sf
from engine.data import saude_fontes as saude

PARES = tuple(sf._DXY_EXP)


def _ep(dia, h, m=0):
    return dt.datetime(2026, 11, dia, h, m, tzinfo=dt.timezone.utc).timestamp()


def _series(t0, base=1.0, n=200):
    return {s: [(t0 - n + i, base) for i in range(n)] for s in PARES}


def _grava(wr, dia, h, base=1.0):
    t = _ep(dia, h)
    return sf.dxy_fechamento_registra(wr, _series(t - 1, base), t - 1)


def test_ultima_amostra_do_dia_utc_vence_ate_23h59(tmp_path):
    assert _grava(tmp_path, 10, 12, 1.00)
    assert _grava(tmp_path, 10, 23, 1.10)  # 22:59 UTC ainda e o dia 10
    f = sf.dxy_fechamentos(tmp_path)
    assert len(f) == 1
    assert abs(f[0] - sf._dxy_de({s: 1.10 for s in PARES})) < 1e-2
    assert _grava(tmp_path, 11, 2, 1.20)  # dia seguinte = outro fechamento
    assert len(sf.dxy_fechamentos(tmp_path)) == 2


def test_dia_sem_par_fresco_nao_ganha_fechamento(tmp_path):
    t = _ep(11, 12)
    velho = _series(t - 600)  # pares velhos (>10 s)
    assert not sf.dxy_fechamento_registra(tmp_path, velho, t)
    assert sf.dxy_fechamentos(tmp_path) == []


def test_persiste_em_reinicio_e_limita_a_10(tmp_path):
    for d in range(1, 14):
        _grava(tmp_path, d, 12, 1.0 + d * 0.01)
    f = sf.dxy_fechamentos(tmp_path)  # releitura do disco = reinicio
    assert len(f) == 10


def test_sem_6_fechamentos_dxy_fora_do_score_fail_closed(tmp_path):
    for d in range(1, 6):
        _grava(tmp_path, d, 12, 1.0 + d * 0.01)
    nulo = lambda url: None
    nulo.somente_cache = True
    assert 'DXY' not in sf.stooq_indices_vies(tmp_path, fetch_fn=nulo)


def test_com_6_fechamentos_dxy_entra_invertido(tmp_path):
    for d in range(1, 8):
        _grava(tmp_path, d, 12, 1.0 + d * 0.05)  # cotacoes sobem: DXY aprox CAI
    nulo = lambda url: None
    nulo.somente_cache = True
    vies = sf.stooq_indices_vies(tmp_path, fetch_fn=nulo)
    assert vies.get('DXY') in (-1, 0, 1)
    sc = sf.risk_on_score(tmp_path, fetch_fn=nulo)
    # so o DXY tem dado: DXY caindo (vies -1) = risk-on (score +1, invertido)
    assert vies['DXY'] == -1 and sc == 1.0


def test_fallback_fred_so_com_dado_menor_que_3_dias(tmp_path):
    def csv(ult):
        base = dt.date.fromisoformat(ult)
        linhas = ['observation_date,DTWEXBGS']
        for i in range(8):
            d = base - dt.timedelta(days=7 - i)
            linhas.append('%s,%.4f' % (d, 120 + i))
        return '\n'.join(linhas).encode()
    agora = _ep(28, 12)
    fresco = lambda url: csv('2026-11-27') if 'DTWEXBGS' in url else None
    assert sf.serie_diaria(tmp_path, 'DXY', agora=agora, fetch_fn=fresco)
    velho_dir = tmp_path / 'v'
    velho = lambda url: csv('2026-11-20') if 'DTWEXBGS' in url else None
    assert sf.serie_diaria(velho_dir, 'DXY', agora=agora, fetch_fn=velho) is None


def test_saude_diario_separada_da_ao_vivo(tmp_path):
    fresco = lambda url: b'observation_date,DTWEXBGS\n2026-11-27,123.0\n'
    sf.serie_diaria(tmp_path, 'DXY', agora=_ep(28, 12), fetch_fn=fresco)
    doc = json.loads((tmp_path / 'saude-fontes' / 'saude_fontes.json').read_text())
    assert 'dxy_diario' in doc and 'dxy' not in doc
    assert 'dxy_diario' in saude.FONTES_PAINEL


def _candles(dias, base=1.0, ate=None):
    out = {}
    for s in PARES:
        out[s] = [(dt.datetime(2026, 11, d, tzinfo=dt.timezone.utc).timestamp(),
                   base + d * 0.01) for d in dias]
    return out


def test_semente_deriv_5_fechamentos_passados_e_dxy_entra_no_score(tmp_path):
    agora = _ep(10, 12)
    n = sf.dxy_seed_deriv(tmp_path, _candles(range(3, 11)), agora)  # dia 10 = aberto
    assert n == 7
    f = sf.dxy_fechamentos(tmp_path)
    assert len(f) == 7  # dia 10 (candle aberto) descartado
    nulo = lambda url: None
    nulo.somente_cache = True
    assert 'DXY' in sf.stooq_indices_vies(tmp_path, fetch_fn=nulo)


def test_semente_so_com_os_5_pares(tmp_path):
    c = _candles(range(3, 10))
    c.pop('frxUSDCHF')
    assert sf.dxy_seed_deriv(tmp_path, c, _ep(10, 12)) == 0
    assert sf.dxy_fechamentos(tmp_path) == []


def test_falha_do_ticks_history_cai_no_6o_dia(tmp_path):
    assert sf.dxy_seed_deriv(tmp_path, {}, _ep(10, 12)) == 0
    assert sf.dxy_seed_deriv(tmp_path, None, _ep(10, 12)) == 0
    nulo = lambda url: None
    nulo.somente_cache = True
    assert 'DXY' not in sf.stooq_indices_vies(tmp_path, fetch_fn=nulo)


def test_semente_e_fixa_e_fechamento_real_vence(tmp_path):
    agora = _ep(10, 12)
    assert sf.dxy_seed_deriv(tmp_path, _candles(range(3, 10)), agora) == 7
    assert sf.dxy_seed_deriv(tmp_path, _candles(range(3, 10), base=5.0), agora) == 0
    antes = sf.dxy_fechamentos(tmp_path)
    assert _grava(tmp_path, 9, 12, 3.0)  # real do dia 9 vence a semente do dia 9
    depois = sf.dxy_fechamentos(tmp_path)
    assert len(depois) == len(antes) and depois != antes


import asyncio
import types


class _Cli:
    def __init__(self, modo='ok'):
        self.modo = modo
        self.fechado = False

    async def connect(self):
        if self.modo == 'falha_conexao':
            raise RuntimeError('ws')

    async def get_ticks_history(self, sym, gran, count):
        assert gran == 86400
        if self.modo == 'travado':
            await asyncio.sleep(10)
        if self.modo == 'vazio':
            return []
        return [types.SimpleNamespace(epoch=int(dt.datetime(2026, 11, d,
                tzinfo=dt.timezone.utc).timestamp()), close=1.0 + d * 0.01)
                for d in range(3, 11)]

    async def close(self):
        self.fechado = True


def _roda(tmp_path, modo, **kw):
    cli = _Cli(modo)
    r = asyncio.run(sf.dxy_semente_deriv(
        tmp_path, client_factory=lambda: cli, now=_ep(10, 12), **kw))
    return r, cli


def test_semente_ligacao_ok(tmp_path):
    r, cli = _roda(tmp_path, 'ok')
    assert r == 'ok' and cli.fechado
    assert len(sf.dxy_fechamentos(tmp_path)) == 7


def test_semente_nao_busca_se_ja_tem_6(tmp_path):
    for d in range(1, 8):
        _grava(tmp_path, d, 12, 1.0 + d * 0.05)
    r, cli = _roda(tmp_path, 'falha_conexao')
    assert r == 'ja_tem'


def test_semente_timeout_nao_levanta_nem_semeia(tmp_path):
    r, cli = _roda(tmp_path, 'travado', timeout_s=0.2)
    assert r == 'falha' and sf.dxy_fechamentos(tmp_path) == []


def test_semente_falha_de_conexao_e_vazio(tmp_path):
    assert _roda(tmp_path, 'falha_conexao')[0] == 'falha'
    assert _roda(tmp_path, 'vazio')[0] == 'vazio'
    assert sf.dxy_fechamentos(tmp_path) == []


def test_tarefa_de_fundo_espera_antes_e_respeita_stop_e_env(tmp_path, monkeypatch):
    import scripts.aceite_1_live_demo as ac
    stop = {'stop': True}
    r = asyncio.run(ac._dxy_semente_fundo(tmp_path, stop, espera_s=5.0,
                                          sleep=lambda s: asyncio.sleep(0)))
    assert r is None  # stop antes de buscar: nada no caminho de subida
    monkeypatch.delenv('ODT_DXY_SEMENTE', raising=False)  # default OFF
    assert asyncio.run(ac._dxy_semente_fundo(tmp_path, {}, espera_s=0.0)) is None
    monkeypatch.setenv('ODT_DXY_SEMENTE', '1')
    chamado = []

    async def fake(wr, **k):
        chamado.append(wr)
        return 'ok'
    monkeypatch.setattr(sf, 'dxy_semente_deriv', fake)
    assert asyncio.run(ac._dxy_semente_fundo(tmp_path, {}, espera_s=0.0)) == 'ok'
    assert chamado == [tmp_path]
