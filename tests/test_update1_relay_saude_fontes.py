"""Guardas do relay de saude das fontes (passo 3, Quadro 30/11 linha 25):
estado + timestamp por fonte, sanitizado, nunca inventado."""
import json
import time as _time

import pytest

from engine.application.forex_demo_relay import _valida_saude_fontes
from engine.data import saude_fontes as sf

# bug 14: com o mercado fechado, fonte dependente de mercado sem registro
# vira OK (nunca FALHA antiga de fim de semana). Estes testes provam o
# comportamento com o mercado ABERTO, entao o relogio fica congelado numa
# quarta-feira as 15h UTC; sem isso, rodar no fim de semana quebrava os
# testes de SEM_REGISTRO/aguardando sem nenhuma mudanca de codigo.
_AGORA_FIXO = 1780498800.0


class _RelogioFixo:
    @staticmethod
    def time():
        return _AGORA_FIXO

    gmtime = staticmethod(_time.gmtime)
    monotonic = staticmethod(_time.monotonic)


@pytest.fixture(autouse=True)
def _relogio_congelado(monkeypatch):
    monkeypatch.setattr(sf, 'time', _RelogioFixo)


def _grava(root, doc):
    pasta = root / sf.PASTA_SAUDE
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / 'saude_fontes.json').write_text(
        json.dumps(doc), encoding='utf-8')


def test_estado_e_timestamp_por_fonte(tmp_path):
    agora = sf.time.time()
    _grava(tmp_path, {'feed': {'ultimo_ok': agora - 5},
                      'llm': {'ultimo_ok': agora - 100}})
    out = _valida_saude_fontes(tmp_path)
    assert out['feed']['estado'] == 'OK'
    assert out['feed']['ultimo_ok'] == int(agora - 5)
    assert out['feed']['idade_s'] is not None
    assert out['llm']['estado'] == 'OK'


def test_sem_arquivo_vira_none_aguardando(tmp_path):
    assert _valida_saude_fontes(tmp_path) is None


def test_fonte_sem_registro_nunca_viva_ou_caida(tmp_path):
    agora = sf.time.time()
    _grava(tmp_path, {'feed': {'ultimo_ok': agora - 5}})
    out = _valida_saude_fontes(tmp_path)
    assert out['payout']['estado'] == 'SEM_REGISTRO'
    assert out['payout']['ultimo_ok'] is None
    assert out['payout']['idade_s'] is None


def test_erro_sanitizado_e_curto(tmp_path):
    agora = sf.time.time()
    _grava(tmp_path, {'feed': {'ultimo_ok': agora - 5,
                               'ultimo_erro': agora - 1,
                               'erro': 'X' * 300}})
    out = _valida_saude_fontes(tmp_path)
    assert out['feed']['estado'] == 'ATENCAO'
    assert out['feed']['erro'] is not None
    assert len(out['feed']['erro']) <= 64


def test_estado_fora_do_conjunto_descartado(tmp_path, monkeypatch):
    agora = sf.time.time()
    _grava(tmp_path, {'feed': {'ultimo_ok': agora - 5}})
    monkeypatch.setattr(sf, 'avalia',
                        lambda *a, **k: {'feed': {'estado': 'MARAVILHOSO',
                                                  'idade_s': 1, 'erro': None}})
    out = _valida_saude_fontes(tmp_path)
    assert out is None or 'feed' not in out


def test_excecao_interna_vira_none(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, 'avalia',
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError))
    assert _valida_saude_fontes(tmp_path) is None


def test_ultimo_ok_de_fail_closed(tmp_path):
    out = sf.ultimo_ok_de(tmp_path, ('feed', 'llm'))
    assert out == {'feed': None, 'llm': None}
    _grava(tmp_path, {'feed': {'ultimo_ok': 'lixo',
                               'latencia_ms': 3},
                      'llm': {'ultimo_ok': 123.0}})
    out = sf.ultimo_ok_de(tmp_path, ('feed', 'llm', 'news'))
    assert out == {'feed': None, 'llm': 123, 'news': None}
