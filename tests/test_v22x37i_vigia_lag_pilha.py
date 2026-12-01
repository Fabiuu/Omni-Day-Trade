"""v22x37i: pilha (funcao:arquivo:linha) quando o loop para > limiar."""
import asyncio
import json
import time

import scripts.aceite_1_live_demo as runner


def test_pilha_so_funcao_arquivo_linha_sem_texto():
    import sys
    pil = runner._pilha_main_sem_texto(sys._getframe())
    assert pil and pil[0].startswith('test_pilha_so_funcao_arquivo_linha')
    assert all(p.count(':') == 2 for p in pil)


def test_vigia_grava_pilha_quando_loop_bloqueia(tmp_path):
    async def go():
        loop = asyncio.get_running_loop()
        para = runner._inicia_vigia_lag(tmp_path, loop, limiar_s=0.4,
                                        passo_s=0.1)
        await asyncio.sleep(0.3)
        time.sleep(1.2)  # bloqueio sincrono do loop
        await asyncio.sleep(0.3)
        para()
    asyncio.run(go())
    linhas = [json.loads(x) for x in
              (tmp_path / 'telemetria.jsonl').read_text().splitlines()]
    assert len(linhas) == 1  # UMA vez por episodio
    r = linhas[0]
    assert r['type'] == 'LAG_PILHA' and r['lag_s'] >= 0.4
    assert any('go' in p for p in r['pilha'])
    assert set(r) == {'type', 'ts_epoch', 'pid', 'lag_s', 'pilha',
                      'pilha_externa'}


def test_sem_bloqueio_nao_grava(tmp_path):
    async def go():
        para = runner._inicia_vigia_lag(
            tmp_path, asyncio.get_running_loop(), limiar_s=0.5,
            passo_s=0.1)
        await asyncio.sleep(0.8)
        para()
    asyncio.run(go())
    assert not (tmp_path / 'telemetria.jsonl').exists()


def test_vigia_so_com_relogio_real_nao_afeta_testes_injetados():
    src = open(runner.__file__, encoding='utf-8').read()
    assert 'if sleep is asyncio.sleep and monotonic is time.monotonic:' in src
