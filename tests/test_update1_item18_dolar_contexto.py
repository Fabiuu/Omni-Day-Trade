"""Item 18 (ordem registrada 03/12): medicao pura da forca do dolar.

- flag ODT_DOLAR_AMPLO_MEDICAO: ligada por padrao (medicao pura), '0' desliga,
  valor invalido NAO recusa episodio: cai no ligado com erro claro
  (excecao ao framework, documentada em FLAGS_OPT_IN_NOTAS);
- mede_dolar_contexto: usd (provider existente) + dolar_amplo_fed
  (FRED DTWEXBGS diario via cache stooq_fng - NAO e o DXY), cada um
  com fonte e idade_s; parte sem dado e
  omitida; as duas ausentes = None (None-esconde); nunca levanta.
"""
import json
import time

from engine.data.dolar_contexto_medicao import (
    FLAG_DOLAR_AMPLO_MEDICAO, le_flag_dolar_amplo_medicao, mede_dolar_contexto)

AGORA = int(time.time())
HOJE = time.strftime('%Y-%m-%d', time.gmtime(AGORA))


def _usd(ret=0.0042, idade=120):
    return {'available': True, 'label': 'deriv:frxUSD',
            'return': ret, 'as_of_epoch': AGORA - idade,
            'previous_epoch': AGORA - idade - 300}


def _cache_dxy(work_root, data=HOJE, valor=99.87):
    pasta = work_root / 'stooq-fng'
    pasta.mkdir(parents=True)
    (pasta / 'dxy-diario.json').write_text(json.dumps({
        'fetched_epoch': AGORA,
        'rows': [[data, valor]]}), encoding='utf-8')


def test_flag_default_ligada():
    assert le_flag_dolar_amplo_medicao(env={}) == (True, None)


def test_flag_desliga_com_zero():
    assert le_flag_dolar_amplo_medicao(env={FLAG_DOLAR_AMPLO_MEDICAO: '0'}) == (False, None)
    assert le_flag_dolar_amplo_medicao(env={FLAG_DOLAR_AMPLO_MEDICAO: 'OFF'}) == (False, None)


def test_flag_invalida_cai_ligada_com_erro():
    ligada, erro = le_flag_dolar_amplo_medicao(env={FLAG_DOLAR_AMPLO_MEDICAO: 'talvez'})
    assert ligada is True
    assert erro is not None and FLAG_DOLAR_AMPLO_MEDICAO in erro


def test_medicao_completa_com_fonte_e_idade(tmp_path):
    _cache_dxy(tmp_path)
    reg = mede_dolar_contexto(tmp_path, _usd(), agora=AGORA)
    assert set(reg) == {'usd', 'dolar_amplo_fed'}
    assert reg['usd']['retorno'] == 0.0042
    assert reg['usd']['fonte'] == 'deriv:frxUSD'
    assert reg['usd']['idade_s'] == 120
    assert reg['dolar_amplo_fed']['valor'] == 99.87
    assert reg['dolar_amplo_fed']['data'] == HOJE
    assert reg['dolar_amplo_fed']['fonte'] == 'FRED DTWEXBGS (diario)'
    assert reg['dolar_amplo_fed']['idade_s'] >= 0


def test_sem_usd_omite_a_parte(tmp_path):
    _cache_dxy(tmp_path)
    reg = mede_dolar_contexto(tmp_path, None, agora=AGORA)
    assert set(reg) == {'dolar_amplo_fed'}


def test_sem_dolar_amplo_omite_a_parte(tmp_path):
    reg = mede_dolar_contexto(tmp_path, _usd(), agora=AGORA)
    assert set(reg) == {'usd'}


def test_sem_as_duas_none_esconde(tmp_path):
    assert mede_dolar_contexto(tmp_path, None, agora=AGORA) is None
    assert mede_dolar_contexto(tmp_path, {'return': 'x'}, agora=AGORA) is None


def test_nunca_levanta(tmp_path):
    assert mede_dolar_contexto(None, object(), agora='nope') is None


def test_dolar_amplo_velho_demais_cai_fora(tmp_path):
    _cache_dxy(tmp_path, data='2020-01-02', valor=97.0)
    reg = mede_dolar_contexto(tmp_path, None, agora=AGORA)
    assert reg is None
