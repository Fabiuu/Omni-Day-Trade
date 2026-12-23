"""Bug 26: provedor falhando (429/cota/skip) rebaixa nas proximas
chamadas e os agentes distribuem pelas chaves existentes saudaveis,
sem chave nova e sem mudar cadeia explicita do papel.
Bug 27: calendario desconhecido/sem cobertura (ex.: moeda fora do
calendario) em DEMO vira aviso, nao bloqueio; em REAL e sem conta o
bloqueio se mantem. Noticia High conhecida bloqueia nas duas."""
import asyncio

import pytest

from engine.agents.forex_role_pipeline import prepare_role_readings
from engine.data.ff_calendar import FF_CALENDAR_URL
import scripts.aceite_1_live_demo as runner

NOW = 1795089600


def _args(symbol='frxUSDMXN', events=None):
    return dict(enabled=True, events=events, symbol=symbol,
                as_of_epoch=NOW, broker_market_open=True,
                usd_context=None, max_age_s=120)


def _evento_high():
    return [dict(title='CPI', currency='USD', impact='High',
                 forecast='2', previous='1',
                 sourceURL=FF_CALENDAR_URL, source='forex_factory',
                 epoch=NOW)]


def test_tokei_calendario_desconhecido_demo_aviso_real_bloqueia():
    # Moeda fora da cobertura do calendario: calendar_unknown mesmo com
    # eventos validos de outras moedas.
    demo = prepare_role_readings(**_args(events=_evento_high()),
                                 conta='DEMO')
    assert demo['block_new_entries'] is False
    guard = demo['readings']['entry_timer']
    assert guard['reason_code'] == 'calendar_unknown'
    assert guard['aviso_calendario'] is True
    assert 'aviso DEMO' in guard['rationale']
    for conta in ('REAL', None, 'outra'):
        view = prepare_role_readings(**_args(events=_evento_high()),
                                     conta=conta)
        assert view['block_new_entries'] is True
        assert 'aviso_calendario' not in view['readings']['entry_timer']


def test_tokei_sem_calendario_demo_aviso_e_high_bloqueia_demo():
    demo = prepare_role_readings(**_args(symbol='frxEURUSD', events=None),
                                 conta='DEMO')
    assert demo['block_new_entries'] is False
    assert demo['readings']['entry_timer']['aviso_calendario'] is True
    # Noticia High conhecida segue bloqueando tambem em DEMO.
    high = prepare_role_readings(
        **_args(symbol='frxEURUSD', events=_evento_high()), conta='DEMO')
    assert high['block_new_entries'] is True
    assert high['readings']['entry_timer']['reason_code'] == (
        'high_impact_news')
    # Mercado fechado segue bloqueando em DEMO.
    fechado = prepare_role_readings(
        **(_args(symbol='frxEURUSD', events=_evento_high())
           | {'broker_market_open': False}), conta='DEMO')
    assert fechado['block_new_entries'] is True


class _Cli:
    def __init__(self, nome, log, falha=None):
        self.nome, self.log, self.falha = nome, log, falha
        self.last_uso = {'prompt_chars': 1}

    async def complete(self, system, user, model):
        self.log.append((self.nome, model))
        if self.falha is not None:
            raise self.falha
        return '{"ok": true}'


class _Resp:
    status_code = 429
    headers = {}


class _Erro429(Exception):
    response = _Resp()


def _fc(log, falhas):
    cl = [_Cli('gemini', log, falhas.get('gemini')),
          _Cli('nvidia', log, falhas.get('nvidia')),
          _Cli('groq', log, falhas.get('groq'))]
    f = runner._FailoverLlmClient(
        cl, ['gm', 'u', 'g1'], provider='gemini+nvidia+groq',
        retries_429=0, sleep=lambda *_: asyncio.sleep(0),
        models_per_client=[['gm'], ['u'], ['g1']])
    f.route_providers = ['gemini', 'nvidia', 'groq']
    return f


def test_provedor_429_rebaixa_e_agente_vai_pra_chave_saudavel():
    log = []
    f = _fc(log, {'gemini': _Erro429()})
    out = asyncio.run(f.complete('s', 'u', 'gm', agent='synthesis'))
    assert out == '{"ok": true}'
    assert log == [('gemini', 'gm'), ('nvidia', 'u')]
    # Proxima chamada: gemini falho vai pro fim, nvidia saudavel primeiro
    # (mesmas chaves existentes, nenhuma rota nova).
    log.clear()
    asyncio.run(f.complete('s', 'u', 'gm', agent='contra'))
    assert log == [('nvidia', 'u')]
    assert f._ordem_ki('contra') == [1, 2, 0]


def test_cadeia_explicita_do_papel_manda_sobre_saude():
    log = []
    f = _fc(log, {'gemini': _Erro429()})
    f.cadeia_papeis = {'synthesis': [('gemini', 'gm'), ('nvidia', 'u')]}
    asyncio.run(f.complete('s', 'u', 'gm', agent='synthesis'))
    assert f._ordem_ki('synthesis') == [0, 1, 2]


def test_sem_falha_ordem_legada_intacta():
    log = []
    f = _fc(log, {})
    asyncio.run(f.complete('s', 'u', 'gm', agent='synthesis'))
    assert log == [('gemini', 'gm')]
    assert f._ordem_ki('synthesis') == [0, 1, 2]


def test_binder_calendario_stale_demo_liga_real_recusa():
    from test_forex_decision_evidence import fixture
    from engine.application.forex_decision_evidence import (
        bind_decision_evidence, EvidenceBindingError)
    args = fixture()
    args['role_inputs']['events'][0]['source'] = 'stale_cache'
    bound = bind_decision_evidence(**args)  # scope DEMO: aviso, liga
    assert bound.direction == 'CALL'
    args['conn'].close()
    args = fixture()
    args['role_inputs']['events'][0]['source'] = 'stale_cache'
    args['scope']['environment'] = 'real'
    with pytest.raises(EvidenceBindingError):
        bind_decision_evidence(**args)
    args['conn'].close()


def test_painel_mostra_aviso_calendario_sem_bloqueio():
    from engine.application.forex_demo_relay import _valida_tokei
    out = _valida_tokei({'block_new_entries': False,
                         'reason_code': 'calendar_unknown',
                         'enabled': True, 'aviso_calendario': True})
    assert out['aviso_calendario'] is True
    assert out['block_new_entries'] is False
    # Sem aviso real, nenhum campo inventado.
    out2 = _valida_tokei({'block_new_entries': True,
                          'reason_code': 'high_impact_news',
                          'enabled': True})
    assert 'aviso_calendario' not in out2
