"""v22x37r: corrida entre done() da task de settle paralelo e o
done-callback que registra o desfecho. O laco de espera saia com todas
as tasks done() mas _settle_desfechos ainda vazio, e o run terminava
como no_signal_documented (rc 8) com o contrato liquidado. Este teste
FORCA a ordem: a task acorda a espera e termina no mesmo passo do loop,
de modo que o callback roda depois da checagem."""
import asyncio

import pytest

import test_aceite1_live_dry_run as f
import test_v22x10_demo96_sem_veto_reserva as base

runner = f.runner


@pytest.mark.asyncio
async def test_desfecho_settled_nao_se_perde_quando_callback_roda_depois(
        tmp_path, monkeypatch, capsys):
    gate = asyncio.Event()
    estado = {'waker': None, 'armado': False}
    original_sleep = runner._sleep_fatiado

    async def fake_settle(**kw):
        await gate.wait()
        # acorda a espera ANTES de a task terminar: o wakeup da espera
        # entra na fila antes dos done-callbacks desta task.
        estado['waker'].set_result(None)
        return 'settled'

    async def sleep_fatiado(duracao, stop_flag, sleep):
        if duracao == 2 and not estado['armado']:
            estado['armado'] = True
            estado['waker'] = asyncio.get_running_loop().create_future()
            gate.set()
            await estado['waker']
            return
        await original_sleep(duracao, stop_flag, sleep)

    monkeypatch.setattr(runner, '_settle_contrato_paralelo', fake_settle)
    monkeypatch.setattr(runner, '_sleep_fatiado', sleep_fatiado)
    code, out, linhas, compras, db = await base._roda3(
        tmp_path, monkeypatch, capsys, payouts=[1.77])
    assert estado['armado'], 'espera dos settles nao foi exercitada'
    assert out['status'] == 'settled', out
    assert code == 0, out


@pytest.fixture(autouse=True)
def _item8_multi_par_off(monkeypatch):
    # Item 8: este arquivo pina o comportamento legado (borda sem fases).
    # O multi-par fica coberto pelos testes test_item8_*.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
