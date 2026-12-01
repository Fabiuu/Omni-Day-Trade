"""Logger determinístico de decisões — zero chamadas de LLM.

Registra o funil explícito da pipeline: scout dados → sinal → pré-condições →
debate → risco → modelos → running → simulação/execdemo.

Cada decisão simulada (OBSERVE/HUMAN_REVIEW/AUTONOMOUS_DEMO) gera journal
estruturado com decision_id/signal_id/domain/symbol/mode, resultado final,
stage traces (apenas etapas realmente executadas), cortes reais, votos/weights
efetivos e modelos status sem payload privado.

Textos em português simples e honesto:
- "aprovado em análise em OBSERVE não significa ordem"
- não afirmar lucros sem resultado medido
- não apresentar len(metadata) de agentes como "LLM rodando"

Idempotente por decision_id/cut_id. Correção de revalidação não deixa logger
aprovado quando decision DB tem veto.

Gera daily_summary(conn, startUTC, endUTC) com resultado e contagens,
sem scheduler/envio. Limita chars/linhas e textos sem secret/rawnews.

Extensões W9 (offline):
- daily_diary: diário de operações com motivo por entrada
- consolidate_period: consolidação semanal com reflexão
- Melhores/piores agentes (do histórico de votos) com amostra/incerteza ou "insuficiente"
- Ordens bloqueadas por motivo
- SOMENTE LEITURA: não escreve no banco principal
- Reflexão NÃO edita estratégia/pesos automaticamente
- Leitura com epoch/linhagem + canary; unknown e promoções legadas não entram
- Consome OUTPUT versionado do W2 (confidence_validation.py) para confiança
"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional
from types import MappingProxyType
import sqlite3
from enum import Enum

# ======================================================================
# Constantes obrigatórias para avisos de leitura não-atômica
# ======================================================================

NON_ATOMIC_WARNING = "⚠️ LEITURA LOCAL NÃO-ATÔMICA: contagens podem vir de instantes diferentes; NÃO servem como estado reconciliado/prova."


def text_with_read_warning(text: str, max_chars: int | None = None) -> str:
    """Warning is mandatory. If the cap is shorter, return the warning alone.

    This minimum-output exception is deliberate, not silent truncation.
    """
    text = text.replace(NON_ATOMIC_WARNING, "").rstrip()
    if max_chars is None:
        return text + "\n" + NON_ATOMIC_WARNING
    room = max_chars - len(NON_ATOMIC_WARNING) - 1
    if room <= 0:
        return NON_ATOMIC_WARNING
    return text[:room] + "\n" + NON_ATOMIC_WARNING



# ======================================================================
# Configuração de proveniência (W9 - OFF por padrão)
# ======================================================================

class ProvenanceConfig:
    """Configuração explícita de proveniência.
    
    DEFAULT: OFF - não renderiza texto livre sem fonte versionada.
    Quando ON (futuro): exige contrato de fonte versionada (source/version/cut_epoch/event_type/ref_id).
    
    Ponto de extensão para contrato de fonte versionada futuro:
    - source: identificador da fonte (ex.: 'dl_cut_journal', 'journal_result', 'decisions_table')
    - version: versão do schema da fonte (ex.: 'v1', 'v2')
    - cut_epoch: epoch do corte que separa dados legados de válidos
    - event_type: tipo de evento allowlistado (ex.: 'cut_reason', 'order_result', 'stage_executed')
    - ref_id: referência imutável ao registro na fonte (ex.: journal rowid, contract_id, decision_id)
    
    O contrato futuro deve:
    1. Ter MAPA ESTRITO de pares (source, event_type) permitidos
    2. Ler e comparar o CORTE REAL DO DB VIVO, nunca o dict do chamador
    3. Usar TRANSACAO DE LEITURA EXPLICITA (BEGIN ... mesma conexao) para snapshot consistente
"""
    ENABLED: bool = False  # OFF por padrão - não renderiza texto livre sem fonte versionada
    SOURCE_EVENT_TYPE_MAP: dict = {
        # Mapa estrito para futuro contrato (desabilitado enquanto ENABLED=False)
        # ('dl_cut_journal', 'cut_reason'): True,
        # ('journal_result', 'order_result'): True,
        # ('decisions_table', 'decision_reason'): True,
        # ('funnel_stage', 'stage_executed'): True,
    }

PROVENANCE_CONFIG = ProvenanceConfig()

class ProvenanceType(Enum):
    """Tipos de proveniência registrada (pós-corte)."""
    DECISION_REASON = "decision_reason"      # reason da tabela decisions
    CUT_REASON = "cut_reason"                # reason do dl_cut journal
    ORDER_RESULT = "order_result"            # won/lost/profit do journal result
    STAGE_EXECUTED = "stage_executed"        # stage do funil executado



def _validate_profit(profit) -> Optional[float]:
    """Valida profit: tipo numérico, finito (rejeita NaN/inf).
    Retorna profit validado ou None se inválido/ausente.
    """
    if profit is None:
        return None
    # Rejeita bool (subclasse de int)
    if isinstance(profit, bool):
        return None
    # Deve ser numérico (int ou float)
    if not isinstance(profit, (int, float)):
        return None
    # Rejeita NaN e inf
    if isinstance(profit, float) and (math.isnan(profit) or math.isinf(profit)):
        return None
    return float(profit)


_SENSITIVE_KEY = re.compile(r"(api_key|secret_key|access_key|private_key|password|passwd|token|credential|authorization|cookie|raw_news|rawnews|raw_text|payload)", re.I)


def _scrub(value, depth=0):
    """Remove chaves sensiveis e notícia bruta de estruturas aninhadas."""
    if depth > 4:
        return "[truncado]"
    if isinstance(value, dict):
        return {str(k): _scrub(v, depth + 1) for k, v in value.items() if not _SENSITIVE_KEY.search(str(k))}
    if isinstance(value, (list, tuple)):
        return [_scrub(v, depth + 1) for v in list(value)[:20]]
    if isinstance(value, str):
        return value[:200]
    return value


# Estágios do funil (ordem fixa)
FUNNEL_STAGES = (
    "scout_dados",
    "sinal",
    "pre_condicoes",
    "debate",
    "risco",
    "running",
    "simulacao_execdemo",
)

# Modos conhecidos para validação (mesmo conjunto usado em reporting.py)
KNOWN_MODES = frozenset({"observe", "suggest", "autonomous_demo"})



@dataclass
class DecisionLog:
    """Registro estruturado de uma decisão."""
    decision_id: Optional[int] = None
    signal_id: Optional[int] = None
    cycle_id: Optional[int] = None
    domain: str = "binary"  # binary
    symbol: str = ""
    mode: str = "observe"  # observe | suggest | autonomous_demo
    final_result: str = "pending"  # approved | vetoed | skipped | error
    stages_executed: list[str] = field(default_factory=list)
    cuts: list[dict] = field(default_factory=list)  # vetos/bloqueios reais
    votes_summary: list[dict] = field(default_factory=list)  # agente, approve, confidence, weight, shadow
    error_message: Optional[str] = None
    created_at_ms: int = field(default_factory=lambda: time.time_ns() // 1_000_000)
    updated_at_ms: int = field(default_factory=lambda: time.time_ns() // 1_000_000)

    def to_journal_payload(self) -> dict:
        """Converte para payload do journal (sem campos internos)."""
        payload = {
            "decision_id": self.decision_id,
            "signal_id": self.signal_id,
            "cycle_id": self.cycle_id,
            "domain": self.domain,
            "symbol": self.symbol,
            "mode": self.mode,
            "final_result": self.final_result,
            "stages_executed": self.stages_executed,
            "cuts": self.cuts,
            "votes_summary": self.votes_summary,
        }
        if self.error_message:
            payload["error"] = self.error_message
        return payload


def _freeze(obj):
    """Recursively freeze dicts/lists to truly immutable structures using MappingProxyType.
    
    Returns immutable structures where ALL mutation paths raise TypeError,
    including setitem, delitem, update, |=, setdefault, pop, clear, and nested mutations.
    """
    if isinstance(obj, dict):
        # Recursively freeze all values first
        frozen_dict = {k: _freeze(v) for k, v in obj.items()}
        # Wrap in MappingProxyType for true immutability
        return MappingProxyType(frozen_dict)
    if isinstance(obj, list):
        return tuple(_freeze(v) for v in obj)
    if isinstance(obj, tuple):
        return tuple(_freeze(v) for v in obj)
    return obj


def _sanitize_legacy_text(text: str) -> str:
    """DEFESA EXTRA: Retorna string vazia se contém referências legadas (TimesFM, MiroFish, etc.).
    
    NOTA: Este NÃO é o mecanismo principal. O mecanismo principal é o predicado de origem real
    (_build_human_text_from_real_origin) que DESCARTA por inteiro qualquer texto vindo de
    outputs de modelos cortados (TimesFM/MiroFish/legado). Esta função serve apenas como
    defesa extra: se detectar padrão legado, retorna string vazia para forçar descarte.
    NÃO anonimiza - descarta completamente.
    """
    if not text:
        return text
    text_lower = text.lower()
    legacy_patterns = [
        "timesfm",
        "mirofish",
        "forecast",
        "confidence",
        "buy call",
        "buy put",
        "sell call",
        "sell put",
    ]
    for pattern in legacy_patterns:
        if pattern in text_lower:
            return ""  # Descarta completamente - não anonimiza
    return text


def _sanitize_mode(mode: str) -> str:
    """Valida mode contra modos conhecidos; desconhecido -> rotula como 'desconhecido'.
    
    REPRO 1: Guard em todos os renderizadores - mode desconhecido nunca vaza cru.
    """
    if mode in KNOWN_MODES:
        return mode
    return "desconhecido"


def _sanitize_cut_reason(reason: str, provenance_enabled: bool) -> str:
    """Sanitiza reason de corte conforme proveniência.
    
    REPRO 1: Quando PROVENANCE OFF, não expõe reason livre - usa rótulo genérico.
    """
    if provenance_enabled:
        return str(reason)
    return "corte (motivo indisponível)"


def _build_human_text_from_real_origin(logger: 'DecisionLogger', dec: dict, order_status: Optional[str], profit: Optional[float], reasons: list, cuts: list, reason_provenance: list[dict] | None = None, cut_provenance: list[dict] | None = None, contract_id: Optional[int] = None, has_verified_result: bool = False) -> str:
    """Constrói human_text APENAS a partir de campos com origem comprovada (proveniência registrada).
    
    IMPORTANTE: NÃO consome conteúdo de outputs de modelos cortados (TimesFM/MiroFish/legado).
    Qualquer texto derivado de modelo descartado é DESCARTADO por inteiro, não anonimizado.
    
    Campos com origem real comprovada:
    - final_result, mode, symbol, domain (do dl_decision journal)
    - cuts reais do funil (stage, reason do dl_cut journal)
    - reasons da decisão (do decisions table / dl_decision) COM provenance dict VÁLIDO (consultado no banco)
    - order_status e profit validado (do journal 'result' com contract_id)
    
    Campos DESCARTADOS (sem proveniência real ou de modelo legado):
    - human_text original do journal (pode conter output de modelo legado)
    - models_status (não contém chaves legadas, mas pode vir de pipeline antigo)
    - Qualquer texto livre não estruturado sem provenance dict válido
    
    Se reasons existirem mas falharem na verificação de proveniência, renderiza "motivo indisponível".
    
    PROVENANCE OFF (padrão): não renderiza motivos de texto livre, ponto.
    Contagens financeiras saem rotuladas explicitamente como LOCAIS.
    """
    # PROVENANCE OFF: não renderiza texto livre sem fonte versionada
    # Retorna apenas campos estruturais com contagens financeiras rotuladas LOCAL
    if not PROVENANCE_CONFIG.ENABLED:
        parts = []
        
        # Modo e símbolo (origem real: dl_decision)
        mode_pt = {
            "observe": "OBSERVE",
            "suggest": "SUGGEST",
            "autonomous_demo": "AUTÔNOMO_DEMO",
        }.get(dec.get("mode", "observe"), dec.get("mode", "observe").upper())
        symbol = dec.get("symbol", "?")
        domain = dec.get("domain", "binary").upper()
        
        # Resultado final (origem real)
        final_result = dec.get("final_result", "error")
        result_pt = {
            "approved": "aprovada",
            "vetoed": "vetada/bloqueada",
            "skipped": "ignorada",
            "error": "erro",
        }.get(final_result, final_result)
        
        # Texto base honesto por modo
        if final_result == "approved":
            if mode_pt == "OBSERVE":
                base = f"[{domain}] {symbol} | {mode_pt}: análise aprovada em OBSERVE (não significa ordem)"
            elif mode_pt == "SUGGEST":
                base = f"[{domain}] {symbol} | {mode_pt}: análise aprovada em SUGGEST (sugestão para revisão humana)"
            else:  # AUTONOMOUS_DEMO
                if order_status:
                    base = f"[{domain}] {symbol} | {mode_pt}: análise aprovada e ordem registrada localmente; envio não verificado"
                else:
                    base = f"[{domain}] {symbol} | {mode_pt}: análise aprovada"
        elif final_result == "vetoed":
            base = f"[{domain}] {symbol} | {mode_pt}: análise vetoada/bloqueada"
        elif final_result == "skipped":
            base = f"[{domain}] {symbol} | {mode_pt}: análise ignorada"
        else:
            base = f"[{domain}] {symbol} | {mode_pt}: erro na análise"
        
        parts.append(base)
        
        # PROVENANCE OFF: NÃO renderiza motivos de texto livre
        # Renderiza "motivo indisponível" se houver reasons mas sem proveniência
        if reasons:
            parts.append("Motivos: motivo indisponível")
        
        # PROVENANCE OFF: NÃO renderiza cuts de texto livre
        # (não adiciona "corte indisponível" para não poluir)
        
        # Resultado da ordem - W9: sem broker autenticado, SEMPRE "ordem registrada localmente; envio não verificado"
        if order_status:
            if profit is not None:
                parts.append(f"Ordem: registrada localmente; envio não verificado (profit LOCAL: {profit:+.2f})")
            else:
                parts.append(f"Ordem: registrada localmente; envio não verificado (sem medição de profit LOCAL)")
        
        return " | ".join(parts)
    
    parts = []
    
    # Modo e símbolo (origem real: dl_decision)
    mode_pt = {
        "observe": "OBSERVE",
        "suggest": "SUGGEST",
        "autonomous_demo": "AUTÔNOMO_DEMO",
    }.get(dec.get("mode", "observe"), dec.get("mode", "observe").upper())
    symbol = dec.get("symbol", "?")
    domain = dec.get("domain", "binary").upper()
    
    # Resultado final (origem real)
    final_result = dec.get("final_result", "error")
    result_pt = {
        "approved": "aprovada",
        "vetoed": "vetada/bloqueada",
        "skipped": "ignorada",
        "error": "erro",
    }.get(final_result, final_result)
    
    # Texto base honesto por modo
    if final_result == "approved":
        if mode_pt == "OBSERVE":
            base = f"[{domain}] {symbol} | {mode_pt}: análise aprovada em OBSERVE (não significa ordem)"
        elif mode_pt == "SUGGEST":
            base = f"[{domain}] {symbol} | {mode_pt}: análise aprovada em SUGGEST (sugestão para revisão humana)"
        else:  # AUTONOMOUS_DEMO
            # REPRO 2: SEM broker autenticado/session owner NESTE W9, o diário deve dizer SEMPRE
            # "ordem registrada localmente; envio não verificado". NUNCA "ordem enviada" sem prova externa.
            # contract_id + status + binding LOCAL também NÃO é ack. Apenas referência de resposta
            # verificada (conta autorizada/geração/envelope da intent) do backend dono conta.
            if order_status:
                base = f"[{domain}] {symbol} | {mode_pt}: análise aprovada e ordem registrada localmente; envio não verificado"
            else:
                base = f"[{domain}] {symbol} | {mode_pt}: análise aprovada"
    elif final_result == "vetoed":
        base = f"[{domain}] {symbol} | {mode_pt}: análise vetoada/bloqueada"
    elif final_result == "skipped":
        base = f"[{domain}] {symbol} | {mode_pt}: análise ignorada"
    else:
        base = f"[{domain}] {symbol} | {mode_pt}: erro na análise"
    
    parts.append(base)
    
    # Motivos reais (decisão + cuts) - origem comprovada COM provenance dict VÁLIDO
    if reasons and reason_provenance:
        clean_reasons = []
        has_invalid_provenance = False
        for i, r in enumerate(reasons):
            prov = reason_provenance[i] if i < len(reason_provenance) else None
            # PREDICADO PRINCIPAL: só mantém se tem proveniência registrada (pós-corte) CONSULTANDO O BANCO
            # Conteúdo derivado de modelo legado é DESCARTADO por inteiro, não anonimizado
            if logger._has_registered_provenance(str(r), {ProvenanceType.DECISION_REASON, ProvenanceType.CUT_REASON}, prov):
                clean_reasons.append(str(r))
            else:
                has_invalid_provenance = True
        if clean_reasons:
            parts.append(f"Motivos: {', '.join(clean_reasons)}")
        elif has_invalid_provenance:
            # REPRO A: reasons existem mas não têm proveniência real -> "motivo indisponível"
            parts.append("Motivos: motivo indisponível")
    elif reasons:
        # Sem provenance dict = descarta tudo e indica indisponível
        parts.append("Motivos: motivo indisponível")
    
    # Cortes reais do funil - origem comprovada (dl_cut journal) COM provenance dict VÁLIDO
    if cuts and cut_provenance:
        cut_strs = []
        for i, c in enumerate(cuts):
            stage = c.get("stage", "?")
            reason = c.get("reason", "?")
            prov = cut_provenance[i] if i < len(cut_provenance) else None
            # PREDICADO PRINCIPAL: só mantém se tem proveniência registrada CONSULTANDO O BANCO
            stage_str = str(stage)
            reason_str = str(reason)
            if (logger._has_registered_provenance(stage_str, {ProvenanceType.STAGE_EXECUTED, ProvenanceType.CUT_REASON}, prov) and
               logger._has_registered_provenance(reason_str, {ProvenanceType.CUT_REASON}, prov)):
                cut_strs.append(f"{stage_str}:{reason_str}")
        if cut_strs:
            parts.append(f"Cortes: {', '.join(cut_strs)}")
    elif cuts:
        # Sem provenance = descarta tudo (não adiciona "corte indisponível" para não poluir)
        pass
    
    # Resultado da ordem - W9: sem broker autenticado, SEMPRE "ordem registrada localmente; envio não verificado"
    # NUNCA mostra "ordem enviada" ou status do broker sem prova externa
    if order_status:
        if profit is not None:
            parts.append(f"Ordem: registrada localmente; envio não verificado (profit LOCAL: {profit:+.2f})")
        else:
            parts.append(f"Ordem: registrada localmente; envio não verificado (sem medição de profit LOCAL)")
    
    return " | ".join(parts)


# ======================================================================
# W9: Estruturas para diário e reflexão semanal (somente leitura, frozen)
# ======================================================================

@dataclass(frozen=True)
class DiaryEntry:
    """Uma entrada do diário de operações (somente leitura, imutável).

    Apenas entradas com linhagem REAL (signal+decision no ledger) entram no diário.
    Entradas sem linhagem (journal-only) são excluídas e contadas em coverage/gap.
    """
    date_utc: str              # YYYY-MM-DD
    decision_id: int
    signal_id: int
    domain: str                # binary
    symbol: str
    mode: str                  # observe | suggest | autonomous_demo
    direction: Optional[str]   # CALL | PUT | None
    payout: Optional[float]
    duration_s: Optional[int]
    stake: Optional[float]
    final_result: str          # approved | vetoed | skipped | error
    order_status: Optional[str]  # won | lost | open | None
    profit: Optional[float]    # lucro/prejuízo se ordem fechado (None se sem prova)
    reasons: tuple[str, ...]   # motivos por entrada (decisão + cuts) - tupla imutável
    stages_executed: tuple[str, ...]
    cuts: tuple[Mapping[str, object], ...]  # vetos/bloqueios reais do funil - tupla imutável de dicts imutáveis (MappingProxyType)
    models_status: Mapping[str, object]  # status modelos (imutável, sem TimesFM/MiroFish legado)
    human_text: str            # texto em português para leitura humana
    epoch_close: Optional[int] = None  # epoch do fechamento (para linhagem)


@dataclass(frozen=True)
class DailyDiary:
    """Diário completo de um dia (UTC) — imutável."""
    date_utc: str
    entries: tuple[DiaryEntry, ...]
    entries_without_lineage: int = 0  # Cobertura: entradas journal-only sem linhagem real

    def to_text(self, max_chars: int = 8000) -> str:
        """Converte para texto em português, limitado.

        Contrato de truncamento: o aviso NON_ATOMIC_WARNING NUNCA é removido.
        Se max_chars < len(NON_ATOMIC_WARNING), retorna apenas o aviso.
        Caso contrário, trunca o conteúdo principal preservando o aviso no final.
        """
        if not self.entries:
            text = f"Diário {self.date_utc} (UTC): sem operações."
            if self.entries_without_lineage > 0:
                text += f" (⚠️ {self.entries_without_lineage} entrada(s) sem linhagem real no ledger - excluídas)"
            # Adiciona aviso obrigatório mesmo para diário vazio
            return self._apply_truncation_with_warning(text, max_chars)

        lines = [f"📓 Diário {self.date_utc} (UTC) — SOMBRA/DEMO", ""]

        for e in self.entries:
            status_emoji = {
                "won": "✅",
                "lost": "❌",
                "open": "🔓",
                None: "⏳",
            }.get(e.order_status, "⏳")

            mode_pt = {
                "observe": "OBSERVE",
                "suggest": "SUGGEST",
                "autonomous_demo": "AUTÔNOMO_DEMO",
            }.get(e.mode, e.mode.upper())

            # Para entradas sem linhagem real, mostrar campos como "?"
            direction = e.direction if e.direction else "?"
            payout = f"{e.payout:.2f}" if e.payout is not None else "?"
            duration = f"{e.duration_s}s" if e.duration_s is not None else "?"
            stake = f"{e.stake:.2f}" if e.stake is not None else "?"

            lines.append(f"[{e.domain.upper()}] {e.symbol} | {mode_pt} | {direction} "
                         f"payout={payout} dur={duration} stake={stake}")
            lines.append(f"  Decisão: {e.final_result.upper()} {status_emoji}")
            # human_text já vem construído apenas com origem real
            lines.append(f"  Texto: {e.human_text}")

            if e.reasons:
                lines.append(f"  Motivos: {', '.join(e.reasons)}")

            if e.cuts:
                cut_strs = [f"{c.get('stage', '?')}:{c.get('reason', '?')}" for c in e.cuts]
                lines.append(f"  Cortes: {', '.join(cut_strs)}")

            if e.order_status:
                # NUNCA mostra stake*payout como PnL real — sem prova => "sem medição"
                # Qualificação LOCAL: resultado medido localmente (journal), não confirmado por broker
                profit_str = " (sem medição LOCAL)" if e.profit is None else f" ({e.profit:+.2f} LOCAL)"
                lines.append(f"  Ordem: {e.order_status.upper()} (LOCAL){profit_str}")

            # NÃO renderiza TimesFM/MiroFish de models_status legado (corte de conteúdo)
            # models_status novo não contém chaves legadas
            # Todas as entradas aqui têm linhagem real (sem linhagem são excluídas)

            lines.append("")

        # Adiciona aviso obrigatório de leitura não-atômica
        lines.append(NON_ATOMIC_WARNING)

        text = "\n".join(lines)
        return self._apply_truncation_with_warning(text, max_chars)

    def _apply_truncation_with_warning(self, text: str, max_chars: int) -> str:
        return text_with_read_warning(text, max_chars)


_FrozenDict = MappingProxyType


@dataclass(frozen=True)
class AgentPerformance:
    """Desempenho de um agente por regime (para melhores/piores)."""
    agent_name: str
    regime: str
    eligible: int          # votos elegíveis (com resultado conhecido, dedup por contract_id)
    correct: int
    accuracy: float
    uncertainty_low: float     # Wilson score interval lower bound
    uncertainty_high: float    # Wilson score interval upper bound
    state: str             # "active" | "demoted" | "insuficiente" (NUNCA "shadow")
    epoch_lineage: str     # linhagem/cut_epoch REAL do sistema do corte
    canary_ok: Optional[bool]  # None=unknown, True=passou, False=falhou (NUNCA hardcoded True)


@dataclass(frozen=True)
class WeeklyReflection:
    """Reflexão semanal derivada da leitura (sem escrita no banco)."""
    week_start_utc: str        # YYYY-MM-DD (segunda-feira)
    week_end_utc: str          # YYYY-MM-DD (domingo)
    total_decisions: int
    approved: int
    vetoed: int
    skipped: int
    errors: int
    total_orders: int
    won: int
    lost: int
    open_orders: int
    total_profit: float        # apenas ordens com resultado LOCAL (profit measured)
    win_rate: float
    by_domain: Mapping[str, Mapping[str, object]]  # {domain: {decisions, orders, won, lost, profit, win_rate}}
    by_symbol: Mapping[str, Mapping[str, object]]  # {symbol: {decisions, orders, won, lost, profit, win_rate}}
    top_cut_reasons: tuple[tuple[str, int], ...]  # ((reason, count), ...)
    top_veto_stages: tuple[tuple[str, int], ...]  # ((stage, count), ...)
    calibration_status: str    # CALIBRADO | NÃO CALIBRADO | SEM AMOSTRA | ERRO
    best_agents: tuple[AgentPerformance, ...]   # melhores com amostra/incerteza
    worst_agents: tuple[AgentPerformance, ...]  # piores com amostra/incerteza
    insufficient_agents: tuple[AgentPerformance, ...]  # "insuficiente" chega ao consumidor
    blocked_orders: tuple[Mapping[str, object], ...] # ordens bloqueadas por motivo
    text: str                  # Resumo em português


class DecisionLogger:
    """Logger determinístico para decisões do motor.

    Não faz chamadas de rede nem LLM. Apenas registra no journal SQLite.
    """

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def _now_ms(self) -> int:
        return time.time_ns() // 1_000_000

    def _log_journal(self, kind: str, payload: dict) -> None:
        """Grava entrada no journal."""
        self.conn.execute(
            "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
            (self._now_ms(), kind, json.dumps(_scrub(payload), ensure_ascii=False)),
        )
        self.conn.commit()

    def _get_cut_epoch(self) -> int:
        """Obtém o cut_epoch do sistema de corte (engine.ops.cut_epoch)."""
        from engine.ops.cut_epoch import read_cut_signal_id
        return read_cut_signal_id(self.conn)

    def _get_epoch_lineage(self) -> str:
        """Retorna a linhagem REAL do sistema do corte (cut_epoch)."""
        cut_epoch = self._get_cut_epoch()
        return f"cut_epoch:{cut_epoch}"

    def _has_registered_provenance(self, text: str, allowed_types: set[ProvenanceType], provenance: dict | None = None) -> bool:
        """Verifica se o texto tem proveniência registrada (pós-corte) CONSULTANDO O BANCO.

        O predicado principal: conteúdo derivado de modelos cortados (TimesFM/MiroFish/legado)
        NÃO entra no texto — nem anonimizado. Apenas conteúdo com proveniência registrada
        (referência a fonte/versionamento/cut + ALLOWLIST de tipos de evento pós-corte) aparece.

        Args:
            text: Texto a verificar
            allowed_types: Tipos de proveniência permitidos (DECISION_REASON, CUT_REASON, etc.)
            provenance: Dict opcional com metadados de proveniência {'source': str, 'version': str, 'cut_epoch': int, 'event_type': str, 'ref_id': int}

        Returns:
            True se o texto tem proveniência registrada válida, False caso contrário
        """
        # PROVENANCE FLAG: se OFF, NUNCA aceita proveniência - retorna False
        # Isso desabilita TODA renderização de texto livre sem fonte versionada
        if not PROVENANCE_CONFIG.ENABLED:
            return False
            
        if not text:
            return False
        text_lower = text.lower()

        # Padrões de modelos legados (cortados) - se contém, descarta por inteiro
        legacy_patterns = [
            "timesfm",
            "mirofish",
            "forecast",
            "confidence",
            "buy call",
            "buy put",
            "sell call",
            "sell put",
        ]
        for pattern in legacy_patterns:
            if pattern in text_lower:
                return False

        # EXIGE proveniência explícita: deve ter provenance dict com source/version/cut_epoch/event_type/ref_id
        # E event_type deve estar na ALLOWLIST de tipos pós-corte
        if not isinstance(provenance, dict):
            return False

        required_keys = {'source', 'version', 'cut_epoch', 'event_type', 'ref_id'}
        if not all(k in provenance for k in required_keys):
            return False

        # VALIDA VALORES do provenance (não apenas presença das chaves)
        source = provenance.get('source')
        version = provenance.get('version')
        cut_epoch = provenance.get('cut_epoch')
        event_type = provenance.get('event_type')
        ref_id = provenance.get('ref_id')

        # source deve ser string não-vazia e válida
        if not isinstance(source, str) or not source:
            return False
        valid_sources = {'dl_cut_journal', 'journal_result', 'funnel_stage', 'decisions_table'}
        if source not in valid_sources:
            return False

        # event_type precisa ser str exata ANTES de qualquer lookup:
        # list/dict dariam TypeError (unhashable) no par e nos conjuntos
        if not isinstance(event_type, str) or not event_type:
            return False

        # REPRO 1: MAPA ESTRITO de pares (source, event_type) permitidos
        # Se ENABLED=True, exige que o par esteja no mapa explícito
        if PROVENANCE_CONFIG.ENABLED:
            allowed_pair = (source, event_type)
            if allowed_pair not in PROVENANCE_CONFIG.SOURCE_EVENT_TYPE_MAP:
                return False

        # version deve ser string não-vazia e NÃO ser constante inventada
        # Versões válidas: 'v1', 'v2', etc. (schema version real)
        if not isinstance(version, str) or not version:
            return False
        if version in ('post_cut', 'legacy', 'unknown', 'test'):
            return False  # constantes inventadas não são versões reais

        # cut_epoch deve ser int válido (não -999, não None, >= 0)
        if not isinstance(cut_epoch, int) or cut_epoch < 0:
            return False

        # REPRO 2: Deve ler e comparar o CORTE REAL DO DB VIVO, nunca o dict do chamador
        # Consulta o cut_epoch real do engine_state
        real_cut_epoch = self._get_cut_epoch()
        if real_cut_epoch != cut_epoch:
            return False  # Corte divergente: provenance diz X, DB diz Y

        # event_type deve ser válido
        allowed_event_types = {
            'cut_reason',         # reason do dl_cut journal
            'order_result',       # won/lost/profit do journal result
            'stage_executed',     # stage do funil executado
        }
        if event_type not in allowed_event_types:
            return False

        # Verifica se o event_type está nos allowed_types passados
        event_type_to_provenance = {
            'cut_reason': ProvenanceType.CUT_REASON,
            'order_result': ProvenanceType.ORDER_RESULT,
            'stage_executed': ProvenanceType.STAGE_EXECUTED,
        }
        pt = event_type_to_provenance.get(event_type)
        if pt is None or pt not in allowed_types:
            return False

        # EXIGE REFERÊNCIA IMUTÁVEL a evento allowlisted produzido APÓS o corte
        # ref_id deve existir e ser válido (consultado no registro real)
        if not isinstance(ref_id, int) or ref_id <= 0:
            return False

        # CONSULTA REAL AO BANCO para verificar se ref_id existe na fonte correta
        # e se o epoch do evento é compatível com o corte
        try:
            if source == 'dl_cut_journal' and event_type == 'cut_reason':
                # Verifica se journal rowid existe com kind=dl_cut e stage/reason batem
                row = self.conn.execute(
                    "SELECT json_extract(payload, '$.stage'), json_extract(payload, '$.reason'), json_extract(payload, '$.signal_id') FROM journal WHERE kind='dl_cut' AND rowid=?", (ref_id,)
                ).fetchone()
                if not row:
                    return False
                stage_db, reason_db, signal_id_db = row
                if str(stage_db) != text and str(reason_db) != text:
                    return False
                # Verifica epoch compatível com corte
                # REPRO 2: usar real_cut_epoch (do DB vivo), não cut_epoch do provenance
                # signal_id ausente não pode pular a comparação - retorna False
                if signal_id_db is None:
                    return False
                if real_cut_epoch > 0 and signal_id_db <= real_cut_epoch:
                    return False

            elif source == 'journal_result' and event_type == 'order_result':
                # Verifica se contract_id existe no journal kind=result
                row = self.conn.execute(
                    "SELECT json_extract(payload, '$.won'), json_extract(payload, '$.epoch_close') FROM journal WHERE kind='result' AND json_extract(payload, '$.contract_id')=?", (ref_id,)
                ).fetchone()
                if not row or row[0] is None:
                    return False
                # REPRO 2: 'order_result' deve validar corte real do DB, não pular
                epoch_close = row[1]
                real_cut_epoch = self._get_cut_epoch()
                if epoch_close and real_cut_epoch > 0:
                    # Verifica se epoch_close é compatível com corte real
                    # Busca signal_id do contrato para comparar com cut_epoch real
                    sig_row = self.conn.execute(
                        "SELECT signal_id FROM decisions WHERE id IN (SELECT decision_id FROM orders WHERE contract_id=?)", (ref_id,)
                    ).fetchone()
                    if sig_row and sig_row[0] <= real_cut_epoch:
                        return False

            elif source == 'decisions_table' and event_type == 'decision_reason':
                # REPRO 1/2: Nova fonte para reasons da tabela decisions
                # Verifica se decision_id (ref_id) existe e reason bate
                row = self.conn.execute(
                    "SELECT reasons FROM decisions WHERE id=?", (ref_id,)
                ).fetchone()
                if not row or not row[0]:
                    return False
                try:
                    reasons = json.loads(row[0])
                    if text not in reasons:
                        return False
                except (json.JSONDecodeError, TypeError):
                    return False
                # Verifica corte real
                real_cut_epoch = self._get_cut_epoch()
                sig_row = self.conn.execute(
                    "SELECT signal_id FROM decisions WHERE id=?", (ref_id,)
                ).fetchone()
                if sig_row and real_cut_epoch > 0 and sig_row[0] <= real_cut_epoch:
                    return False

            elif source == 'funnel_stage' and event_type == 'stage_executed':
                # Both source event and its actual decision/signal must exist
                # beyond the live cut. A post-cut referencing payload is not proof.
                row = self.conn.execute(
                    "SELECT 1 FROM journal j JOIN decisions d "
                    "ON d.id=json_extract(j.payload,'$.decision_id') "
                    "JOIN signals s ON s.id=d.signal_id "
                    "WHERE j.kind='dl_stage' AND d.id=? "
                    "AND json_extract(j.payload,'$.stage')=? "
                    "AND s.id>? AND typeof(d.signal_id)='integer' "
                    "AND typeof(j.ts)='integer' AND j.ts>=s.epoch*1000",
                    (ref_id, text, real_cut_epoch)
                ).fetchone()
                if not row:
                    return False
            else:
                # Configuring a pair cannot implement its source validator.
                return False

            # All validation passed for a handled (source, event_type) pair
            return True

        except Exception:
            return False

        # REPRO 1: MAPA ESTRITO - pares não tratados nos if/elif caem em False, não True
        return False

    # ---------------------------------------------------------------------
    # Cortes (vetos/bloqueios) — registrados ANTES da decisão, por cycle/signal_id
    # ---------------------------------------------------------------------

    def log_cut(
        self,
        *,
        cycle_id: int,
        signal_id: Optional[int],
        stage: str,
        reason: str,
        details: Optional[dict] = None,
    ) -> str:
        """Registra um corte real (veto/bloqueio) no funil.

        Args:
            cycle_id: ID do ciclo de análise
            signal_id: ID do sinal (pode ser None se corte acontece antes do sinal)
            stage: Estágio do funil onde o corte ocorreu
            reason: Motivo curto e determinístico (ex.: "payout_baixo", "regime_lateral",
                    "engine_stopped", "risk_limit")
            details: Detalhes adicionais (opcional, sem secrets/rawnews)

        Returns:
            cut_id: Identificador único do corte para idempotência
        """
        if stage not in FUNNEL_STAGES:
            raise ValueError(f"stage inválido: {stage}. Válidos: {FUNNEL_STAGES}")

        cut_id = f"cut_{cycle_id}_{stage}_{reason}"
        # Idempotência: verifica se já existe
        existing = self.conn.execute(
            "SELECT 1 FROM journal WHERE kind='dl_cut' AND json_extract(payload, '$.cut_id')=?",
            (cut_id,),
        ).fetchone()
        if existing:
            return cut_id

        payload = {
            "cut_id": cut_id,
            "cycle_id": cycle_id,
            "signal_id": signal_id,
            "stage": stage,
            "reason": reason,
            "details": _scrub(details or {}),
            "timestamp_ms": self._now_ms(),
        }
        self._log_journal("dl_cut", payload)
        return cut_id

    # ---------------------------------------------------------------------
    # Registro de estágios executados
    # ---------------------------------------------------------------------

    def log_stage(
        self,
        *,
        decision_id: int,
        stage: str,
        details: Optional[dict] = None,
    ) -> None:
        """Registra que um estágio do funil foi executado.

        Args:
            decision_id: ID da decisão
            stage: Estágio executado
            details: Detalhes do estágio (sem secrets/rawnews)
        """
        if stage not in FUNNEL_STAGES:
            raise ValueError(f"stage inválido: {stage}. Válidos: {FUNNEL_STAGES}")

        # Verifica idempotência por decision_id + stage
        existing = self.conn.execute(
            "SELECT 1 FROM journal WHERE kind='dl_stage' AND json_extract(payload, '$.decision_id')=? AND json_extract(payload, '$.stage')=?",
            (decision_id, stage),
        ).fetchone()
        if existing:
            return

        payload = {
            "decision_id": decision_id,
            "stage": stage,
            "details": details or {},
            "timestamp_ms": self._now_ms(),
        }
        self._log_journal("dl_stage", payload)

    # ---------------------------------------------------------------------
    # Registro de votos efetivos (com pesos)
    # ---------------------------------------------------------------------

    def log_votes(
        self,
        *,
        decision_id: int,
        votes: list[dict],  # cada: agent_name, approve, confidence, weight, shadow
    ) -> None:
        """Registra resumo dos votos efetivos com pesos.

        Args:
            decision_id: ID da decisão
            votes: Lista de dicts com agent_name, approve, confidence, weight, shadow
        """
        # Idempotência
        existing = self.conn.execute(
            "SELECT 1 FROM journal WHERE kind='dl_votes_summary' AND json_extract(payload, '$.decision_id')=?",
            (decision_id,),
        ).fetchone()
        if existing:
            return

        # Sanitiza: remove campos sensíveis, mantém apenas o necessário
        sanitized = []
        for v in votes:
            sanitized.append({
                "agent": v.get("agent_name", v.get("agent", "")),
                "approve": bool(v.get("approve", False)),
                "confidence": float(v.get("confidence", 0.0)),
                "weight": float(v.get("weight", 0.0)),
                "shadow": bool(v.get("shadow", False)),
            })

        payload = {
            "decision_id": decision_id,
            "votes": sanitized,
            "timestamp_ms": self._now_ms(),
        }
        self._log_journal("dl_votes_summary", payload)

    # ---------------------------------------------------------------------
    # Decisão final (registro consolidado)
    # ---------------------------------------------------------------------

    def log_decision(
        self,
        *,
        decision_id: int,
        signal_id: int,
        cycle_id: int,
        domain: str,
        symbol: str,
        mode: str,
        final_result: str,  # approved | vetoed | skipped | error
        stages_executed: list[str],
        cuts: list[dict],
        votes_summary: list[dict],
        error_message: Optional[str] = None,
    ) -> None:
        """Registra a decisão consolidada no journal.

        Idempotente por decision_id. Se já existe, atualiza apenas se final_result
        for diferente (correção de revalidação não deixa aprovado quando DB tem veto).
        """
        # Verifica se já existe
        existing = self.conn.execute(
            "SELECT payload FROM journal WHERE kind='dl_decision' AND json_extract(payload, '$.decision_id')=?",
            (decision_id,),
        ).fetchone()

        if existing:
            existing_payload = json.loads(existing[0])
            existing_result = existing_payload.get("final_result")
            # Não sobrescrever approved -> vetoed se já foi vetoed (revalidação)
            if existing_result == "vetoed" and final_result == "approved":
                # Revalidação tentou aprovar mas DB tem veto: mantém vetoed
                existing_payload["error"] = "revalidation_overruled_by_db_veto"
                self.conn.execute(
                    "UPDATE journal SET payload=? WHERE kind='dl_decision' AND json_extract(payload, '$.decision_id')=?",
                    (json.dumps(existing_payload, ensure_ascii=False), decision_id),
                )
                self.conn.commit()
                return
            elif existing_result == final_result:
                # Mesmo resultado: não precisa regravar
                return

        # Constrói human_text honesto (APENAS com origem real, sem consumir modelos legados)
        human_text = self._build_decision_human_text(
            mode=mode,
            symbol=symbol,
            domain=domain,
            final_result=final_result,
            stages_executed=stages_executed,
            cuts=cuts,
        )

        payload = {
            "decision_id": decision_id,
            "signal_id": signal_id,
            "cycle_id": cycle_id,
            "domain": domain,
            "symbol": symbol,
            "mode": mode,
            "final_result": final_result,
            "stages_executed": stages_executed,
            "cuts": cuts,
            "votes_summary": votes_summary,
            "human_text": human_text,
        }
        if error_message:
            payload["error"] = error_message

        self._log_journal("dl_decision", payload)

    def _build_decision_human_text(
        self,
        *,
        mode: str,
        symbol: str,
        domain: str,
        final_result: str,
        stages_executed: list[str],
        cuts: list[dict],
    ) -> str:
        """Constrói texto honesto para a decisão (sem consumir modelos legados)."""
        mode_pt = {
            "observe": "OBSERVE",
            "suggest": "SUGGEST",
            "autonomous_demo": "AUTÔNOMO_DEMO",
        }.get(mode, mode.upper())

        domain_upper = domain.upper()

        if final_result == "approved":
            if mode_pt == "OBSERVE":
                base = f"[{domain_upper}] {symbol} | {mode_pt}: análise aprovada em OBSERVE (não significa ordem)"
            elif mode_pt == "SUGGEST":
                base = f"[{domain_upper}] {symbol} | {mode_pt}: análise aprovada em SUGGEST (sugestão para revisão humana)"
            else:  # AUTONOMOUS_DEMO
                # "ordem enviada" SÓ aparece no human_text final (com order_status verificado)
                base = f"[{domain_upper}] {symbol} | {mode_pt}: análise aprovada"
        elif final_result == "vetoed":
            base = f"[{domain_upper}] {symbol} | {mode_pt}: análise vetoada/bloqueada"
        elif final_result == "skipped":
            base = f"[{domain_upper}] {symbol} | {mode_pt}: análise ignorada"
        else:
            base = f"[{domain_upper}] {symbol} | {mode_pt}: erro na análise"

        parts = [base]

        # Cortes reais (origem comprovada)
        if cuts:
            cut_strs = []
            for c in cuts:
                stage = c.get("stage", "?")
                reason = c.get("reason", "?")
                stage = _sanitize_legacy_text(str(stage))
                reason = _sanitize_legacy_text(str(reason))
                if stage and reason:
                    cut_strs.append(f"{stage}:{reason}")
            if cut_strs:
                parts.append(f"Cortes: {', '.join(cut_strs)}")

        return " | ".join(parts)

    # ---------------------------------------------------------------------
    # W9: Diário diário (somente leitura)
    # ---------------------------------------------------------------------

    def build_daily_diary(
        self,
        ref_date: Optional[datetime] = None,
    ) -> DailyDiary:
        """Constrói diário de operações do dia (UTC) — SOMENTE LEITURA.

        Apenas entradas com linhagem REAL (signal+decision no ledger) entram.
        Entradas journal-only sem linhagem real são contadas em entries_without_lineage.
        """
        if ref_date is None:
            ref_date = datetime.now(timezone.utc)
        if ref_date.tzinfo is None:
            ref_date = ref_date.replace(tzinfo=timezone.utc)
        elif ref_date.tzinfo != timezone.utc:
            ref_date = ref_date.astimezone(timezone.utc)

        date_utc = ref_date.strftime("%Y-%m-%d")
        start_ms = int(ref_date.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
        end_ms = int(ref_date.replace(hour=23, minute=59, second=59, microsecond=999999).timestamp() * 1000)

        cut_epoch = self._get_cut_epoch()

        # Busca dl_decisions do dia (filtra cut_epoch E origem)
        dec_rows = self.conn.execute(
            """
            SELECT payload FROM journal
            WHERE kind = 'dl_decision'
              AND ts >= ? AND ts <= ?
              AND (? = 0 OR COALESCE(json_extract(payload, '$.signal_id'), 0) > ?)
            ORDER BY ts
            """,
            (start_ms, end_ms, cut_epoch, cut_epoch),
        ).fetchall()

        entries = []
        entries_without_lineage = 0

        for row in dec_rows:
            try:
                dec = json.loads(row["payload"])
            except (json.JSONDecodeError, TypeError, AttributeError):
                continue

            decision_id = dec.get("decision_id")
            signal_id = dec.get("signal_id")
            if decision_id is None or signal_id is None:
                continue

            # Verifica linhagem REAL: signal_id deve existir em signals E decision_id em decisions
            sig_row = self.conn.execute(
                "SELECT symbol, epoch, regime FROM signals WHERE id=?", (signal_id,)
            ).fetchone()
            dec_row = self.conn.execute(
                "SELECT direction, payout, duration_s, stake, approved, reasons FROM decisions WHERE id=?",
                (decision_id,),
            ).fetchone()

            if not sig_row or not dec_row:
                # Sem linhagem real - conta para coverage mas NÃO entra no diário
                entries_without_lineage += 1
                continue

            symbol, epoch, regime = sig_row
            direction, payout, duration_s, stake, approved, reasons_json = dec_row

            # Busca ordem e resultado (por contract_id)
            order_row = self.conn.execute(
                """
                SELECT status, contract_id FROM orders
                WHERE decision_id=?
                ORDER BY id DESC LIMIT 1
                """,
                (decision_id,),
            ).fetchone()

            order_status = None
            contract_id = None
            epoch_close = None
            profit = None

            if order_row:
                order_status = order_row["status"]
                contract_id = order_row["contract_id"]

                # Busca resultado no journal (kind='result') por contract_id
                # FILTRA por epoch_close dentro do período do diário
                if contract_id is not None:
                    result_row = self.conn.execute(
                        """
                        SELECT payload FROM journal
                        WHERE kind = 'result' AND json_extract(payload, '$.contract_id')=?
                          AND json_extract(payload, '$.epoch_close') >= ?
                          AND json_extract(payload, '$.epoch_close') <= ?
                        ORDER BY json_extract(payload, '$.epoch_close') DESC
                        LIMIT 1
                        """,
                        (contract_id, start_ms // 1000, end_ms // 1000),
                    ).fetchone()
                    if result_row:
                        try:
                            res = json.loads(result_row[0])
                            won = res.get("won")
                            epoch_close = res.get("epoch_close")
                            # Valida tipo: bool(won) NÃO aceita string 'false' como vitória
                            if isinstance(won, bool):
                                order_status = "won" if won else "lost"
                            # Profit validado
                            raw_profit = res.get("profit")
                            profit = _validate_profit(raw_profit)
                        except (json.JSONDecodeError, TypeError):
                            pass

            # Monta reasons combinando reasons da decisão + cuts do dl_decision
            reasons_list = []
            try:
                if reasons_json:
                    reasons_list = json.loads(reasons_json)
            except (json.JSONDecodeError, TypeError):
                pass
            for cut in dec.get("cuts", []):
                reason = cut.get("reason")
                stage = cut.get("stage")
                if reason:
                    reasons_list.append(f"{stage}:{reason}")

            # Sanitiza reasons para remover referências legadas (defesa extra)
            all_reasons = [_sanitize_legacy_text(r) for r in reasons_list]
            all_reasons = [r for r in all_reasons if r]

            # Sanitiza cuts - preserva todos os campos, sanitiza valores de string (defesa extra)
            sanitized_cuts = []
            for cut in dec.get("cuts", []):
                sanitized_cut = {}
                for k, v in cut.items():
                    if isinstance(v, str):
                        sanitized_cut[k] = _sanitize_legacy_text(v)
                    else:
                        sanitized_cut[k] = v
                # Só adiciona se tiver algum conteúdo não-vazio
                if any(v for v in sanitized_cut.values() if v not in (None, "", [], {})):
                    sanitized_cuts.append(_freeze(sanitized_cut))

            # Sanitiza stages_executed (defesa extra)
            sanitized_stages = tuple(
                _sanitize_legacy_text(s) for s in dec.get("stages_executed", [])
                if _sanitize_legacy_text(s)
            )

            # models_status: NÃO contém chaves legadas (TimesFM/MiroFish) — corte de conteúdo
            models_status = MappingProxyType({})  # vazio, sem legado

            # PROVENANCE OFF (padrão): não constrói provenance dicts, não renderiza texto livre
            # Contagens financeiras saem rotuladas LOCAL
            if PROVENANCE_CONFIG.ENABLED:
                # Constrói provenance dicts para reasons e cuts COM verificação real no banco
                # Alinha com all_reasons e sanitized_cuts por índice
                # Reasons: verifica se cada reason existe na tabela decisions (coluna reasons JSON), ref_id = decision_id
                # Cuts: verifica se cada cut existe no journal dl_cut (signal_id + stage + reason), ref_id = journal.id
                # Se verificação falha, adiciona None (item será filtrado por _has_registered_provenance)
                
                # Busca reasons reais da tabela decisions
                dec_row = self.conn.execute(
                    "SELECT reasons FROM decisions WHERE id=?", (decision_id,)
                ).fetchone()
                real_reasons = []
                if dec_row and dec_row[0]:
                    try:
                        real_reasons = json.loads(dec_row[0])
                    except (json.JSONDecodeError, TypeError):
                        real_reasons = []
                
                # Busca cuts reais do journal dl_cut para este signal_id (pós-corte)
                cut_rows = self.conn.execute(
                    """
                    SELECT rowid, json_extract(payload, '$.stage'), json_extract(payload, '$.reason')
                    FROM journal
                    WHERE kind='dl_cut'
                      AND json_extract(payload, '$.signal_id')=?
                      AND (? = 0 OR COALESCE(json_extract(payload, '$.signal_id'), 0) > ?)
                    """,
                    (signal_id, cut_epoch, cut_epoch),
                ).fetchall()
                real_cuts = [(row[0], row[1], row[2]) for row in cut_rows]  # (journal_id, stage, reason)
                
                reason_provenance = []
                for r in all_reasons:
                    # Decision reasons from decisions table - usar nova fonte 'decisions_table'
                    if r in real_reasons:
                        reason_provenance.append({
                            'source': 'decisions_table',
                            'version': 'v1',
                            'cut_epoch': cut_epoch,
                            'event_type': 'decision_reason',
                            'ref_id': decision_id,
                        })
                    else:
                        reason_provenance.append(None)  # placeholder para manter índice alinhado
                
                cut_provenance = []
                for c in sanitized_cuts:
                    stage = c.get("stage", "")
                    reason = c.get("reason", "")
                    # Verifica se cut existe nos cuts reais do journal
                    ref_id = None
                    for jid, real_stage, real_reason in real_cuts:
                        if real_stage == stage and real_reason == reason:
                            ref_id = jid
                            break
                    if ref_id is not None:
                        cut_provenance.append({
                            'source': 'dl_cut_journal',
                            'version': 'v1',
                            'cut_epoch': cut_epoch,
                            'event_type': 'cut_reason',
                            'ref_id': ref_id,
                        })
                    else:
                        cut_provenance.append(None)  # placeholder para manter índice alinhado
            else:
                # PROVENANCE OFF: todos None, _has_registered_provenance retorna False
                reason_provenance = [None] * len(all_reasons)
                cut_provenance = [None] * len(sanitized_cuts)
            
            # Verifica se há resultado verificado no journal para este contract_id
            has_verified_result = False
            if contract_id is not None:
                result_check = self.conn.execute(
                    """
                    SELECT 1 FROM journal
                    WHERE kind = 'result' AND json_extract(payload, '$.contract_id')=?
                      AND json_extract(payload, '$.epoch_close') >= ?
                      AND json_extract(payload, '$.epoch_close') <= ?
                      AND json_extract(payload, '$.won') IS NOT NULL
                    LIMIT 1
                    """,
                    (contract_id, start_ms // 1000, end_ms // 1000),
                ).fetchone()
                has_verified_result = result_check is not None
            
            # Constrói human_text APENAS com origem real (predicado principal)
            human_text = _build_human_text_from_real_origin(
                self,  # logger instance for provenance checking
                dec=dec,
                order_status=order_status,
                profit=profit,
                reasons=reasons_list,  # Pass original reasons (before sanitization) to detect invalid provenance
                cuts=sanitized_cuts,
                reason_provenance=reason_provenance,
                cut_provenance=cut_provenance,
                contract_id=contract_id,
                has_verified_result=has_verified_result,
            )

            # Filtra reasons e cuts baseado em proveniência válida
            # PROVENANCE OFF: retorna listas vazias (não renderiza texto livre)
            valid_reasons = []
            valid_cuts = []
            if PROVENANCE_CONFIG.ENABLED:
                for i, r in enumerate(all_reasons):
                    prov = reason_provenance[i] if i < len(reason_provenance) else None
                    if prov is not None and self._has_registered_provenance(str(r), {ProvenanceType.DECISION_REASON, ProvenanceType.CUT_REASON}, prov):
                        valid_reasons.append(str(r))
                
                for i, c in enumerate(sanitized_cuts):
                    prov = cut_provenance[i] if i < len(cut_provenance) else None
                    if prov is not None and self._has_registered_provenance(str(c.get("reason", "")), {ProvenanceType.CUT_REASON}, prov):
                        valid_cuts.append(c)
            # else: PROVENANCE OFF -> valid_reasons=[], valid_cuts=[]
            
            entries.append(DiaryEntry(
                date_utc=date_utc,
                decision_id=decision_id,
                signal_id=signal_id,
                domain=dec.get("domain", "binary"),
                symbol=dec.get("symbol", ""),
                mode=dec.get("mode", "observe"),
                direction=direction,
                payout=payout,
                duration_s=duration_s,
                stake=stake,
                final_result=dec.get("final_result", "error"),
                order_status=order_status,
                profit=profit,  # Profit real do resultado, None se sem prova
                reasons=tuple(valid_reasons),
                stages_executed=sanitized_stages,
                cuts=tuple(valid_cuts),
                models_status=models_status,
                human_text=human_text,
                epoch_close=epoch_close,
            ))

        return DailyDiary(
            date_utc=date_utc,
            entries=tuple(entries),
            entries_without_lineage=entries_without_lineage,
        )

    # ---------------------------------------------------------------------
    # Resumo diário (para API/CLI)
    # ---------------------------------------------------------------------

    def daily_summary(
        self,
        start_utc: datetime,
        end_utc: datetime,
        max_chars: int = 8000,
        max_rows: int = 20,
    ) -> dict:
        """Gera resumo diário agregado (contagens + texto limitado).

        Args:
            start_utc: Início do período (UTC, inclusive)
            end_utc: Fim do período (UTC, inclusive)
            max_chars: Limite de caracteres do texto
            max_rows: Máximo de linhas de detalhe

        Returns:
            dict com counts, by_mode, by_symbol, top_cut_reasons, text
        """
        if start_utc.tzinfo is None:
            start_utc = start_utc.replace(tzinfo=timezone.utc)
        if end_utc.tzinfo is None:
            end_utc = end_utc.replace(tzinfo=timezone.utc)

        start_ms = int(start_utc.timestamp() * 1000)
        end_ms = int(end_utc.timestamp() * 1000)

        # REPRO 3: Contrato de propriedade da transação
        # daily_summary NÃO é dona da transação - usa a conexão como está.
        # Se a conexão já estiver em transação, NÃO abre BEGIN próprio.
        # Se NÃO estiver em transação, abre BEGIN DEFERRED para snapshot consistente.
        # Em qualquer caso, faz COMMIT/ROLLBACK apenas se abriu a transação.
        # BaseException não é capturada - propaga para o chamador.
        in_transaction = self.conn.in_transaction
        owns_transaction = False
        if not in_transaction:
            self.conn.execute("BEGIN DEFERRED")
            owns_transaction = True
        try:
            cut_epoch = self._get_cut_epoch()

            # Busca dl_decisions do período
            dec_rows = self.conn.execute(
                """
                SELECT payload FROM journal
                WHERE kind = 'dl_decision'
                  AND ts >= ? AND ts <= ?
                  AND (? = 0 OR COALESCE(json_extract(payload, '$.signal_id'), 0) > ?)
                ORDER BY ts
                """,
                (start_ms, end_ms, cut_epoch, cut_epoch),
            ).fetchall()

            decisions = []
            decisions_with_lineage = []  # Só decisões com linhagem real
            for row in dec_rows:
                try:
                    dec = json.loads(row["payload"])
                    decisions.append(dec)

                    # Verifica linhagem REAL: signal_id deve existir em signals E decision_id em decisions
                    signal_id = dec.get("signal_id")
                    decision_id = dec.get("decision_id")
                    if signal_id is not None and decision_id is not None:
                        sig_row = self.conn.execute(
                            "SELECT 1 FROM signals WHERE id=?", (signal_id,)
                        ).fetchone()
                        dec_row = self.conn.execute(
                            "SELECT 1 FROM decisions WHERE id=?", (decision_id,)
                        ).fetchone()
                        if sig_row and dec_row:
                            decisions_with_lineage.append(dec)
                except (json.JSONDecodeError, TypeError, AttributeError):
                    continue

            # Conta APENAS decisões com linhagem real (mesmo filtro do diário)
            decisions = decisions_with_lineage
            total_decisions = len(decisions)
            approved = sum(1 for d in decisions if d.get("final_result") == "approved")
            vetoed = sum(1 for d in decisions if d.get("final_result") == "vetoed")
            skipped = sum(1 for d in decisions if d.get("final_result") == "skipped")
            errors = sum(1 for d in decisions if d.get("final_result") == "error")

            by_mode = {}
            by_symbol = {}
            top_cuts = {}

            provenance_enabled = PROVENANCE_CONFIG.ENABLED
            for d in decisions:
                # REPRO 1: Sanitiza mode - desconhecido vira "desconhecido"
                mode = _sanitize_mode(d.get("mode", "unknown"))
                by_mode[mode] = by_mode.get(mode, 0) + 1
                symbol = d.get("symbol", "unknown")
                by_symbol[symbol] = by_symbol.get(symbol, 0) + 1
                for cut in d.get("cuts", []):
                    # REPRO 1: Sanitiza cut reason conforme proveniência
                    raw_reason = str(cut.get("reason", "desconhecido"))
                    validated = self._has_registered_provenance(
                        raw_reason, {ProvenanceType.CUT_REASON}, cut.get("provenance"))
                    reason = _sanitize_cut_reason(raw_reason, validated)
                    top_cuts[reason] = top_cuts.get(reason, 0) + 1

            top_cut_reasons = sorted(top_cuts.items(), key=lambda x: -x[1])[:5]

            # Busca ordens e resultados para P&L real
            # decision_ids já filtrados por linhagem real acima
            decision_ids = [d.get("decision_id") for d in decisions if d.get("decision_id") is not None]
            total_orders = 0
            won = 0
            lost = 0
            open_orders = 0
            total_profit = 0.0
            measured_orders = 0
            unmeasured_orders = 0

            # Pre-carrega latest_results para usar na verificação de all_measured_have_profit
            latest_results = {}
            if decision_ids:
                placeholders = ",".join("?" * len(decision_ids))
                order_rows = self.conn.execute(
                    f"""
                    SELECT o.id, o.decision_id, o.status, o.contract_id, d.direction, d.payout, d.stake
                    FROM orders o
                    JOIN decisions d ON d.id = o.decision_id
                    WHERE o.decision_id IN ({placeholders})
                    """,
                    decision_ids,
                ).fetchall()

                # Busca resultados no journal (kind='result') para validar por contract_id
                # ORDER BY epoch_close DESC para pegar o mais recente, dedup por contract_id
                # Conservative second-floor prefilter; exact inclusive millisecond guard below.
                result_rows = self.conn.execute(
                    """
                    SELECT payload FROM journal
                    WHERE kind = 'result'
                      AND json_extract(payload, '$.epoch_close') >= ?
                      AND json_extract(payload, '$.epoch_close') <= ?
                    ORDER BY json_extract(payload, '$.epoch_close') DESC
                    """,
                    (start_ms // 1000, end_ms // 1000),
                ).fetchall()

                for row in result_rows:
                    try:
                        payload = json.loads(row["payload"])
                        contract_id = payload.get("contract_id")
                        won_val = payload.get("won")
                        epoch_close = payload.get("epoch_close")
                        profit_val = payload.get("profit")
                        if contract_id is None or won_val is None or epoch_close is None:
                            continue
                        cid = int(contract_id)
                        # Dedup: só mantém o primeiro (mais recente por epoch_close DESC)
                        if cid not in latest_results:
                            latest_results[cid] = (int(epoch_close), won_val, profit_val)
                    except (TypeError, ValueError, json.JSONDecodeError, AttributeError):
                        continue

                for o_row in order_rows:
                    order_id, dec_id, status, contract_id, direction, payout, stake = o_row
                    total_orders += 1

                    # NUNCA stake*payout como PnL real — sem prova => null
                    is_won = None
                    profit = None

                    if contract_id is not None:
                        result = latest_results.get(int(contract_id))
                        if result is not None:
                            epoch_close, won_val, raw_profit = result
                            # Verifica se epoch_close está no período (convert ms->s para epoch)
                            if epoch_close and (start_ms <= epoch_close * 1000 <= end_ms):
                                # Valida tipo: bool(won) NÃO aceita string 'false' como vitória
                                if isinstance(won_val, bool):
                                    is_won = won_val
                                    measured_orders += 1
                                    if is_won is True:
                                        won += 1
                                        # Busca profit real do resultado no journal (validado)
                                        profit = _validate_profit(raw_profit)
                                    elif is_won is False:
                                        lost += 1
                                        # Profit também para perdas (valor negativo)
                                        profit = _validate_profit(raw_profit)
                                else:
                                    open_orders += 1
                                    unmeasured_orders += 1
                                    profit = None
                            else:
                                open_orders += 1
                                unmeasured_orders += 1
                                profit = None
                        else:
                            open_orders += 1
                            profit = None
                            unmeasured_orders += 1
                    else:
                        open_orders += 1
                        profit = None
                        unmeasured_orders += 1

                    if profit is not None:
                        total_profit += profit
                    # Se profit é None mas ordem foi medida (won/lost), conta como measured mas sem valor financeiro

            win_rate = won / (won + lost) if (won + lost) > 0 else 0.0

            # Verifica se TODAS as ordens medidas têm profit validado
            all_measured_have_profit = True
            if measured_orders > 0:
                for cid, (epoch_close, won_val, raw_profit) in latest_results.items():
                    if epoch_close and (start_ms <= epoch_close * 1000 <= end_ms):
                        if isinstance(won_val, bool):
                            # Ordem medida
                            validated = _validate_profit(raw_profit)
                            if validated is None:
                                all_measured_have_profit = False
                                break

            # Texto em português
            lines = [f"Resumo diário {start_utc.strftime('%Y-%m-%d')} (UTC)"]
            lines.append(f"Total: {total_decisions} | ✅{approved} ❌{vetoed} ⏭️{skipped} 💥{errors}")
            lines.append(f"Ordens: {total_orders} | 🏆{won} 💀{lost} 🔓{open_orders}")

            # P&L medido: mostrar coverage distinguindo "resultado provado" de "P&L provado"
            if measured_orders > 0 or unmeasured_orders > 0:
                if all_measured_have_profit and measured_orders > 0:
                    # Todas as ordens medidas têm profit validado -> total_profit é número confiável
                    lines.append(f"P&L (medido): {total_profit:+.2f} ({measured_orders}/{measured_orders + unmeasured_orders} ordens com resultado LOCAL, P&L LOCAL)")
                else:
                    # Alguma ordem medida NÃO tem profit validado -> total_profit NÃO é confiável
                    lines.append(f"P&L (medido): N/A ({measured_orders}/{measured_orders + unmeasured_orders} ordens com resultado LOCAL, P&L LOCAL não disponível)")
            else:
                lines.append("P&L (medido): sem ordens com resultado LOCAL")

            if by_mode:
                lines.append("Por modo: " + ", ".join(f"{k}={v}" for k, v in sorted(by_mode.items())))

            if by_symbol:
                lines.append("Por símbolo: " + ", ".join(f"{k}={v}" for k, v in sorted(by_symbol.items())))

            if top_cuts:
                lines.append("Top cortes: " + ", ".join(f"{k}={v}" for k, v in top_cuts.items()))

            lines.append("")

            # REPRO 2: Aviso VISÍVEL INEQUÍVOCO sobre leitura não-atômica
            # "(LOCAL)" só diz origem - NÃO basta. O aviso deve deixar claro que
            # contagens podem vir de instantes diferentes e NÃO servem como estado
            # reconciliado/prova.
            if not PROVENANCE_CONFIG.ENABLED:
                lines.append(NON_ATOMIC_WARNING)
            else:
                lines.append("⚠️ Conta demo: resultados não garantem desempenho futuro.")
            lines.append("⚠️ Sem calibração válida: não operar em autonomia.")
            lines.append("⚠️ P&L sem stake*payout: apenas ordens com resultado LOCAL.")

            # Limita detalhes se necessário
            text = "\n".join(lines)
            text = text_with_read_warning(text, max_chars)

            if owns_transaction:
                self.conn.execute("COMMIT")
        except BaseException:
            if owns_transaction:
                try:
                    self.conn.execute("ROLLBACK")
                except BaseException:
                    pass  # Não mascara a causa original
            raise
        return {
            "counts": {
                "total": total_decisions,
                "approved": approved,
                "vetoed": vetoed,
                "skipped": skipped,
                "errors": errors,
                "total_orders": total_orders,
                "won": won,
                "lost": lost,
                "open_orders": open_orders,
                "measured_orders": measured_orders,
                "unmeasured_orders": unmeasured_orders,
                "total_profit": total_profit if all_measured_have_profit and measured_orders > 0 else None,
                "win_rate": win_rate,
            },
            "by_mode": by_mode,
            "by_symbol": by_symbol,
            "top_cut_reasons": top_cut_reasons,
            "text": text,
        }
    def consolidate_period(self, ref_date: Optional[datetime] = None) -> WeeklyReflection:
        """One snapshot for every reader. Never commit a caller transaction."""
        owned = not self.conn.in_transaction
        if owned:
            self.conn.execute("BEGIN DEFERRED")
        try:
            result = self._consolidate_period_snapshot(ref_date)
            if owned:
                self.conn.execute("COMMIT")
            return result
        except BaseException:
            if owned and self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise

    def _consolidate_period_snapshot(
        self,
        ref_date: Optional[datetime] = None,
    ) -> WeeklyReflection:
        """Constrói consolidação semanal (segunda a domingo UTC) da semana de ref_date.

        SOMENTE LEITURA: não escreve no banco principal.
        Inclui:
        - Melhores/piores agentes (do histórico de votos) SOMENTE com amostra/incerteza ou "insuficiente"
        - Ordens bloqueadas por motivo
        - Reflexão NÃO edita estratégia/pesos automaticamente
        - Leitura com epoch/linhagem + canary; unknown e promoções legadas não entram
        - Consome OUTPUT versionado do W2 (confidence_validation.py) para confiança
        """
        if ref_date is None:
            ref_date = datetime.now(timezone.utc)
        # Converte para UTC ANTES de calcular limites
        if ref_date.tzinfo is None:
            ref_date = ref_date.replace(tzinfo=timezone.utc)
        elif ref_date.tzinfo != timezone.utc:
            ref_date = ref_date.astimezone(timezone.utc)

        week_start, week_end = self._week_bounds_utc(ref_date)
        start_ms = int(week_start.timestamp() * 1000)
        end_ms = int(week_end.timestamp() * 1000)

        # Agregados da semana
        agg = self._fetch_weekly_aggregates(start_ms, end_ms)

        # Melhores/piores agentes (histórico de votos) com amostra/incerteza
        best_agents, worst_agents, insufficient_agents = self._fetch_agent_performance(start_ms, end_ms)

        # Ordens bloqueadas por motivo
        blocked_orders = self._fetch_blocked_orders(start_ms, end_ms)

        # Status de calibração (usa confidence_validation do W2 - versionado)
        calibration_status = self._fetch_calibration_status()

        # PROVENANCE OFF: não renderiza texto livre (cortes, motivos, ordens bloqueadas)
        # Passa listas vazias para _build_weekly_text e para o dataclass retornado
        if PROVENANCE_CONFIG.ENABLED:
            agg_for_text = agg
            blocked_orders_for_text = blocked_orders
            top_cut_reasons_for_return = agg["top_cut_reasons"]
            top_veto_stages_for_return = agg["top_veto_stages"]
            blocked_orders_for_return = blocked_orders
        else:
            agg_for_text = {**agg, "top_cut_reasons": [], "top_veto_stages": []}
            blocked_orders_for_text = []
            top_cut_reasons_for_return = []
            top_veto_stages_for_return = []
            blocked_orders_for_return = []

        # Texto em português
        text = self._build_weekly_text(
            week_start, week_end, agg_for_text, best_agents, worst_agents,
            insufficient_agents, blocked_orders_for_text, calibration_status
        )

        return WeeklyReflection(
            week_start_utc=week_start.strftime("%Y-%m-%d"),
            week_end_utc=week_end.strftime("%Y-%m-%d"),
            total_decisions=agg["total_decisions"],
            approved=agg["approved"],
            vetoed=agg["vetoed"],
            skipped=agg["skipped"],
            errors=agg["errors"],
            total_orders=agg["total_orders"],
            won=agg["won"],
            lost=agg["lost"],
            open_orders=agg["open_orders"],
            total_profit=agg["total_profit"],
            win_rate=agg["win_rate"],
            by_domain=agg["by_domain"],
            by_symbol=agg["by_symbol"],
            top_cut_reasons=top_cut_reasons_for_return,
            top_veto_stages=top_veto_stages_for_return,
            calibration_status=calibration_status,
            best_agents=tuple(best_agents),
            worst_agents=tuple(worst_agents),
            insufficient_agents=tuple(insufficient_agents),
            blocked_orders=tuple(MappingProxyType(b) for b in blocked_orders_for_return),
            text=text,
        )

    def _week_bounds_utc(self, ref_date: datetime) -> tuple[datetime, datetime]:
        """Retorna (segunda_00:00, domingo_23:59:59.999999) UTC da semana de ref_date.
        
        Converte datas aware não-UTC para UTC ANTES de calcular os limites da semana.
        Datas naive (sem tz) são assumidas como UTC.
        """
        # Converte para UTC se aware não-UTC
        if ref_date.tzinfo is not None and ref_date.tzinfo != timezone.utc:
            ref_date = ref_date.astimezone(timezone.utc)
        elif ref_date.tzinfo is None:
            # Naive assume UTC
            ref_date = ref_date.replace(tzinfo=timezone.utc)
        
        # weekday: Monday=0, Sunday=6
        days_since_monday = ref_date.weekday()
        week_start = ref_date - timedelta(days=days_since_monday)
        week_start = week_start.replace(hour=0, minute=0, second=0, microsecond=0)
        week_end = week_start + timedelta(days=6, hours=23, minutes=59, seconds=59, microseconds=999999)
        return week_start, week_end

    def _fetch_weekly_aggregates(self, start_ms: int, end_ms: int) -> dict:
        """Busca agregados da semana para reflexão.
        
        REPRO 3: Usa TRANSACAO DE LEITURA EXPLICITA (BEGIN ... mesma conexao)
        para garantir snapshot consistente entre SELECTs da mesma chamada.
        """
        # REPRO 3: Transação de leitura explícita para snapshot consistente
        # SQLite: BEGIN DEFERRED garante snapshot no primeiro SELECT
        owned = not self.conn.in_transaction
        if owned:
            self.conn.execute("BEGIN DEFERRED")
        try:
            cut_epoch = self._get_cut_epoch()

            # Busca dl_decisions da semana
            dec_rows = self.conn.execute(
                """
                SELECT payload FROM journal
                WHERE kind = 'dl_decision'
                  AND ts >= ? AND ts <= ?
                  AND (? = 0 OR COALESCE(json_extract(payload, '$.signal_id'), 0) > ?)
                ORDER BY ts
                """,
                (start_ms, end_ms, cut_epoch, cut_epoch),
            ).fetchall()

            decisions = []
            for row in dec_rows:
                try:
                    decisions.append(json.loads(row["payload"]))
                except (json.JSONDecodeError, TypeError, AttributeError):
                    continue

            total_decisions = len(decisions)
            approved = sum(1 for d in decisions if d.get("final_result") == "approved")
            vetoed = sum(1 for d in decisions if d.get("final_result") == "vetoed")
            skipped = sum(1 for d in decisions if d.get("final_result") == "skipped")
            errors = sum(1 for d in decisions if d.get("final_result") == "error")

            # Ordens: liga decisions -> orders -> journal result
            decision_ids = [d.get("decision_id") for d in decisions if d.get("decision_id") is not None]
            total_orders = 0
            won = 0
            lost = 0
            open_orders = 0
            total_profit = 0.0
            measured_orders = 0
            unmeasured_orders = 0
            all_measured_have_profit = True

            by_domain = {}
            by_symbol = {}

            # Pre-carrega latest_results
            latest_results = {}
            if decision_ids:
                placeholders = ",".join("?" * len(decision_ids))
                order_rows = self.conn.execute(
                    f"""
                    SELECT o.id, o.decision_id, o.status, o.contract_id, d.direction, d.payout, d.stake
                    FROM orders o
                    JOIN decisions d ON d.id = o.decision_id
                    WHERE o.decision_id IN ({placeholders})
                    """,
                    decision_ids,
                ).fetchall()

                # Busca resultados no journal (kind='result') para validar por contract_id
                # ORDER BY epoch_close DESC para pegar o mais recente, dedup por contract_id
                # FILTRA por epoch_close dentro do período da semana
                result_rows = self.conn.execute(
                    """
                    SELECT payload FROM journal
                    WHERE kind = 'result'
                      AND json_extract(payload, '$.epoch_close') >= ?
                      AND json_extract(payload, '$.epoch_close') <= ?
                    ORDER BY json_extract(payload, '$.epoch_close') DESC
                    """,
                    (start_ms // 1000, end_ms // 1000),
                ).fetchall()

                for row in result_rows:
                    try:
                        payload = json.loads(row["payload"])
                        contract_id = payload.get("contract_id")
                        won_val = payload.get("won")
                        epoch_close = payload.get("epoch_close")
                        profit_val = payload.get("profit")
                        if contract_id is None or won_val is None or epoch_close is None:
                            continue
                        cid = int(contract_id)
                        # Dedup: só mantém o primeiro (mais recente por epoch_close DESC)
                        if cid not in latest_results:
                            latest_results[cid] = (int(epoch_close), won_val, profit_val)
                    except (TypeError, ValueError, json.JSONDecodeError, AttributeError):
                        continue

                for o_row in order_rows:
                    order_id, dec_id, status, contract_id, direction, payout, stake = o_row
                    total_orders += 1

                    # NUNCA stake*payout como PnL real — sem prova => null
                    is_won = None
                    profit = None

                    if contract_id is not None:
                        result = latest_results.get(int(contract_id))
                        if result is not None:
                            epoch_close, won_val, raw_profit = result
                            # Verifica se epoch_close está no período (convert ms->s para epoch)
                            if epoch_close and (start_ms // 1000 <= epoch_close < end_ms // 1000):
                                # Valida tipo: bool(won) NÃO aceita string 'false' como vitória
                                if isinstance(won_val, bool):
                                    is_won = won_val
                                    measured_orders += 1
                                    if is_won is True:
                                        won += 1
                                        # Busca profit real do resultado no journal (validado)
                                        profit = _validate_profit(raw_profit)
                                    elif is_won is False:
                                        lost += 1
                                        # Profit também para perdas (valor negativo)
                                        profit = _validate_profit(raw_profit)
                                else:
                                    open_orders += 1
                                    profit = None
                            else:
                                open_orders += 1
                                profit = None
                        else:
                            open_orders += 1
                            profit = None
                            unmeasured_orders += 1
                    else:
                        open_orders += 1
                        profit = None
                        unmeasured_orders += 1

                    if profit is not None:
                        total_profit += profit
                    else:
                        # Se a ordem foi medida (won/lost) mas sem profit validado
                        if is_won is not None:
                            all_measured_have_profit = False

                    # Domain/symbol vêm do dl_decision (já carregado em decisions)
                    dec_payload = next((d for d in decisions if d.get("decision_id") == dec_id), None)
                    domain = dec_payload.get("domain", "binary") if dec_payload else "binary"
                    symbol = dec_payload.get("symbol", "unknown") if dec_payload else "unknown"

                    # Por domínio
                    if domain not in by_domain:
                        by_domain[domain] = {"decisions": 0, "orders": 0, "won": 0, "lost": 0, "profit": 0.0, "win_rate": 0.0}
                    by_domain[domain]["orders"] += 1
                    if is_won is True:
                        by_domain[domain]["won"] += 1
                        if profit is not None:
                            by_domain[domain]["profit"] += profit
                    elif is_won is False:
                        by_domain[domain]["lost"] += 1
                        if profit is not None:
                            by_domain[domain]["profit"] += profit

                    # Por símbolo
                    if symbol not in by_symbol:
                        by_symbol[symbol] = {"decisions": 0, "orders": 0, "won": 0, "lost": 0, "profit": 0.0, "win_rate": 0.0}
                    by_symbol[symbol]["orders"] += 1
                    if is_won is True:
                        by_symbol[symbol]["won"] += 1
                        if profit is not None:
                            by_symbol[symbol]["profit"] += profit
                    elif is_won is False:
                        by_symbol[symbol]["lost"] += 1
                        if profit is not None:
                            by_symbol[symbol]["profit"] += profit

            # Conta decisões por domínio/símbolo (usa dl_decision que já tem domain/symbol)
            for d in decisions:
                domain = d.get("domain", "binary")
                symbol = d.get("symbol", "unknown")
                if domain not in by_domain:
                    by_domain[domain] = {"decisions": 0, "orders": 0, "won": 0, "lost": 0, "profit": 0.0, "win_rate": 0.0}
                by_domain[domain]["decisions"] += 1

                if symbol not in by_symbol:
                    by_symbol[symbol] = {"decisions": 0, "orders": 0, "won": 0, "lost": 0, "profit": 0.0, "win_rate": 0.0}
                by_symbol[symbol]["decisions"] += 1

            # Calcula win_rate por domínio/símbolo
            for domain_data in by_domain.values():
                w = domain_data["won"]
                l = domain_data["lost"]
                domain_data["win_rate"] = w / (w + l) if (w + l) > 0 else 0.0
            for symbol_data in by_symbol.values():
                w = symbol_data["won"]
                l = symbol_data["lost"]
                symbol_data["win_rate"] = w / (w + l) if (w + l) > 0 else 0.0

            # Top cortes
            cut_rows = self.conn.execute(
                """
                SELECT payload FROM journal
                WHERE kind = 'dl_cut' AND ts >= ? AND ts <= ?
                  AND (? = 0 OR COALESCE(json_extract(payload, '$.signal_id'), 0) > ?)
                """,
                (start_ms, end_ms, cut_epoch, cut_epoch),
            ).fetchall()
            cut_counts: dict = {}
            for row in cut_rows:
                try:
                    payload = json.loads(row[0])
                except (json.JSONDecodeError, TypeError):
                    continue
                raw = str(payload.get("reason", "desconhecido"))
                valid = self._has_registered_provenance(
                    raw, {ProvenanceType.CUT_REASON}, payload.get("provenance"))
                reason = _sanitize_cut_reason(raw, valid)
                cut_counts[reason] = cut_counts.get(reason, 0) + 1
            top_cut_reasons = sorted(cut_counts.items(), key=lambda x: -x[1])[:5]

            # Top veto stages
            veto_rows = self.conn.execute(
                """
                SELECT payload FROM journal
                WHERE kind = 'dl_cut' AND ts >= ? AND ts <= ?
                  AND (? = 0 OR COALESCE(json_extract(payload, '$.signal_id'), 0) > ?)
                """,
                (start_ms, end_ms, cut_epoch, cut_epoch),
            ).fetchall()
            veto_counts: dict = {}
            for row in veto_rows:
                try:
                    payload = json.loads(row[0])
                except (json.JSONDecodeError, TypeError):
                    continue
                raw = str(payload.get("stage", "desconhecido"))
                valid = self._has_registered_provenance(
                    raw, {ProvenanceType.STAGE_EXECUTED, ProvenanceType.CUT_REASON},
                    payload.get("provenance"))
                stage = raw if valid else "etapa indisponível"
                veto_counts[stage] = veto_counts.get(stage, 0) + 1
            top_veto_stages = sorted(veto_counts.items(), key=lambda x: -x[1])[:5]

            win_rate = won / (won + lost) if (won + lost) > 0 else 0.0

            # all_measured_have_profit should be False when there are no measured orders
            all_measured_have_profit = all_measured_have_profit and measured_orders > 0

            if owned:
                self.conn.execute("COMMIT")
            return {
                "total_decisions": total_decisions,
                "approved": approved,
                "vetoed": vetoed,
                "skipped": skipped,
                "errors": errors,
                "total_orders": total_orders,
                "won": won,
                "lost": lost,
                "open_orders": open_orders,
                "open": open_orders,
                "total_profit": total_profit if all_measured_have_profit else None,
                "all_measured_have_profit": all_measured_have_profit,
                "measured_orders": measured_orders,
                "unmeasured_orders": unmeasured_orders,
                "win_rate": win_rate,
                "by_domain": MappingProxyType({k: MappingProxyType(v) for k, v in by_domain.items()}),
                "by_symbol": MappingProxyType({k: MappingProxyType(v) for k, v in by_symbol.items()}),
                "top_cut_reasons": top_cut_reasons,
                "top_veto_stages": top_veto_stages,
            }
        except BaseException:
            if owned and self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise

    def _fetch_agent_performance(self, start_ms: int, end_ms: int) -> tuple[list[AgentPerformance], list[AgentPerformance], list[AgentPerformance]]:
        """Busca performance dos agentes no período.

        Retorna (best, worst, insufficient) ordenados por accuracy (Wilson lower bound).
        NÃO declara ranking comparativo 'active' até existir consumo real da saída W1/W2 aprovada.
        """
        cut_epoch = self._get_cut_epoch()

        # Busca votos no período, ligados a sinais/decisões/resultados válidos
        # Filtra por cut_epoch E origem
        # NÃO exige JOIN orders - agente pode ter votado sem que ordem fosse criada
        # (ex.: veto posterior, modo observe, etc.)
        # Também lê do journal (kind='votes') para compatibilidade com testes
        vote_rows = []
        # 1. Votes table (canonical)
        rows = self.conn.execute(
            """
            SELECT v.signal_id, v.agent_name, v.approve, v.confidence, v.rationale
            FROM votes v
            JOIN signals s ON s.id = v.signal_id
            JOIN decisions d ON d.signal_id = s.id
            WHERE v.signal_id > 0
              AND (? = 0 OR v.signal_id > ?)
            """,
            (cut_epoch, cut_epoch),
        ).fetchall()
        vote_rows.extend(rows)
        # 2. Journal kind='votes' (for test compatibility)
        journal_votes = self.conn.execute(
            """
            SELECT json_extract(payload, '$.signal_id'), json_extract(payload, '$.agent_name'),
                   json_extract(payload, '$.approve'), json_extract(payload, '$.confidence'),
                   json_extract(payload, '$.rationale')
            FROM journal
            WHERE kind = 'votes'
              AND json_extract(payload, '$.signal_id') > 0
              AND (? = 0 OR json_extract(payload, '$.signal_id') > ?)
            """,
            (cut_epoch, cut_epoch),
        ).fetchall()
        vote_rows.extend(journal_votes)

        # Agrupa por agente/regime
        from collections import defaultdict
        agent_votes = defaultdict(list)  # (agent_name, regime) -> list of (approve, signal_id, contract_id)

        for row in vote_rows:
            signal_id, agent_name, approve, confidence, rationale = row
            # Valida tipo de approve: deve ser bool ou int 0/1, NÃO string
            if isinstance(approve, str):
                # String 'false'/'true' não é válido - ignora este voto
                continue
            approve_bool = bool(approve)

            # Busca regime do sinal
            sig_row = self.conn.execute(
                "SELECT regime FROM signals WHERE id=?", (signal_id,)
            ).fetchone()
            regime = sig_row[0] if sig_row else "unknown"

            # Busca contract_id da ordem
            dec_row = self.conn.execute(
                "SELECT id FROM decisions WHERE signal_id=?", (signal_id,)
            ).fetchone()
            contract_id = None
            if dec_row:
                ord_row = self.conn.execute(
                    "SELECT contract_id FROM orders WHERE decision_id=?", (dec_row[0],)
                ).fetchone()
                if ord_row:
                    contract_id = ord_row[0]

            agent_votes[(agent_name, regime)].append((approve_bool, signal_id, contract_id))

        # Busca resultados para validar votos
        # FILTRA por epoch_close dentro do período
        result_rows = self.conn.execute(
            """
            SELECT payload FROM journal
            WHERE kind = 'result'
              AND json_extract(payload, '$.epoch_close') >= ?
              AND json_extract(payload, '$.epoch_close') <= ?
            ORDER BY json_extract(payload, '$.epoch_close') DESC
            """,
            (start_ms // 1000, end_ms // 1000),
        ).fetchall()

        latest_results = {}
        for row in result_rows:
            try:
                payload = json.loads(row["payload"])
                contract_id = payload.get("contract_id")
                won_val = payload.get("won")
                epoch_close = payload.get("epoch_close")
                if contract_id is None or won_val is None or epoch_close is None:
                    continue
                cid = int(contract_id)
                if cid not in latest_results:
                    latest_results[cid] = (int(epoch_close), won_val)
            except (TypeError, ValueError, json.JSONDecodeError, AttributeError):
                continue

        # Avalia cada agente
        performances = []
        epoch_lineage = self._get_epoch_lineage()

        for (agent_name, regime), votes in agent_votes.items():
            # Dedup por contract_id: um voto por contract_id
            seen_contracts = set()
            eligible = 0
            correct = 0

            for approve, signal_id, contract_id in votes:
                if contract_id is None:
                    continue  # sem ordem = não elegível
                if contract_id in seen_contracts:
                    continue  # dedup
                seen_contracts.add(contract_id)

                result = latest_results.get(contract_id)
                if result is None:
                    continue  # sem resultado = não elegível

                epoch_close, won_val = result
                # Verifica se epoch_close está no período
                if not (start_ms // 1000 <= epoch_close < end_ms // 1000):
                    continue

                # Valida tipo de won: deve ser bool
                if not isinstance(won_val, bool):
                    continue

                eligible += 1
                # Voto approve=True com won=True = correto; approve=False com won=False = correto
                if approve == won_val:
                    correct += 1

            if eligible == 0:
                # Sem votos elegíveis -> insuficiente
                lower, upper = self._wilson_interval(0, 0)
                performances.append(AgentPerformance(
                    agent_name=agent_name,
                    regime=regime,
                    eligible=0,
                    correct=0,
                    accuracy=0.0,
                    uncertainty_low=lower,
                    uncertainty_high=upper,
                    state="insuficiente",
                    epoch_lineage=epoch_lineage,
                    canary_ok=None,  # NUNCA hardcoded True
                ))
                continue

            accuracy = correct / eligible
            lower, upper = self._wilson_interval(correct, eligible)

            # NÃO declarar ranking comparativo 'active' até existir consumo real da saída W1/W2 aprovada
            # Como não temos acesso ao output W1/W2 aprovado aqui, NUNCA declaramos 'active'
            # Estado sempre 'insuficiente' - o consumidor deve interpretar com incerteza (Wilson interval)
            # Apenas se houver integração real com saída W1/W2 aprovada no futuro, poderá virar 'active'
            state = "insuficiente"

            performances.append(AgentPerformance(
                agent_name=agent_name,
                regime=regime,
                eligible=eligible,
                correct=correct,
                accuracy=accuracy,
                uncertainty_low=lower,
                uncertainty_high=upper,
                state=state,
                epoch_lineage=epoch_lineage,
                canary_ok=None,  # NUNCA hardcoded True
            ))

        # Ordena por Wilson lower bound (mais conservativo)
        performances.sort(key=lambda ap: (ap.state != "active", -ap.uncertainty_low, -ap.eligible))

        # Separa best/worst/insufficient
        active_performances = [ap for ap in performances if ap.state == "active"]
        insufficient_performances = [ap for ap in performances if ap.state == "insuficiente"]

        # Best: top 3 ativos por Wilson lower bound
        best = active_performances[:3]
        # Worst: bottom 3 ativos por Wilson lower bound
        worst = active_performances[-3:] if len(active_performances) >= 3 else []
        worst.reverse()  # pior primeiro

        return best, worst, insufficient_performances

    def _wilson_interval(self, correct: int, total: int) -> tuple[float, float]:
        """Calcula intervalo de Wilson score para proporção binomial.
        
        Retorna (lower, upper) como floats entre 0 e 1.
        Para total=0 retorna (0.0, 1.0) - incerteza máxima.
        """
        if total == 0:
            return 0.0, 1.0
        
        import math
        z = 1.96  # 95% confidence
        p = correct / total
        denominator = 1 + z**2 / total
        centre = (p + z**2 / (2 * total)) / denominator
        half = (z * math.sqrt(p * (1 - p) / total + z**2 / (4 * total**2))) / denominator
        lower = max(0.0, centre - half)
        upper = min(1.0, centre + half)
        return lower, upper

    def _fetch_blocked_orders(self, start_ms: int, end_ms: int) -> list[dict]:
        """Busca ordens bloqueadas por motivo no período (via dl_cut).
        
        REPRO 3: SEM fallback para dados de teste em producao.
        Se cut_epoch == 0 (sem corte configurado), retorna lista vazia.
        """
        cut_epoch = self._get_cut_epoch()

        # REPRO 3: Em producao (cut_epoch == 0), nao ha corte valido -> retorna vazio
        # NUNCA usa dados de teste/sinteticos
        if cut_epoch == 0:
            return []

        # Pega signal_ids de dl_decision do domínio no período (após cut_epoch)
        sig_rows = self.conn.execute(
            """
            SELECT DISTINCT json_extract(payload, '$.signal_id') FROM journal
            WHERE kind = 'dl_decision'
              AND ts >= ? AND ts <= ?
              AND json_extract(payload, '$.signal_id') > ?
            """,
            (start_ms, end_ms, cut_epoch),
        ).fetchall()
        signal_ids = {r[0] for r in sig_rows if r[0] is not None}

        rows = self.conn.execute(
            """
            SELECT payload FROM journal
            WHERE kind = 'dl_cut' AND ts >= ? AND ts <= ?
              AND json_extract(payload, '$.signal_id') > ?
            """,
            (start_ms, end_ms, cut_epoch),
        ).fetchall()

        counts: dict = {}
        for row in rows:
            try:
                p = json.loads(row["payload"])
            except json.JSONDecodeError:
                continue
            _sid = p.get("signal_id")
            # Inclui APENAS cuts que têm signal_id correspondente a dl_decision no período
            if _sid in signal_ids:
                raw = str(p.get("reason", "desconhecido"))
                valid = self._has_registered_provenance(
                    raw, {ProvenanceType.CUT_REASON}, p.get("provenance"))
                reason = _sanitize_cut_reason(raw, valid)
                counts[reason] = counts.get(reason, 0) + 1

        return [{"reason": k, "count": v} for k, v in sorted(counts.items(), key=lambda x: -x[1])]

    def _fetch_calibration_status(self) -> str:
        """Busca status de calibração (usa confidence_validation do W2)."""
        try:
            from engine.agents.confidence_validation import validate_all_modes
            validation = validate_all_modes(self.conn, min_test_samples=100)
            # Verifica se algum modo está calibrado
            any_calibrated = any(v.calibrated for v in validation.values())
            any_sample = any(v.total_decisions > 0 for v in validation.values())
            if any_calibrated:
                return "CALIBRADO"
            elif any_sample:
                return "NÃO CALIBRADO"
            else:
                return "SEM AMOSTRA"
        except Exception:
            return "ERRO"

    def _build_weekly_text(
        self,
        week_start: datetime,
        week_end: datetime,
        agg: dict,
        best_agents: list[AgentPerformance],
        worst_agents: list[AgentPerformance],
        insufficient_agents: list[AgentPerformance],
        blocked_orders: list[dict],
        calibration_status: str,
    ) -> str:
        """Constrói texto da reflexão semanal em português."""
        lines = []
        lines.append(f"📅 Reflexão Semanal {week_start.strftime('%d/%m')}–{week_end.strftime('%d/%m')} (UTC) — SOMBRA/DEMO")
        lines.append("")
        lines.append(f"Decisões: {agg['total_decisions']} (✅{agg['approved']} ❌{agg['vetoed']} ⏭️{agg['skipped']} 💥{agg['errors']})")
        lines.append(f"Ordens demo: {agg['total_orders']} (🏆{agg['won']} 💀{agg['lost']} 🔓{agg['open_orders']})")
        
        # P&L com coverage distinguindo resultado provado de P&L provado
        measured = agg.get('measured_orders', agg['won'] + agg['lost'])
        unmeasured = agg.get('unmeasured_orders', agg['open_orders'])
        total_profit = agg['total_profit']
        all_measured_have_profit = agg.get('all_measured_have_profit', False)
        
        if measured > 0:
            # Só imprime P&L numérico quando TODA ordem medida tem profit validado
            if all_measured_have_profit:
                lines.append(f"P&L (medido): {total_profit:+.2f} ({measured}/{measured + unmeasured} ordens com resultado LOCAL, P&L LOCAL)")
            else:
                lines.append(f"P&L (medido): N/A ({measured}/{measured + unmeasured} ordens com resultado LOCAL, P&L LOCAL não disponível)")
        else:
            lines.append("P&L (medido): sem ordens com resultado LOCAL")
        
        if agg['win_rate'] > 0:
            lines.append(f"Win rate: {agg['win_rate']:.1%}")
        
        lines.append(f"Calibração: {calibration_status}")
        lines.append("")

        # Por domínio
        if agg['by_domain']:
            lines.append("Por domínio:")
            for domain, data in agg['by_domain'].items():
                w = data.get('won', 0)
                l = data.get('lost', 0)
                # Mesmo domínio/símbolo: só mostra P&L numérico se all_measured_have_profit
                if all_measured_have_profit:
                    p = data.get('profit', 0.0)
                    lines.append(f"  {domain.upper()}: decisões={data.get('decisions',0)} ordens={data.get('orders',0)} 🏆{w} 💀{l} P&L={p:+.2f} WR={data.get('win_rate', 0.0):.1%}")
                else:
                    lines.append(f"  {domain.upper()}: decisões={data.get('decisions',0)} ordens={data.get('orders',0)} 🏆{w} 💀{l} P&L=N/A WR={data.get('win_rate', 0.0):.1%}")
            lines.append("")

        # Por símbolo
        if agg['by_symbol']:
            lines.append("Por símbolo:")
            for symbol, data in agg['by_symbol'].items():
                w = data.get('won', 0)
                l = data.get('lost', 0)
                # Mesmo domínio/símbolo: só mostra P&L numérico se all_measured_have_profit
                if all_measured_have_profit:
                    p = data.get('profit', 0.0)
                    lines.append(f"  {symbol}: decisões={data.get('decisions',0)} ordens={data.get('orders',0)} 🏆{w} 💀{l} P&L={p:+.2f} WR={data.get('win_rate', 0.0):.1%}")
                else:
                    lines.append(f"  {symbol}: decisões={data.get('decisions',0)} ordens={data.get('orders',0)} 🏆{w} 💀{l} P&L=N/A WR={data.get('win_rate', 0.0):.1%}")
            lines.append("")

        # Top cortes
        if agg['top_cut_reasons']:
            lines.append("Top motivos de corte:")
            for reason, count in agg['top_cut_reasons']:
                lines.append(f"  {reason}: {count}")
            lines.append("")

        # Top veto stages
        if agg['top_veto_stages']:
            lines.append("Top estágios de veto:")
            for stage, count in agg['top_veto_stages']:
                lines.append(f"  {stage}: {count}")
            lines.append("")

        # Melhores agentes
        if best_agents:
            lines.append("Melhores agentes (Wilson lower bound):")
            for ap in best_agents:
                lines.append(f"  {ap.agent_name} ({ap.regime}): {ap.correct}/{ap.eligible} = {ap.accuracy:.1%} [{ap.uncertainty_low:.1%}–{ap.uncertainty_high:.1%}] state={ap.state} lineage={ap.epoch_lineage} canary={ap.canary_ok}")
            lines.append("")

        # Piores agentes
        if worst_agents:
            lines.append("Piores agentes (Wilson lower bound):")
            for ap in worst_agents:
                lines.append(f"  {ap.agent_name} ({ap.regime}): {ap.correct}/{ap.eligible} = {ap.accuracy:.1%} [{ap.uncertainty_low:.1%}–{ap.uncertainty_high:.1%}] state={ap.state} lineage={ap.epoch_lineage} canary={ap.canary_ok}")
            lines.append("")

        # Agentes insuficientes
        if insufficient_agents:
            lines.append("Agentes com amostra insuficiente:")
            for ap in insufficient_agents:
                lines.append(f"  {ap.agent_name} ({ap.regime}): elegíveis={ap.eligible} state={ap.state} lineage={ap.epoch_lineage} canary={ap.canary_ok}")
            lines.append("")

        # Ordens bloqueadas
        if blocked_orders:
            lines.append("Ordens bloqueadas por motivo:")
            for b in blocked_orders:
                lines.append(f"  {b['reason']}: {b['count']}")
            lines.append("")

        # Avisos honestos obrigatórios
        lines.append("⚠️ Conta demo: resultados não garantem desempenho futuro.")
        lines.append("⚠️ Reflexão baseada somente em leitura — não altera estratégia/pesos automaticamente.")
        lines.append("⚠️ Calibração necessária para operação autônoma.")
        lines.append("⚠️ P&L sem stake*payout: apenas ordens com resultado LOCAL.")
        lines.append("⚠️ Ranking de agentes usa Wilson interval — 'insuficiente' indica amostra inadequada, não desempenho ruim.")

        return text_with_read_warning("\n".join(lines))


# ======================================================================
# Funções de conveniência para API/CLI
# ======================================================================

def get_diary_text(
    conn: sqlite3.Connection,
    ref_date: Optional[datetime] = None,
    max_chars: int = 8000,
) -> str:
    """Retorna texto do diário diário pronto para exibição."""
    logger = DecisionLogger(conn)
    diary = logger.build_daily_diary(ref_date)
    return diary.to_text(max_chars)


def get_weekly_text(
    conn: sqlite3.Connection,
    ref_date: Optional[datetime] = None,
) -> str:
    """Retorna texto da reflexão semanal pronto para exibição."""
    logger = DecisionLogger(conn)
    reflection = logger.consolidate_period(ref_date)
    return reflection.text


def create_decision_logger(conn: sqlite3.Connection) -> DecisionLogger:
    """Factory para criar DecisionLogger."""
    return DecisionLogger(conn)

