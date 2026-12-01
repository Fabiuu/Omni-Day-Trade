"""COT no runner: opt-in ODT_COT=1; texto so de cache; loop fora do ciclo."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import aceite_1_live_demo as a1  # noqa: E402
import engine.data.cot_semanal as C  # noqa: E402

CORPO = (Path(__file__).parent / 'data_cot'
         / 'deafut_amostra_20261117.txt').read_bytes()
PUB = 1795206600.0


def _semeia(work):
    C.atualiza(work, agora=PUB + 5 * 3600,
               fetch_fn=lambda: (CORPO, 'Fri, 20 Nov 2026 20:27:45 GMT'))


def test_flag_off_texto_inalterado(tmp_path, monkeypatch):
    _semeia(tmp_path)
    monkeypatch.delenv('ODT_COT', raising=False)
    assert a1._junta_cot('base', tmp_path) == 'base'
    assert a1._junta_cot(None, tmp_path) is None


def test_flag_on_acrescenta_so_com_dado_valido(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_COT', '1')
    assert a1._junta_cot('base', tmp_path) == 'base'   # sem arquivo
    _semeia(tmp_path)
    monkeypatch.setattr(C.time, 'time', lambda: PUB + 2 * 86400)
    t = a1._junta_cot('base', tmp_path)
    assert t.startswith('base | COT CFTC') and 'EUR vendido' in t
    assert a1._junta_cot(None, tmp_path).startswith('Contexto de risco global')
    monkeypatch.setattr(C.time, 'time', lambda: PUB + 12 * 86400)  # vencido
    assert a1._junta_cot('base', tmp_path) == 'base'


def test_loop_off_nao_faz_nada(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_COT', raising=False)
    chamou = []
    monkeypatch.setattr(C, 'atualiza', lambda *a, **k: chamou.append(1))
    asyncio.run(a1._cot_refresco_loop(tmp_path, {}))
    assert chamou == []


def test_loop_chama_atualiza_e_para_no_stop(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_COT', '1')
    chamou = []
    monkeypatch.setattr(C, 'atualiza', lambda *a, **k: chamou.append(a[0]))
    stop = {}

    async def _sleep(_s):
        stop['stop'] = True
    asyncio.run(a1._cot_refresco_loop(tmp_path, stop, intervalo_s=3600.0,
                                      sleep=_sleep))
    assert chamou == [tmp_path]


def test_atualiza_que_levanta_nao_derruba_o_loop(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_COT', '1')

    def _boom(*a, **k):
        raise RuntimeError('x')
    monkeypatch.setattr(C, 'atualiza', _boom)
    asyncio.run(a1._cot_refresco_loop(tmp_path, {}))  # retorna sem levantar
