"""Bug 35: voto late gravado sempre e coleta alinhada E-40.

Campo DEMO: borda com votos no log e banco zerado porque a
coleta perdeu o prazo (collection_deadline_missed) antes do
callback da onda gravar; a janela E-35 empurrava a ancora.
Correcao: janela E-40 no relogio Deriv (coleta T+28=E-12,
decisao em E-5 = 35s do inicio, dispatch na grade) e voto
que perdeu o prazo grava como late, sem contar quorum.
"""
import asyncio
import pathlib
import sqlite3

import scripts.aceite_1_live_demo as runner

SRC = pathlib.Path(runner.__file__).read_text(encoding='utf-8')


def _collected():
    return {'records': {
        'favor': {'status': 'available', 'action': 'CALL',
                  'confidence': 0.8, 'rationale': 'x'},
        'contra': {'status': 'available', 'action': 'PUT',
                   'confidence': 0.6, 'rationale': 'y'},
        'synthesis': {'status': 'unavailable', 'action': None,
                      'confidence': None,
                      'reason_code': 'collect_timeout'},
    }, 'rationales': {}}


def test_borda_simulada_decisao_dentro_do_corte35():
    entry_s = 900_000
    inicio = entry_s - runner.JANELA_BORDA_S
    fim_coleta = inicio + runner.DEADLINE_COLETA_BORDA_S
    decisao = fim_coleta + runner.RESERVA_CONSUMO_DISPATCH_S
    assert runner.JANELA_BORDA_S == 40.0
    assert runner.DEADLINE_CICLO_S == 35.0
    assert fim_coleta == entry_s - 12
    assert decisao == entry_s - 5
    assert decisao - inicio == 35.0
    assert 'JANELA_BORDA_S if _borda40_ativo' in SRC
    assert 'utc_borda = relogio.utc_corrigido' in SRC


def test_voto_late_grava_marcado_sem_quorum(tmp_path):
    path = tmp_path / 'run.sqlite'
    conn = runner._abre_conn_runner(str(path))
    cols = {r[1] for r in conn.execute('PRAGMA table_info(votes)')}
    assert 'late' in cols
    sid = runner._persist_votos_coletados(
        conn, symbol='frxEURUSD', epoch=900,
        collected=_collected(), late=True)
    assert sid is not None
    votos = conn.execute(
        'SELECT agent_name, approve, abstain, abstain_reason, late,'
        ' rationale FROM votes ORDER BY agent_name').fetchall()
    assert votos == [
        ('contra', 0, 1, 'late', 1, 'late:PUT y'),
        ('favor', 0, 1, 'late', 1, 'late:CALL x'),
        ('synthesis', 0, 1, 'late', 1, ''),
    ]
    # Sem decision: late nunca vira quorum/ordem/scoreboard.
    assert conn.execute(
        'SELECT COUNT(*) FROM decisions').fetchone()[0] == 0
    assert runner._ja_decidiu_borda(
        conn, symbol='frxEURUSD', epoch_ini=900,
        epoch_fim=900) is False
    # Idempotente: normal depois do late nao duplica a borda.
    assert runner._persist_votos_coletados(
        conn, symbol='frxEURUSD', epoch=900,
        collected=_collected()) is None
    assert conn.execute(
        'SELECT COUNT(*) FROM votes').fetchone()[0] == 3
    conn.close()


def test_fila_writer_grava_late_mesmo_com_pipe_cancelado(tmp_path):
    path = tmp_path / 'run.sqlite'
    conn = runner._abre_conn_runner(str(path))

    async def cenario():
        fila = runner._FilaGravacaoVotos(conn)
        pipe = asyncio.ensure_future(fila.grava(
            symbol='frxEURUSD', epoch=900,
            collected=_collected(), late=True))
        await asyncio.sleep(0)
        pipe.cancel()
        try:
            await pipe
        except asyncio.CancelledError:
            pass
        await fila.drena()
        await fila.fechar()

    asyncio.run(cenario())
    outra = sqlite3.connect('file:%s?mode=ro' % path, uri=True)
    assert outra.execute(
        'SELECT COUNT(*) FROM votes WHERE late=1').fetchone()[0] == 3
    outra.close()
    conn.close()


def test_deadline_missed_chama_gravacao_late():
    trecho = SRC.split("_prazo_global_borda = True")[1][:1800]
    assert 'late=True' in trecho
    assert "_gravador_votos[" in trecho
    assert "reason='collection_deadline_missed'" in SRC
