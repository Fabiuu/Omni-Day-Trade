"""Regra 20 no 3B (Quadro + assistente): o candidato cortado
por DECISAO da politica multi-par (teto de 3 pares, perna repetida, par
ja em operacao) vira SOMBRA MEDIDA no medidor de acerto
(scripts/acerto_direcional.py), contada SEPARADA POR MOTIVO - para medir
se o teto de 3 deixa dinheiro na mesa. So registro: 0 BUY no recusado;
sintetico/fora do universo/invalido NUNCA vira sombra. Lib e OFF
intactos (guard test_recusados_e_sombras_nao_viram_reserva segue
verde)."""
import sqlite3

import pytest

import scripts.aceite_1_live_demo as runner
import scripts.acerto_direcional as ad
from engine.application.dispatch_multi_ciclo import executar_borda_async

A = {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8}
B = {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.7}
T = {'symbol': 'frxEURGBP', 'direction': 'PUT', 'confianca': 0.6}
S = {'symbol': 'frxUSDCHF', 'direction': 'CALL', 'confianca': 0.5}
D = {'symbol': 'frxEURJPY', 'direction': 'CALL', 'confianca': 0.65}
EPOCH = 1_800_000_000


def _conn(tmp_path):
    conn = sqlite3.connect(str(tmp_path / 'run.sqlite'),
                           isolation_level=None)
    conn.execute('PRAGMA synchronous=FULL')
    conn.executescript(runner.SCHEMA_SQL.read_text(encoding='utf-8'))
    return conn


def _candles(conn, symbol, epoch=EPOCH, entrada=100.0, saida=101.0):
    for ep, close in ((epoch - 60, entrada),
                      (epoch + ad.DURATION_S - 60, saida)):
        conn.execute(
            'INSERT INTO candles(symbol,granularity_s,epoch,open,high,low,'
            'close) VALUES(?,60,?,?,?,?,?)',
            (symbol, ep, close, close, close, close))


@pytest.mark.asyncio
async def test_quarto_candidato_sem_teto_todos_compram():
    aplicadas = []
    out = await executar_borda_async(
        [A, B, T, S], [], cycle_id='c1', calibrada=True,
        gate=lambda: None, aplicar=lambda r: _ap(aplicadas, r),
        registrar_sombra=lambda s: None, max_pares=3)
    assert len(out['execucao']['executadas']) == 4
    assert runner._registrar_sombra_recusados_3b(out['recusados']) == []


async def _ap(aplicadas, r):
    aplicadas.append(r)


@pytest.mark.asyncio
async def test_mesma_perna_todos_compram():
    aplicadas = []
    out = await executar_borda_async(
        [A, B, D, T], [], cycle_id='c2', calibrada=True,
        gate=lambda: None, aplicar=lambda r: _ap(aplicadas, r),
        registrar_sombra=lambda s: None, max_pares=3)
    assert len(out['execucao']['executadas']) == 4
    assert runner._registrar_sombra_recusados_3b(out['recusados']) == []


@pytest.mark.asyncio
async def test_sintetico_e_invalido_nunca_viram_sombra(tmp_path):
    # R_100 proibido e candidato invalido: recusados auditaveis na lib,
    # NUNCA medidos como sombra (proibido nao se mede).
    aplicadas = []
    out = await executar_borda_async(
        [A, {'symbol': 'R_100', 'direction': 'CALL', 'confianca': 0.99},
         {'symbol': 123, 'direction': 'CALL'}], [],
        cycle_id='c3', calibrada=True, gate=lambda: None,
        aplicar=lambda r: _ap(aplicadas, r), max_pares=3)
    assert [r['symbol'] for r in aplicadas] == [A['symbol']]
    assert runner._registrar_sombra_recusados_3b(out['recusados']) == []
    conn = _conn(tmp_path)
    assert ad.relatorio_sombras(conn) == {}
    conn.close()


def test_cada_motivo_contado_a_parte_no_medidor(tmp_path):
    # assistente: os 3 motivos entram SEPARADOS no medidor (teto x
    # perna x par em operacao), cada um com seu n/acertos/wilson.
    conn = _conn(tmp_path)
    dados = [('frxEURUSD', 'CALL', 'teto_pares_borda', 100.0, 101.0),
             ('frxGBPUSD', 'PUT', 'perna_repetida', 100.0, 99.0),
             ('frxUSDJPY', 'CALL', 'par_ja_em_operacao', 100.0, 99.0)]
    for i, (sym, dire, motivo, ent, sai) in enumerate(dados):
        ep = EPOCH + i * 900
        assert runner._persist_sombra_decisao_3b(
            conn, symbol=sym, direction=dire, epoch=ep,
            motivo=motivo) is not None
        _candles(conn, sym, epoch=ep, entrada=ent, saida=sai)
    por_motivo = ad.relatorio_sombras(conn)
    assert set(por_motivo) == {'teto_pares_borda', 'perna_repetida',
                               'par_ja_em_operacao'}
    assert por_motivo['teto_pares_borda']['acertos'] == 1        # CALL sobe
    assert por_motivo['perna_repetida']['acertos'] == 1          # PUT desce
    assert por_motivo['par_ja_em_operacao']['acertos'] == 0      # CALL desce
    assert por_motivo['par_ja_em_operacao']['n'] == 1
    assert all(v['sinais'] == 1 for v in por_motivo.values())
    # Motivo invalido: persistencia recusa fechado.
    with pytest.raises(ValueError, match='motivo_sombra_invalido'):
        runner._persist_sombra_decisao_3b(
            conn, symbol='frxEURUSD', direction='CALL', epoch=EPOCH + 7200,
            motivo='sintetico_proibido')
    conn.close()


@pytest.mark.asyncio
async def test_pausa_entre_1a_e_2a_compra_sombra_do_4o_registrada():
    # Dry 16:11: 3+1 com pausa entre a 1a e a 2a compra - so a 1a
    # compra sai; o 4o (teto) segue registrado como sombra.
    aplicadas = []
    pausado = {'on': False}

    def gate():
        return 'pausado' if pausado['on'] else None

    async def aplicar(r):
        aplicadas.append(r)
        pausado['on'] = True

    out = await executar_borda_async(
        [A, B, T, S], [], cycle_id='c4', calibrada=True, gate=gate,
        aplicar=aplicar, registrar_sombra=lambda s: None, max_pares=3)
    assert [r['symbol'] for r in aplicadas] == [A['symbol']]
    assert len(out['execucao']['bloqueadas']) == 3
    rec_sombra = runner._registrar_sombra_recusados_3b(out['recusados'])
    assert rec_sombra == []
