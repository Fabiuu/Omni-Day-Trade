from dataclasses import replace

import pytest

from scripts.sonda_item13_v1 import (
    EPISODIOS,
    VERSAO,
    Envio,
    Espera,
    recortar_esperas,
    resumir,
)


def test_versao_sonda_e_1_2_0():
    assert VERSAO == '1.2.0'


def test_prepara_cache_numba_fixa_dir_antes_do_import(monkeypatch, tmp_path):
    import os

    from scripts import aceite_1_live_demo as runner
    from scripts.sonda_item13_fixture_v1 import _prepara_cache_numba

    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('XDG_CACHE_HOME', raising=False)
    monkeypatch.delenv('NUMBA_CACHE_DIR', raising=False)
    esperado = tmp_path / '.cache' / 'OmniDayTrade' / 'numba_cache'
    assert _prepara_cache_numba(runner) == str(esperado)
    assert os.environ['NUMBA_CACHE_DIR'] == str(esperado)
    assert esperado.is_dir()
    # Idempotente e respeita valor já definido.
    assert _prepara_cache_numba(runner) == str(esperado)
    monkeypatch.setenv('NUMBA_CACHE_DIR', '/tmp/ja')
    assert _prepara_cache_numba(runner) == '/tmp/ja'


@pytest.mark.asyncio
async def test_gancho_diagnostico_registra_agendamento_e_cancela(capsys):
    import asyncio

    import scripts.rodar_sonda_item13_v1 as sonda_exec

    loop = asyncio.get_running_loop()
    cancelar = sonda_exec._instalar_gancho_diagnostico(loop, atraso_s=60)
    # stderr, nunca stdout: o harness parseia o stdout como JSON.
    err = capsys.readouterr().err
    assert f'[sonda-diag] gancho agendado modulo={sonda_exec.__name__}' in err
    assert f'id={id(sonda_exec)}' in err
    cancelar()
    await asyncio.sleep(0.1)
    assert 'gancho disparado' not in capsys.readouterr().err


@pytest.mark.asyncio
async def test_gancho_diagnostico_despeja_tarefas_pendentes(capsys):
    import asyncio

    import scripts.rodar_sonda_item13_v1 as sonda_exec

    loop = asyncio.get_running_loop()
    pendente = asyncio.create_task(asyncio.sleep(10),
                                   name='tarefa-pendente-teste')
    try:
        sonda_exec._dump_tarefas(loop)
    finally:
        pendente.cancel()
        try:
            await pendente
        except asyncio.CancelledError:
            pass
    err = capsys.readouterr().err
    assert 'gancho disparado' in err
    assert 'tarefas pendentes: ' in err
    assert 'tarefa-pendente-teste' in err


def test_recorta_une_e_nao_desconta_espera_duas_vezes():
    a0 = Espera('um', 'A0', 2, 6)
    a1 = Espera('dois', 'A1', 4, 8)
    b = Espera('tres', 'B', 9, 12)
    intervalos, duracao = recortar_esperas(3, 10, (a0, a0, a1, b))
    assert duracao == 6
    assert [(e.ident, e.inicio_ns, e.fim_ns) for e in intervalos] == [
        ('um', 3, 6), ('dois', 4, 8), ('tres', 9, 10),
    ]
    with pytest.raises(ValueError, match='ID de espera conflitante'):
        recortar_esperas(3, 10, (a0, replace(a0, fim_ns=7)))


def test_resumo_exclui_aquecimento_e_exige_multiplas_amostras():
    mi = 1_000_000
    medido = Envio(0, False, 'mock', 0, 900 * mi,
                   (Espera('id', 'A0', 0, 800 * mi),))
    envios = [replace(medido, episodio=ep, aquecimento=warm, simbolo=str(i),
                      escrita_ns=(9000 if warm else 900 + ep * 10) * mi)
              for ep in range(EPISODIOS) for warm in (False, True) for i in range(4)]
    resumo = resumir(envios)
    assert resumo['amostras'] == resumo['aquecimentos_excluidos'] == 40
    assert resumo['residual'] == {'p50_ms': 145.0, 'p95_ms': 190.0}
    with pytest.raises(ValueError, match='serie incompleta'):
        resumir(envios[:-1])
    with pytest.raises(ValueError, match='envio duplicado'):
        resumir([*envios, envios[0]])


@pytest.mark.asyncio
async def test_sonda_roda_harness_demo(tmp_path, monkeypatch, capsys):
    import os

    from scripts.sonda_item13_fixture_v1 import medir_episodio
    from tests import test_item8_e2e_pesado as fixture

    envios = await medir_episodio(fixture, tmp_path, monkeypatch, capsys, 0, False)
    assert len(envios) == 4
    # O cache do numba é fixado antes da medição (v1.1.0).
    assert os.environ.get('NUMBA_CACHE_DIR'), 'cache numba nao fixado'
    assert {e.simbolo for e in envios} == {'frxEURCHF', 'frxGBPJPY', 'frxAUDCAD', 'frxNZDUSD'}
    for envio in envios:
        bruto, espera, residual = envio.tempos_ns()
        assert bruto == espera + residual and espera > 0 and residual >= 0
