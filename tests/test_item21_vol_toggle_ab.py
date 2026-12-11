"""A/B offline do toggle de sombra em volatilidade extrema no DEMO 96."""
import json
import sqlite3
from contextlib import closing

import pytest

from tests import test_aceite1_fixes_driver as fx


@pytest.mark.asyncio
async def test_volatilidade_extrema_so_vira_sombra_com_toggle_on(
    tmp_path, monkeypatch, capsys,
):
    borda = 1000800
    contexto_original = fx.dry._fake_contexts

    def contexto_volatil(agents, feeds, **kwargs):
        contextos = contexto_original(agents, feeds)
        for contexto in contextos.values():
            contexto['indicators'] = {**contexto.get('indicators', {}), 'atr_14': 0.012}
            contexto['close'] = 1.1
            contexto['regime'] = 'volatile'
        return contextos

    resultados = {}
    for caso in ('default', 'on'):
        raiz = tmp_path / caso
        work = raiz / 'work'
        work.mkdir(parents=True)
        if caso == 'on':
            (work / 'config-local.json').write_text(
                json.dumps({'demo96_vol_extrema_sombra': True}), encoding='utf-8')
        with monkeypatch.context() as local:
            local.setenv('ODT_MULTI_PAR', '0')
            local.setattr(fx.dry, '_fake_contexts', contexto_volatil)
            local.setattr(fx.runner, '_TOGGLES96_ESTADO', {'atual': None})
            feeds = {s: fx._BatchFeed([borda - 120], last_rx=borda - 33)
                     for s in fx.runner.PAIRS}
            rc, envios, saida = await fx._run_opcao_b(
                raiz, local, capsys, feeds=feeds,
                rx_schedule=(borda - 33, borda - 3, borda + 2, borda + 32),
                extra_argv=('--perfil-demo-96', '--symbols', 'frxEURUSD'),
                stop_at_clock=borda + 120)
        assert (rc, saida['status']) == (4, 'stopped_by_owner')
        linhas = [json.loads(linha) for linha in
                  (work / 'cycle-log.jsonl').read_text(encoding='utf-8').splitlines()]
        uri = (raiz / 'a.sqlite').as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as banco:
            intents = banco.execute('SELECT COUNT(*) FROM order_intents').fetchone()[0]
        resultados[caso] = {
            'envios': envios,
            'intents': intents,
            'sombra': [(r['symbol'], r['direction']) for r in linhas
                       if r.get('gate_reason') == 'vol_extrema_sombra'],
            'despacho': [(r['symbol'], r['direction'], r['ts_epoch']) for r in linhas
                         if r.get('gate_reason') == 'dispatch_validated'],
        }

    padrao, ligado = resultados['default'], resultados['on']
    assert padrao['intents'] == 1 and padrao['sombra'] == []
    assert len(padrao['envios']) == 1 and borda <= padrao['envios'][0] < borda + 2
    assert padrao['despacho'] == [('frxEURUSD', 'CALL', borda)]
    assert ligado == {'envios': [], 'intents': 0, 'sombra': [('frxEURUSD', 'CALL')],
                       'despacho': []}
