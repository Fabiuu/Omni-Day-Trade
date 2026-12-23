"""Ciclo de análise e operação do motor."""
from __future__ import annotations

import inspect
import json
import math
import os
import time
import asyncio
from datetime import datetime, timezone
from typing import Optional

from engine.agents.decision_logger import DecisionLogger
from engine.agents.confidence import compute_confidence, log_confidence
from engine.agents.scoreboard import Scoreboard, EvaluationScope
from engine.data.market_domain import MarketDomain, get_default_symbols, validate_symbol
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from engine.data.news import EconomicCalendar
from engine.models import Candidate, Decision, Direction, Mode, Regime, SignalSet
from engine.risk.manager import DayState
from engine.signals.filters import break_even_win_rate, passes_gates
from engine.signals.indicators import compute_indicators, detect_regime
from engine.signals.price_structure import analyze_price_structure, events_to_dashboard
from engine.storage.db import log_journal

# v21 (decisão registrada, fonte): especialistas independentes que
# podem votar em paralelo na coleta forex (nao consomem synthesis_vote
# nem specialist_votes). Concorrencia baixa de proposito (free tier).
_COLLECT_PARALLEL_IDS = frozenset((
    'analyst_technical', 'analyst_volatility', 'analyst_news',
    'entry_timer', 'analyst_context_score',
    'timemachine', 'multiround_debate', 'risk_debate'))
_COLLECT_PARALLEL_CONCURRENCY = 3
from decimal import Decimal, InvalidOperation
from engine.config import get_settings
from engine.storage.payout_sinal_medicao import le_flag_item11, mede_payout_sinal

def _asset_class_for_symbol(symbol: str) -> str:
    """Return the asset class for a trading symbol."""
    return "forex" if symbol.startswith("frx") else "synthetic_index"


def _pilha_sem_texto(exc):
    # v22x37h: pilha so com funcao:arquivo:linha (ate 12 quadros). NUNCA
    # a mensagem da excecao nem a linha de codigo (podem carregar dado).
    try:
        import traceback
        from os.path import basename
        quadros = traceback.extract_tb(exc.__traceback__)[-12:]
        return [f'{basename(q.filename)}:{q.lineno}:{q.name}'
                for q in quadros]
    except Exception:
        return []


class Orchestrator:
    @property
    def agents(self):
        # Materializacao preguiçosa do time (agents_factory): roda uma
        # unica vez no primeiro acesso; depois segue a lista cacheada.
        if self._agents is None and self._agents_factory is not None:
            self._agents = list(self._agents_factory() or [])
            self._agents_factory = None
        return self._agents if self._agents is not None else []

    @agents.setter
    def agents(self, value):
        self._agents = list(value or [])
        self._agents_factory = None

    def __init__(
        self,
        mode: Mode = Mode.OBSERVE,
        *,
        conn=None,
        symbols=None,
        agents=None,
        scoreboard=None,
        risk_manager=None,
        executor=None,
        calendar=None,
        payout_provider=None,
        day_state=None,
        duration_s: int = 120,
        analysis_granularity_s: int = 60,
        margin: float = 0.02,
        alert_queue=None,
        collector_health_limits=None,
        # T59: parâmetros opcionais para modelos externos
        allowed_context_symbols: Optional[frozenset[str]] = None,
        clock=None,
        # T65: market domain isolation
        market_domain: MarketDomain = MarketDomain.BINARY,
        allowed_symbols: Optional[frozenset[str]] = None,
        # T141: ciclo paper por preço (opcional; escopo proxy separado)
        paper_cycle=None,
        fixture_execution_harness=None,
        # Frente D: adaptador de modelos reais, para proveniência de IA no journal
        model_adapter=None,
        # P2: ablação de memória SÓ para comparador offline A/B (nunca produto)
        memory_ablation: bool = False,
        memory_account_ref=None,
        memory_cross_account=False,
        research_observer_runner=None,
        forex_directional_enabled=False,
        forex_cycle_input=None,
        forex_monotonic=None,
        # PAYOUT_BELOW_MIN: optional configured reference payout (not broker quote)
        forex_payout_total_config=None,
        # Forex proposal adapter (optional, only when forex_directional_enabled)
        forex_proposal_adapter=None,
        forex_stake_usd=None,
        forex_context_roles_enabled=False,
        forex_context_role_provider=None,
        forex_atlas_max_adjustment=0.05,
        forex_collection_observer=None,
        # Lazy-load de agentes (assistente): fabrica aditiva; quando
        # agents e None e a fabrica vem preenchida, o time so e montado no
        # primeiro acesso a .agents. Default None = comportamento atual.
        agents_factory=None,
    ) -> None:
        # Cache preguiçoso do time inicializado antes de qualquer
        # validacao: a property .agents depende desses atributos.
        self._agents = None
        self._agents_factory = None
        if type(forex_directional_enabled) is not bool:raise ValueError('forex_directional_enabled must be bool')
        if type(forex_context_roles_enabled) is not bool:
            raise ValueError('forex_context_roles_enabled must be bool')
        if forex_context_roles_enabled and (not forex_directional_enabled or not callable(forex_context_role_provider)):
            raise ValueError('context roles require forex directional and callable provider')
        from engine.agents.forex_context_roles import _is_finite_number
        if not _is_finite_number(forex_atlas_max_adjustment) or not 0<=forex_atlas_max_adjustment<=0.05:
            raise ValueError('invalid forex_atlas_max_adjustment')
        if forex_collection_observer is not None and (not forex_directional_enabled or not callable(forex_collection_observer)):
            raise ValueError('forex_observer_requires_directional_callable')
        self.forex_collection_observer=forex_collection_observer
        self.forex_context_roles_enabled=forex_context_roles_enabled
        self.forex_context_role_provider=forex_context_role_provider
        self.forex_atlas_max_adjustment=forex_atlas_max_adjustment
        self.forex_payout_total_config = None
        self.forex_min_payout_total = None
        self.forex_payout_filtered_signals = 0
        self._forex_payout_filtered_keys = set()
        if forex_payout_total_config is not None:
            if isinstance(forex_payout_total_config, bool):
                raise ValueError('forex_payout_total_config cannot be boolean')
            try:
                payout_val = Decimal(str(forex_payout_total_config))
            except (InvalidOperation, ValueError, TypeError):
                raise ValueError('forex_payout_total_config must be a valid decimal string')
            if not payout_val.is_finite() or payout_val < Decimal('1') or payout_val > Decimal('100'):
                raise ValueError('forex_payout_total_config must be finite and between 1 and 100')
            self.forex_payout_total_config = payout_val
            # Load threshold from config at construction time
            settings = get_settings()
            self.forex_min_payout_total = settings.forex_min_payout_total
        self.forex_directional_enabled=forex_directional_enabled
        self.forex_cycle_input=forex_cycle_input
        self.forex_monotonic=forex_monotonic if forex_monotonic is not None else time.monotonic
        self._forex_phase_state={}
        if forex_stake_usd is not None and type(forex_stake_usd) is not Decimal:
            raise ValueError('forex_stake_invalid')
        self._forex_stake_usd = forex_stake_usd
        # Forex proposal adapter (optional, only when forex_directional_enabled)
        self._forex_proposal_adapter = None
        if forex_directional_enabled:
            if forex_proposal_adapter is not None:
                # Import only when forex is ON
                from engine.data.forex_proposal import DerivForexProposal
                if type(forex_proposal_adapter) is not DerivForexProposal:
                    raise ValueError('forex_proposal_adapter must be DerivForexProposal instance')
                self.forex_proposal_adapter = forex_proposal_adapter
            # Load threshold from config whenever forex flag is ON, even if config is None
            settings = get_settings()
            self.forex_min_payout_total = settings.forex_min_payout_total
        self.mode = Mode(mode)
        self.conn = conn
        self.market_domain = MarketDomain(market_domain)
        # Default allowed symbols per domain; user can restrict known symbols
        if forex_directional_enabled:
            # issue 8: universo forex real de 25 (recibo publico);
            # fora dele (sintetico/ouro) segue recusado fail-closed.
            forex_pairs=FOREX_UNIVERSE_20261112
            self.allowed_symbols=forex_pairs if allowed_symbols is None else frozenset(allowed_symbols)
            if not self.allowed_symbols<=forex_pairs:raise ValueError('invalid_forex_symbols')
        elif allowed_symbols is not None:
            self.allowed_symbols = frozenset(allowed_symbols)
            if not self.allowed_symbols <= get_default_symbols(self.market_domain):
                raise ValueError("Symbols outside market domain")
        else:
            self.allowed_symbols = get_default_symbols(self.market_domain)

        # Filter provided symbols against allowed set
        provided_symbols = list(symbols or [])
        self._discover_symbols = not provided_symbols
        self.symbols = [s for s in provided_symbols if validate_symbol(s, self.allowed_symbols)]
        # Log skipped symbols
        for s in provided_symbols:
            if not validate_symbol(s, self.allowed_symbols):
                self._log("symbol_skipped", {"symbol": s, "reason": "wrong_market_domain"})

        self.research_observer_runner = research_observer_runner
        self._research_frames = []
        if agents is None and agents_factory is not None:
            # Caminho preguiçoso: nao constroi o time no boot; o primeiro
            # acesso a .agents materializa e cacheia (ver property abaixo).
            self._agents = None
            self._agents_factory = agents_factory
        else:
            self._agents_factory = None
            self.agents = list(agents or [])
        self._default_scoreboard = scoreboard is None
        self.scoreboard = scoreboard or (Scoreboard(conn) if conn is not None else None)
        self.risk_manager = risk_manager
        # Perfil contract120: granularidade de ANÁLISE escolhida pelo host
        # (padrão 60 = comportamento anterior). Não altera contrato, risco,
        # cadência de decisão nem cooldowns.
        from engine.data.history_repository import validate_granularity
        self.analysis_granularity_s = validate_granularity(analysis_granularity_s)
        self.executor = executor
        # Ponte PC-nuvem (frente F): dict de bridge.wiring.build_pc_side ou None.
        self.pc_bridge = None
        self.calendar = calendar
        self.payout_provider = payout_provider
        self.day_state = day_state
        # Origem do ultimo payout efetivo devolvido por _payout
        # ('provider', 'cached' ou 'piso'; None antes da 1a chamada).
        self._ultimo_payout_origem = None
        self.duration_s = duration_s
        self.margin = margin
        self.alert_queue = alert_queue
        self.collector_health_limits = collector_health_limits
        # T59
        self.allowed_context_symbols = self.allowed_symbols if allowed_context_symbols is None else self.allowed_symbols & frozenset(allowed_context_symbols)
        self.clock = clock
        self.paper_cycle = paper_cycle
        self.model_adapter = model_adapter
        # T235: explicit offline-only alternate sink, never a fallback executor.
        # All production approval/revalidation gates still run before this sink.
        self.fixture_execution_harness = fixture_execution_harness
        if fixture_execution_harness is not None:
            from engine.jobs.demo_execution_harness import DemoExecutionHarness
            if (type(fixture_execution_harness) is not DemoExecutionHarness
                    or fixture_execution_harness.conn is not conn or executor is not None):
                raise ValueError('isolated_fixture_handoff_required')

        # T66: DecisionLogger determinístico
        self.decision_logger = DecisionLogger(conn) if conn is not None else None
        # P2: memória cumulativa DEFAULT-ON no caminho normal (não é research
        # opt-in). Ausência/falha gera estado claro e BLOQUEIA abertura de
        # novas operações até recuperar a garantia de memória; nunca segue
        # silenciosamente como se lembrasse. Ablação existe só para o
        # comparador offline A/B (parâmetro explícito), nunca em produto.
        self.memory_ledger = None
        self.memory_context = None
        self._memory_blocked = False
        if conn is not None and not memory_ablation:
            try:
                from engine.agents.memory_ledger import MemoryLedger
                from engine.agents.memory_context import MemoryContextBuilder
                self.memory_ledger = MemoryLedger(conn)
                # partição de conta: memory_account_ref (sessão autenticada) OU
                # memory_cross_account=True explícito. Sem nenhum: fail-closed
                # (nada elegível), nunca fallback automático.
                self.memory_context = MemoryContextBuilder(
                    self.memory_ledger, account_ref=memory_account_ref,
                    cross_account=bool(memory_cross_account))
            except Exception as exc:
                self._memory_blocked = True
        self._cycle_counter = time.time_ns() // 1_000_000  # único entre reinícios (idempotência do logger)

    @property
    def forex_stake_usd(self):
        return self._forex_stake_usd

    @property
    def forex_proposal_adapter(self):
        return self._forex_proposal_adapter

    @forex_proposal_adapter.setter
    def forex_proposal_adapter(self, adapter):
        if adapter is not None:
            from engine.data.forex_proposal import DerivForexProposal, check_adapter_stake
            if type(adapter) is not DerivForexProposal:
                raise ValueError('forex_proposal_adapter must be DerivForexProposal instance')
            check_adapter_stake(adapter, getattr(self, 'forex_stake_usd', None))
        self._forex_proposal_adapter = adapter

    async def collect_forex_votes(self, candidate, *, trusted_scope, eligible_symbols, contexts, monotonic=None, context_roles_enabled=False, context_role_inputs=None, extra_symbols=None, official_gate=None, vol_gate=None, tokei_factor=1.0, parallel_specialists=False, cycle_anchor_mono=None, parallel_concurrency=None, parallel_favor_contra=False, phase_timing=None, agent_timeout_s=None, stagger_specialists_s=None, phase_deadline_mono=None, phase_budget_s=None, phase_gate_disponivel=False):
        # v22u (assistente item 1): timeout POR AGENTE — quem nao responde
        # ate o prazo vira abstencao (reason_code 'collect_timeout', conta
        # presenca no quorum, sem voto), NUNCA trava a decisao. Kwarg
        # ADITIVO: default None = legado byte-identico (sem wait_for).
        if agent_timeout_s is not None:
            # i249 (issue #249 parte 2, ordem 10:45:13): timeout POR
            # PROVEDOR/AGENTE = dict {nome_agente: segundos}. Aditivo:
            # o scalar (int/float) continua aceito com a MESMA regra
            # fail-closed; dict com chave nao-str ou valor invalido
            # (tipo, finite, >0) tambem = invalid_agent_timeout_s.
            if type(agent_timeout_s) is dict:
                for _k, _v in agent_timeout_s.items():
                    if type(_k) is not str:
                        raise ValueError('invalid_agent_timeout_s')
                    if type(_v) not in (int, float) or isinstance(_v, bool) \
                            or not math.isfinite(_v) or _v <= 0:
                        raise ValueError('invalid_agent_timeout_s')
            elif type(agent_timeout_s) not in (int, float) or isinstance(agent_timeout_s, bool) \
                    or not math.isfinite(agent_timeout_s) or agent_timeout_s <= 0:
                raise ValueError('invalid_agent_timeout_s')
        # v22f (decisão registrada): concorrencia dos independentes
        # parametrizavel por kwarg ADITIVO (default None = constante do
        # engine, 3 — testes pinados intactos); o runner do ensaio opta
        # por 6 (sem 429 no smoke v22d, meta span<35s). Fail-closed.
        if parallel_concurrency is None:
            parallel_concurrency = _COLLECT_PARALLEL_CONCURRENCY
        if type(parallel_concurrency) is not int or not 1 <= parallel_concurrency <= 16:
            raise ValueError('invalid_parallel_concurrency')
        # v22h (decisão registrada): favor e contra NAO dependem um do
        # outro (ambos leem so a sintese) — roda-los em PARALELO apos
        # a sintese economiza uma latencia inteira (no smoke v22g das
        # 11:59: 12,3s). Kwarg ADITIVO fail-closed: default False =
        # sequencial legado byte-a-byte; o runner do ensaio opta por
        # True. Ordem de fases (especialistas -> sintese ->
        # favor/contra), quorum e limiares INTOCÁVEIS.
        if parallel_favor_contra not in (True, False):
            raise ValueError('invalid_parallel_favor_contra')
        # v22j (decisão registrada, item 2): timing do CICLO por etapa —
        # dict ADITIVO preenchido in-place (especialistas_s, sintese_s,
        # favor_contra_s, medidos com o MESMO clock da coleta).
        # Default None = nada e preenchido (legado byte-identico).
        # Medicao passiva: nao altera ordem, quorum, limiar ou fluxo.
        if phase_timing is not None and type(phase_timing) is not dict:
            raise ValueError('invalid_phase_timing')
        # v22x36h (decisão registrada item 2 / 16:12): orcamento por fase
        # contra o prazo global (E-5s, calculado pelo runner no MESMO
        # clock): se o tempo restante NAO cobre o custo estimado da
        # proxima fase, ela NAO comeca e a coleta segue com o que ja
        # tem (abstencao por ausencia; quorum/limiares intactos).
        # Kwargs ADITIVOS: default None = legado byte-identico.
        if phase_deadline_mono is not None and (type(phase_deadline_mono) not in (int, float)
                or isinstance(phase_deadline_mono, bool)
                or not math.isfinite(phase_deadline_mono)):
            raise ValueError('invalid_phase_deadline_mono')
        if phase_gate_disponivel not in (True, False):
            raise ValueError('invalid_phase_gate_disponivel')
        if phase_budget_s is not None and (type(phase_budget_s) is not dict
                or any(type(v) not in (int, float) or isinstance(v, bool)
                       or not math.isfinite(v) or v <= 0
                       for v in phase_budget_s.values())):
            raise ValueError('invalid_phase_budget_s')

        # Bug 21: orcamento de fase e deadline DURO cumulativo, nao so
        # gate de inicio. Antes a fase que cabia no papel rodava ate o
        # timeout cheio do agente (25s) mesmo com budget de 15s, e a
        # decisao passava de 60s (3 fases x 25s). Agora cada agente e
        # cortado no restante da fase e vira ABSTAIN
        # (collect_timeout). O teto cumulativo (especialistas ->
        # sintese -> favor_contra) garante coleta <= soma dos budgets
        # a partir do inicio da votacao, e fase que termina cedo
        # devolve folga para a seguinte.
        # Gate de inicio = o proprio budget duro: fase so comeca se
        # o budget inteiro dela couber ate o deadline. Gate estimado
        # MAIOR que o budget (legado 25/15/15 contra budget 18/12/12)
        # pulava fase que cabia no teto duro e esvaziava a coleta
        # (sem votos, sem coleta_span) sem ganhar seguranca: a fase
        # nunca passa do budget. Agente nunca
        # chamado = 'missing', sem presenca no quorum
        # (collect_timeout conta presenca so de quem rodou e
        # estourou). Fase pulada pula as dependentes.
        _coleta_t0 = {'mono': None}
        _fase_limite = {'mono': None}
        _fase_decisao = {}
        _fase_pulada = {'nome': None}
        _ORDEM_FASES = ('especialistas', 'sintese', 'favor_contra')

        def _deadline_fase(fase):
            if phase_deadline_mono is None and phase_budget_s is None:
                return None
            limite = phase_deadline_mono
            if phase_budget_s is not None:
                acumulado = 0.0
                for nome_fase in _ORDEM_FASES:
                    b = phase_budget_s.get(nome_fase)
                    if type(b) in (int, float):
                        acumulado += float(b)
                    if nome_fase == fase:
                        break
                if acumulado > 0 and _coleta_t0['mono'] is not None:
                    teto = _coleta_t0['mono'] + acumulado
                    limite = teto if limite is None else min(limite, teto)
            return limite

        def _abre_fase(fase):
            # Caminho legado sem budget/deadline: nenhuma leitura
            # extra de relogio (relogio escalonado de teste/campo
            # mudaria os recebimentos) e nenhuma fase pulada.
            if phase_deadline_mono is None and phase_budget_s is None:
                _fase_limite['mono'] = None
                return True
            agora = None
            if _coleta_t0['mono'] is None:
                agora = clock()
                _coleta_t0['mono'] = agora
            _fase_limite['mono'] = _deadline_fase(fase)
            if _fase_pulada['nome'] is not None:
                return False
            if fase in _fase_decisao:
                return _fase_decisao[fase]
            cabe = True
            if phase_gate_disponivel:
                # Ciclo 40s: quorum dos DISPONIVEIS - a fase comeca com
                # qualquer fatia restante ate o limite cumulativo dela
                # (nao exige o budget inteiro caber); quem nao responde
                # na fatia vira ABSTAIN collect_timeout e o quorum
                # (5 direcionais no perfil) decide com quem chegou.
                # Sem fatia nenhuma, fase pulada como antes.
                limite = _fase_limite['mono']
                if limite is not None:
                    if agora is None:
                        agora = clock()
                    cabe = agora < limite
            elif phase_deadline_mono is not None \
                    and phase_budget_s is not None:
                custo = phase_budget_s.get(fase)
                if type(custo) in (int, float):
                    if agora is None:
                        agora = clock()
                    cabe = agora + float(custo) <= phase_deadline_mono
            _fase_decisao[fase] = cabe
            if not cabe:
                _fase_pulada['nome'] = fase
            return cabe
        """Isolated staged collection, never an execution or run_cycle hook.

        Caller owns source eligibility/TTL. Only six enabled LLM wrappers run;
        numeric agents opt-in via team flag. Memory comes from the account-bound
        builder.
        """
        from engine.agents.base import DirectionalAgent, NumericDirectionalAgent
        from engine.agents.directional_contract import AGENT_IDS, build_directional_vote
        from engine.agents.synthesis import _FOREX_SPECIALISTS, build_forex_specialist_packet
        from engine.agents.llm import OPENROUTER_TRADE_CONTEXT
        if type(context_roles_enabled) is not bool:raise ValueError('invalid_context_roles_enabled')
        clock = monotonic or time.monotonic
        records, receipts, rationales = {}, {}, {}
        agent_errors = {}
        agent_error_fases = {}
        agent_error_stacks = {}
        def envelope():
            # v22c (registro:59): ancora do ciclo propagada em TODO
            # envelope construido aqui (pacotes das dependentes, retorno da
            # coleta = envelope do smoke/journal). Default None = legado.
            return build_directional_vote(records, trusted_scope=trusted_scope,
                eligible_symbols=eligible_symbols, received_mono=receipts, now_mono=clock(),
                profile='forex_v1', trusted_stake=(1 if getattr(self,'forex_stake_usd',None) is None else self.forex_stake_usd), extra_symbols=extra_symbols,
                cycle_anchor_mono=cycle_anchor_mono)
        envelope()  # Validate trusted scope before any provider/memory call.
        if (type(contexts) is not dict or any(k not in AGENT_IDS or type(v) is not dict
                                             for k,v in contexts.items())):
            raise ValueError('invalid_forex_contexts')
        names=[a.name for a in self.agents]
        if len(names)!=len(set(names)) or any(n not in AGENT_IDS for n in names):
            raise ValueError('invalid_forex_agents')
        memory_summaries={}
        role_view=None
        if context_roles_enabled:
            if (type(context_role_inputs) is not dict or set(context_role_inputs)!=
                    {'events','as_of_epoch','broker_market_open','usd_context','max_age_s'}):
                raise ValueError('invalid_context_role_inputs')
            from engine.agents.forex_role_pipeline import prepare_role_readings
            role_view=prepare_role_readings(enabled=True,symbol=trusted_scope['symbol'],extra_symbols=extra_symbols,official_gate=official_gate,vol_gate=vol_gate,tokei_factor=tokei_factor,conta={'demo':'DEMO','real':'REAL'}.get(trusted_scope.get('environment')),**context_role_inputs)
            if role_view['block_new_entries']:
                return dict(records=records,received_mono=receipts,rationales=rationales,envelope=envelope(),
                    role_readings=role_view['readings'],block_new_entries=True,
                    agent_errors=agent_errors)
        agents={a.name:a for a in self.agents if type(a) in (DirectionalAgent, NumericDirectionalAgent)}
        memory_scope={k:trusted_scope[k] for k in ('broker','product','contract_family',
                      'asset_class','symbol','environment','duration_s')}
        memory_scope.update(granularity_s=60, provenance_class='demo_analysis')
        async def _run_one(name):
            # Profiling nao pode consumir leituras do relogio da
            # coleta quando desligado (legado byte-identico).
            _ag_t0=clock() if phase_timing is not None else None
            agent=agents.get(name)
            if agent is None:return
            ctx=dict(contexts.get(name,{}))
            for key in ('memory_package','specialist_votes','synthesis_vote','role_readings'):ctx.pop(key,None)
            ctx.update(symbol=trusted_scope['symbol'],duration_s=trusted_scope['duration_s'])
            if role_view is not None:ctx['role_readings']=role_view['readings']
            if name=='synthesis':
                env=envelope()
                available={a.id for a in env.agents if a.status=='available'}
                # pacote7: o parser do runner aceita rationale ate 1000; o
                # pacote da sintese limita a 500. Corta so o TEXTO mostrado
                # a sintese (501..1000) e marca o corte com reticencias (final
                # com 500); acima de 1000 segue falhando.
                # frente 1: rationale do ESPERAR tambem entra no pacote
                # da sintese (dado presente, sem direcao).
                _com_esperar=available|{a.id for a in env.agents
                                        if a.reason_code=='esperar'}
                ctx['specialist_votes']=build_forex_specialist_packet(env,
                    {k:(v[:499]+'\u2026' if type(v) is str and 500<len(v)<=1000 else v)
                     for k,v in rationales.items() if k in _FOREX_SPECIALISTS and k in _com_esperar})
            elif name in ('favor','contra'):
                entry=next(a for a in envelope().agents if a.id=='synthesis')
                # frente 1: sintese ESPERAR e dado presente p/ favor e
                # contra votarem; sem isso eles abstinham por 'missing'
                # mesmo com a coleta completa.
                if entry.status=='available' or entry.reason_code=='esperar':
                    ctx['synthesis_vote']=dict(agent='synthesis',status=entry.status,
                        action=entry.action or 'ESPERAR',
                        confidence=entry.confidence,
                        rationale=rationales.get('synthesis',''))
            view=dict(status='unavailable',direction=None,confidence=None,rationale='',reason_code='model_unavailable')
            memory_ok=True
            if getattr(agent, 'memory_enabled', False):
                if self.memory_context is None or self._memory_blocked:memory_ok=False
                else:
                    try:
                        ctx['memory_package']=self.memory_context.package(role=name,scope=memory_scope,
                            decision_id=trusted_scope['decision_id'],as_of=int(self._utc_now().timestamp()))
                    except Exception:memory_ok=False
            async def _analyze():
                # No settlement exists for this decision yet. No borrowed
                # result, free text, or project identifiers enter this path.
                context = None
                utc_now = getattr(self, '_utc_now', None)
                if name == 'synthesis' and callable(utc_now):
                    # Only the protected HTTP route evaluates this clock.
                    context = dict(papel=name, par=trusted_scope['symbol'],
                                   hora=lambda: int(utc_now().timestamp() * 1000),
                                   direcao='ESPERAR', resultado=None,
                                   votos=ctx.get('specialist_votes', ()))
                token = OPENROUTER_TRADE_CONTEXT.set(context)
                try:
                    return await agent.analyze_direction(candidate, ctx)
                finally:
                    OPENROUTER_TRADE_CONTEXT.reset(token)

            # Bug 21: fase vencida = ABSTAIN mesmo sem memoria ok
            # (antes o ramo memory_ok=False escapava do deadline e
            # registrava model_unavailable, nao abstencao por prazo).
            if _fase_limite['mono'] is not None and \
                    _fase_limite['mono'] - clock() <= 0:
                records[name]=dict(scope=dict(trusted_scope),
                    status='unavailable',action=None,confidence=None,
                    reason_code='collect_timeout')
                receipts[name]=clock()
                return
            if memory_ok:
                from engine.agents.prompts import memory_summary_audit
                audit = memory_summary_audit(ctx)
                if audit is not None:
                    memory_summaries[name] = audit
                # i249 (issue #249 parte 2, ordem 10:45:13): timeout POR
                # PROVEDOR/AGENTE. Scalar = prazo unico (legado v22u
                # byte-identico). Dict = prazo do agente pelo nome;
                # agente AUSENTE do mapa = SEM wait_for (legado
                # byte-identico).
                _prazo=None
                if type(agent_timeout_s) is dict:
                    if name in agent_timeout_s:
                        _prazo=agent_timeout_s[name]
                elif agent_timeout_s is not None:
                    _prazo=agent_timeout_s
                # Bug 21: o restante da fase capa o timeout do agente;
                # sem restante, ABSTAIN registrado sem chamar o agente
                # (nunca trava a decisao nem inventa voto).
                if _fase_limite['mono'] is not None:
                    _restante=_fase_limite['mono']-clock()
                    if _restante <= 0:
                        view=dict(status='unavailable',direction=None,
                                  confidence=None,rationale='',
                                  reason_code='collect_timeout')
                        records[name]=dict(scope=dict(trusted_scope),
                            status=view['status'],action=view['direction'],
                            confidence=view['confidence'],
                            reason_code=view['reason_code'])
                        receipts[name]=clock()
                        return
                    _prazo=_restante if _prazo is None else min(
                        float(_prazo), _restante)
                if _prazo is not None:
                    # Bug 25: cancelamento DURO - wait_for esperava o
                    # agente que ignora cancelamento (shield/retry/
                    # sync) e o ciclo passava de 100s. Estouro =
                    # cancela, graca curta, ABANDONA e segue ABSTAIN.
                    from engine.application.ciclo_deadline import (
                        aguardar_com_deadline_duro)
                    try:
                        view=await aguardar_com_deadline_duro(
                            _analyze(),timeout_s=_prazo,clock=clock)
                    except asyncio.TimeoutError:
                        # v22u (assistente item 1): estouro vira abstencao
                        # registrada; o motivo entra no envelope/log e o
                        # agente NAO trava a decisao.
                        view=dict(status='unavailable',direction=None,
                                  confidence=None,rationale='',
                                  reason_code='collect_timeout')
                    except Exception as exc:
                        # v22x36zi (decisão registrada): excecao
                        # inesperada do agente = abstencao registrada
                        # (nome + CLASSE do erro, NUNCA str(exc) - o
                        # texto pode carregar dado do provedor). O
                        # ciclo segue; guarda de timeout intacto.
                        view=dict(status='unavailable',direction=None,
                                  confidence=None,rationale='',
                                  reason_code='agent_error')
                        agent_errors[name]=type(exc).__name__
                        agent_error_fases[name]='com_timeout'
                        agent_error_stacks[name]=_pilha_sem_texto(exc)
                else:
                    try:
                        view=await _analyze()
                    except Exception as exc:
                        # v22x36zi: idem no caminho sem timeout.
                        view=dict(status='unavailable',direction=None,
                                  confidence=None,rationale='',
                                  reason_code='agent_error')
                        agent_errors[name]=type(exc).__name__
                        agent_error_fases[name]='sem_timeout'
                        agent_error_stacks[name]=_pilha_sem_texto(exc)
            if phase_timing is not None:
                # Bug 25 profiling: duracao e desfecho por agente
                # (aditivo em timing_etapas_s; so numeros/codigo).
                _ag_ini=locals().get('_ag_t0')
                if _ag_ini is not None:
                    phase_timing['agente_'+name+'_s']=round(
                        clock()-_ag_ini,3)
                phase_timing['agente_'+name+'_motivo']=str(
                    view.get('reason_code'))
            records[name]=dict(scope=dict(trusted_scope),status=view['status'],action=view['direction'],
                confidence=view['confidence'],reason_code=view['reason_code'])
            receipts[name]=clock()
            # frente 1: rationale do ESPERAR tambem e auditavel.
            if view['status']=='available' or view.get('reason_code')=='esperar':
                if view.get('rationale'):rationales[name]=view['rationale']
        # v21 (decisão registrada, fonte): os 6 especialistas
        # INDEPENDENTES (sem synthesis_vote/specialist_votes no ctx) rodam
        # em paralelo com concorrencia baixa SOMENTE com opt-in
        # (parallel_specialists=True, default OFF: caminho legado
        # sequencial byte-a-byte). Ordem especialistas -> synthesis ->
        # favor/contra, quorum e limiares INTOCÁVEIS nos dois modos.
        if parallel_specialists:
            _sem=asyncio.Semaphore(parallel_concurrency)
            # v22x4 (decisão registrada): 429 de TPM na Groq com os 5
            # especialistas LLM disparados JUNTOS - com
            # stagger_specialists_s (segundos; None/0 = legado
            # byte-identico) cada um ARRANCA i*stagger depois do
            # inicio da fase, espalhando os tokens na janela.
            _stagger=(float(stagger_specialists_s)
                      if stagger_specialists_s else 0.0)
            async def _guarded(name, _idx=0):
                if _stagger and _idx:
                    _sono=_stagger*_idx
                    if _fase_limite['mono'] is not None:
                        _sono=min(_sono, max(
                            0.0, _fase_limite['mono']-clock()))
                    if _sono > 0:
                        await asyncio.sleep(_sono)
                # Bug 25: fila do semaforo tambem tem teto - quem
                # nao arranca ate o limite da fase vira ABSTAIN
                # collect_timeout sem chamar o agente tarde.
                if _fase_limite['mono'] is not None:
                    from engine.application.ciclo_deadline import (
                        aguardar_com_deadline_duro)
                    try:
                        await aguardar_com_deadline_duro(
                            _sem.acquire(),
                            deadline_mono=_fase_limite['mono'],
                            clock=clock)
                    except TimeoutError:
                        records[name]=dict(
                            scope=dict(trusted_scope),
                            status='unavailable',action=None,
                            confidence=None,
                            reason_code='collect_timeout')
                        receipts[name]=clock()
                        if phase_timing is not None:
                            phase_timing['agente_'+name+'_motivo']=(
                                'collect_timeout_fila')
                        return
                    try:
                        await _run_one(name)
                    finally:
                        _sem.release()
                else:
                    async with _sem:await _run_one(name)
            _fase_t0=clock() if phase_timing is not None else None
            if _abre_fase('especialistas'):
                for name in _FOREX_SPECIALISTS:
                    if name not in _COLLECT_PARALLEL_IDS:await _run_one(name)
                _par=[n for n in _FOREX_SPECIALISTS
                      if n in _COLLECT_PARALLEL_IDS]
                # frente 1: stagger so entre especialistas LLM (TPM);
                # numericos (technical/volatility/entry/contexto/timemachine)
                # arrancam ja e nao empurram o ultimo LLM pra fora da janela.
                _llm_par={'analyst_news', 'multiround_debate', 'risk_debate'}
                _idx_llm={}
                for _n in _par:
                    if _n in _llm_par:
                        _idx_llm[_n]=len(_idx_llm)
                await asyncio.gather(*(_guarded(n, _idx_llm.get(n, 0))
                                       for n in _par))
            if phase_timing is not None:phase_timing['especialistas_s']=phase_timing.get('especialistas_s',0.0)+(clock()-_fase_t0)
            _fase_t0=clock() if phase_timing is not None else None
            if _abre_fase('sintese'):
                await _run_one('synthesis')
            if phase_timing is not None:phase_timing['sintese_s']=phase_timing.get('sintese_s',0.0)+(clock()-_fase_t0)
            # v22h (decisão registrada): favor e contra leem so a
            # sintese (ja gravada acima) — paralelo, sem somar
            # latencia. Fase anterior/posterior intacta.
            _fase_t0=clock() if phase_timing is not None else None
            if _abre_fase('favor_contra'):
                if parallel_favor_contra:
                    await asyncio.gather(*(_run_one(n)
                                           for n in ('favor', 'contra')))
                else:
                    for name in ('favor','contra'):await _run_one(name)
            if phase_timing is not None:phase_timing['favor_contra_s']=phase_timing.get('favor_contra_s',0.0)+(clock()-_fase_t0)
        else:
            for name in (*_FOREX_SPECIALISTS, 'synthesis', 'favor', 'contra'):
                _fase_t0=clock() if phase_timing is not None else None
                if _abre_fase('sintese' if name=='synthesis' else
                              'favor_contra' if name in ('favor','contra')
                              else 'especialistas'):
                    await _run_one(name)
                if phase_timing is not None:
                    _k=('sintese_s' if name=='synthesis' else
                        'favor_contra_s' if name in ('favor','contra') else
                        'especialistas_s')
                    phase_timing[_k]=phase_timing.get(_k,0.0)+(clock()-_fase_t0)
        # Fase pulada pelo gate de deadline e fato da coleta, nao
        # ausencia comum: o runner classifica o prazo global com
        # motivo explicito em vez de esconder em no_quorum.
        _pulada=({'phase_skipped': _fase_pulada['nome']}
                 if _fase_pulada['nome'] else {})
        if role_view is not None:
            return dict(records=records,received_mono=receipts,rationales=rationales,envelope=envelope(),
                role_readings=role_view['readings'],block_new_entries=False,
                agent_errors=agent_errors, **_pulada,
                **({'memory_summaries': memory_summaries} if memory_summaries else {}))
        return dict(records=records,received_mono=receipts,rationales=rationales,envelope=envelope(),
            agent_errors=agent_errors,
            agent_error_fases=agent_error_fases,
            agent_error_stacks=agent_error_stacks, **_pulada,
            **({'memory_summaries': memory_summaries} if memory_summaries else {}))

    def select_forex_votes(self, collected, *, trusted_scope, eligible_symbols, now_mono, weight_would_be=None, extra_symbols=None, cycle_anchor_mono=None):
        """Reuse pure forex selection, then journal canonical eleven-vote diagnostics.

        Learning stays off. Would-be weights are caller diagnostics, not computed
        by legacy Scoreboard. No run_cycle/runner hook or execution authority.
        """
        from engine.agents.directional_contract import AGENT_IDS, build_directional_vote
        from engine.agents.directional_selection import select
        if weight_would_be is not None and (type(weight_would_be) is not dict or any(
                k not in AGENT_IDS or type(v) not in (int,float) or not .5<=v<=2
                for k,v in weight_would_be.items())):
            raise ValueError('invalid_weight_diagnostic')
        args=dict(trusted_scope=trusted_scope,eligible_symbols=eligible_symbols,
                  received_mono=collected['received_mono'],now_mono=now_mono,
                  profile='forex_v1',trusted_stake=(1 if getattr(self,'forex_stake_usd',None) is None else self.forex_stake_usd),extra_symbols=extra_symbols,
                  cycle_anchor_mono=cycle_anchor_mono)
        env=build_directional_vote(collected['records'],**args)
        selection=select(collected['records'],**args,policy_weights=tuple((a,'1') for a in AGENT_IDS),
                         **{k:trusted_scope[k] for k in ('weight_version','config_version','memory_version')})
        votes=[dict(agent=e.id,status=e.status,action=e.action,confidence=e.confidence,
                    reason_code=e.reason_code,weight_effective=1.0,
                    weight_would_be=(weight_would_be or {}).get(e.id)) for e in env.agents]
        self._log('forex_directional_decision',dict(decision_id=trusted_scope['decision_id'],
            scope=dict(trusted_scope),selector_version=selection.version,result=selection.result,
            reason=selection.result,execution_allowed=False,votes=votes,weight_learning=False,
            memory_version=trusted_scope['memory_version']))
        return selection

    def _utc_now(self) -> datetime:
        """Retorna agora em UTC, usando clock injetado para testes determinísticos."""
        if self.clock is not None:
            value = self.clock() if callable(self.clock) else self.clock
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)
        return datetime.now(timezone.utc)

    async def _value(self, value, *args):
        result = value(*args) if callable(value) else value
        return await result if inspect.isawaitable(result) else result

    @staticmethod
    def paper_record_rejeicoes() -> int:
        """Total de rejeicoes de registro paper no processo (fix #128):
        0 = nenhuma. Leitura do contador falha_memoria; nunca levanta."""
        try:
            from engine.data.falha_memoria import contadores
            return int(contadores().get('paper_cycle_record', 0))
        except Exception:
            return 0

    def _medidor_acerto_update(self, outcomes) -> None:
        """Item A (medidor ON desde o inicio): 1 atualizacao por episodio
        liquidado, idempotente por position_id. Falha NUNCA afeta o ciclo:
        contador falha_memoria['medidor_acerto'] + warning (padrao #128)."""
        import logging
        try:
            from engine.storage.medidor_acerto import MedidorAcerto
            row = self.conn.execute(
                "SELECT file FROM pragma_database_list WHERE name='main'"
            ).fetchone()
            if not row or not row[0]:
                return
            medidor = MedidorAcerto(row[0])
            for out in outcomes:
                if getattr(out, 'outcome', None) in ('win', 'loss'):
                    medidor.computar_acertos_episodio(out.position_id)
        except Exception as exc:
            try:
                from engine.data.falha_memoria import registra_falha
                registra_falha('medidor_acerto', exc)
            except Exception as exc_guard:
                logging.getLogger('odt.cadeia').warning(
                    'medidor_acerto: contador indisponivel: %s', exc_guard)

    def _registra_posicao_paper(self, *, signal_id, symbol, direction,
                                regime, payout, votes, decided_ts) -> bool:
        """Decisao aprovada -> posicao paper. Rejeicao NUNCA passa em
        silencio (fix #128): journal de erro + contador
        falha_memoria['paper_cycle_record'] (alerta no status/pulso).
        A falha nao afeta a decisao. Devolve True quando registra."""
        try:
            return bool(self.paper_cycle.record_decision(
                signal_id=signal_id, symbol=symbol, direction=direction,
                regime=regime, duration_s=self.duration_s, payout=payout,
                votes=votes, decided_ts=decided_ts))
        except Exception as exc:
            # Contador PRIMEIRO (nunca levanta): a rejeicao conta e
            # alerta mesmo se o journal estiver indisponivel.
            import logging
            log = logging.getLogger('odt.cadeia')
            try:
                from engine.data.falha_memoria import registra_falha
                registra_falha('paper_cycle_record', exc)
            except Exception as exc_guard:
                log.warning('paper_cycle_record: contador indisponivel: %s',
                            exc_guard)
            try:
                self._log("error", {"step": "paper_cycle_record",
                                    "message": str(exc)})
            except Exception as exc_guard2:
                log.warning('paper_cycle_record: journal indisponivel: %s',
                            exc_guard2)
            return False

    def _log(self, kind: str, payload: dict) -> None:
        if self.conn is not None:
            log_journal(self.conn, kind, payload)

    def _ai_calls_details(self) -> dict:
        """Frente D: proveniência das chamadas de IA da decisão para o journal.

        Despeja os registros do adaptador (provider/model/outcome/latência;
        nunca prompts nem segredos). Sem adaptador, devolve {}.
        """
        if self.model_adapter is None:
            return {}
        return {"ai_calls": self.model_adapter.drain_summary()}

    async def _payout(self, symbol: str) -> float:
        """Payout efetivo em convencao TOTAL (stake+lucro), NUNCA 0.0.

        Ordem (fix #128): provider ao vivo (proposta Deriv DEMO) ->
        cached_payout valido (>1) -> piso forex_min_payout_total
        (default 1.75) logado. Provider que falha ou devolve valor
        invalido (nao-finito ou <=1 = taxa) cai no fallback com log,
        nunca propaga lixo. Todo fallback e logado: nada silencioso.
        """
        origem = None
        if self.payout_provider is not None:
            try:
                value = await self._value(self.payout_provider, symbol)
                if isinstance(value, dict):
                    value = value.get(symbol, value.get("payout", 0.0))
                value = float(value)
                if math.isfinite(value) and value > 1.0:
                    self._ultimo_payout_origem = 'provider'
                    return value
                origem = 'payout_provider_invalido'
            except Exception:
                origem = 'payout_provider_erro'
        try:
            cached = float(getattr(self, "cached_payout", 0.0))
        except Exception:
            cached = 0.0
        if math.isfinite(cached) and cached > 1.0:
            if origem is not None:
                self._log_payout_fallback(origem, cached)
            self._ultimo_payout_origem = 'cached'
            return cached
        piso = self.forex_min_payout_total
        if piso is None:
            try:
                from engine.config import Settings as _Settings
                piso = _Settings.model_fields[
                    'forex_min_payout_total'].default
            except Exception:
                piso = 1.75
        piso = float(piso)
        self._log_payout_fallback(origem or 'sem_payout_real', piso)
        self._ultimo_payout_origem = 'piso'
        return piso

    def _log_payout_fallback(self, origem: str, valor: float) -> None:
        """Fallback de payout nunca e silencioso: warning + journal."""
        import logging
        logging.getLogger('odt.cadeia').warning(
            'payout_fallback origem=%s valor=%.2f', origem, valor)
        self._log("payout_fallback", {"origem": origem,
                                      "valor": round(float(valor), 6)})

    def _read_running(self) -> bool:
        """Lê a flag running do engine_state. True = ligado, False = parado."""
        if self.conn is None:
            return True
        import sqlite3
        try:
            row = self.conn.execute("SELECT value FROM engine_state WHERE key='running'").fetchone()
        except sqlite3.OperationalError as exc:
            if "no such table: engine_state" not in str(exc):
                raise
            # Banco incompleto: falha fechado para ordens, observação continua.
            return False
        if row is None:
            return False
        return row[0] == '1'

    def _filter_news_items(self, news_items: list[dict], domain: MarketDomain) -> list[dict]:
        """Only known domain-compatible items. Unknown provenance fails closed."""
        from engine.data.source_registry import ALL_SOURCES
        categories = {src.id.lower(): src.category for src in ALL_SOURCES}
        aliases = {"fed": "central_bank", "ecb": "central_bank",
                   "bbcbusiness": "business", "bbcworld": "world", "cnbcmarkets": "markets",
                   "agenciabrasileconomia": "economia", "agenciabrasilinternacional": "internacional"}
        categories.update(aliases)
        shared = {"central_bank", "economic", "geopolitics", "business", "markets", "world", "economia", "internacional"}
        allowed = shared | {"binary"}
        result = []
        for item in news_items:
            if not isinstance(item, dict):
                continue
            source_category = categories.get(str(item.get("source", "")).lower(), "")
            explicit_category = str(item.get("category", "")).lower()
            if source_category and explicit_category and source_category != explicit_category:
                continue
            # Both known source and explicit metadata must be compatible.
            if source_category and source_category not in allowed:
                continue
            if explicit_category and explicit_category not in allowed:
                continue
            if (explicit_category or source_category) in allowed:
                result.append(dict(item))
        return result

    def _build_news_summary(self, news_items: list[dict]) -> str:
        """Resumo de notícias: uma linha por item, com timestamp UTC (ideia 2).
        Determinístico e offline; delega a engine.data.news_oneline."""
        from engine.data.news_oneline import build_news_oneline_summary
        return build_news_oneline_summary(news_items)

    async def _run_forex_directional_cycle(self):
        """Explicit offline analysis input. Never falls back to execution."""
        packet=await self._value(self.forex_cycle_input) if self.forex_cycle_input is not None else None
        # Audit defaults defined ONCE at function entry for ALL hold paths
        audit_defaults = dict(
            higher_payout_side=None,
            higher_payout_status='unavailable',
            comparison_basis='payout_total_ratio'
        )
        if packet is None:
            self._log('forex_directional_hold',dict(result='HOLD',reason='input_missing',execution_allowed=False,missing=[],**audit_defaults))
            return
        if type(packet) is not dict or set(packet) not in ({'candidate','trusted_scope','contexts','eligible_symbols'}, {'candidate','trusted_scope','contexts','eligible_symbols','timing'}):
            raise ValueError('invalid_forex_cycle_packet')
        candidate=packet['candidate'];scope=packet['trusted_scope'];eligible=packet['eligible_symbols']
        symbol=getattr(getattr(candidate,'signal',None),'symbol',None)
        pairs=FOREX_UNIVERSE_20261112  # issue 8: 25 pares
        if (symbol not in pairs or symbol not in self.symbols or type(scope) is not dict
                or scope.get('symbol')!=symbol or getattr(candidate,'duration_s',None)!=900
                or self.duration_s!=900 or type(eligible) is not frozenset
                or symbol not in eligible or not eligible<=pairs or not eligible<=self.allowed_symbols):
            raise ValueError('invalid_forex_cycle_scope')
        mono=self.forex_monotonic
        def stamp():
            value=mono()
            if type(value) not in (int,float) or not __import__('math').isfinite(value):raise ValueError('invalid_forex_clock')
            return value
        start=stamp(); timing=packet.get('timing'); phase='single'; state=None
        def hold(reason, **extra):
            self._log('forex_directional_hold',dict(result='HOLD',reason=reason,phase=phase,
                decision_id=scope['decision_id'],execution_allowed=False,missing=[],**audit_defaults,**extra))
        if 'timing' in packet:
            if (type(timing) is not dict or set(timing)!={'next_entry_ms','candle_asof_ms'}
                    or any(type(v) is not int or not 0<v<=2**53 for v in timing.values())):
                raise ValueError('invalid_forex_timing')
            now=int(self._utc_now().timestamp()*1000); entry=timing['next_entry_ms']; candle=timing['candle_asof_ms']
            phase='final' if entry-now<=60000 else 'prep'
            if now>=entry:hold('entry_elapsed',latency_s=0,candle_age_ms=now-candle);return
            previous=self._forex_phase_state.get(symbol)
            if previous is not None and entry<previous[0]:raise ValueError('forex_entry_regressed')
            state=previous if previous is not None and previous[0]==entry else (entry,None,False,False)
            if state[1] is not None and start<state[1]:raise ValueError('forex_clock_regressed')
            if not 0<=now-candle<=60000:
                if phase=='prep' and previous is not None and previous[0]==entry and not previous[2]:
                    self._forex_phase_state[symbol]=(*state[:3],True)
                hold('candle_stale',latency_s=0,candle_age_ms=now-candle);return
            if state[2] or (phase=='prep' and not state[3] and state[1] is not None and start-state[1]<180):return
        # PAYOUT_BELOW_MIN filter: check configured payout against threshold AFTER timing validation
        if getattr(self, 'forex_proposal_adapter', None) is None and self.forex_payout_total_config is not None:
            # Derive entry epoch from timing for dedup key (exact milliseconds)
            entry_epoch = None
            if timing is not None and 'next_entry_ms' in timing:
                entry_epoch = timing['next_entry_ms']  # use exact milliseconds for dedup key
            else:
                entry_epoch = scope.get('decision_id', 0)
            dedup_key = (scope.get('signal_id'), symbol, entry_epoch)
            if self.forex_payout_total_config < self.forex_min_payout_total:
                # Bound check only when adding a NEW cut key
                if len(self._forex_payout_filtered_keys) >= 4096 and dedup_key not in self._forex_payout_filtered_keys:
                    raise RuntimeError('forex_payout_filtered_keys exceeded bound')
                # Only increment if this is a NEW dedup key
                if dedup_key not in self._forex_payout_filtered_keys:
                    self.forex_payout_filtered_signals += 1
                    self._forex_payout_filtered_keys.add(dedup_key)
                self._log('forex_directional_hold', dict(
                    result='HOLD',
                    reason='PAYOUT_BELOW_MIN',
                    phase=phase,
                    decision_id=scope['decision_id'],
                    symbol=symbol,
                    payout_total=str(self.forex_payout_total_config),
                    min_payout_total=str(self.forex_min_payout_total),
                    payout_source='config',
                    payout_is_live=False,
                    filtered_signals_count=self.forex_payout_filtered_signals,
                    execution_allowed=False,
                    **audit_defaults,
                ))
                return
            # If equal or above threshold, do NOT track in dedup set (only cut keys stored)
        roles_on=getattr(self,'forex_context_roles_enabled',False)
        role_inputs=None
        if roles_on:
            try:
                raw=await self._value(self.forex_context_role_provider,symbol)
                if type(raw) is not dict or set(raw)!={'events','broker_market_open','usd_context','max_age_s'}:
                    raise ValueError('invalid_role_provider')
                role_inputs=dict(raw,as_of_epoch=self._utc_now().timestamp())
            except Exception:
                hold('context_roles_unavailable',latency_s=stamp()-start)
                return
        collected=await self.collect_forex_votes(candidate,trusted_scope=scope,
            eligible_symbols=eligible,contexts=packet['contexts'],monotonic=stamp,
            **({'context_roles_enabled':True,'context_role_inputs':role_inputs} if roles_on else {}))
        if roles_on:
            self._log('forex_context_readings',dict(decision_id=scope['decision_id'],scope=dict(scope),
                readings=collected['role_readings'],execution_allowed=False))
            if collected['block_new_entries']:
                hold('tokei_blocked',latency_s=stamp()-start,
                    role_readings=collected['role_readings'])
                return
        end=stamp(); latency=end-start
        if latency<0:raise ValueError('forex_clock_regressed')
        selection=self.select_forex_votes(collected,trusted_scope=scope,eligible_symbols=eligible,now_mono=end)
        reason=selection.result; metrics=dict(latency_s=latency)
        if roles_on:
            from engine.agents.forex_role_pipeline import prepare_role_readings,apply_role_confidence
            refreshed=prepare_role_readings(enabled=True,symbol=symbol,
                conta={'demo':'DEMO','real':'REAL'}.get(scope.get('environment')),
                **dict(role_inputs,as_of_epoch=self._utc_now().timestamp()))
            if refreshed['block_new_entries']:
                hold('tokei_blocked_after_analysis',latency_s=latency,role_readings=refreshed['readings'])
                return
            winning=[a.confidence for a in collected['envelope'].agents
                if a.status=='available' and a.action==selection.result]
            if selection.result in ('CALL','PUT') and winning:
                confidence=sum(winning)/len(winning)
                adjusted=apply_role_confidence(enabled=True,usd_context=role_inputs['usd_context'],
                    symbol=symbol,direction=selection.result,confidence=confidence,
                    max_adjustment=self.forex_atlas_max_adjustment,
                    as_of_epoch=self._utc_now().timestamp(),max_age_s=role_inputs['max_age_s'])
                metrics.update(consolidated_confidence=adjusted['adjusted_confidence'],
                    consolidated_confidence_before=confidence,atlas_adjustment=adjusted['adjustment'],
                    confidence_method='mean_available_winning_votes',confidence_calibrated=False)

        if timing is not None:
            after=int(self._utc_now().timestamp()*1000); age=after-candle
            stale=after<now or not 0<=age<=60000
            self._forex_phase_state[symbol]=(entry,start,phase=='final',phase=='prep' and stale)
            metrics['candle_age_ms']=age
            if stale:reason='candle_stale_after_analysis'
            if after>=entry:reason='entry_elapsed'
            if phase=='final' and latency>60:
                reason='final_latency_exceeded'
                self._log('forex_final_latency_warning',dict(symbol=symbol,latency_s=latency,execution_allowed=False))
        adapter = getattr(self, 'forex_proposal_adapter', None)
        payout_log = {}
        # Initialize higher payout audit fields for ALL directional holds (POST-VOTE only)
        # These are for later outcome audit, NOT for decision making
        payout_log.update(
            higher_payout_side=None,          # 'CALL', 'PUT', 'TIE', or None
            higher_payout_status='unavailable',  # 'valid' or 'unavailable'
            comparison_basis='payout_total_ratio'
        )
        if adapter is not None and selection.result in ('CALL', 'PUT') and reason == selection.result:
            side = selection.result
            opposite = 'PUT' if side == 'CALL' else 'CALL'
            payout_log = dict(symbol=symbol, selected_side=side, opposite_side=opposite,
                payout_source='unavailable', payout_is_live=False, raw_payout=None,
                ask_price=None, payout_total=None, min_payout_total=str(self.forex_min_payout_total),
                opposite_payout=None, opposite_ask=None, opposite_ratio=None, opposite_status='unavailable',
                higher_payout_side=None, higher_payout_status='unavailable', comparison_basis='payout_total_ratio')
            chosen = None
            other = None
            try:
                chosen = await adapter.quote(symbol, side)
                adapter.freshness(chosen, symbol, side)
            except Exception:
                chosen = None
            if chosen is not None:
                try:
                    other = await adapter.quote(symbol, opposite)
                    other_ratio = adapter.freshness(other, symbol, opposite)
                    payout_log.update(opposite_payout=str(other.payout), opposite_ask=str(other.ask_price),
                        opposite_ratio=str(other_ratio), opposite_status='valid')
                except Exception:
                    pass
                try:
                    ratio = adapter.freshness(chosen, symbol, side)
                    payout_log.update(payout_source='deriv_proposal', payout_is_live=True,
                        raw_payout=str(chosen.payout), ask_price=str(chosen.ask_price), payout_total=str(ratio))
                except Exception:
                    chosen = None
                # Item 11 (medicao pura, LIGADA por padrao): compara o payout
                # cotado do contrato do sinal com o payout que a decisao de
                # fato usou (candidate.payout, do _payout com origem). So
                # registra: divergencia vira chave aditiva no audit +
                # evento 'payout_divergente' contado; NUNCA bloqueia nem
                # altera a decisao. Flag invalida: recusa o valor, cai no
                # default ligado com erro logado claro, sem derrubar o ciclo.
                if chosen is not None:
                    _lig11, _err11 = le_flag_item11()
                    if _err11 is not None:
                        import logging
                        logging.getLogger(__name__).error('%s', _err11)
                        self._log('item11_flag_invalida', dict(
                            decision_id=scope['decision_id'], symbol=symbol, erro=_err11))
                    if _lig11:
                        try:
                            _m11 = mede_payout_sinal(
                                ratio, fonte='deriv_proposal',
                                usado=getattr(candidate, 'payout', None),
                                origem_usado=getattr(self, '_ultimo_payout_origem', None),
                                duration_s=getattr(candidate, 'duration_s', 0))
                            if _m11 is not None:
                                payout_log['payout_sinal'] = _m11
                                if _m11['divergente']:
                                    self._payout_divergente_count = getattr(
                                        self, '_payout_divergente_count', 0) + 1
                                    self._log('payout_divergente', dict(
                                        decision_id=scope['decision_id'], symbol=symbol,
                                        contador=self._payout_divergente_count, **_m11))
                        except Exception as _exc11:
                            self._log('item11_medicao_erro', dict(
                                decision_id=scope['decision_id'], symbol=symbol,
                                error=str(_exc11)))
            # Proposal waits are part of the final latency and candle/entry checks.
            final_stamp = stamp()
            if final_stamp < end:raise ValueError('forex_clock_regressed')
            metrics['latency_s'] = final_stamp-start
            if timing is not None:
                after_quote = int(self._utc_now().timestamp()*1000)
                quote_age = after_quote-candle
                metrics['candle_age_ms'] = quote_age
                stale_quote_time = after_quote < after or not 0 <= quote_age <= 60000
                self._forex_phase_state[symbol]=(entry,start,phase=='final',phase=='prep' and stale_quote_time)
                if stale_quote_time:reason='candle_stale_after_analysis'
                if after_quote >= entry:reason='entry_elapsed'
                if phase=='final' and metrics['latency_s']>60:
                    reason='final_latency_exceeded'
                    self._log('forex_final_latency_warning',dict(symbol=symbol,latency_s=metrics['latency_s'],execution_allowed=False))
            # Final freshness recheck BOTH quotes; TIE/CALL/PUT audit only
            if reason == selection.result and chosen is not None and other is not None:
                try:
                    chosen_ratio = adapter.freshness(chosen, symbol, side)
                    other_ratio = adapter.freshness(other, symbol, opposite)
                    if chosen_ratio == other_ratio:
                        payout_log['higher_payout_side'] = 'TIE'
                    elif chosen_ratio > other_ratio:
                        payout_log['higher_payout_side'] = side
                    else:
                        payout_log['higher_payout_side'] = opposite
                    payout_log['higher_payout_status'] = 'valid'
                except Exception:
                    payout_log['higher_payout_side'] = None
                    payout_log['higher_payout_status'] = 'unavailable'
            if reason == selection.result:
                if chosen is None:
                    reason='PAYOUT_UNAVAILABLE'
                    payout_log.update(skip_reason='payout_unavailable', payout_is_live=False,
                        payout_source='unavailable', raw_payout=None, ask_price=None, payout_total=None)
                elif ratio < self.forex_min_payout_total:
                    reason='PAYOUT_BELOW_MIN'
                    key=(scope.get('signal_id'),symbol,timing['next_entry_ms'] if timing else scope['decision_id'])
                    if len(self._forex_payout_filtered_keys)>=4096 and key not in self._forex_payout_filtered_keys:
                        raise RuntimeError('forex_payout_filtered_keys exceeded bound')
                    if key not in self._forex_payout_filtered_keys:
                        self._forex_payout_filtered_keys.add(key)
                        self.forex_payout_filtered_signals+=1
                    payout_log.update(skip_reason='payout_below_min',filtered_signals_count=self.forex_payout_filtered_signals)
        # Ensure audit defaults present for non-adapter paths and early holds
        payout_log.setdefault('higher_payout_side', audit_defaults['higher_payout_side'])
        payout_log.setdefault('higher_payout_status', audit_defaults['higher_payout_status'])
        payout_log.setdefault('comparison_basis', audit_defaults['comparison_basis'])
        missing=[a.id for a in collected['envelope'].agents if a.status!='available']
        if self.forex_collection_observer is not None:
            observed=self.forex_collection_observer(scope=dict(scope),collected=collected,
                selection_result=selection.result,reason=reason,phase=phase,
                observed_ms=int(self._utc_now().timestamp()*1000),now_mono=stamp(),
                timing=timing,role_inputs=role_inputs,metrics=dict(metrics),payout=dict(payout_log))
            if inspect.isawaitable(observed):
                if inspect.iscoroutine(observed):observed.close()
                raise ValueError('synchronous_forex_observer_required')
        self._log('forex_directional_hold',dict(result='SKIP' if reason=='PAYOUT_UNAVAILABLE' else 'HOLD',selector_result=selection.result,
            reason=reason,decision_id=scope['decision_id'],missing=missing,execution_allowed=False,phase=phase,**metrics,**payout_log))

    async def run_cycle(self) -> None:
        if self.forex_directional_enabled:
            await self._run_forex_directional_cycle()
            return
        self._research_frames = []
        await self._run_baseline_cycle()
        if self.research_observer_runner is not None:
            from engine.agents.research_observers import record_observations
            try:
                await record_observations(self.conn, self.research_observer_runner, self._research_frames)
            except Exception:
                # Baseline decisions/orders are already durable; research must
                # never turn their success into a failed/retried cycle.
                pass
        self._maybe_run_hunter()
        self._research_frames = []

    def _maybe_run_hunter(self) -> None:
        """Cacador shadow-only (HUNTER_ENABLED default OFF). Import e execucao
        dentro da fronteira protegida: com o gate OFF nada e chamado nem
        escrito, e qualquer falha (incl. de import) nunca derruba o ciclo."""
        try:
            from engine.signals.hunter import HUNTER_ENABLED, run_hunter_cycle_observations
            if HUNTER_ENABLED:
                run_hunter_cycle_observations(self.conn, now_epoch=int(time.time()))
        except Exception:
            pass

    async def _run_baseline_cycle(self) -> None:
        """Analisa os símbolos configurados e registra cada etapa no journal."""
        if self.conn is None:
            raise RuntimeError("conexão SQLite obrigatória para o ciclo")

        # Incrementa contador de ciclo
        self._cycle_counter += 1
        cycle_id = self._cycle_counter

        # P2: settlement DEMO verificado vira memória factual imediata no
        # ledger a cada ciclo (default-on, batch bounded), sem esperar a
        # reflexão LLM nem a consolidação noturna
        if self.memory_ledger is not None and not self._memory_blocked:
            try:
                from engine.agents.memory import AgentMemoryStore
                from engine.agents.memory_runtime import (
                    link_verified_outcomes_to_ledger)
                linked = link_verified_outcomes_to_ledger(
                    AgentMemoryStore(self.conn), self.memory_ledger)
                if linked:
                    self._log("memory_outcomes_linked", {"count": len(linked)})
            except Exception as exc:
                self._memory_blocked = True
                self._log("memory_blocked", {"stage": "settlement_link",
                                             "error": type(exc).__name__})

        # Lê a flag de parada uma vez por ciclo
        running = self._read_running()

        # T141: reconcilia posições paper vencidas com os ticks já gravados.
        # Falha aqui nunca interrompe a análise do ciclo.
        if self.paper_cycle is not None:
            try:
                paper_outcomes = self.paper_cycle.on_new_prices()
                if paper_outcomes:
                    self._log("paper_outcomes", {"resolved": len(paper_outcomes)})
                    self._medidor_acerto_update(paper_outcomes)
            except Exception as exc:
                self._log("error", {"step": "paper_cycle", "message": str(exc)})

        try:
            from engine.collector_health import check_collector_health
            await check_collector_health(self.conn, self.collector_health_limits,
                                         queue=self.alert_queue)
        except Exception:
            # A observação informativa nunca pode interromper a análise do ciclo.
            pass

        # If no symbols configured, try to get from database (filtered by domain)
        symbols = self.symbols
        if self._discover_symbols:
            rows = self.conn.execute(
                "SELECT DISTINCT symbol FROM candles ORDER BY symbol").fetchall()
            all_symbols = [row[0] for row in rows]
            symbols = [s for s in all_symbols if validate_symbol(s, self.allowed_symbols)]

        events = []
        if self.calendar is not None and self.market_domain != MarketDomain.BINARY:
            if hasattr(self.calendar, "refresh"):
                try:
                    events = await self.calendar.refresh()
                except Exception as exc:
                    self._log("error", {"step": "economic_calendar", "message": str(exc)})
                    events = []
            else:
                events = getattr(self.calendar, "events", [])

        for symbol in symbols:
            # Skip symbols not in allowed set (defense in depth)
            if not validate_symbol(symbol, self.allowed_symbols):
                self._log("signal_skipped", {"symbol": symbol, "reason": "wrong_market_domain"})
                if self.decision_logger:
                    self.decision_logger.log_cut(
                        cycle_id=cycle_id,
                        signal_id=None,
                        stage="sinal",
                        reason="wrong_market_domain",
                        details={"symbol": symbol},
                    )
                continue

            # Confirmed contract evidence must belong to this product and symbol.
            # No migration/relabeling of legacy rows or paper outcomes is performed.
            if self._default_scoreboard and self.market_domain == MarketDomain.BINARY:
                self.scoreboard = Scoreboard(self.conn, scope=EvaluationScope(
                    broker="deriv", asset_class=_asset_class_for_symbol(symbol), product="options",
                    contract_family="rise_fall", symbol=symbol, environment="demo",
                    duration_s=self.duration_s))

            # contract120: o runtime consome o REPOSITÓRIO (fetch_page
            # bounded) via AnalysisSelection validada — nunca SQL cru solto.
            # A seleção descreve como LER o histórico local; NÃO altera
            # contrato, duração, stake, risco, latch nem fonte de preços.
            g = self.analysis_granularity_s
            from engine.agents.analysis_selection import AnalysisSelection
            from engine.agents.analysis_selection import receipt as analysis_receipt
            from engine.data.history_repository import fetch_page
            now_ts = int(self._utc_now().timestamp())
            # janela ancorada na ÚLTIMA vela disponível (dado, não relógio):
            # histórico parcial/atrasado ainda é lido; o cutoff anti-futuro
            # segue no instante real da decisão
            cutoff = (now_ts // 60) * 60
            anchor_row = self.conn.execute(
                "SELECT MAX(epoch) FROM candles WHERE symbol=? AND granularity_s=60"
                " AND epoch<?",  # velas futuras NUNCA ancoram a janela
                (symbol, cutoff)).fetchone()
            anchor = (int(anchor_row[0])
                      if anchor_row is not None and anchor_row[0] is not None
                      else now_ts)
            selection = AnalysisSelection(
                symbol=symbol, granularity_s=g, candle_type="standard_ohlc",
                display_type="candlestick",
                history_start_epoch=anchor - 201 * g, history_end_epoch=anchor + 60,
                evidence_refs=())
            page = fetch_page(self.conn, symbol, g,
                              selection.history_start_epoch,
                              selection.history_end_epoch,
                              cutoff_epoch=cutoff)
            bars = page["bars"][-200:]
            rec = analysis_receipt(selection, coverage={
                "bar_count": len(bars),
                "partial_history": page["partial_history"],
                "missing": page["missing"][:10],
            })
            # recibo de leitura: trilha interna (dl_*), fora do journal público
            self._log("dl_analysis_receipt", {"symbol": symbol, "receipt": rec})
            if len(bars) < 50:
                self._log("signal_skipped", {"symbol": symbol, "reason": "poucos candles"})
                if self.decision_logger:
                    self.decision_logger.log_cut(
                        cycle_id=cycle_id,
                        signal_id=None,
                        stage="sinal",
                        reason="poucos_candles",
                        details={"symbol": symbol, "count": len(bars)},
                    )
                continue
            from engine.models import Candle
            candles = [Candle(symbol, g, int(b["epoch"]), float(b["open"]),
                              float(b["high"]), float(b["low"]), float(b["close"]))
                       for b in bars]
            # T73: Price structure analysis (shadow indicator, no future look-ahead)
            # Isolated try/except: failure must not prevent indicators/gates/base decision
            price_structure = None
            dashboard_data = []
            try:
                price_structure = analyze_price_structure(candles)
                dashboard_data = events_to_dashboard(price_structure)
                self._log("dl_structure", {
                    "symbol": symbol,
                    "epoch": candles[-1].epoch,
                    "pivots_count": len(price_structure.get("pivots", [])),
                    "fvgs_count": len(price_structure.get("fvgs", [])),
                    "breaks_count": len(price_structure.get("breaks", [])),
                    "dashboard": dashboard_data,
                })
            except Exception as exc:
                # Log structure error but continue with indicators/gates/decision
                self._log("dl_structure_error", {
                    "symbol": symbol,
                    "epoch": candles[-1].epoch,
                    "error": str(exc),
                })
                price_structure = None
                dashboard_data = []

            try:
                indicators = compute_indicators(candles)
                regime = detect_regime(candles, indicators)
            except ValueError as exc:
                self._log("signal_skipped", {"symbol": symbol, "reason": str(exc)})
                if self.decision_logger:
                    self.decision_logger.log_cut(
                        cycle_id=cycle_id,
                        signal_id=None,
                        stage="sinal",
                        reason="indicadores_invalidos",
                        details={"symbol": symbol, "error": str(exc)},
                    )
                continue
            epoch = candles[-1].epoch

            # Persiste signal (sempre, para que shadow agents possam registrar votos na tabela votes)
            payout = await self._payout(symbol)
            direction = Direction.CALL if indicators.get("macd_hist", 0) >= 0 else Direction.PUT
            self.conn.execute("INSERT INTO signals (symbol, epoch, regime, indicators) VALUES (?,?,?,?)",
                              (symbol, epoch, regime.value, json.dumps(indicators)))
            self.conn.commit()
            signal_id = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]

            # T66: Log stage "sinal" executado
            if self.decision_logger:
                self.decision_logger.log_stage(decision_id=signal_id, stage="sinal", details={"symbol": symbol, "epoch": epoch})
                self.decision_logger.log_stage(decision_id=signal_id, stage="scout_dados", details={"symbol": symbol})

                # Frente D (D5): chamadas de IA deixadas por uma decisão
                # interrompida (exceção/cancelamento entre a chamada e o
                # drain) não podem ser atribuídas a ESTA decisão: despeja
                # como órfãs com registro próprio antes da fase sombra.
                orphan = self._ai_calls_details()
                if orphan and orphan["ai_calls"]["total"] > 0:
                    self._log("ai_calls_interrompidos",
                              {"signal_id_atual": signal_id, **orphan})

            self._log("signal", {"signal_id": signal_id, "symbol": symbol, "epoch": epoch,
                                  "regime": regime.value, "indicators": indicators})

            signal = SignalSet(symbol, epoch, indicators, regime)
            candidate = Candidate(signal, direction, payout, self.duration_s)

            # Contexto completo compartilhado por shadow e ativos
            context = {"symbol": symbol, "direction": direction.value, "payout": payout,
                       "duration_s": self.duration_s, "regime": regime.value,
                       "indicators": indicators}
            context["granularity_s"] = self.analysis_granularity_s
            context["close"] = float(candles[-1].close)
            context["returns"] = [
                float(candles[index].close / candles[index - 1].close - 1)
                for index in range(max(1, len(candles) - 120), len(candles))
            ]
            context["news_items"] = []
            context["news_summary"] = ""
            if self.market_domain != MarketDomain.BINARY:
                calendar_events = []
                try:
                    rows = self.conn.execute(
                        "SELECT title, impact, epoch, currency FROM economic_calendar_events "
                        "WHERE epoch >= ? AND epoch <= ? ORDER BY epoch",
                        (epoch - 7200, epoch + 7200),
                    ).fetchall()
                    calendar_events = [dict(zip(("title", "impact", "epoch", "currency"), row)) for row in rows]
                except Exception:
                    try:
                        calendar_events = [
                            {"title": event.event_name, "epoch": event.release_date}
                            for event in events if abs(event.release_date - epoch) <= 7200
                        ]
                    except AttributeError:
                        calendar_events = []
                titles = dict.fromkeys(str(event["title"]) for event in sorted(calendar_events, key=lambda item: item["epoch"]))
                summary_parts = ["; ".join(titles)] if titles else []
                rss_collector = getattr(self, "news_sentiment", None)
                if rss_collector is not None:
                    try:
                        await rss_collector.refresh()
                    except Exception as exc:
                        self._log("error", {"step": "news_sentiment", "message": str(exc)})
                # T65: Filter news items by domain
                context["news_items"] = []
                if rss_collector is not None and hasattr(rss_collector, "recent_items"):
                    try:
                        recent_items = rss_collector.recent_items(int(self._utc_now().timestamp()), limit=5)
                        # Filter by domain
                        filtered_items = self._filter_news_items(recent_items, self.market_domain)
                        context["news_items"] = filtered_items
                    except Exception as exc:
                        self._log("error", {"step": "news_items", "message": str(exc)})

                # Build news_summary from filtered items for prompt
                context["news_summary"] = self._build_news_summary(context["news_items"])
                if summary_parts:
                    # Include calendar events too
                    if context["news_summary"]:
                        context["news_summary"] = "; ".join(summary_parts) + "; " + context["news_summary"]
                    else:
                        context["news_summary"] = "; ".join(summary_parts)

            # contexto de mercado externo (funding/long-short) removido: Omni so binario
            context["market_context"] = {}

            # T65: Include market_domain in context for prompts (tests need this)
            context["market_domain"] = self.market_domain.value

            # P2: escopo estável da decisão (normalize_scope_key; timestamps
            # NUNCA fazem parte da chave) + snapshot comum ANTES do debate
            memory_snapshot = {
                "symbol": symbol, "direction": direction.value,
                "payout": float(payout),
                "duration_s": int(self.duration_s),
                "regime": regime.value,
                "granularity_s": int(self.analysis_granularity_s),
                "close": context.get("close"),
                "indicators": indicators,
            }
            memory_scope = {
                "broker": "deriv", "product": "options",
                "contract_family": "rise_fall",
                "asset_class": _asset_class_for_symbol(symbol), "symbol": symbol,
                "environment": "demo", "duration_s": int(self.duration_s),
                "granularity_s": int(self.analysis_granularity_s),
                "provenance_class": "demo_analysis",
            }

            context["votes"] = []
            if self.research_observer_runner is not None and len(self._research_frames) < 2:
                import copy
                try:
                    self._research_frames.append((copy.deepcopy(candidate), copy.deepcopy(context), signal_id))
                except Exception:
                    pass
            shadow_votes = []
            shadow_vote_objs = []

            # Fase shadow: sempre roda, mesmo com motor parado
            # Executa apenas analistas shadow e registra votos na tabela votes
            for agent in self.agents:
                if not getattr(agent, "shadow", False):
                    continue
                shadow_context = dict(context)
                shadow_context["votes"] = list(shadow_votes)
                if self.memory_context is not None and not self._memory_blocked:
                    try:
                        shadow_context["memory_package"] = self.memory_context.package(
                            role=getattr(agent, "name", "agent"),
                            scope=memory_scope, decision_id=str(signal_id),
                            as_of=int(self._utc_now().timestamp()))  # instante real
                    except Exception as exc:
                        self._memory_blocked = True
                        self._log("memory_blocked", {"stage": "retrieval_shadow",
                                                     "error": type(exc).__name__})
                try:
                    vote = await agent.analyze(candidate, shadow_context)
                    shadow_vote_objs.append(vote)
                    shadow_votes.append({"agent": vote.agent_name, "approve": vote.approve,
                                         "confidence": vote.confidence, "rationale": vote.rationale})
                    # Registra voto shadow na tabela votes E no journal
                    self.conn.execute(
                        "INSERT INTO votes (signal_id, agent_name, approve, confidence, rationale) VALUES (?,?,?,?,?)",
                        (signal_id, vote.agent_name, int(vote.approve), vote.confidence, vote.rationale))
                    self.conn.commit()
                    self._log("vote", {"signal_id": signal_id, "agent_name": vote.agent_name,
                                        "approve": vote.approve, "confidence": vote.confidence,
                                        "rationale": vote.rationale, "shadow": True})
                except Exception as exc:
                    self._log("error", {"step": "shadow_agent", "agent": agent.name, "message": str(exc)})

            # T66: Log stage "pre_condicoes" - shadow votes são pré-condição
            if self.decision_logger:
                self.decision_logger.log_stage(decision_id=signal_id, stage="pre_condicoes", details={"shadow_votes_count": len(shadow_votes)})

            # Se motor parado, pula fase ativa para este símbolo (mas signal e votos shadow já foram persistidos)
            if not running:
                # P2: análise shadow de candidato cortado TAMBÉM entra no ledger
                self._capture_memory_decision(
                    signal_id=signal_id, memory_scope=memory_scope,
                    snapshot=memory_snapshot, shadow_votes=shadow_votes,
                    active_votes=[],
                    decided_ts=int(self._utc_now().timestamp()))
                self._log("cycle_skipped", {"signal_id": signal_id, "symbol": symbol, "reason": "engine_stopped"})
                if self.decision_logger:
                    self.decision_logger.log_cut(
                        cycle_id=cycle_id,
                        signal_id=signal_id,
                        stage="running",
                        reason="engine_stopped",
                        details={"symbol": symbol, **self._ai_calls_details()},
                    )
                    # Registra decisão final como skipped
                    self.decision_logger.log_decision(
                        decision_id=signal_id,
                        signal_id=signal_id,
                        cycle_id=cycle_id,
                        domain=self.market_domain.value,
                        symbol=symbol,
                        mode=self.mode.value,
                        final_result="skipped",
                        stages_executed=["scout_dados", "sinal", "pre_condicoes"],
                        cuts=[{"stage": "running", "reason": "engine_stopped"}],
                        votes_summary=[],
                        )
                continue

            # Fase ativa: só roda se running == True
            # T66: Log stage "pre_condicoes" (gates)
            blackout = EconomicCalendar.is_blackout(epoch, events)
            passed, reasons = passes_gates(signal, payout, blackout)
            signal.passed_filters = passed
            signal.reasons.extend(reasons)
            if not passed:
                # P2: análise shadow de candidato cortado no gate entra no ledger
                self._capture_memory_decision(
                    signal_id=signal_id, memory_scope=memory_scope,
                    snapshot=memory_snapshot, shadow_votes=shadow_votes,
                    active_votes=[],
                    decided_ts=int(self._utc_now().timestamp()))
                self._log("gate", {"signal_id": signal_id, "passed": False, "reasons": reasons})
                if self.decision_logger:
                    self.decision_logger.log_cut(
                        cycle_id=cycle_id,
                        signal_id=signal_id,
                        stage="pre_condicoes",
                        reason=reasons[0] if reasons else "gate_failed",
                        details={"reasons": reasons, "payout": payout, "blackout": blackout,
                                 **self._ai_calls_details()},
                    )
                    self.decision_logger.log_decision(
                        decision_id=signal_id,
                        signal_id=signal_id,
                        cycle_id=cycle_id,
                        domain=self.market_domain.value,
                        symbol=symbol,
                        mode=self.mode.value,
                        final_result="vetoed",
                        stages_executed=["scout_dados", "sinal", "pre_condicoes"],
                        cuts=[{"stage": "pre_condicoes", "reason": reasons[0] if reasons else "gate_failed"}],
                        votes_summary=[],
                    )
                continue

            if self.decision_logger:
                self.decision_logger.log_stage(decision_id=signal_id, stage="pre_condicoes", details={"passed": True, "reasons": reasons})

            decision = Decision(candidate)
            numeric_only = False
            active_votes_for_logger = []  # Para o logger

            if self.agents:
                try:
                    for agent in self.agents:
                        if getattr(agent, "shadow", False):
                            continue  # shadow já votou na fase shadow
                        context["votes"] = shadow_votes + [{"agent": v.agent_name, "approve": v.approve,
                                             "confidence": v.confidence, "rationale": v.rationale}
                                            for v in decision.votes]
                        if self.memory_context is not None and not self._memory_blocked:
                            try:
                                context["memory_package"] = self.memory_context.package(
                                    role=getattr(agent, "name", "agent"),
                                    scope=memory_scope, decision_id=str(signal_id),
                                    as_of=int(self._utc_now().timestamp()))  # instante real
                            except Exception as exc:
                                self._memory_blocked = True
                                self._log("memory_blocked", {"stage": "retrieval_debate",
                                                             "error": type(exc).__name__})
                        vote = await agent.analyze(candidate, context)
                        decision.votes.append(vote)
                        self.conn.execute(
                            "INSERT INTO votes (signal_id, agent_name, approve, confidence, rationale) VALUES (?,?,?,?,?)",
                            (signal_id, vote.agent_name, int(vote.approve), vote.confidence, vote.rationale))
                        self._log("vote", {"signal_id": signal_id, "agent_name": vote.agent_name,
                                            "approve": vote.approve, "confidence": vote.confidence,
                                            "rationale": vote.rationale})
                        # Coleta para logger com peso
                        weight = self._weight(vote.agent_name, regime)
                        active_votes_for_logger.append({
                            "agent_name": vote.agent_name,
                            "approve": vote.approve,
                            "confidence": vote.confidence,
                            "weight": weight,
                            "shadow": False,
                        })
                except Exception as exc:
                    from engine.agents.llm import QuotaExceeded
                    if not isinstance(exc, QuotaExceeded):
                        raise
                    numeric_only = True
                    decision.votes.clear()
                    self.conn.execute("DELETE FROM votes WHERE signal_id = ? AND agent_name NOT IN ("
                                      + ",".join("?" for _ in shadow_votes) + ")",
                                      (signal_id, *(v["agent"] for v in shadow_votes)))
                    self._log("quota_exceeded", {"signal_id": signal_id, "state": "numeric_only"})
                self.conn.commit()

            # Sombra promovida pelo placar conta de verdade: a promoção é
            # consultada pelo nome do voto gravado (inner), não pelo nome
            # do invólucro, e o voto sombra entra em active_votes. Sem
            # promoção, peso segue 0 e o voto não conta (proteção intacta).
            promoted_shadow = set()
            if self.scoreboard is not None:
                for agent in self.agents:
                    if getattr(agent, "shadow", False):
                        inner_name = getattr(getattr(agent, "inner", None), "name", None)
                        if inner_name and self.scoreboard.is_active(inner_name, regime):
                            promoted_shadow.add(inner_name)

            # Adiciona shadow votes para o logger
            for sv in shadow_votes:
                promoted = sv["agent"] in promoted_shadow
                active_votes_for_logger.append({
                    "agent_name": sv["agent"],
                    "approve": sv["approve"],
                    "confidence": sv["confidence"],
                    "weight": self._weight(sv["agent"], regime) if promoted else 0.0,
                    "shadow": not promoted,
                })

            _decision_names = {v.agent_name for v in decision.votes}
            active_votes = [v for v in decision.votes
                            if (agent := next((a for a in self.agents
                                               if a.name == v.agent_name
                                               or (getattr(a, "shadow", False)
                                                   and getattr(getattr(a, "inner", None), "name", None) == v.agent_name)), None)) is not None
                            and (not getattr(agent, "shadow", False) or v.agent_name in promoted_shadow)]
            active_votes += [v for v in shadow_vote_objs
                             if v.agent_name in promoted_shadow
                             and v.agent_name not in _decision_names]

            # T66: Log stage "debate" executado
            if self.decision_logger:
                # Frente D: ai_calls = proveniência das chamadas de IA desta
                # decisão (fase sombra + debate), sem prompts nem segredos.
                self.decision_logger.log_stage(decision_id=signal_id, stage="debate", details={
                    "active_votes": len(active_votes),
                    "shadow_votes": len(shadow_votes),
                    "numeric_only": numeric_only,
                    **self._ai_calls_details(),
                })

            if numeric_only or not self.agents:
                approved = self._numeric_approval(signal, direction, payout)
            elif not active_votes:
                approved = False
            else:
                yes = sum(self._weight(v.agent_name, regime) * v.confidence for v in active_votes if v.approve)
                no = sum(self._weight(v.agent_name, regime) * v.confidence for v in active_votes if not v.approve)
                approved = yes > no and self._historical_rate(symbol, regime) > break_even_win_rate(payout) + self.margin

            # P2: captura atômica da decisão com TODOS os votos (aprovação,
            # rejeição e abstenção — nunca só vencedores). Falha bloqueia
            # novas operações (fail-closed), nunca segue "sem memória".
            self._capture_memory_decision(
                signal_id=signal_id, memory_scope=memory_scope,
                snapshot=memory_snapshot, shadow_votes=shadow_votes,
                active_votes=list(decision.votes),
                decided_ts=int(self._utc_now().timestamp()))  # decisão real; epoch da vela é só cutoff

            # T66: Log stage "risco" - stake e veto de risco
            stake = 0.0
            veto_reasons = []
            # freshness: janela ancorada em dado ATRASADO não autoriza entrada
            if approved and now_ts - anchor > max(3 * g, 300):
                approved = False
                veto_reasons.append("stale_history")
                self._log("veto", {"signal_id": signal_id,
                                   "reasons": ["stale_history"],
                                   "anchor": anchor, "now": now_ts})
            if self._memory_blocked and approved:
                # memória indisponível: NUNCA abre operação nova até recuperar
                approved = False
                veto_reasons.append("memory_unavailable")
                self._log("veto", {"signal_id": signal_id,
                                   "reasons": ["memory_unavailable"]})
            # Fail-closed: min_stake_verified (fonte canônica) e account/day binding
            # estão não-resolvidos. Não chamar size_stake/check/executor neste caminho.
            # Rejeição explícita com veto_reasons fixos, persistir decisão rejeitada.
            if (approved and self.fixture_execution_harness is None
                    and (self.risk_manager is not None or self.mode == Mode.AUTONOMOUS_DEMO)):
                # A DayState object alone is not authenticated account/day evidence.
                veto_reasons.append("min_stake_unverified")
                veto_reasons.append("account_day_state_unverified")
                approved = False
                stake = 0.0
                decision.stake = 0.0
                self._log("veto", {"signal_id": signal_id, "reasons": veto_reasons})
                if self.decision_logger:
                    self.decision_logger.log_cut(
                        cycle_id=cycle_id,
                        signal_id=signal_id,
                        stage="risco",
                        reason="min_stake_unverified",
                        details={"veto_reasons": veto_reasons, "stake": 0.0},
                    )
            elif approved and self.risk_manager is not None:
                bankroll = self.day_state or DayState()
                stake = self.risk_manager.size_stake(bankroll.bankroll)
                decision.stake = stake
                allowed, veto_reasons = self.risk_manager.check(decision, bankroll)
                approved = approved and allowed
                if not allowed:
                    self._log("veto", {"signal_id": signal_id, "reasons": veto_reasons})
                    if self.decision_logger:
                        self.decision_logger.log_cut(
                            cycle_id=cycle_id,
                            signal_id=signal_id,
                            stage="risco",
                            reason=veto_reasons[0] if veto_reasons else "risk_veto",
                            details={"veto_reasons": veto_reasons, "stake": stake},
                        )
            elif approved:
                stake = 0.0

            if self.decision_logger:
                self.decision_logger.log_stage(decision_id=signal_id, stage="risco", details={
                    "stake": stake,
                    "veto_reasons": veto_reasons,
                })

            if self.mode == Mode.AUTONOMOUS_DEMO and not self._read_running():
                approved = False
                veto_reasons.append("engine_stopped_during_debate")
                if self.decision_logger:
                    self.decision_logger.log_cut(
                        cycle_id=cycle_id,
                        signal_id=signal_id,
                        stage="running",
                        reason="engine_stopped_during_debate",
                        details={},
                    )

            # T66: Log stage "running"
            if self.decision_logger:
                self.decision_logger.log_stage(decision_id=signal_id, stage="running", details={
                    "running": self._read_running(),
                    "mode": self.mode.value,
                })

            decision.approved = approved
            decision.reasons.extend(veto_reasons)
            self.conn.execute(
                "INSERT INTO decisions (signal_id, direction, payout, duration_s, approved, stake, reasons) VALUES (?,?,?,?,?,?,?)",
                (signal_id, direction.value, payout, self.duration_s, int(approved), stake,
                 json.dumps(veto_reasons or (["aprovado"] if approved else ["critérios não atingidos"]))))
            self.conn.commit()
            decision_id = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            self._log("decision", {"decision_id": decision_id, "signal_id": signal_id,
                                    "approved": approved, "mode": self.mode.value,
                                    "numeric_only": numeric_only, "reasons": veto_reasons})

            # T141: decisão aprovada vira posição paper (simulação por preço).
            # Timestamp REAL da decisão; a entrada será o primeiro tick
            # ESTRITAMENTE posterior — a decisão nunca finge existir antes.
            # Payout real do momento é registrado (o scorecard não inventa).
            # Escopo paper_price_proxy separado: não é contrato demo confirmado
            # e não liquida a memória verificada. Falha não afeta a decisão.
            if approved and self.paper_cycle is not None:
                self._registra_posicao_paper(
                    signal_id=str(signal_id), symbol=signal.symbol,
                    direction=direction.value, regime=regime.value,
                    payout=float(payout), votes=decision.votes,
                    decided_ts=int(self._utc_now().timestamp()))

            # T66: Log final decision consolidada
            if self.decision_logger:
                # Prepara cuts para o log consolidado
                cuts = []
                # Adiciona cuts que já foram logados individualmente
                # (o logger já tem eles no journal, mas consolidamos aqui)
                for vr in veto_reasons:
                    # Mapeia motivo para stage
                    stage_map = {
                        "payout_baixo": "pre_condicoes",
                        "regime_lateral": "pre_condicoes",
                        "gate_failed": "pre_condicoes",
                        "limite_diario": "risco",
                        "risco": "risco",
                        "engine_stopped_during_debate": "running",
                        "engine_stopped": "running",
                    }
                    cuts.append({"stage": stage_map.get(vr, "unknown"), "reason": vr})

                final_result = "approved" if approved else ("vetoed" if veto_reasons else "skipped")
                stages_executed = ["scout_dados", "sinal", "pre_condicoes", "debate", "risco", "running"]
                if approved and self.mode == Mode.AUTONOMOUS_DEMO:
                    stages_executed.append("simulacao_execdemo")

                self.decision_logger.log_votes(decision_id=decision_id, votes=active_votes_for_logger)

                # T72: Compute and log confidence (shadow-only, does not affect decision/risk/execution)
                if self.decision_logger and self.scoreboard:
                    # Gera scoreboard_stats por agente a partir dos votos ativos
                    scoreboard_stats = {}
                    for v in active_votes_for_logger:
                        agent_name = v["agent_name"]
                        # Pula shadow votes para o scoreboard (eles têm weight=0)
                        if not v.get("shadow", False):
                            eligible, correct, accuracy = self.scoreboard.accuracy_stats(agent_name, regime)
                            scoreboard_stats[agent_name] = (eligible, correct, accuracy)
                        else:
                            scoreboard_stats[agent_name] = (0, 0, 0.0)

                    # Converte Vote objects para compute_confidence
                    from engine.models import Vote as VoteModel
                    votes_for_confidence = []
                    for v in active_votes_for_logger:
                        votes_for_confidence.append(VoteModel(
                            agent_name=v["agent_name"],
                            approve=v["approve"],
                            confidence=v["confidence"],
                            rationale="",  # rationale não usado no compute_confidence
                        ))

                    confidence_report = compute_confidence(
                        votes=votes_for_confidence,
                        scoreboard_stats=scoreboard_stats,
                        regime=regime,
                        domain=self.market_domain,
                        cuts=cuts,
                        symbol=symbol,
                        allowed_symbols=self.allowed_symbols,
                        price_structure=price_structure,
                    )
                    log_confidence(self.decision_logger, decision_id, confidence_report)

                self.decision_logger.log_decision(
                    decision_id=decision_id,
                    signal_id=signal_id,
                    cycle_id=cycle_id,
                    domain=self.market_domain.value,
                    symbol=symbol,
                    mode=self.mode.value,
                    final_result=final_result,
                    stages_executed=stages_executed,
                    cuts=cuts,
                    votes_summary=active_votes_for_logger,
                )

            # T59: Revalida antes de execute (snapshot fresco, prazo, running)
            if approved and self.mode == Mode.AUTONOMOUS_DEMO:
                still_running = self._read_running()

                if not still_running:
                    self._log("running_revalidation", {
                        "decision_id": decision_id,
                        "signal_id": signal_id,
                        "passed": False,
                        "reason": "engine_stopped_during_debate",
                    })
                    if self.decision_logger:
                        self.decision_logger.log_cut(
                            cycle_id=cycle_id,
                            signal_id=signal_id,
                            stage="running",
                            reason="engine_stopped_during_debate",
                            details={},
                        )
                    self.conn.execute("UPDATE decisions SET approved=0, reasons=? WHERE id=?",
                                      (json.dumps(["engine_stopped_during_debate"]), decision_id))
                    self.conn.commit()
                    if self.decision_logger:
                        self.decision_logger.log_decision(
                            decision_id=decision_id,
                            signal_id=signal_id,
                            cycle_id=cycle_id,
                            domain=self.market_domain.value,
                            symbol=symbol,
                            mode=self.mode.value,
                            final_result="vetoed",
                            stages_executed=stages_executed + ["revalidacao"],
                            cuts=cuts + [{"stage": "running", "reason": "engine_stopped_during_debate"}],
                            votes_summary=active_votes_for_logger,
                        )
                    continue

                if self.fixture_execution_harness is not None:
                    # Do not create a Result or cycle_result: neither fixture P&L
                    # nor seeded synthetic history is broker-measured evidence.
                    fixture_report = await self.fixture_execution_harness.run(decision)
                    self._log("fixture_cycle_result", fixture_report)
                    continue

                if self.executor is None:
                    raise RuntimeError("Executor obrigatório no modo autônomo demo")

                # T66: Log stage "simulacao_execdemo"
                if self.decision_logger:
                    self.decision_logger.log_stage(decision_id=decision_id, stage="simulacao_execdemo", details={})

                if getattr(self.executor, "supports_pre_buy_guard", False):
                    # running revalidado sincrono imediatamente antes do buy
                    # (STOP durante o await da proposta ainda barra a ordem)
                    def _pre_buy_guard():
                        if not self._read_running():
                            raise RuntimeError("engine_stopped_during_debate")
                    order = await self.executor.execute(
                        decision, pre_buy_guard=_pre_buy_guard)
                else:
                    order = await self.executor.execute(decision)
                result = await self.executor.wait_result(order)
                self._log("cycle_result", {"decision_id": decision_id, "won": result.won,
                                            "profit": result.profit})

    def _capture_memory_decision(self, *, signal_id, memory_scope, snapshot,
                                 shadow_votes, active_votes, decided_ts) -> None:
        """P2: captura atômica da decisão com TODOS os votos disponíveis
        (aprovação, rejeição e abstenção — inclusive dos ramos de gate).
        Falha liga o estado bloqueado (fail-closed): novas operações são
        vetadas até a memória recuperar a garantia de escrita."""
        if self.memory_ledger is None or self._memory_blocked:
            return
        try:
            self.memory_ledger.capture_decision(
                operation_id=str(signal_id),
                scope=memory_scope,
                snapshot=snapshot,
                votes=([{"agent_id": v["agent"], "approve": v["approve"],
                         "confidence": v["confidence"],
                         "rationale": v["rationale"], "round_id": 0,
                         "shadow": True} for v in shadow_votes]
                       + [{"agent_id": v.agent_name, "approve": v.approve,
                           "confidence": v.confidence,
                           "rationale": v.rationale, "round_id": 0,
                           "shadow": False} for v in active_votes]),
                decided_ts=decided_ts)
        except Exception as exc:
            self._memory_blocked = True
            self._log("memory_blocked", {"stage": "capture",
                                         "error": type(exc).__name__})

    def _weight(self, name: str, regime: Regime) -> float:
        return self.scoreboard.weight(name, regime) if self.scoreboard is not None else 0.5

    def _historical_rate(self, symbol: str, regime: Regime) -> float:
        row = self.conn.execute("SELECT SUM(wins), SUM(samples) FROM stats_regime_hour WHERE symbol=? AND regime=?",
                                (symbol, regime.value)).fetchone()
        return (float(row[0]) / float(row[1])) if row and row[1] else 0.0

    def _numeric_approval(self, signal: SignalSet, direction: Direction, payout: float) -> bool:
        row = self.conn.execute("SELECT SUM(wins), SUM(samples) FROM stats_regime_hour WHERE symbol=? AND regime=?",
                                (signal.symbol, signal.regime.value)).fetchone()
        try:
            breakeven_ref = break_even_win_rate(payout)
        except ValueError:
            # payout invalido (taxa/ausente): sem aprovacao numerica,
            # sem excecao - o gate :1243 ja veta antes; guarda defensiva
            self._log("numeric_approval_payout_invalido", {"payout": payout})
            return False
        return bool(row and row[1] and float(row[0]) / float(row[1]) > breakeven_ref + self.margin)


async def run_cycle_loop(orchestrator: Orchestrator, interval_s: float = 60.0,
                         stop_event=None) -> None:
    """Roda ciclos em sequência; stop_event opcional encerra o loop."""
    while True:
        try:
            await orchestrator.run_cycle()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            orchestrator._log("error", {"step": "run_cycle", "message": str(exc)})
        if stop_event is not None:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval_s)
            except asyncio.TimeoutError:
                pass
            else:
                return
        else:
            await asyncio.sleep(interval_s)


async def _serve() -> None:
    """Executa o endpoint de saúde e o coletor na mesma event loop."""
    import uvicorn
    import httpx
    from contextlib import AsyncExitStack
    from engine.data.context_runtime import start_context_collectors
    from engine.data.source_registry import approved_feeds

    from engine.config import get_settings
    from engine.agents.llm import HttpLlmClient
    from engine.agents.model_adapter import ModelAdapter
    from engine.agents.team import build_team
    from engine.storage.db import connect as db_connect, log_journal
    from engine.health import HealthReporter, build_app

    settings = get_settings()
    reporter = HealthReporter()
    # bind so em loopback por padrao; acesso remoto via tunel/CRD.
    # Quem realmente precisar expor define ODT_HEALTH_HOST de proposito.
    config = uvicorn.Config(build_app(reporter),
                            host=os.environ.get("ODT_HEALTH_HOST", "127.0.0.1"),
                            port=int(os.environ.get("PORT", "8000")), log_level="warning")
    server_task = asyncio.create_task(uvicorn.Server(config).serve())
    reporter.mode = "OBSERVE"
    conn = db_connect(settings.database_path)
    loop_task = None
    context_stack = AsyncExitStack()
    # Stream público 24/7 (item obrigatório do ecossistema): UM socket público
    # supervisionado substitui o caminho legacy DerivClient+TickRecorder na
    # ingesta. Sem token/auth: só ticks públicos. Readiness "live" só com
    # dado válido + heartbeat confirmado. Sem símbolos configurados, o stream
    # não inventa dado: fica desligado e registrado.
    from engine.data.stream import wiring as stream_wiring
    from engine.data.stream.supervisor import StreamLatched
    stream_stack = None
    recorder_task = None
    readiness_task = None
    if settings.symbols:
        stream_stack = stream_wiring.PublicStreamStack(
            conn, list(settings.symbols),
            transport_factory=stream_wiring.public_ws_factory(
                settings.deriv_ws_url, settings.deriv_app_id),
            rss_kb=stream_wiring.current_rss_kb,  # RSS corrente, não pico histórico
            rss_limit_kb=stream_wiring.boot_memory_ceiling_kb())  # teto real medido no boot
        _on_tick = stream_stack.on_tick

        def on_tick(clean: dict) -> None:
            reporter.touch()
            _on_tick(clean)

        stream_stack.on_tick = on_tick

        async def _run_stream() -> None:
            try:
                reason = await stream_stack.run(lambda: False)
                log_journal(conn, "stream_end", {"reason": reason})
            except StreamLatched as latched:
                log_journal(conn, "error", {"step": "stream",
                                            "message": f"latched:{latched.reason}"})

        async def _watch_readiness() -> None:
            while True:
                reporter.set_ws(stream_stack.readiness == "live")
                await asyncio.sleep(5)

        recorder_task = asyncio.create_task(_run_stream())
        readiness_task = asyncio.create_task(_watch_readiness())
    else:
        log_journal(conn, "stream_off", {"reason": "sem_simbolos_configurados"})
    try:
        if not settings.ai_model_cheap:
            log_journal(conn, "error", {"step": "motor_start", "message": "AI_MODEL_CHEAP não configurado"})
        else:
            model = settings.ai_model_cheap
            # Frente D: adaptador único com deadline, sem retry, sem segredos
            # em erros e dedup em voo; limites diário/RPM seguem no HttpLlmClient.
            llm_client = ModelAdapter(
                HttpLlmClient(provider=settings.ai_provider, api_key=settings.ai_api_key,
                              daily_call_limit=settings.ai_daily_call_limit),
                settings.ai_provider,
            )
            # T65: Pass market_domain from settings (default BINARY)
            market_domain = getattr(settings, "market_domain", MarketDomain.BINARY)
            # T141: ciclo paper por preço (opcional via ENABLE_PAPER_CYCLE).
            # Simulação em escopo proxy separado: nenhuma ordem, nenhuma
            # chamada extra à Deriv, nenhuma liquidação de memória verificada.
            paper_cycle = None
            if getattr(settings, "enable_paper_cycle", False):
                from engine.jobs.paper_cycle import PaperCycle
                paper_cycle = PaperCycle(conn)
                log_journal(conn, "info", {"step": "motor_start",
                                           "message": "ciclo paper ligado (escopo proxy, sem ordens)"})
            # Lazy-load do time de agentes (assistente; default OFF):
            # com OMNIDAYT_LAZY_AGENTS=1 o build_team so roda no primeiro
            # uso de .agents; sem a flag o boot monta o time como sempre.
            _lazy_agents = os.environ.get("OMNIDAYT_LAZY_AGENTS") == "1"
            orchestrator = Orchestrator(
                Mode.OBSERVE,
                conn=conn,
                symbols=settings.symbols,
                agents=None if _lazy_agents else build_team(
                    llm_client, model, debate_rounds=2, debate_max_calls=8),
                agents_factory=(lambda: build_team(
                    llm_client, model, debate_rounds=2, debate_max_calls=8)) if _lazy_agents else None,
                executor=None,
                market_domain=market_domain,
                paper_cycle=paper_cycle,
                model_adapter=llm_client,
            )
            # Frente F (F6): ponte PC-nuvem. O CommandGate SEMPRE usa
            # db_path fixo ao lado do banco principal: o latch PARAR TUDO
            # sobrevive a reinício do processo ou do PC. Sem transporte
            # HTTPS real aqui, o polling sobe depois (PollClient é criado
            # por quem injeta o transporte); sem batida o link fica
            # obsoleto e nenhuma ordem nova passa (fail-closed).
            if getattr(settings, "pc_bridge_key", ""):
                from engine.bridge import wiring as bridge_wiring
                try:
                    bridge_key = bytes.fromhex(settings.pc_bridge_key)
                except ValueError:
                    raise RuntimeError("PC_BRIDGE_KEY inválida (hex de 32 bytes)")
                bridge = bridge_wiring.build_pc_side(
                    bridge_key,
                    owner=settings.pc_bridge_owner,
                    device=settings.pc_bridge_device,
                    db_path=bridge_wiring.fixed_gate_db_path(settings.database_path),
                    executor=orchestrator.executor)
                orchestrator.pc_bridge = bridge
                if orchestrator.executor is not None:
                    orchestrator.executor = bridge["executor"]
                log_journal(conn, "info", {"step": "motor_start",
                                           "message": "ponte PC ativa: gate com db fixo; polling aguarda transporte"})
            http_client = await context_stack.enter_async_context(httpx.AsyncClient(timeout=10.0))
            await context_stack.enter_async_context(start_context_collectors(
                conn, http_client, orchestrator, feeds=approved_feeds(),
                enable_market=False, enable_calendar=False, market_domain=market_domain))
            loop_task = asyncio.create_task(run_cycle_loop(orchestrator))
        wait_tasks = {t for t in (server_task, recorder_task, readiness_task)
                      if t is not None}
        await asyncio.wait(wait_tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        tasks = [task for task in (loop_task, recorder_task, readiness_task, server_task)
                 if task is not None]
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await context_stack.aclose()
        conn.close()


def main() -> None:
    import asyncio

    asyncio.run(_serve())


if __name__ == "__main__":
    main()
