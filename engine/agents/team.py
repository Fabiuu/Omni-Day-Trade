"""Montagem do time de agentes do debate."""
from engine.agents.analysts import EntryTimerAgent, NewsAnalyst, TechnicalAnalyst, VolatilityAnalyst, ContextScoreAnalyst
from engine.agents.analysts import (forex_technical_vote, forex_volatility_vote,
                                    forex_entry_timer_vote, forex_context_vote)
from engine.agents.timemachine import forex_monte_carlo_vote
from engine.agents.base import ShadowAgent, DirectionalAgent
from engine.agents.base import NumericDirectionalAgent
from engine.agents.debaters import ContraAgent, FavorAgent
from engine.agents.debate_rounds import MultiRoundDebateAgent
from engine.agents.risk_debate import RiskDebateAgent
from engine.agents.llm import LlmClient
from engine.agents.synthesis import SynthesisAgent
from engine.agents.timemachine import MonteCarloAgent
from engine.agents.knowledge import get_role_knowledge, compose_directional_system


FOREX_V1_ROLE_NAMES = tuple(cls.name for cls in (
    FavorAgent, ContraAgent, TechnicalAnalyst, VolatilityAnalyst, NewsAnalyst,
    EntryTimerAgent, MonteCarloAgent, ContextScoreAnalyst, MultiRoundDebateAgent,
    RiskDebateAgent, SynthesisAgent,
))


def build_team(
    client: LlmClient,
    model: str,
    *,
    profile: str = "legacy",
    directional_enabled: bool = False,
    numeric_directional_enabled: bool = False,
    azathoth_directional_enabled: bool = False,
    memory_enabled: bool = True,
    debate_rounds: int = 0,
    debate_max_calls: int = 8,
    debate_active: bool = True,
    risk_debate_rounds: int = 0,
    risk_debate_max_calls: int = 5,
    memory_store=None,
    tolerant_parse: bool = False,
    retry_invalid_response: bool = False,
    retry_policy: str = 'cego',  # pacote5: 'seletivo' = sem retry cego (runner)
    rationale_max: int = 500,  # pacote5: limite estrito da rationale (runner usa 1000; prompt segue pedindo 450)
    prompt_variant: str = 'atual',  # v22k: default ON de producao e a flag do runner; engine = legado
    pre_treino_enabled: bool = False,  # v22x36f item 13a/b (decisão registrada): playbook M15 + checklist nos 6 LLMs
    grafico_enabled: bool = False,  # v22x36f grafico 3/4 (decisão registrada): LLMs recebem 20 velas OHLC + sinais do estudo
) -> list:
    """Time padrão; debate multi-rodada é opcional e o voto dele conta.

    debate_rounds=0 (padrão) mantém o time idêntico ao original — nenhuma
    chamada de IA a mais. Com debate_rounds>=1, acrescenta o agente
    multiround_debate ativo (debate_active=False só para pesquisa em
    sombra), sempre com no mínimo 2 rodadas para a rodada 2 responder ao
    oponente; 2 rodadas + síntese = 5 chamadas, dentro do orçamento
    padrão debate_max_calls=8. No perfil forex_v1 o debate entra sempre.
    """
    if type(memory_enabled) is not bool:raise ValueError("memory_enabled must be bool")
    if type(directional_enabled) is not bool:
        raise ValueError("directional_enabled must be bool")
    if type(numeric_directional_enabled) is not bool:
        raise ValueError("numeric_directional_enabled must be bool")
    if numeric_directional_enabled and not directional_enabled:
        raise ValueError("numeric_directional_enabled requires directional_enabled=True")
    if type(azathoth_directional_enabled) is not bool:
        raise ValueError("azathoth_directional_enabled must be bool")
    if azathoth_directional_enabled and not numeric_directional_enabled:
        raise ValueError("azathoth_directional_enabled requires numeric_directional_enabled=True")
    if numeric_directional_enabled and profile != "forex_v1":
        raise ValueError("numeric_directional_enabled requires profile=forex_v1")
    if directional_enabled and profile != "forex_v1":
        raise ValueError("directional_enabled requires profile=forex_v1")
    if type(pre_treino_enabled) is not bool:
        raise ValueError("pre_treino_enabled must be bool")
    if type(grafico_enabled) is not bool:
        raise ValueError("grafico_enabled must be bool")
    if type(debate_active) is not bool:
        raise ValueError("debate_active must be bool")
    if profile not in ("legacy", "forex_v1"):
        raise ValueError("invalid team profile")
    if profile == "forex_v1":
        debate_rounds = max(2, debate_rounds)
        risk_debate_rounds = max(1, risk_debate_rounds)
    elif debate_rounds > 0:
        debate_rounds = max(2, debate_rounds)
    team = [
        FavorAgent(client, model), ContraAgent(client, model),
        ShadowAgent(TechnicalAnalyst()), ShadowAgent(VolatilityAnalyst()),
        ShadowAgent(NewsAnalyst()), ShadowAgent(EntryTimerAgent()),
        ShadowAgent(MonteCarloAgent()), ShadowAgent(ContextScoreAnalyst()),
        ShadowAgent(SynthesisAgent(client, model)),
    ]
    if debate_rounds > 0:
        debate_agent = MultiRoundDebateAgent(
            client, model,
            rounds=debate_rounds,
            max_calls=debate_max_calls,
            memory_store=memory_store,
        )
        if debate_active:
            debate_agent.shadow = False
            team.insert(-1, debate_agent)
        else:
            team.insert(-1, ShadowAgent(debate_agent))
    if risk_debate_rounds > 0:
        team.insert(
            -1,
            ShadowAgent(RiskDebateAgent(
                client, model,
                rounds=risk_debate_rounds,
                max_calls=risk_debate_max_calls,
            )),
        )

    if profile == "forex_v1":
        team = [a.inner if isinstance(a, ShadowAgent) else a for a in team]
        for agent in team:
            setattr(agent, "shadow", False)

    if directional_enabled:
        # Explicit input requirements, not proof of eligibility/freshness (caller owns it).
        sources = {'analyst_news': ('forex_news_packet',), 'synthesis': ('specialist_votes',),
                   'favor': ('indicators', 'synthesis_vote'), 'contra': ('indicators', 'synthesis_vote'),
                   'multiround_debate': ('indicators',), 'risk_debate': ('indicators',)}
        # v22x36f grafico 3/4 (decisão registrada): com a flag, os LLMs de
        # direcao recebem tambem as ~20 velas OHLC compactas e os
        # sinais do estudo (chaves so existem no pool com ODT_GRAFICO;
        # default OFF = source_keys legado byte-identico).
        if grafico_enabled:
            for _nome in ('favor', 'contra', 'multiround_debate',
                          'risk_debate', 'synthesis'):
                sources[_nome] = sources[_nome] + ('candles_ohlc',
                                                   'chart_signals')
        team = [DirectionalAgent(a, client, model, system_prompt=compose_directional_system(a.name, incluir_pre_treino=pre_treino_enabled),
                                 source_keys=sources[a.name], memory_enabled=memory_enabled,
                                 tolerant_parse=tolerant_parse,
                                 retry_invalid_response=retry_invalid_response,
                                 prompt_variant=prompt_variant,
                                 rationale_max=rationale_max,
                                 retry_policy=retry_policy) if a.name in sources else a for a in team]

        # Numeric directional agents (forex only): wrap inner analysts, no LLM calls
        # Only applied when numeric_directional_enabled=True (opt-in)
        if numeric_directional_enabled:
            numeric_wrappers = {
                # v22x36f grafico 2/4: 'chart_signals'/'chart_last_candle'
                # so existem no pool com ODT_GRAFICO=1; sem elas o
                # contexto fica byte-identico (chave ausente nao entra).
                # so existem no pool com ODT_GRAFICO=1; sem a flag o
                # source_keys fica legado (chave ausente NAO pode
                # derrubar o voto para 'missing').
                'analyst_technical': (forex_technical_vote, ('indicators',)
                                      + (('chart_signals', 'chart_last_candle')
                                         if grafico_enabled else ())),
                'analyst_volatility': (forex_volatility_vote, ('indicators', 'close', 'regime')),
                # frente 1: entry_timer e context_score votam de verdade
                # (CALL/PUT/ESPERAR), nao sao mais so guard/modificador.
                'entry_timer': (forex_entry_timer_vote, ('indicators', 'close')),
                'analyst_context_score': (forex_context_vote, ('indicators', 'close', 'regime')),
            }
            if azathoth_directional_enabled:
                numeric_wrappers['timemachine'] = (forex_monte_carlo_vote, ('returns', 'duration_s', 'granularity_s', 'gross_payout'))
            team = [
                NumericDirectionalAgent(a, numeric_wrappers[a.name][0], source_keys=numeric_wrappers[a.name][1])
                if a.name in numeric_wrappers else a
                for a in team
            ]

    for agent in team:
        agent.role_knowledge = get_role_knowledge(agent.name)
        if hasattr(agent, "inner"):
            agent.inner.role_knowledge = agent.role_knowledge
    return team


def build_shadow_research_team(client,model,conn,*,rounds=2,max_calls=5,risk_rounds=1,risk_max_calls=4):
    """Explicit research opt-in. No process/provider startup and no orders.

    Defaults add at most9calls/candidate, inside existing globalclientlimits.
    Persistent memory is local; outcomes only via verified contract adapter.
    """
    from engine.agents.memory import AgentMemoryStore
    memory=AgentMemoryStore(conn)
    return build_team(client,model,debate_rounds=rounds,debate_max_calls=max_calls,
                      debate_active=False,
                      risk_debate_rounds=risk_rounds,risk_debate_max_calls=risk_max_calls,
                      memory_store=memory),memory
