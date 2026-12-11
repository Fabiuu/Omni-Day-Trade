"""A/B do peso de regime no seletor do loop, sem rede ou código de produção."""
import sqlite3
from contextlib import closing

import pytest

from engine.agents import directional_selection
from tests import test_aceite1_fixes_driver as fx
from tests import test_fiacao_item17_peso_regime_runner as hist


@pytest.mark.asyncio
async def test_regime_com_evidencia_chega_ao_seletor(tmp_path, monkeypatch, capsys):
    borda = 1000800
    contexto_original = fx.dry._fake_contexts
    selecionar = directional_selection.select
    politica_original = fx.runner._policy_weights_selecao
    pesos = {}
    for regime in ('sideways', 'trend'):
        raiz = tmp_path / regime
        work = raiz / 'work'
        work.mkdir(parents=True)
        with monkeypatch.context() as local:
            with local.context() as writer:
                hist._grava_votos_pelo_runner(work, writer, 35)

            def contexto(agents, feeds):
                resultado = contexto_original(agents, feeds)
                for per in resultado.values():
                    if 'regime' in per:
                        per['regime'] = regime
                return resultado

            vistos = []

            def observar(*args, **kwargs):
                if kwargs.get('eligible_symbols') == frozenset({'frxEURUSD'}):
                    vistos.append(dict(kwargs['policy_weights']))
                return selecionar(*args, **kwargs)

            local.setenv('ODT_MULTI_PAR', '0')
            local.setenv('ODT_APRENDIZADO_LLM', '1')
            local.setattr(fx.dry, '_fake_contexts', contexto)

            async def sem_preparo_llm(*args, **kwargs):
                return None

            # A sonda mede os pesos do journal, nao o cache de contexto do LLM.
            local.setattr(fx.runner, '_injeta_memoria_off_thread', sem_preparo_llm)

            def politica_base(*args, **kwargs):
                # Historico sintetico apos o drain, que nao e parte deste teste.
                with closing(hist._journal(raiz, 35)) as origem, closing(
                    sqlite3.connect(raiz / 'a.sqlite')
                ) as destino:
                    for tabela in ('signals', 'decisions', 'order_intents'):
                        dados = origem.execute(f'SELECT * FROM {tabela}')
                        colunas = ','.join(d[0] for d in dados.description)
                        marcas = ','.join('?' for _ in dados.description)
                        destino.executemany(
                            f'INSERT INTO {tabela} ({colunas}) VALUES ({marcas})', dados)
                    destino.commit()
                base, versao = politica_original(*args, **kwargs)
                pesos_fixos = tuple(
                    (agente, '0.8' if agente == 'analyst_technical' else '1')
                    for agente, _ in base
                )
                return pesos_fixos, versao

            local.setattr(fx.runner, '_policy_weights_selecao', politica_base)
            local.setattr(directional_selection, 'select', observar)
            feeds = {s: fx._BatchFeed([borda - 120], last_rx=borda - 33)
                     for s in fx.runner.PAIRS}
            rc, envios, out = await fx._run_opcao_b(
                raiz, local, capsys, feeds=feeds,
                rx_schedule=(borda - 33, borda - 3, borda + 2, borda + 32),
                extra_argv=('--symbols', 'frxEURUSD'), stop_at_clock=borda + 120)
        assert (rc, out['status']) == (4, 'stopped_by_owner'), out
        assert len(envios) == 1 and borda <= envios[0] < borda + 2
        assert len(vistos) == 1, vistos
        pesos[regime] = vistos[0]

    assert set(pesos['sideways']) == set(pesos['trend'])
    assert {a: p for a, p in pesos['sideways'].items() if a != 'analyst_technical'} == {
        a: p for a, p in pesos['trend'].items() if a != 'analyst_technical'
    }
    assert pesos['trend']['analyst_news'] == '1'
    assert pesos['sideways']['analyst_technical'] == '1.1314', pesos
    assert pesos['trend']['analyst_technical'] == '1.6', pesos
