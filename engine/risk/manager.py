"""Gerente de risco: regras duras que nenhum agente quebra."""
from __future__ import annotations

import math
import random
import sqlite3
from dataclasses import dataclass
from decimal import Decimal

from engine.execution.executor import require_intent_schema, slot_intent_key
from engine.models import Decision
from engine.risk.forex_stake_cfg import ForexCfg, cfg_do_env
from engine.risk.forex_perda_dia import net_dia_conta, inicio_dia_brt_s, ref_da_conta

import re


@dataclass(frozen=True)
class ReservationDenied:
    reason: str


@dataclass(frozen=True)
class RiskLimits:
    """Limites do dia. Valores finais são do dono; estes são os padrões iniciais."""
    max_stake_pct: float = 0.01        # 1% da banca por entrada
    max_daily_loss_pct: float = 0.05   # para o dia ao perder 5% da banca
    max_consecutive_losses: int = 5    # para após N perdas seguidas no dia
    max_trades_per_day: int = 30
    news_blackout_min: int = 15        # janela de bloqueio de notícia forte

    def __post_init__(self):
        """Validação estrita dos limites na criação."""
        for field_name, value in (
            ("max_stake_pct", self.max_stake_pct),
            ("max_daily_loss_pct", self.max_daily_loss_pct),
            ("max_consecutive_losses", self.max_consecutive_losses),
            ("max_trades_per_day", self.max_trades_per_day),
            ("news_blackout_min", self.news_blackout_min),
        ):
            if isinstance(value, bool):
                raise ValueError(f"{field_name} não pode ser bool")
        if self.max_stake_pct is None:
            raise ValueError("max_stake_pct não pode ser None")
        if not isinstance(self.max_stake_pct, (int, float)) or isinstance(self.max_stake_pct, bool) or not 0 < self.max_stake_pct <= 1:
            raise ValueError("max_stake_pct deve ser float entre 0 e 1")
        if not isinstance(self.max_daily_loss_pct, (int, float)) or isinstance(self.max_daily_loss_pct, bool) or not 0 < self.max_daily_loss_pct <= 1:
            raise ValueError("max_daily_loss_pct deve ser float entre 0 e 1")
        if not isinstance(self.max_consecutive_losses, int) or isinstance(self.max_consecutive_losses, bool) or self.max_consecutive_losses <= 0:
            raise ValueError("max_consecutive_losses deve ser int positivo")
        if not isinstance(self.max_trades_per_day, int) or isinstance(self.max_trades_per_day, bool) or self.max_trades_per_day <= 0:
            raise ValueError("max_trades_per_day deve ser int positivo")
        if not isinstance(self.news_blackout_min, int) or isinstance(self.news_blackout_min, bool) or self.news_blackout_min < 0:
            raise ValueError("news_blackout_min deve be int não-negativo")


@dataclass
class DayState:
    """Estado do dia corrente, lido do banco antes de cada decisão.
    NOTA: daily_loss = PERDA ACUMULADA DO DIA (não-negativa). Não é PnL.
    PnL é conceito separado: ganho/perda líquido. Aqui só acumulamos perdas."""
    bankroll: float = 0.0
    daily_loss: float = 0.0
    consecutive_losses: int = 0
    trades_today: int = 0

    def __post_init__(self):
        """Validação estrita dos campos numéricos - rejeitar bool e NaN/Inf."""
        for field_name, value in (
            ("bankroll", self.bankroll),
            ("daily_loss", self.daily_loss),
            ("consecutive_losses", self.consecutive_losses),
            ("trades_today", self.trades_today),
        ):
            if isinstance(value, bool):
                raise ValueError(f"DayState.{field_name} não pode ser bool")
        for field_name, value in (
            ("bankroll", self.bankroll),
            ("daily_loss", self.daily_loss),
        ):
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
                raise ValueError(f"DayState.{field_name} deve ser float finito")
        for field_name, value in (
            ("consecutive_losses", self.consecutive_losses),
            ("trades_today", self.trades_today),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"DayState.{field_name} deve ser int não-negativo")


def _validate_finite_float(name: str, value: float) -> None:
    """Valida que um valor é float finito (não NaN, não Inf, não bool)."""
    if isinstance(value, bool):
        raise ValueError(f"{name} não pode ser bool")
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} deve ser float finito")


def _validate_daystate_at_use(day: DayState) -> None:
    """REPRO 1: Revalida TODOS os campos do DayState NO MOMENTO DO USO.
    Protege contra mutação pós-construção (ex.: d.consecutive_losses = float('nan')).
    Também valida semântica: daily_loss = perda acumulada NÃO-NEGATIVA."""
    _validate_finite_float("day.bankroll", day.bankroll)
    _validate_finite_float("day.daily_loss", day.daily_loss)
    if day.bankroll <= 0:
        raise ValueError("day.bankroll deve ser positivo")
    # daily_loss = PERDA ACUMULADA DO DIA (não PnL). Não pode ser negativo.
    if day.daily_loss < 0:
        raise ValueError("day.daily_loss não pode ser negativo: é perda acumulada, não PnL")
    # ints: validar tipo e não-negativo (bool já rejeitado acima)
    if not isinstance(day.consecutive_losses, int) or isinstance(day.consecutive_losses, bool) or day.consecutive_losses < 0:
        raise ValueError("day.consecutive_losses deve ser int não-negativo")
    if not isinstance(day.trades_today, int) or isinstance(day.trades_today, bool) or day.trades_today < 0:
        raise ValueError("day.trades_today deve ser int não-negativo")


class RiskManager:
    def __init__(
        self,
        limits: RiskLimits,
        journal_conn: sqlite3.Connection | None = None,
        intent_conn: sqlite3.Connection | None = None,
        scope: str | None = None,
        allow_fixture_no_intent_conn: bool = False,
        forex_cfg=None,
    ) -> None:
        """
        Inicializa o gerente de risco.
        
        Args:
            limits: Limites de risco do dia.
            journal_conn: Conexão opcional para journal.
            intent_conn: Conexão opcional para banco de intents (schema F16).
            scope: Escopo obrigatório quando intent_conn fornecido (str não-vazia após strip()).
            allow_fixture_no_intent_conn: Se True, permite operar SEM intent_conn (modo fixture rotulado).
                Sem esta flag, ausência de intent_conn = fail-closed (não operável).
                ATENÇÃO: sem intent_conn, o guard de intenção está NÃO CONECTADO - sem claim de proteção global.
        """
        if forex_cfg is not None and type(forex_cfg) is not ForexCfg:
            raise ValueError("invalid_forex_cfg")
        self.forex_cfg = forex_cfg if forex_cfg is not None else cfg_do_env({})
        self.limits = limits
        self.journal_conn = journal_conn
        self.intent_conn = intent_conn
        self.scope = scope
        self.allow_fixture_no_intent_conn = allow_fixture_no_intent_conn

        self._original_scope = scope
        self._original_allow_fixture = allow_fixture_no_intent_conn
        self._original_intent_conn = intent_conn

        # REPRO 1: Validar schema F16 na inicialização - fail-closed se ausente/incompatível
        if self.intent_conn is not None:
            require_intent_schema(self.intent_conn)
        elif not self.allow_fixture_no_intent_conn:
            # Sem intent_conn e sem flag explícita = não operável (fail-closed)
            raise RuntimeError("intent_conn ausente e allow_fixture_no_intent_conn=False: não operável sem conexão de intents")

        # REPRO 3: Flag fixture deve ser EXATAMENTE bool (type(flag) is bool)
        # Rejeitar 1, 'true', objetos truthy. Só flag is True permite fixture.
        if type(self.allow_fixture_no_intent_conn) is not bool:
            raise ValueError("allow_fixture_no_intent_conn deve ser bool (type exato)")

        # REPRO 2: Validar scope quando intent_conn presente
        if self.intent_conn is not None:
            if self.scope is None or not isinstance(self.scope, str) or not self.scope.strip():
                raise ValueError("scope obrigatório e não-vazio quando intent_conn fornecido")

        # REPRO 2: Scope canônico - rejeitar whitespace nas pontas, controles, tipo errado
        # Sem strip silencioso. Scope bem formado não autentica conta/sessão nem substitui binding.
        if self.intent_conn is not None and self.scope is not None:
            if not isinstance(self.scope, str):
                raise ValueError("scope deve ser str")
            if self.scope == "":
                raise ValueError("scope não pode ser vazio")
            # Verificar whitespace nas pontas (leading/trailing) - SEM strip silencioso
            if self.scope != self.scope.strip():
                raise ValueError("scope não pode ter whitespace nas pontas")
            # Verificar caracteres de controle
            if re.search(r'[\x00-\x1f\x7f]', self.scope):
                raise ValueError("scope não pode conter caracteres de controle")

    def _get_active_intent_count(self) -> int:
        """Verifica quantas intenções ATIVAS existem no escopo atual.
        ATIVO = state NOT IN ('settled', 'resolved_no_buy') - mesma regra do índice F16.
        State desconhecido/fora do CHECK = fail-closed (bloqueia)."""
        # REPRO BUG: Revalidar binding antes de qualquer uso
        self._validate_binding_unchanged()
        if self.intent_conn is None:
            # REPRO 2: fixture explícita rotulada via allow_fixture_no_intent_conn
            return 0
        try:
            # REPRO 2: Verificar states válidos primeiro - state fora do CHECK = fail-closed
            valid_states = ("intent", "unknown", "bought_unrecorded", "bought", "settled", "resolved_no_buy")
            rows = self.intent_conn.execute(
                "SELECT state FROM order_intents WHERE scope = ?", (self.scope,)
            ).fetchall()
            for row in rows:
                state = row[0]
                if state not in valid_states:
                    raise ValueError(f"state inválido na order_intents: {state}")
            # Contar ativos (mesma regra do índice único parcial F16)
            active = self.intent_conn.execute(
                "SELECT COUNT(*) FROM order_intents WHERE scope = ? AND state NOT IN (?, ?)",
                (self.scope, "settled", "resolved_no_buy")
            ).fetchone()[0]
            return active
        except sqlite3.OperationalError as e:
            if "no such table" in str(e):
                raise RuntimeError("tabela order_intents ausente: schema F16 não instalado") from None
            raise

    def check(self, decision: Decision, day: DayState) -> tuple[bool, list[str]]:
        """Valida a decisão contra TODOS os limites. Pode vetar qualquer operação."""
        # REPRO BUG: Revalidar binding antes de qualquer uso
        self._validate_binding_unchanged()
        # REPRO 1: Validar NaN/Inf em todos os floats de entrada
        _validate_finite_float("decision.stake", decision.stake)
        # REPRO 1: Revalidar TODOS os campos do DayState NO MOMENTO DO USO
        _validate_daystate_at_use(day)

        reasons: list[str] = []
        if day.daily_loss >= self.limits.max_daily_loss_pct * day.bankroll:
            reasons.append("perda máxima do dia atingida")
        if day.consecutive_losses >= self.limits.max_consecutive_losses:
            reasons.append("sequência de perdas no limite")
        if day.trades_today >= self.limits.max_trades_per_day:
            reasons.append("máximo de operações do dia")
        if decision.stake > self.limits.max_stake_pct * day.bankroll:
            reasons.append("valor da entrada acima do limite")
        if decision.stake <= 0:
            reasons.append("valor inválido")
        # REPRO 2: Bloquear se houver intenção ativa no escopo
        active_intents = self._get_active_intent_count()
        if active_intents > 0:
            reasons.append("intenção ativa no escopo: compra bloqueada")
        return not reasons, reasons

    def check_forex_session(self, *, net_pnl_usd, reserved_count, stake_usd=1, limite_perda_sessao_usd=None, limite_perda_diaria_usd=None):
        """Pure USD net/session bound, not account proof or an atomic reservation.

        Caller must bind DEMO account/session/day and verify the minimum stake.
        Legacy cumulative-percent DayState/check remain separate and unchanged.
        Accepts EXACT Decimal in addition to int/float, finite bounded abs <= 1e9.
        """
        from decimal import Decimal, localcontext
        if limite_perda_sessao_usd is not None and limite_perda_diaria_usd is not None:
            raise ValueError('limites_sessao_e_diario_exclusivos')
        if type(net_pnl_usd) not in (int,float,Decimal):raise ValueError('invalid_net_pnl')
        if isinstance(net_pnl_usd, Decimal):
            if not net_pnl_usd.is_finite() or net_pnl_usd.copy_abs() > 10**9:
                raise ValueError('invalid_net_pnl')
        else:
            try:_validate_finite_float('net_pnl_usd',net_pnl_usd)
            except (ValueError,OverflowError):raise ValueError('invalid_net_pnl') from None
        if type(reserved_count) is not int or not 0<=reserved_count<=2**53:
            raise ValueError('invalid_reserved_count')
        if type(stake_usd) not in (int,float,Decimal):raise ValueError('invalid_stake_usd')
        if isinstance(stake_usd,Decimal):
            if not stake_usd.is_finite() or stake_usd<=0:raise ValueError('invalid_stake_usd')
        else:
            try:_validate_finite_float('stake_usd',stake_usd)
            except (ValueError,OverflowError):raise ValueError('invalid_stake_usd') from None
            if stake_usd<=0:raise ValueError('invalid_stake_usd')
        if not isinstance(stake_usd,Decimal):stake_usd=Decimal(str(stake_usd))
        limite=None
        if limite_perda_sessao_usd is not None:
            if type(limite_perda_sessao_usd) not in (int,float,Decimal):raise ValueError('invalid_limite_perda_sessao_usd')
            if isinstance(limite_perda_sessao_usd,Decimal):
                if not limite_perda_sessao_usd.is_finite() or limite_perda_sessao_usd<=0:raise ValueError('invalid_limite_perda_sessao_usd')
                limite=limite_perda_sessao_usd
            else:
                try:_validate_finite_float('limite_perda_sessao_usd',limite_perda_sessao_usd)
                except (ValueError,OverflowError):raise ValueError('invalid_limite_perda_sessao_usd') from None
                if limite_perda_sessao_usd<=0:raise ValueError('invalid_limite_perda_sessao_usd')
                limite=Decimal(str(limite_perda_sessao_usd))
        limite_diario=None
        if limite_perda_diaria_usd is not None:
            if type(limite_perda_diaria_usd) not in (int,float,Decimal):raise ValueError('invalid_limite_perda_diaria_usd')
            if isinstance(limite_perda_diaria_usd,Decimal):
                if not limite_perda_diaria_usd.is_finite() or limite_perda_diaria_usd<=0:raise ValueError('invalid_limite_perda_diaria_usd')
                limite_diario=limite_perda_diaria_usd
            else:
                try:_validate_finite_float('limite_perda_diaria_usd',limite_perda_diaria_usd)
                except (ValueError,OverflowError):raise ValueError('invalid_limite_perda_diaria_usd') from None
                if limite_perda_diaria_usd<=0:raise ValueError('invalid_limite_perda_diaria_usd')
                limite_diario=Decimal(str(limite_perda_diaria_usd))
        if limite_diario is not None:limite=limite_diario
        razao_limite='forex_daily' if limite_diario is not None else 'forex_session'
        reasons=[]
        with localcontext() as ctx:
            ctx.prec=400
            net=Decimal(net_pnl_usd) if isinstance(net_pnl_usd, Decimal) else Decimal(str(net_pnl_usd))
            if limite is not None and net<=-limite:reasons.append(razao_limite+'_net_loss_limit')
            if limite is not None and net-Decimal(reserved_count)*stake_usd-stake_usd < -limite:reasons.append(razao_limite+'_reserved_exposure')
        return not reasons,reasons

    def check_forex_limite_diario(self, conn, *, pair_scopes, now_ms, reserved_count):
        if self.forex_cfg.limite_perda_diaria_usd is None:
            return []
        net = net_dia_conta(conn, ref_da_conta(pair_scopes), inicio_dia_brt_s(now_ms // 1000))
        _, reasons = self.check_forex_session(
            net_pnl_usd=net, reserved_count=reserved_count,
            stake_usd=self.forex_cfg.stake_usd,
            limite_perda_diaria_usd=self.forex_cfg.limite_perda_diaria_usd)
        return reasons

    def forex_intent_exposure(self, conn, *, pair_scopes, session_start_ms, day_start_ms, extra_symbols=None, forex_symbols=None, on_fora_janela=None, stake_usd=Decimal("1")):
        """Read existing F16 inside caller-owned write transaction, no commit.

        Scope strings are caller bindings, NOT broker/session authentication.
        Active unresolved stakes remain reserved across day/session boundaries.
        """
        from decimal import Decimal, InvalidOperation, localcontext
        if type(stake_usd) not in (int,float,Decimal):raise ValueError('invalid_stake_usd')
        try:
            stake=stake_usd if isinstance(stake_usd,Decimal) else Decimal(str(stake_usd))
            if not stake.is_finite() or stake<=0:raise ValueError
        except Exception:raise ValueError('invalid_stake_usd') from None
        pairs=('frxEURUSD','frxGBPUSD','frxUSDJPY')
        # Opt-in Driver v15 (ensaios em sintetico 24/7): extra_symbols ADITIVO
        # aceita escopos de ativos como R_100 com os MESMOS controles (valores
        # unicos e nao-vazios, IN dinamico com cardinalidade exata); default
        # None exige o trio forex EXATO, como antes.
        if not (extra_symbols is None or (type(extra_symbols) is frozenset
                and all(type(s) is str and s not in pairs
                        and re.fullmatch(r'[A-Za-z0-9_]{1,32}',s) is not None
                        for s in extra_symbols))):raise ValueError('invalid_pair_scopes')
        # v22x37b (fix B complemento): forex_symbols ADITIVO (universo
        # 25, namespace frx); default None = legado byte-identico.
        if not (forex_symbols is None or (type(forex_symbols) is frozenset
                and all(type(s) is str and s not in pairs
                        and re.fullmatch(r'frx[A-Za-z0-9_]{1,29}',s) is not None
                        for s in forex_symbols))):raise ValueError('invalid_pair_scopes')
        if conn.isolation_level is not None or not conn.in_transaction:
            raise ValueError('caller_transaction_required')
        if extra_symbols is None and forex_symbols is None:
            bad_scopes=(type(pair_scopes) is not dict or set(pair_scopes)!=set(pairs))
        else:
            bad_scopes=(type(pair_scopes) is not dict or not pair_scopes
                        or not set(pair_scopes)<=(set(pairs)|set(extra_symbols or ()) | set(forex_symbols or ())))
        if (bad_scopes
                or any(type(v) is not str or not v or v!=v.strip() for v in pair_scopes.values())
                or len(set(pair_scopes.values()))!=len(pair_scopes)):raise ValueError('invalid_pair_scopes')
        if any(type(v) is not int or not 0<v<=2**53 for v in (session_start_ms,day_start_ms)):
            raise ValueError('invalid_window')
        require_intent_schema(conn)
        rows=conn.execute("SELECT scope,state,ask_price,created_ms,settle_profit,settle_epoch,settle_digest,settle_status,contract_id,idempotency_key FROM order_intents WHERE scope IN ("+','.join('?'*len(pair_scopes))+")",tuple(pair_scopes.values())).fetchall()
        active=[];net=Decimal(0); fora=[]; sem_prova=[]
        with localcontext() as ctx:
            ctx.prec=400
            for scope,state,ask,created,profit,epoch,digest,status,contract_id,intent_key in rows:
                if state=='resolved_no_buy':continue
                try:ask_value=Decimal(str(ask))
                except Exception:raise ValueError('invalid_fixed_stake') from None
                if type(ask) not in (int,float,Decimal) or not ask_value.is_finite() or ask_value!=stake:raise ValueError('invalid_fixed_stake')
                if type(created) is not int or created<=0:raise ValueError('invalid_created_ms')
                if state in ('intent','unknown','bought_unrecorded','bought'):
                    active.append(scope);continue
                if state not in ('settled','settled_sem_prova'):raise ValueError('invalid_intent_state')
                trio=(type(profit) is str and bool(profit) and type(epoch) is int and epoch>0
                      and type(digest) is str and bool(digest) and status in ('won','lost','tie'))
                if not trio and created < session_start_ms:
                    ident=contract_id or intent_key
                    if contract_id is not None:
                        fora.append(ident)
                        if on_fora_janela is not None:on_fora_janela(ident)
                    continue
                if state=='settled_sem_prova' or not trio:
                    if contract_id is None:raise ValueError('invalid_settlement')
                    sem_prova.append(contract_id);net-=Decimal(ask);continue
                if (type(profit) is not str or not profit or len(profit)>100
                        or type(epoch) is not int or epoch<=0 or type(digest) is not str or not digest
                        or status not in ('won','lost','tie')):raise ValueError('invalid_settlement')
                try:value=Decimal(profit)
                except InvalidOperation:raise ValueError('invalid_profit') from None
                if not value.is_finite() or abs(value)>10**9:raise ValueError('invalid_profit')
                if status=='tie' and value!=0:raise ValueError('invalid_tie_profit')
                if created>=session_start_ms and epoch*1000>=max(session_start_ms,day_start_ms):net+=value
        # Empilhar no mesmo par e permitido (mesma direcao): active
        # pode repetir scope; reserved_count conta cada operacao.
        result=dict(net_pnl_usd=str(net),reserved_count=len(active),
                    active_pairs=tuple(p for p in pair_scopes if pair_scopes[p] in active))
        if fora:result['fora_janela_invalidos']=tuple(fora)
        if sem_prova:result['sem_prova']=tuple(sem_prova)
        return result

    def reserve_forex_intent(self, conn, *, pair_scopes, session_start_ms, day_start_ms,
                             symbol, decision_id, proposal_id, created_ms,
                             control_session_id=None, expected_decision_row=None, expected_risk_context=None,
                             extra_symbols=None, forex_symbols=None) -> str:
        """Offline F16 reservation, mandatory controls, NOT broker authorization.

        _tx takes write lock before controls. Denial commits observed daily latch
        without inserting an intent, then raises outside the transaction.
        """
        from decimal import Decimal
        from engine.execution.executor import _tx
        from engine.risk.forex_control import observe_net
        from engine.risk.forex_streak import _key, _state
        _key(control_session_id,'control_session_id')
        if not (extra_symbols is None or (type(extra_symbols) is frozenset
                and all(type(s) is str and s not in ('frxEURUSD','frxGBPUSD','frxUSDJPY')
                        and re.fullmatch(r'[A-Za-z0-9_]{1,32}',s) is not None
                        for s in extra_symbols))):
            raise ValueError('invalid_symbol')
        # v22x37b (fix B complemento): forex_symbols ADITIVO (frx 25).
        if not (forex_symbols is None or (type(forex_symbols) is frozenset
                and all(type(s) is str and s not in ('frxEURUSD','frxGBPUSD','frxUSDJPY')
                        and re.fullmatch(r'frx[A-Za-z0-9_]{1,29}',s) is not None
                        for s in forex_symbols))):
            raise ValueError('invalid_symbol')
        if (type(symbol) is not str
                or (symbol not in ('frxEURUSD','frxGBPUSD','frxUSDJPY')
                    and not (type(extra_symbols) is frozenset
                             and symbol in extra_symbols)
                    and not (type(forex_symbols) is frozenset
                             and symbol in forex_symbols))):
            raise ValueError('invalid_symbol')
        if any(type(v) is not int or not 0<v<=2**53 for v in (decision_id,created_ms)):
            raise ValueError('invalid_intent_integer')
        if type(proposal_id) is not str or not proposal_id or proposal_id!=proposal_id.strip() or len(proposal_id)>128:
            raise ValueError('invalid_proposal_id')
        result=None
        with _tx(conn):
            if expected_risk_context is not None:
                from engine.risk.forex_persistent_session import require_risk_context_in_tx
                require_risk_context_in_tx(conn,expected_risk_context,pair_scopes=pair_scopes,
                    session_start_ms=session_start_ms,control_session_id=control_session_id)
            if expected_decision_row is not None:
                if type(expected_decision_row) is not tuple or len(expected_decision_row)!=9:
                    raise ValueError('invalid_expected_decision_binding')
                actual=conn.execute('''SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,
                    d.duration_s,d.approved,d.stake FROM decisions d JOIN signals s ON s.id=d.signal_id
                    WHERE d.id=?''',(decision_id,)).fetchall()
                if len(actual)!=1 or tuple(actual[0])!=expected_decision_row or expected_decision_row[0]!=decision_id:
                    raise ValueError('decision_binding_changed_before_reservation')
            exposure=self.forex_intent_exposure(conn,pair_scopes=pair_scopes,
                session_start_ms=session_start_ms,day_start_ms=day_start_ms,
                extra_symbols=extra_symbols,forex_symbols=forex_symbols,
                stake_usd=self.forex_cfg.stake_usd)
            if created_ms<session_start_ms:raise ValueError('created_before_session')
            if day_start_ms!=created_ms//86_400_000*86_400_000:raise ValueError('day_start_mismatch')
            ctrl=observe_net(conn,control_session_id,created_ms,Decimal(exposure['net_pnl_usd']),
                limite_perda_diaria_usd=self.forex_cfg.limite_perda_diaria_usd)
            streak,pause=_state(conn,control_session_id)
            last=conn.execute('SELECT max(settled_ms) FROM forex_streak_events WHERE session_id=?',(control_session_id,)).fetchone()[0]
            if last is not None and created_ms<last:raise ValueError('clock_before_settlement')
            allowed,reasons=self.check_forex_session(net_pnl_usd=Decimal(exposure['net_pnl_usd']),
                reserved_count=exposure['reserved_count'],stake_usd=self.forex_cfg.stake_usd,
                limite_perda_sessao_usd=self.forex_cfg.limite_perda_sessao_usd)
            reasons=list(reasons)+self.check_forex_limite_diario(conn,pair_scopes=pair_scopes,now_ms=created_ms,reserved_count=exposure["reserved_count"])
            # v22x36q (o dono + decisão registrada): na DEMO NAO ha
            # pausa automatica por sequencia de perdas - a pause do
            # streak (inclusive uma JA gravada antes do fix) NUNCA
            # bloqueia a reserva; so o STOP/PARAR TUDO do dono para.
            # O _state acima segue lido para validar a integridade do
            # estado persistido (fail-closed em corrupcao).
            # Limite manual configurado bloqueia.
            # Vazio=DESLIGADO nao gera razoes.
            # Empilhar no mesmo par: mesma direcao libera sem teto;
            # direcao oposta a aberta bloqueia. Direcao nova vem da
            # decision ligada; sem decision legivel, par ativo segue
            # bloqueado (fail-closed, motivo historico active_pair).
            _dir_nova=None
            _tem_dec=conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='decisions'").fetchone()
            if _tem_dec:
                _drow=conn.execute('SELECT direction FROM decisions WHERE id=?',(decision_id,)).fetchone()
                if _drow and _drow[0] in ('CALL','PUT'):_dir_nova=_drow[0]
            _dirs_abertas=[];_ambiguo=False
            if symbol in exposure['active_pairs']:
                # intent/unknown = buy ambiguo (pode ter executado):
                # bloqueia recompra no par, qualquer direcao.
                _ambiguo=conn.execute(
                    "SELECT 1 FROM order_intents WHERE scope=?"
                    " AND state IN ('intent','unknown')",
                    (pair_scopes[symbol],)).fetchone() is not None
                if _tem_dec:
                    _dirs_abertas=[r[0] for r in conn.execute(
                        "SELECT d.direction FROM order_intents i"
                        " JOIN decisions d ON d.id=i.decision_id"
                        " WHERE i.scope=? AND i.state IN"
                        " ('bought_unrecorded','bought')",
                        (pair_scopes[symbol],)).fetchall()
                        if r[0] in ('CALL','PUT')]
            _oposta=any(d!=_dir_nova for d in _dirs_abertas)
            _sem_direcao=(_ambiguo or (symbol in exposure['active_pairs']
                          and (_dir_nova is None or not _dirs_abertas)))
            reason=('forex_kill_switch' if ctrl['kill']
                    else 'direcao_oposta_par' if _oposta
                    else 'active_pair' if _sem_direcao
                    else reasons[0] if reasons else None)
            if reason:result=ReservationDenied(reason)
            else:
                # Candle fix 1.1.0 (ordem do dono 13:35:04 + 13:49:28):
                # chave idempotente POR SLOT (par + epoch de abertura do
                # slot). O slot vem do sinal/duracao da propria decision
                # (esperado e validado acima); sem a linha da decision
                # (testes de reserva direta sem schema de decisions) o
                # fallback e created_ms na grade de 900s. Gravada com
                # state 'intent' e contract_id NULL (pendente) ANTES do
                # envio; o contract_id chega no update pos-compra. Dois
                # disparos concorrentes no mesmo slot: o INSERT puro
                # deixa passar SO 1; o perdedor recebe IntegrityError ->
                # denial slot_ja_reservado com ZERO buy (desenho
                # aprovado pelo dono 13:51:15). No restart, linha do
                # slot com contract_id NULL = reconcilia Deriv
                # (portfolio/profit_table) antes de liberar ou negar.
                if expected_decision_row is not None:
                    sig_epoch,dur_s=expected_decision_row[3],expected_decision_row[6]
                else:
                    _tem=conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='decisions'").fetchone()
                    _erow=(conn.execute('SELECT s.epoch,d.duration_s FROM decisions d JOIN signals s ON s.id=d.signal_id WHERE d.id=?',(decision_id,)).fetchone()
                           if _tem else None)
                    if _erow is not None:sig_epoch,dur_s=_erow
                    else:sig_epoch,dur_s=created_ms//1000,900
                scope=pair_scopes[symbol]
                chave=slot_intent_key(scope,sig_epoch,dur_s)
                try:
                    conn.execute("INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state) VALUES(?,?,?,?,?,?,'intent')",
                        (chave,scope,decision_id,proposal_id,float(self.forex_cfg.stake_usd),created_ms))
                    result=chave
                except sqlite3.IntegrityError:
                    result=ReservationDenied('slot_ja_reservado')
        if isinstance(result,ReservationDenied):raise ValueError(result.reason)
        return result

    def size_stake(self, bankroll: float, min_stake_verified: float | None = None) -> float:
        """Calcula a entrada. min_stake_verified OBRIGATÓRIO - ausência => fail-closed.
        Não há BUY real - só DEMO/paper.
        
        PROVENIÊNCIA DO MÍNIMO (PENDENTE - integração futura, sem rede aqui):
        A fonte real do mínimo, método, moeda, contrato e validade seguem PENDENTES.
        Não há evidência de que proposal(amount=0) retorne o mínimo da Deriv
        nem de que active_symbols exponha isso. Integração futura necessária.
        
        O chamador DEVE obter o mínimo de fonte canônica verificada e provar a origem
        (registrando no journal/código). Se não há fonte verificada = fail-closed.
        """
        if min_stake_verified is None:
            raise RuntimeError("min_stake_verified obrigatório: ausência => não operável (fail-closed)")
        _validate_finite_float("min_stake_verified", min_stake_verified)
        if min_stake_verified <= 0:
            raise ValueError("min_stake_verified deve ser positivo")
        _validate_finite_float("bankroll", bankroll)
        if bankroll <= 0:
            raise ValueError("bankroll deve ser positivo")

        # REPRO BUG: Revalidar binding antes de qualquer uso
        self._validate_binding_unchanged()

        worst_streak = simulate_worst_streak(0.56, 300)
        pct = self.limits.max_stake_pct
        reduced_pct = min(pct, 0.20 / worst_streak) if worst_streak else pct
        if reduced_pct < pct and self.journal_conn is not None:
            from engine.storage.db import log_journal
            log_journal(self.journal_conn, "risk_stake_reduced", {
                "reason": "sequência simulada excede 20% da banca",
                "worst_streak": worst_streak,
                "old_stake_pct": pct,
                "new_stake_pct": reduced_pct,
            })
        calculated = round(reduced_pct * bankroll, 2)
        return max(min_stake_verified, calculated)


    def _validate_binding_unchanged(self) -> None:
        """REPRO BUG: Validar que binding original não foi mutado.
        Se intent_conn/scope/flag mudaram após construção, negar operação.
        Binding/modo DEVEM ser imutáveis com identidade preservada.
        Outro scope bem formado TAMBÉM não pode mudar o binding original.
        """
        if self.intent_conn is not self._original_intent_conn:
            raise RuntimeError("binding mutado: intent_conn alterado após construção")
        if self.scope != self._original_scope:
            raise RuntimeError("binding mutado: scope alterado após construção")
        if self.allow_fixture_no_intent_conn is not self._original_allow_fixture:
            raise RuntimeError("binding mutado: allow_fixture_no_intent_conn alterado após construção")


def simulate_worst_streak(win_rate: float, n_trades: int, simulations: int = 10_000) -> int:
    """Retorna o percentil 95 da maior sequência de perdas simulada."""
    if n_trades <= 0 or simulations <= 0:
        return 0
    if not 0 <= win_rate <= 1:
        raise ValueError("win_rate deve estar entre 0 e 1")
    rng = random.Random(42)
    streaks: list[int] = []
    for _ in range(simulations):
        current = longest = 0
        for _ in range(n_trades):
            if rng.random() < win_rate:
                current = 0
            else:
                current += 1
                longest = max(longest, current)
        streaks.append(longest)
    streaks.sort()
    return streaks[min(len(streaks) - 1, int(0.95 * len(streaks)))]


def discipline_reminder(old: RiskLimits, new: RiskLimits, day: DayState) -> str | None:
    """Lembra o dono de refletir ao afrouxar limites após perdas seguidas."""
    loosened = (
        new.max_stake_pct > old.max_stake_pct
        or new.max_daily_loss_pct > old.max_daily_loss_pct
        or new.max_consecutive_losses > old.max_consecutive_losses
        or new.max_trades_per_day > old.max_trades_per_day
        or new.news_blackout_min < old.news_blackout_min
    )
    if loosened and day.consecutive_losses > 0:
        return "Você está afrouxando os limites após uma sequência de perdas. Faça uma pausa e reflita antes de decidir; a decisão final é sua."
    return None
