# v22n teste 2 (decisão registrada): bordas da janela Tokei lidas DO CONFIG
# (engine/agents/forex_role_pipeline.py), nunca inventadas no teste.
# Dentro por 1 min = bloqueia; fora por 1 min = libera; controles de
# impacto medio/baixo e moeda sem relacao nao bloqueiam; moeda 'All'
# bloqueia. Consistencia: os pontos de chamada do runner usam os MESMOS
# valores do config.
import re
from pathlib import Path

from engine.data.ff_calendar import FF_CALENDAR_URL, high_impact_window

ROOT = Path(__file__).resolve().parents[1]


def _config_janela():
    src = (ROOT / 'engine/agents/forex_role_pipeline.py').read_text(
        encoding='utf-8')
    m = re.search(r'before_min=(\d+),\s*after_min=(\d+)', src)
    assert m, 'config da janela nao encontrado no pipeline'
    return int(m.group(1)), int(m.group(2))


def _evento(*, currency='EUR', impact='High', epoch):
    return dict(title='CPI', currency=currency, impact=impact,
                forecast='1.0%', previous='0.9%',
                sourceURL=FF_CALENDAR_URL, source='forex_factory',
                epoch=epoch)


def _janela(events, now, before, after):
    return high_impact_window(events, 'frxEURUSD', now,
                              before_min=before, after_min=after)


def test_borda_antes_dentro_bloqueia_fora_libera():
    before, after = _config_janela()
    epoch = 10_000_000
    ev = [_evento(epoch=epoch)]
    dentro = epoch - (before * 60 - 60)  # 1 min dentro da borda inicial
    fora = epoch - (before * 60 + 60)    # 1 min fora da borda inicial
    assert _janela(ev, dentro, before, after)['abstain'] is True
    assert _janela(ev, fora, before, after)['abstain'] is False


def test_borda_depois_dentro_bloqueia_fora_libera():
    before, after = _config_janela()
    epoch = 10_000_000
    ev = [_evento(epoch=epoch)]
    dentro = epoch + (after * 60 - 60)   # 1 min dentro da borda final
    fora = epoch + (after * 60 + 60)     # 1 min fora da borda final
    assert _janela(ev, dentro, before, after)['abstain'] is True
    assert _janela(ev, fora, before, after)['abstain'] is False


def test_controles_impacto_e_moeda():
    before, after = _config_janela()
    epoch = 10_000_000
    now = epoch  # centro da janela
    for impacto in ('Medium', 'Low'):
        assert _janela([_evento(impact=impacto, epoch=epoch)],
                       now, before, after)['abstain'] is False
    # moeda sem relacao com frxEURUSD (EUR/USD) nao bloqueia
    assert _janela([_evento(currency='JPY', epoch=epoch)],
                   now, before, after)['abstain'] is False
    # 'All' bloqueia qualquer par
    assert _janela([_evento(currency='All', epoch=epoch)],
                   now, before, after)['abstain'] is True


def test_runner_usa_a_mesma_janela_do_config():
    before, after = _config_janela()
    src = (ROOT / 'scripts/aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    padrao = 'before_min={}, after_min={}'.format(before, after)
    assert padrao in src, (
        'runner diverge do config de janela: esperado ' + padrao)
