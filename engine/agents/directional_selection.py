"""Inert OFFLINE selection. Raw records enter the actual V2 validator first.
No operational source-freshness proof, runtime hook, order or account access.
"""
from dataclasses import dataclass, field
from decimal import Decimal, Context, localcontext, ROUND_HALF_EVEN
import os
import re
from engine.agents.directional_contract import AGENT_IDS, build_directional_vote, DirectionalContractError

VERSION = 'offline_selection_v1_exact_margin10_grid6_weights12'
EXTRA_ZERO_CONFIDENCE = 'EXTRA_ZERO_CONFIDENCE'
ORIGINAL_9, EXTRA_2 = AGENT_IDS[:9], AGENT_IDS[9:]
# Forex, opt-in ODT_FOREX_SO_8_DIRECAO=1: so estes 8 ids votam direcao.
# Filtros (analyst_volatility, entry_timer, analyst_context_score) ficam
# fora de policy, denominador e scores mesmo se chegarem disponiveis com
# CALL/PUT. Sem a flag: regra anterior (byte-identica).
DIRECAO_FOREX = ('favor', 'contra', 'analyst_technical', 'analyst_news',
                 'timemachine', 'synthesis', 'multiround_debate',
                 'risk_debate')
CTX = Context(prec=40, rounding=ROUND_HALF_EVEN)

class SelectionError(ValueError):
    pass

def _confidence(v):
    if type(v) not in (int, float) or not 0 <= v <= 1:
        raise SelectionError('invalid_confidence')
    with localcontext(CTX):
        d = Decimal(str(v))
        if not d.is_finite() or d % Decimal('.000001') != 0:
            raise SelectionError('invalid_confidence')
    return d.copy_abs() if d == 0 else d

def _weights(items, *, profile='legacy'):
    if type(items) is not tuple or len(items) != 11:
        raise SelectionError('invalid_weights')
    out = []
    for name, item in zip(AGENT_IDS, items):
        if type(item) is not tuple or len(item) != 2 or item[0] != name or type(item[0]) is not str:
            raise SelectionError('invalid_weights')
        v = item[1]
        if type(v) is not str or len(v) > 24 or re.fullmatch(r'(?:0|1|2)(?:\.[0-9]{1,12})?' if profile=='forex_v1' else r'(?:0|1)(?:\.[0-9]{1,12})?', v) is None:
            raise SelectionError('invalid_weight')
        d = Decimal(v)
        if not (Decimal('.5') <= d <= 2 if profile=='forex_v1' else Decimal('.1') <= d <= 1):
            raise SelectionError('invalid_weight')
        out.append(d)
    return tuple(out)

@dataclass(frozen=True)
class Selection:
    scope: tuple[tuple[str, object], ...]
    weights: tuple[tuple[str, str], ...]
    effective_policy: tuple[str, ...]
    removed_extras: tuple[str, ...]
    fallback_reasons: tuple[tuple[str, str], ...]
    scores: tuple[tuple[str, str], ...]
    configured_weight_sum: str
    margin: str
    threshold: str
    quorum_count: int
    winner: str | None
    result: str
    version: str = field(default=VERSION, init=False)
    execution_allowed: bool = field(default=False, init=False)
    purchase_gate: bool = field(default=False, init=False)
    calibrated: bool = field(default=False, init=False)
    profile: str = 'legacy'

    def __post_init__(self):
        if self.profile=='forex_v1':object.__setattr__(self,'version','forex_selection_v1_margin10_quorum7')

def select(records, *, trusted_scope, eligible_symbols, received_mono, now_mono, policy_weights, weight_version, config_version, memory_version, profile='legacy', trusted_stake=None, extra_symbols=None, cycle_anchor_mono=None):
    """Trusted caller supplies scope/version/weights; untrusted records cannot select them.

    Deliberately accepts no pre-built envelope to bypass raw V2 structural checks.
    Future consumers must branch on result, never diagnostic winner/scores.
    No selection-to-scoreboard provenance adapter is implemented.
    Receipt freshness is inherited from V2, NOT a claim of source-data freshness.
    """
    if type(profile) is not str or profile not in ('legacy','forex_v1'):raise SelectionError('invalid_profile')
    forex = profile=='forex_v1'
    ws = _weights(policy_weights, profile=profile)
    if type(trusted_scope) is not dict:
        raise SelectionError('invalid_scope')
    for k, v in (('weight_version', weight_version), ('config_version', config_version), ('memory_version', memory_version)):
        if type(v) is not str or trusted_scope.get(k) != v:
            raise SelectionError('policy_version_mismatch')
    try:
        env = build_directional_vote(records, trusted_scope=trusted_scope, eligible_symbols=eligible_symbols, received_mono=received_mono, now_mono=now_mono, profile=profile, trusted_stake=trusted_stake, extra_symbols=extra_symbols, cycle_anchor_mono=cycle_anchor_mono)
    except (DirectionalContractError, TypeError, ValueError, OverflowError):
        raise SelectionError('invalid_directional_envelope') from None
    # Validate precision of EVERY supplied available record before stale stripping
    # or fallback can conceal malformed confidence.
    for r in records.values():
        if r['status'] == 'available':
            _confidence(r['confidence'])
    reasons = []
    for e in env.agents[9:]:
        if e.status != 'available':
            reasons.append((e.id, e.reason_code))
        elif _confidence(e.confidence) == 0:
            reasons.append((e.id, EXTRA_ZERO_CONFIDENCE))
    policy = AGENT_IDS[:9] if reasons else AGENT_IDS
    quorum = sum(e.status == 'available' and _confidence(e.confidence) > 0 for e in env.agents[:9])
    if forex:
        from engine.agents.directional_contract import ABSTAIN_CODES
        # v22t (o dono/assistente): abstencao REGISTRADA (coleta viva sem
        # materia fresca, filtro sem direcao, timeout de coleta) conta como
        # PRESENCA no quorum, NUNCA como voto direcional: fica fora de
        # policy (scores) e fora do denominador do threshold.
        abstainers = sum(1 for e in env.agents
                         if e.status != 'available'
                         and e.reason_code in ABSTAIN_CODES)
        reasons = [(e.id,e.reason_code) for e in env.agents if e.status!='available']
        policy = tuple(e.id for e in env.agents if e.status=='available')
        if os.environ.get('ODT_FOREX_SO_8_DIRECAO') == '1':
            policy = tuple(a for a in policy if a in DIRECAO_FOREX)
        quorum = len(policy) + abstainers
        # v22x36f (registro, aprovado literal: "A >= 7 OU
        # (A >= 6 e A+B >= 8)"): A = votos direcionais disponiveis com
        # conf>0 entre os 8 de direcao (os 9 votantes - o roster de
        # VOTERS, que inclui os 2 sombras e exclui Tokei/Atlas - MENOS
        # o Raiden, que e filtro e nunca vota direcao); B = abstencoes
        # registradas (presenca, nunca voto). Raiden sozinho NUNCA
        # completa o quorum; 7 votos direcionais sempre bastam (18/11).
        _a = sum(1 for e in env.agents
                 if e.id not in ('analyst_volatility', 'entry_timer',
                                 'analyst_context_score')
                 and e.status == 'available'
                 and _confidence(e.confidence) > 0)
        quorum_ok = _a >= 7 or (_a >= 6 and _a + abstainers >= 8)
        # registro(relay do parent): quorum 5 votos direcionais
        # dos 8 votantes (Raiden, Tokei e Atlas seguem como filtros, sem
        # voto direcional), margem 10% e pesos iguais mantidos. Opt-in
        # por env; default = regra anterior.
        if os.environ.get('ODT_QUORUM_5DE8') == '1':
            quorum_ok = _a >= 5
    with localcontext(CTX):
        scores = dict.fromkeys(('CALL','PUT') if forex else ('BUY','SELL','WAIT'), Decimal('0'))
        for i, e in enumerate(env.agents):
            if e.id in policy and e.status == 'available':
                scores[e.action] += ws[i] if forex else ws[i] * _confidence(e.confidence)
        denominator = sum((ws[i] for i,e in enumerate(env.agents) if e.id in policy), Decimal('0')) if forex else sum(ws[:len(policy)], Decimal('0'))
        threshold = Decimal('.10') * denominator
        top = max(scores.values())
        leaders = tuple(a for a, s in scores.items() if s == top)
        winner = leaders[0] if len(leaders) == 1 else None
        margin = top - sorted(scores.values(), reverse=True)[1]
        if forex and not quorum_ok: result = 'NO_TRADE_QUORUM'
        elif not forex and quorum < 6: result = 'NO_TRADE_QUORUM'
        elif winner is None: result = 'NO_TRADE_TIE'
        elif margin < threshold: result = 'NO_TRADE_MARGIN'
        elif winner == 'WAIT': result = 'CONSENSUS_WAIT'
        else: result = winner
        # Exact fixed-point output, never quantize score products before comparison.
        return Selection(env.scope, tuple((a, format(w.quantize(Decimal('.000000000001')), 'f')) for a, w in zip(AGENT_IDS, ws)), tuple(policy), EXTRA_2 if reasons and not forex else (), tuple(reasons), tuple((a, format(s, 'f')) for a, s in scores.items()), format(denominator, 'f'), format(margin, 'f'), format(threshold, 'f'), quorum, winner, result, profile)
