from dataclasses import replace

import pytest

from scripts.sonda_item13_v1 import EPISODIOS, Envio, Espera, recortar_esperas, resumir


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
              for ep in range(EPISODIOS) for warm in (False, True) for i in range(3)]
    resumo = resumir(envios)
    assert resumo['amostras'] == resumo['aquecimentos_excluidos'] == 30
    assert resumo['residual'] == {'p50_ms': 145.0, 'p95_ms': 190.0}
    with pytest.raises(ValueError, match='serie incompleta'):
        resumir(envios[:-1])
    with pytest.raises(ValueError, match='envio duplicado'):
        resumir([*envios, envios[0]])


@pytest.mark.asyncio
async def test_sonda_roda_harness_demo(tmp_path, monkeypatch, capsys):
    from scripts.sonda_item13_fixture_v1 import medir_episodio
    from tests import test_item8_e2e_pesado as fixture

    envios = await medir_episodio(fixture, tmp_path, monkeypatch, capsys, 0, False)
    assert len(envios) == 3
    assert {e.simbolo for e in envios} == {'frxEURCHF', 'frxGBPJPY', 'frxAUDCAD'}
    for envio in envios:
        bruto, espera, residual = envio.tempos_ns()
        assert bruto == espera + residual and espera > 0 and residual >= 0
