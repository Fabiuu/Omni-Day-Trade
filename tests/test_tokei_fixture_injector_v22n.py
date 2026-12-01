# v22n teste 2 (decisão registrada, opt-in --tokei-fixture-json, default
# OFF): o wrapper injeta os eventos do arquivo na instancia viva do
# FFCalendarRuntime (mesmo gate de producao, fonte de teste), o gate
# Tokei bloqueia com evento High na janela e o fixture invalido falha
# na largada (fail-closed). Sintetico nunca combina com fixture.
import asyncio
import json
import time

import pytest

from engine.agents.forex_context_roles import tokei_context
from engine.data.ff_calendar import FF_CALENDAR_URL, FFCalendarRuntime
from scripts.aceite_1_live_demo import _tokei_fixture_wrap

EPOCH = int(time.time())


def _fixture(tmp_path, eventos):
    arq = tmp_path / 'tokei-fixture.json'
    arq.write_text(json.dumps({'events': eventos}), encoding='utf-8')
    return str(arq)


def _evento(**kw):
    base = dict(title='NFP', currency='EUR', impact='High',
                forecast='1', previous='1',
                sourceURL=FF_CALENDAR_URL, source='forex_factory',
                epoch=EPOCH)
    base.update(kw)
    return base


def _runtime():
    return FFCalendarRuntime(None, ttl_s=3600, timeout_s=30,
                             cache_path=None)


def test_wrapper_injeta_eventos_e_gate_bloqueia(tmp_path):
    cal = _runtime()
    arq = _fixture(tmp_path, [_evento()])
    _tokei_fixture_wrap(cal, arq)
    assert isinstance(cal, FFCalendarRuntime)  # contrato do provider
    assert asyncio.run(cal.refresh()) is True
    eventos = cal.get()
    assert len(eventos) == 1 and eventos[0]['title'] == 'NFP'
    saida = tokei_context(enabled=True, events=eventos,
                          symbol='frxEURUSD', as_of_epoch=EPOCH,
                          broker_market_open=True,
                          before_min=15, after_min=30)
    assert saida['block_new_entries'] is True
    assert saida['reason_code'] == 'high_impact_news'


def test_fixture_invalido_falha_na_largada(tmp_path):
    cal = _runtime()
    ruim = tmp_path / 'ruim.json'
    ruim.write_text('{"events": [{"title": 1}]}', encoding='utf-8')
    with pytest.raises(ValueError):
        _tokei_fixture_wrap(cal, str(ruim))
    vazio = tmp_path / 'vazio.json'
    vazio.write_text('{"events": []}', encoding='utf-8')
    with pytest.raises(ValueError):
        _tokei_fixture_wrap(cal, str(vazio))
    ausente = tmp_path / 'ausente.json'
    with pytest.raises(ValueError):
        _tokei_fixture_wrap(cal, str(ausente))


def test_wiring_default_off_e_sintetico_proibido():
    src = open('scripts/aceite_1_live_demo.py', encoding='utf-8').read()
    assert "parser.add_argument('--tokei-fixture-json', default=None)" \
        in src
    assert "if args.synthetic_r100:" in src
    assert "_tokei_fixture_wrap(calendar," in src
