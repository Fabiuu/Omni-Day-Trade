# v22n (decisão registrada): sync de relogio pela hora do SERVIDOR Deriv —
# offset medido no ponto medio, recalculo periodico, offset logado,
# janela de 5s e bordas do ciclo usam o relogio corrigido. Testes NOVOS
# com fonte de tempo FAKE (sem rede, sem sessao).
import asyncio
import json

import pytest

import scripts.aceite_1_live_demo as runner


def _relogio(servidor=1_000_000, local=999_990.0):
    estado = {'local': local, 'mono': 0.0}

    async def medidor():
        return servidor

    rel = runner._RelogioDeriv(medidor, utc=lambda: estado['local'],
                               monotonic=lambda: estado['mono'])
    return rel, estado


def test_offset_no_ponto_medio_descarta_meia_latencia():
    rel, _ = _relogio()
    ok = asyncio.run(rel.medir())
    assert ok is True
    # local parado: t0 == t1 -> offset = servidor - local
    assert rel.offset_s == 10.0
    assert rel.utc_corrigido() == 1_000_000.0


def test_sem_medida_offset_zero_e_relogio_local_intacto():
    rel, _ = _relogio()
    assert rel.offset_s == 0.0
    assert rel.utc_corrigido() == 999_990.0


def test_falha_na_medida_mantem_ultimo_offset_e_nao_derruba():
    rel, _ = _relogio()
    assert asyncio.run(rel.medir()) is True
    offset_bom = rel.offset_s

    async def medidor_quebrado():
        raise ConnectionError('ws morto')

    rel._medidor = medidor_quebrado
    assert asyncio.run(rel.medir()) is False
    assert rel.offset_s == offset_bom
    assert rel.medidas == 1


def test_medida_nao_inteira_rejeitada():
    async def medidor_ruim():
        return '1000000'  # str NAO e epoch

    rel = runner._RelogioDeriv(medidor_ruim, utc=lambda: 1.0,
                               monotonic=lambda: 0.0)
    assert asyncio.run(rel.medir()) is False
    assert rel.offset_s == 0.0


def test_recalculo_periodico_por_relogio_monotonico():
    rel, estado = _relogio()
    assert asyncio.run(rel.medir_se_vencido()) is True   # 1a medida
    assert asyncio.run(rel.medir_se_vencido()) is False  # fresco: pula
    estado['mono'] = runner._RelogioDeriv.RECALC_S
    assert asyncio.run(rel.medir_se_vencido()) is True   # venceu: remede
    assert rel.medidas == 2


def test_offset_logado_a_cada_medida():
    rel, _ = _relogio()
    saidas = []
    asyncio.run(rel.medir(log=saidas.append))
    obj = json.loads(saidas[0])
    assert obj == {'clock_sync': 'offset_s', 'offset_s': 10.0}


def test_medidor_nao_chamavel_rejeitado():
    with pytest.raises(ValueError):
        runner._RelogioDeriv(None, utc=lambda: 0.0, monotonic=lambda: 0.0)


def test_offset_inicial_reusa_handshake_sem_leitura_extra():
    # v22n wiring (decisão registrada): offset_inicial (ex.: server_offset_s
    # do handshake do feed) vale de imediato e o recalculo respeita os
    # 300s monotonicos ANTES de chamar o medidor.
    estado = {'local': 999_990.0, 'mono': 0.0}
    chamadas = []

    async def medidor():
        chamadas.append(1)
        return 1_000_005

    rel = runner._RelogioDeriv(medidor, utc=lambda: estado['local'],
                               monotonic=lambda: estado['mono'],
                               offset_inicial=8.5)
    assert rel.utc_corrigido() == 999_998.5
    ok = asyncio.run(rel.medir_se_vencido())
    assert ok is False and chamadas == []          # vencido so em 300s
    estado['mono'] = 300.0
    ok = asyncio.run(rel.medir_se_vencido())
    assert ok is True and chamadas == [1]
    assert rel.offset_s == 15.0                    # recalculou


def test_wiring_atras_da_flag_e_bordas_no_relogio_corrigido():
    # Wiring (decisão registrada): --clock-sync default OFF (legado); bordas
    # (entry_s), wait_s, janelas E-55/E-5s e o smoke usam utc_borda;
    # o relogio so e criado com a flag; recalculo por iteracao.
    import inspect
    src = inspect.getsource(runner)
    assert "parser.add_argument('--clock-sync', action='store_true')" \
        in src
    assert 'if args.clock_sync:' in src
    assert 'utc_borda = relogio.utc_corrigido if relogio is not None' \
        ' else utc' in src
    assert src.count('utc_borda()') >= 6
    assert 'entry_s = (math.floor(utc_borda() / DURATION_S)' in src
    # v22x36h (74f95f18): ENTRY_WINDOW_S virou _janela_entrada (90 com
    # --universo-forex-25; sem a flag = ENTRY_WINDOW_S, legado). A espera
    # segue calculada no relogio corrigido (utc_borda).
    assert 'wait_s = entry_s - _janela_entrada - utc_borda()' in src
    # v22x4 hotfix 9b (decisão registrada; pin pre-aprovado Driver 03:28):
    # espera do close 5s->ate 20s no perfil DEMO 96; demais 5s intacto.
    # v22x37a (5f8098e9): com DEMO 96 + universo 25 o teto encurta para
    # E-45s; DEMO 96 sem a flag segue E-40 e os demais perfis E-55
    # (limites legados intactos, so uma ramificacao nova antes).
    assert "_limite_close = (entry_s - 45" in src
    assert 'else (entry_s - 40' in src
    assert 'else entry_s - 55))' in src
    assert 'if utc_borda() >= _limite_close:' in src
    assert 'if utc_borda() > entry_s - 5:' in src
    assert 'await relogio.medir_se_vencido(' in src
    # offset inicial reusa o server_offset_s do handshake do feed
    assert "'server_offset_s'" in src and 'offset_inicial=_off0' in src
    # medidor pela leitura allowlisted {'time':1}
    assert 'await session._time_message()' in src


def test_perfil_do_ensaio_passa_a_flag():
    # decisão registrada: o sync de relogio fica ON no perfil do ensaio de
    # domingo — o controlador do ensaio 3 passa --clock-sync ao runner.
    from pathlib import Path
    ensaio3 = (Path(__file__).resolve().parent.parent / 'ops'
               / 'controlador_ensaio3.ps1')
    src = ensaio3.read_text(encoding='utf-8-sig')
    linha = [l for l in src.splitlines() if 'RunnerExtraArgs =' in l
             and '--feed-tick-log' in l]
    assert len(linha) == 1
    assert "'--clock-sync'" in linha[0]
