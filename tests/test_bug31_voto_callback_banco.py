"""Bug 31: voto coletado na onda nao ia ao banco sem dispatch.

Campo DEMO: onda coletava (collect_window com votos dos 11),
mas o banco do trial/producao ficava com zero votos da borda
quando nao havia quorum/dispatch ou o pipe era cancelado no
consumo: voto so persistia em _persist_decision (dispatch) ou
no painel persistido opt-in. Correcao: callback de conclusao
da onda grava signal+votos (sem decision) via fila writer
unica shielded, com commit; cancelamento do pipe nao cancela
o writer nem o item enfileirado.
"""
import asyncio
import pathlib
import sqlite3

import scripts.aceite_1_live_demo as runner

SRC = pathlib.Path(runner.__file__).read_text(encoding='utf-8')


def _conn(tmp_path):
    path = tmp_path / 'run.sqlite'
    conn = runner._abre_conn_runner(str(path))
    return conn, path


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


def test_grava_votos_sem_decision_e_idempotente(tmp_path):
    conn, _ = _conn(tmp_path)
    sid = runner._persist_votos_coletados(
        conn, symbol='frxEURUSD', epoch=900, collected=_collected())
    assert sid is not None
    votos = conn.execute(
        'SELECT agent_name, approve, abstain, abstain_reason'
        ' FROM votes ORDER BY agent_name').fetchall()
    assert votos == [('contra', 1, None, None),
                     ('favor', 1, None, None),
                     ('synthesis', 0, 1, 'collect_timeout')]
    # Sem decision: nao bloqueia dispatch nem suja audit-empty.
    assert conn.execute(
        'SELECT COUNT(*) FROM decisions').fetchone()[0] == 0
    assert runner._ja_decidiu_borda(
        conn, symbol='frxEURUSD', epoch_ini=900, epoch_fim=900) is False
    # Idempotente: mesma borda nao duplica signal/votos.
    assert runner._persist_votos_coletados(
        conn, symbol='frxEURUSD', epoch=900,
        collected=_collected()) is None
    assert conn.execute(
        'SELECT COUNT(*) FROM votes').fetchone()[0] == 3
    assert conn.execute(
        'SELECT COUNT(*) FROM signals').fetchone()[0] == 1
    conn.close()


def test_sem_records_nao_grava(tmp_path):
    conn, _ = _conn(tmp_path)
    assert runner._persist_votos_coletados(
        conn, symbol='frxEURUSD', epoch=900,
        collected={'records': {}}) is None
    assert conn.execute(
        'SELECT COUNT(*) FROM signals').fetchone()[0] == 0
    conn.close()


def test_cancela_pipe_banco_mantem_voto(tmp_path):
    # Pipe (quem aguarda a gravacao) cancelado no meio: o writer
    # shielded commita mesmo assim e outra conexao le os votos.
    conn, path = _conn(tmp_path)

    async def cenario():
        fila = runner._FilaGravacaoVotos(conn)
        pipe = asyncio.ensure_future(fila.grava(
            symbol='frxEURUSD', epoch=900, collected=_collected()))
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
        'SELECT COUNT(*) FROM votes').fetchone()[0] == 3
    assert outra.execute(
        'SELECT COUNT(*) FROM decisions').fetchone()[0] == 0
    outra.close()
    conn.close()


def test_fila_writer_serializa_pares_da_onda(tmp_path):
    conn, _ = _conn(tmp_path)

    async def cenario():
        fila = runner._FilaGravacaoVotos(conn)
        sids = await asyncio.gather(*(
            fila.grava(symbol='frxEURUSD', epoch=900 + 900 * i,
                       collected=_collected())
            for i in range(5)))
        await fila.fechar()
        return sids

    sids = asyncio.run(cenario())
    assert len(set(sids)) == 5
    assert conn.execute(
        'SELECT COUNT(*) FROM votes').fetchone()[0] == 15
    conn.close()


def test_callback_da_onda_grava_e_consumo_tambem():
    assert 'ao_concluir=_salva_voto_onda' in SRC
    assert "_gravador_votos['fila'].grava(" in SRC
    assert 'asyncio.shield(futuro)' in SRC
    assert "reason='voto_persist_falhou'" in SRC


def test_rollback_serial_nao_grava_golden_off():
    # Multi-par desligado: caminho sequencial legado byte-identico;
    # a gravacao nova so entra no multi-par/onda.
    assert "if _multi_par_ativo and type(_estado_par) is dict:" in SRC
    assert 'await _fila_votos.fechar()' in SRC
