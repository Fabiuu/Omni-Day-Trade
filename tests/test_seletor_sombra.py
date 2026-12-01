import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.agents import seletor_sombra as ss
from engine.agents.medidor_cota import MedidorCota


class _Llm:
    def __init__(self, resp):
        self.resp = resp
        self.chamadas = []
        self.last_uso = None

    async def complete(self, system, user, model):
        self.chamadas.append(model)
        return self.resp


def _ok_json(sym='EURUSD'):
    return json.dumps({'symbol': sym, 'granularity_s': 60,
                       'candle_type': 'standard_ohlc',
                       'display_type': 'candlestick',
                       'history_start_epoch': 1000, 'history_end_epoch': 2000,
                       'evidence_refs': []})


def _run(c):
    return asyncio.run(c)


def test_default_off():
    assert ss.ligado({}) is False
    assert ss.ligado({'ODT_SELETOR_SOMBRA': '0'}) is False
    assert ss.ligado({'ODT_SELETOR_SOMBRA': '1'}) is True


def test_um_a_cada_5_ciclos():
    llm = _Llm(_ok_json())
    s = ss.SeletorSombra(llm, MedidorCota(), approved_symbols=['EURUSD'])
    res = [_run(s.rodar(c, 'ctx')) for c in range(1, 11)]
    assert len(llm.chamadas) == 2
    assert [r is not None for r in res] == [c % 5 == 0 for c in range(1, 11)]
    assert s.contagem['puladas_ciclo'] == 8


def test_so_usa_qwen_groq_e_recusa_outro_modelo():
    llm = _Llm(_ok_json())
    with pytest.raises(ValueError):
        ss.SeletorSombra(llm, MedidorCota(), approved_symbols=['EURUSD'],
                         modelo='outro/modelo')
    s = ss.SeletorSombra(llm, MedidorCota(), approved_symbols=['EURUSD'],
                         a_cada=1)
    _run(s.rodar(1, 'x'))
    assert llm.chamadas == ['qwen/qwen3.8-27b']


def test_resposta_valida_e_invalida_so_registradas():
    s = ss.SeletorSombra(_Llm(_ok_json()), MedidorCota(),
                         approved_symbols=['EURUSD'], a_cada=1)
    r = _run(s.rodar(1, 'x'))
    assert r['resultado'] == 'valida' and 'selecao' in r
    s2 = ss.SeletorSombra(_Llm('nao e json'), MedidorCota(),
                          approved_symbols=['EURUSD'], a_cada=1)
    r2 = _run(s2.rodar(1, 'x'))
    assert r2['resultado'] == 'invalida' and r2['motivo'] == 'invalid_json'
    s3 = ss.SeletorSombra(_Llm(_ok_json('GBPUSD')), MedidorCota(),
                          approved_symbols=['EURUSD'], a_cada=1)
    assert _run(s3.rodar(1, 'x'))['motivo'] == 'symbol_not_approved'


def test_contador_proprio_e_do_modelo_no_medidor():
    med = MedidorCota()
    s = ss.SeletorSombra(_Llm(_ok_json()), med,
                         approved_symbols=['EURUSD'], a_cada=1)
    _run(s.rodar(1, 'x'))
    assert med.uso('qwen/qwen3.8-27b')[0] == 1
    assert med.uso('qwen/qwen3.8-27b#seletor')[0] == 1


def test_desliga_sozinho_acima_de_70_por_cento():
    med = MedidorCota()
    for _ in range(701):                    # 70,1% de 1000 req/dia
        med.registra('qwen/qwen3.8-27b', 0)
    llm = _Llm(_ok_json())
    s = ss.SeletorSombra(llm, med, approved_symbols=['EURUSD'], a_cada=1)
    assert _run(s.rodar(1, 'x')) is None
    assert llm.chamadas == [] and s.desligado_cota is True
    assert s.contagem['puladas_cota'] == 1


def test_70_por_cento_exato_ainda_roda_e_trava_depois():
    med = MedidorCota()
    for _ in range(699):
        med.registra('qwen/qwen3.8-27b', 0)
    s = ss.SeletorSombra(_Llm(_ok_json()), med,
                         approved_symbols=['EURUSD'], a_cada=1)
    assert _run(s.rodar(1, 'x')) is not None    # 699/1000 roda (agora 700)
    assert _run(s.rodar(2, 'x')) is not None    # 700/1000 = 70% nao passa
    assert _run(s.rodar(3, 'x')) is None        # agora 701 > 70%
    assert s.desligado_cota is True


def test_erro_do_llm_nunca_levanta():
    class Ruim:
        async def complete(self, *a):
            raise RuntimeError('boom')
    s = ss.SeletorSombra(Ruim(), MedidorCota(),
                         approved_symbols=['EURUSD'], a_cada=1)
    r = _run(s.rodar(1, 'x'))
    assert r['resultado'] == 'erro' and s.contagem['erros'] == 1


def test_nao_importa_execucao_nem_openrouter():
    import ast
    src = Path(ss.__file__).read_text(encoding='utf-8')
    nomes = set()
    for no in ast.walk(ast.parse(src)):
        if isinstance(no, ast.ImportFrom) and no.module:
            nomes.add(no.module)
        elif isinstance(no, ast.Import):
            nomes.update(a.name for a in no.names)
    assert not any(n.startswith('engine.execution') for n in nomes)
    assert 'openrouter' not in src.lower()


# ---- parte 2: cooldown compartilhado e nunca atrasar o ciclo ----
import time


class _Fc:
    """Imita o cooldown do cliente de failover dos votantes."""
    def __init__(self):
        self._exhausted = set()
        self.marcas = 0

    def _rota_em_cooldown(self, key):
        return key in self._exhausted

    def _marca_cooldown_429(self, key, exc):
        self.marcas += 1


class _Err429(Exception):
    status = 429


def test_timeout_padrao_5s():
    assert ss.TIMEOUT_S == 5.0
    s = ss.SeletorSombra(_Llm(_ok_json()), MedidorCota(),
                         approved_symbols=['EURUSD'])
    assert s._timeout_s == 5.0


def test_sombra_em_cooldown_nao_chama_e_volta_na_hora():
    fc = _Fc()
    fc._exhausted.add((2, 'qwen/qwen3.8-27b'))
    llm = _Llm(_ok_json())
    s = ss.SeletorSombra(llm, MedidorCota(), approved_symbols=['EURUSD'],
                         a_cada=1, cooldown=ss.CooldownCompartilhado(fc, 2))
    t0 = time.monotonic()
    assert _run(s.rodar(1, 'x')) is None
    assert time.monotonic() - t0 < 0.05
    assert llm.chamadas == [] and s.contagem['puladas_cooldown'] == 1


def test_429_da_sombra_marca_o_cooldown_dos_votantes():
    class L429:
        async def complete(self, *a):
            raise _Err429()
    fc = _Fc()
    s = ss.SeletorSombra(L429(), MedidorCota(), approved_symbols=['EURUSD'],
                         a_cada=1, cooldown=ss.CooldownCompartilhado(fc, 2))
    r = _run(s.rodar(1, 'x'))
    assert r['resultado'] == 'erro'
    assert (2, 'qwen/qwen3.8-27b') in fc._exhausted and fc.marcas == 1
    assert s.contagem['limites_429'] == 1


def test_chamada_pendurada_estoura_no_timeout():
    class Pendurada:
        async def complete(self, *a):
            await asyncio.sleep(30)
    s = ss.SeletorSombra(Pendurada(), MedidorCota(),
                         approved_symbols=['EURUSD'], a_cada=1,
                         timeout_s=0.05)
    t0 = time.monotonic()
    r = _run(s.rodar(1, 'x'))
    assert r['resultado'] == 'timeout' and time.monotonic() - t0 < 1.0


def test_disparar_nunca_atrasa_o_ciclo_mesmo_pendurada_ou_acima_de_70():
    class Pendurada:
        async def complete(self, *a):
            await asyncio.sleep(30)

    async def cenario():
        s = ss.SeletorSombra(Pendurada(), MedidorCota(),
                             approved_symbols=['EURUSD'], a_cada=1,
                             timeout_s=5.0)
        t0 = time.monotonic()
        assert s.disparar(1, 'x') is True      # agendou e voltou
        assert time.monotonic() - t0 < 0.05
        assert s.disparar(2, 'x') is False     # 1 em voo no maximo
        s._tarefa.cancel()
        # acima de 70%: tambem volta na hora, sem chamada
        med = MedidorCota()
        for _ in range(701):
            med.registra('qwen/qwen3.8-27b', 0)
        llm = _Llm(_ok_json())
        s2 = ss.SeletorSombra(llm, med, approved_symbols=['EURUSD'],
                              a_cada=1)
        t1 = time.monotonic()
        s2.disparar(1, 'x')
        await s2._tarefa
        assert time.monotonic() - t1 < 0.05 and llm.chamadas == []
    asyncio.run(cenario())


def test_disparar_sem_loop_nao_faz_nada():
    s = ss.SeletorSombra(_Llm(_ok_json()), MedidorCota(),
                         approved_symbols=['EURUSD'], a_cada=1)
    assert s.disparar(1, 'x') is False
