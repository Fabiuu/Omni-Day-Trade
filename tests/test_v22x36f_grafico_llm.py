"""Grafico 3/4 (decisão registrada): LLMs de direcao recebem velas + sinais."""
from engine.agents.team import build_team
from engine.agents.base import DirectionalAgent
from tests.test_forex_team_directional_optin import FakeLlmClient


def _keys(team, nome):
    for a in team:
        if isinstance(a, DirectionalAgent) and a.name == nome:
            return a.source_keys
    raise AssertionError(nome)


def test_default_off_source_keys_legado():
    team = build_team(FakeLlmClient(), 'fake', profile='forex_v1',
                      directional_enabled=True)
    assert _keys(team, 'favor') == ('indicators', 'synthesis_vote')
    assert _keys(team, 'synthesis') == ('specialist_votes',)
    assert _keys(team, 'analyst_news') == ('forex_news_packet',)


def test_on_llms_recebem_velas_e_sinais():
    team = build_team(FakeLlmClient(), 'fake', profile='forex_v1',
                      directional_enabled=True, grafico_enabled=True)
    for nome in ('favor', 'contra', 'multiround_debate', 'risk_debate',
                 'synthesis'):
        keys = _keys(team, nome)
        assert 'candles_ohlc' in keys and 'chart_signals' in keys
    # Fumi (noticias) segue so com o pacote oficial
    assert _keys(team, 'analyst_news') == ('forex_news_packet',)
