"""Aceite 1 live DEMO runner. DEMO/USD/pin verificado, US$1, one-shot; REAL nunca.

Sem a flag --aceite1-live-demo imprime {"status":"disabled"} e sai 0 sem tocar
em nada. Nenhum segredo em logs/prints (token, otp, url, pin, proposal_id,
contract_id, req_id nunca aparecem; somente codigos de status).
STOP do dono: arquivo-sentinela <work_root>/STOP (sem endpoint/socket de
controle); fallback operacional: encerrar o processo (taskkill /T /F).
Fluxo: sessao DEMO nova (accounts->OTP->WS), 11 agentes reais, calendario real,
reserva local, UM frame de compra via kernel+boundary, receipt, profit_table,
settlement, memoria JSON conta=DEMO. Sem sinal em --max-minutes: recusas
documentadas e saida 2.
"""
from contextlib import closing, nullcontext
import contextvars
import argparse
import asyncio
import dataclasses
import errno
import hashlib
import os
import hmac
import json
import math
import random
import re
import secrets
import socket
import sqlite3
import sys
import time
import traceback
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
import httpx
from websockets.exceptions import ConnectionClosed, InvalidStatus
from pathlib import Path

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.data.deriv_demo_readonly import DemoReadOnlySession, DemoReadOnlyError, PAIRS, CONTRATO_DURACAO_S
from engine.storage.panel_json import append_panel_cycle_json_debounced
from engine.storage.panel_json import _RC_ABSTAIN_PANEL
from engine.storage.ajustes_demo import diff_toggles, le_toggles
from engine.storage import streak_stake
from engine.storage import exposicao_moeda as _exp_moeda
from engine.data.agent_learning import banda_vol_alta
from engine.data.peso_scorecard import (
    aplica_peso_scorecard as _aplica_peso_scorecard,
    decisoes_scorecard as _decisoes_scorecard,
)
from engine.data.peso_regime import (
    aplica_peso_regime as _aplica_peso_regime,
    decisoes_regime as _decisoes_regime,
)
from engine.agents.evidence_scorecard import score_decisions as _score_decisions
from engine.data.dolar_contexto_medicao import (
    le_flag_dolar_amplo_medicao, mede_dolar_contexto)
from engine.execution.executor import install_intent_schema, _tx
from engine.application.forex_demo_terminal import install_demo_terminal_outbox, apply_demo_profit_table
from engine.application.forex_demo_side_projection import (
    capture_forex_demo_buy_copy, observe_demo_side, project_forex_demo_side_copy,
    side_divergence_cycle_reporter,
)
from engine.ops.real_executor import RealExecutor
from engine.ops import real_config
from engine.ops import ciclo_preso as _ciclo_preso
from engine.application.forex_demo_reservation import prepare_demo_reservation
from engine.application.forex_demo_reservation import prepare_quote_multi, reserve_from_quote_multi
from engine.application.borda_fases import reservar_em_fases
from engine.application.dispatch_multi_ciclo import executar_borda_async
from engine.application.coleta_paralela_borda import (
    CONCORRENCIA_COLETA_BORDA, CONCORRENCIA_VOTACAO_BORDA, coletar_top_n,
    limite_pre_coleta)
from engine.application.votacao_paralela_borda import votar_top_n
from engine.application.candidatos_borda import montar_candidatos
from engine.data.multi_par_politica import MAX_PARES_BORDA
from engine.data.confidence_calibration import mapa_isotonic
from engine.config import Settings
from engine.data.payout_peso import confianca_exigida, le_flag_item6
from engine.storage.payout_sinal_medicao import mede_payout_comprado
from engine.application.forex_demo_dispatch_kernel import create_demo_dispatch_kernel
from engine.application.forex_settlement_cure import run_cure, CureRunner
from engine.application.forex_cure_session import CureSessionManager
from engine.application.forex_demo_dispatch_ledger import snapshot_reserved_demo_intent, ReservedDemoIntent, persist_demo_recusa_api_no_buy, stake_gravado
from engine.data.deriv_janela_oferta import forex_duracao_curta_bloqueada as _janela_oferta_bloqueada
from engine.application.forex_demo_dispatch_ledger import persist_demo_dry_no_buy
from engine.application.forex_demo_dispatch_ledger import persist_demo_corte_no_buy, persist_demo_unknown_resolved_no_buy
from engine.application.forex_demo_dispatch_ledger import persist_demo_corte_no_buy
from engine.application.forex_demo_owner_stop import create_demo_stop_command
from engine.application.forex_demo_refusal_log import create_demo_refusal_log
from engine.application.forex_decision_evidence import SourceStamp
from engine.application.forex_demo_stake_spin import SpinStakeDemo, MOTIVO_PARADA_STAKE, grava_halt_stake
from engine.data.deriv_demo_write_boundary import (
    StopWriteBoundary, WEBSOCKETS_REQUIRED_VERSION, websocket_version_supported,
)
from engine.data.deriv_demo_reconciliation import DemoSettlementEvidence, achado_unico_na_janela, parse_demo_profit_table, parse_demo_poc_settlement
from engine.application.forex_demo_dispatch_ledger import stake_kw
from engine.risk.manager import RiskManager, RiskLimits
from engine.risk.stake_regra import stake_valido
from engine.risk.forex_persistent_session import load_or_create_risk_context
from engine.risk.forex_stake_cfg import abre_cfg_da_sessao, avisos_limites, parse_limite_usd
from engine.risk.forex_perda_dia import net_dia_conta, inicio_dia_brt_s
from engine.storage.forex_operation_json import load_operation, save_operation
from engine.orchestrator import Orchestrator
from engine.agents.team import build_team
from engine.agents.directional_contract import AGENT_IDS
from engine.agents.llm import (HttpLlmClient, BudgetedLlmClient,
                                OpenRouterContextUnavailable,
                                multiround_cadeia_on as
                                _multiround_cadeia_on)
from engine.data.ff_calendar import FFCalendarRuntime, high_impact_window
from engine.data.local_source_context import LocalSourceContext
from engine.data.source_registry import currency_news_sources
from engine.data.usd_proxy import FRX_PAIRS, usd_proxy_context
from engine.agents.forex_context_roles import tokei_context
from engine.data.forex_public_feed import (ForexPublicFeed,
    time_request as public_time_request,
                                           parse_trading_times_day,
                                           parse_active_symbols)
from engine.data.forex_context_role_provider import collect_context_role_inputs
from engine.relay.public_api_diagnostic import PUBLIC_OPTIONS_WS
from engine.signals.indicators import compute_indicators, detect_regime

VERSION = 'aceite1_live_demo_v1'
DEFAULT_WORK_ROOT = 'C:/omnidayt/aceite1'
# Derivado da FONTE UNICA da proposta Deriv (o dono/assistente) -
# antes: constante duplicada. Contrato M15 (900s).
DURATION_S = CONTRATO_DURACAO_S
# Opt-in Driver v15 (ensaios tecnicos 3/4/5 em indice sintetico 24/7 da
# Deriv, NUNCA aceite oficial forex): --synthetic-r100 troca o universo
# do runner para R_100. PAIRS segue pinada e o default (sem a flag) e
# byte-identico ao comportamento forex anterior.
SYNTHETIC_SYMBOLS = frozenset({'R_100'})


def _tx_compra(session):
    """Item 8: buy-send + receipt-recv sob a transacao da sessao DEMO real;
    sessoes de teste sem a transacao seguem sem ela (nullcontext). Checagem
    por capacidade: testes injetam a sessao via monkeypatch no simbolo."""
    tx = getattr(session, 'transacao_compra', None)
    if callable(tx):
        return tx()
    return nullcontext()


def _forex_cfg_boot(minimo=None, fonte_minimo=None):
    def emit(linha):
        print(json.dumps(dict(forex_cfg_log=linha), ensure_ascii=False), file=sys.stderr, flush=True)
    return abre_cfg_da_sessao(
        os.environ, emit, minimo=minimo, fonte_minimo=fonte_minimo
    )


def _runner_symbols(args):
    # v22 (registro:25, opt-in ADITIVO): --symbols a,b,c fixa o
    # universo do ciclo (aceite FOREX de 1 simbolo, ex.: frxEURUSD).
    # Sem a flag o comportamento e BYTE-IDENTICO ao anterior: R_100 com
    # --synthetic-r100, universo PAIRS sem flag nenhuma. As duas flags
    # juntas ou simbolo desconhecido = erro (fail-closed).
    symbols = getattr(args, 'symbols', None)
    # v22x36h (decisão registrada): universo forex COMPLETO (25
    # pares de FOREX_UNIVERSE_20261112) por flag ADITIVA. Default OFF
    # byte-identico: sem a flag nada muda (PAIRS de 3 / --symbols /
    # --synthetic-r100 seguem exatamente como antes). Exclusiva com as
    # outras duas (fail-closed).
    if getattr(args, 'universo_forex_25', False):
        if symbols:
            raise SystemExit('--universo-forex-25 e --symbols sao exclusivos')
        if getattr(args, 'synthetic_r100', False):
            raise SystemExit(
                '--universo-forex-25 e --synthetic-r100 sao exclusivos')
        from engine.data.forex_universe_20261112 import (
            FOREX_UNIVERSE_20261112)
        out = sorted(FOREX_UNIVERSE_20261112)
    elif symbols:
        if getattr(args, 'synthetic_r100', False):
            raise SystemExit('--symbols e --synthetic-r100 sao exclusivos')
        out = sorted({s.strip() for s in symbols.split(',') if s.strip()})
        unknown = [s for s in out
                   if s not in PAIRS and s not in SYNTHETIC_SYMBOLS]
        if unknown:
            raise SystemExit('simbolos desconhecidos: ' + ','.join(unknown))
        if not out:
            raise SystemExit('--symbols vazio')
    elif getattr(args, 'synthetic_r100', False):
        out = sorted(SYNTHETIC_SYMBOLS)
    else:
        out = sorted(PAIRS)
    # issue 70 fatia 2b (criterio do dono): --excluir-symbols ADITIVO
    # subtrai pares bloqueados (manual_review) do universo resolvido.
    # Sem a flag: byte-identico. Simbolo fora do universo ou universo
    # esvaziado = erro (fail-closed).
    excluir = getattr(args, 'excluir_symbols', None)
    if excluir:
        exs = sorted({s.strip() for s in excluir.split(',') if s.strip()})
        fora = [s for s in exs if s not in out]
        if fora:
            raise SystemExit('--excluir-symbols fora do universo: '
                             + ','.join(fora))
        out = [s for s in out if s not in exs]
        if not out:
            raise SystemExit('--excluir-symbols esvaziou o universo')
    return out


def _extra_syms_feed(symbols):
    """extra_symbols do FEED: simbolos do ciclo fora da PAIRS do runner E
    fora da PAIRS do feed. Pos-#71 o feed cobre os 25; extra so pode ter
    simbolo que o feed NAO conhece (senao ForexPublicConfig recusa com
    ValueError). Default PAIRS pura = frozenset() (efeito do None legado);
    sintetico segue fora das duas e entra aqui no opt-in."""
    from engine.data.forex_public_feed import PAIRS as _FEED_PAIRS
    return frozenset(symbols) - PAIRS - frozenset(_FEED_PAIRS)


def _scope_ns(symbol):
    return ('synthetic_index' if symbol in SYNTHETIC_SYMBOLS else 'forex')

def _simbolo_do_scope(scope):
    # Simbolo de um escopo 'conta:<classe>:<simbolo>'; None se a forma
    # nao e reconhecida (fail-closed: o chamador trata como ATIVO, nunca
    # exclui por engano). Mesmo parse de _account_from_scope.
    if type(scope) is not str:
        return None
    for sep in (':forex:', ':synthetic_index:'):
        head, found, tail = scope.partition(sep)
        if found and head and tail:
            return tail
    return None


def _account_from_scope(scope):
    # Extrai a conta de um escopo 'conta:<classe>:<simbolo>' de forma
    # AGNOSTICA a classe (Driver, revisao R_100): split fixo em ':forex:'
    # devolvia o escopo inteiro para ':synthetic_index:R_100' e o
    # parse_demo_profit_table recusava a conta. Fail-closed: escopo sem um
    # separador de classe conhecido nunca vira conta por engano.
    if type(scope) is not str:
        raise ValueError('invalid_scope')
    for sep in (':forex:', ':synthetic_index:'):
        head, found, tail = scope.partition(sep)
        if found and head and tail:
            return head
    raise ValueError('invalid_scope')
STAKE = 1


def _resolve_min_payout_total(env=None, log=None):
    """Piso de payout do runner = override FOREX_MIN_PAYOUT_TOTAL (a
    MESMA fonte que Settings/orquestrador), com a MESMA faixa validada
    do campo (1..100, decimal finito, nunca booleano). Vazio, invalido
    ou fora de faixa = default com log SO da categoria (nunca o valor).
    Kill flag ODT_FLAG_ITEM6_PISO_ENV=0 = default fixo, silencioso.
    """
    from decimal import InvalidOperation as _Inv
    default = Settings.model_fields['forex_min_payout_total'].default
    env = os.environ if env is None else env
    if env.get('ODT_FLAG_ITEM6_PISO_ENV', '1') != '1':
        return default
    bruto = env.get('FOREX_MIN_PAYOUT_TOTAL')
    if bruto is None:
        return default
    if not bruto.strip():
        (log or (lambda c: None))('piso_payout_env_invalido')
        return default
    try:
        d = Decimal(bruto.strip())
    except (_Inv, ValueError, TypeError):
        (log or (lambda c: None))('piso_payout_env_invalido')
        return default
    if not d.is_finite() or d < 1 or d > 100:
        (log or (lambda c: None))('piso_payout_env_invalido')
        return default
    return d


# Follow-up do item 6: o runner ADOTA o override de ambiente (como
# Settings e orquestrador); antes mantinha o default fixo.
MIN_PAYOUT_TOTAL = _resolve_min_payout_total()
ENTRY_WINDOW_S = 60
QUOTE_TIMEOUT_S = 15
# v22x36zy (decisão registrada): teto do PREPARO de cache na borda (fetch +
# compute do estudo de base / azathoth longo). Estourou = abandona e
# o par segue com priors neutros (fail-closed) - a borda NUNCA espera
# o compute. Respeita tambem o marco E-5s (min dos dois).
_PREP_CACHE_TETO_S = 10.0


class _SondaLimiteBorda(Exception):
    """Limite de sondas de payout da borda atingido (top ~5). Local,
    SEM reconnect: o par segue com payout None (neutro)."""
RECEIPT_TIMEOUT_S = 15
CANDLE_REFRESH_S = 30
RECV_POLL_S = 5
# Refresh de candles sincronizado com o fechamento do minuto (+2s) e um extra
# 3s antes de cada janela de entrada (multiplos de 900s): o ultimo fechado
# fica genuinamente fresco na borda (binder candle_asof<=60s), sem relaxar TTL.
CANDLE_CLOSE_SYNC_S = 2
# v22x37f P2: candle de 60 s e margem ate o feed confirmar a virada.
CANDLE_PERIODO_S = 60
CANDLE_ROLL_MARGEM_S = 10.0
PRE_ENTRY_REFRESH_S = 3
CLOSE_SYNC_RETRY_S = 2
CLOSE_SYNC_MAX_RETRIES = 3
# v22m (decisão registrada): keepalive do feed publico com a flag
# --feed-reconnect=on. ping 3/timeout 5 detecta conexao morta em ~5s;
# se a Deriv derrubar por excesso de ping, subir para 10/5 (fallback
# acordado). Sem a flag: ping_interval=None legado, byte-identico.
FEED_PING_INTERVAL_S = 3
FEED_PING_TIMEOUT_S = 5
# v22w (decisão registrada): keepalive ~30s/20s SOMENTE no caminho
# --feed-reconnect-infinito (o contrato de aceite v22m congela o 3/5
# legado byte-identico). Mesma convencao do feed publico (EMENDA f9q,
# 30/20): timeout 5s derrubava conexao saudavel em rajada (31
# reconexoes em 120.833s no DRY 2adaa1e). O pong NAO e tick: a janela
# de ticks estaveis (f9u/f9x) nao e afetada.
FEED_PING_INTERVAL_INF_S = 30
FEED_PING_TIMEOUT_INF_S = 20
# v22x36f (decisão registrada): heartbeat de NIVEL DE API ({"ping":1},
# req_id=5) a cada 30s no caminho infinito - o pong prova que o servidor
# ATENDE a API (o keepalive de protocolo 30/20 prova so o socket).
FEED_API_PING_S = 30
# Margem da borda: o backoff de reconexao nunca cruza a janela de
# entrada - a espera e cortada para (borda - margem - agora).
FEED_BORDA_MARGEM_S = 45.0
# Checagem de SAUDE 60s antes de cada borda M15 (ajuste o dono
# 11:56): so reconecta se FALHAR (tick recente + pong/handshake
# recente) - derrubar conexao sadia cria risco de buraco na coleta.
# A reconexao refaz a assinatura de candles (backfill do historico no
# proprio subscribe) e chega a borda com socket novo.
FEED_RECONEXAO_PRE_BORDA_S = 60.0
# v22x36zo (decisão registrada): endpoint APP com o app_id PUBLICO padrao
# da Deriv (1089, o default de engine/config.py - NAO e o app_id de
# producao). Smoke discriminador: so dados de mercado publicos, sem
# token, sem conta.
FEED_SMOKE_APP1089_WS = 'wss://ws.derivws.com/websockets/v3?app_id=1089'
# v22x36zp (decisão registrada): pacing da rajada de subscribe - lotes de
# 10 requests com 0.5s + jitter 0.25s entre lotes (50 envios = ~2s por
# (re)conexao; orcamento Deriv 100 req/s por conexao fica com folga).
FEED_SUBSCRIBE_LOTE = 10
FEED_SUBSCRIBE_LOTE_S = 0.5
FEED_SUBSCRIBE_JITTER_S = 0.25
# Idade maxima do ultimo tick para a conexao ser considerada saudavel
# na checagem pre-borda (mesmo limite da conexao tolerante, v22x36b).
FEED_BORDA_TICK_MAX_AGE_S = 10.0


def _proxima_borda_epoca():
    # v22x36f: proxima borda M15 (multiplo de DURATION_S) em epoch local.
    # Precisao de segundos basta: os consumidores usam margem de 45-60s.
    return (int(time.time()) // DURATION_S) * DURATION_S + DURATION_S


# Orcamento de IA POR CANDIDATO/decisao (teto duro da classe: 1..20): os 11
# agentes votantes fazem 1 chamada cada, sem debate/memoria neste perfil; 1 de
# margem. Cada candidato recebe orcamento NOVO, entao varias janelas de 15 min
# cabem; o teto diario (200) e o RPM (40) ficam no HttpLlmClient. Esgotar =>
# BudgetExceeded => coleta falha fechada (sem ordem).
LLM_BUDGET_PER_DECISION = 12
SETTLE_POLL_S = 15
SETTLE_MARGIN_S = 300
# v22x30 (decisão registrada): teto de falha CONTINUA das DUAS fontes de
# settlement (POC + profit_table) antes de manual_review (~10 min).
SETTLE_DUAL_FAIL_S = 600
SCHEMA_SQL = Path(__file__).resolve().parents[1] / 'engine' / 'storage' / 'schema.sql'

SAFE_STATUS = {'disabled': 0, 'settled': 0, 'config_valid': 0,
               'session_failed': 1, 'llm_unavailable': 1,
               'config_invalid': 2, 'llm_config_missing': 2, 'session_config_missing': 2,
               # v22x3 (decisão registrada): no_signal_documented ganha rc
               # dedicado 8 (fim de janela auditado, benigno) - sai da
               # denylist de seguranca do rc 2 (config/drain). rc 7 ja
               # era do scan tokei (Driver v15).
               'no_signal_documented': 8, 'startup_drain_failed': 2,
               'manual_review_unknown': 3,
               # v22m (Driver v22m aceite 18:52): divergencia do gate
               # pos-reconnect = pausa + revisao manual, NUNCA ordem.
               'manual_review_reconnect_diverged': 3,
               'feed_unavailable_persistent': 6,
               'market_closed': 0,
               'stopped_by_owner': 4, 'stop_failed_manual_review': 5,
               # v22x16 (decisão registrada): parada pela sentinela
               # HALT_SISTEMA leva rotulo proprio; mesmo rc 4 (parada
               # limpa, launcher trata como stop).
               'halt_sistema': 4,
               'feed_pump_failed': 6, 'error': 1,
               # v21 (registro:50 achado 5): saida limpa do smoke.
               'v20_smoke_done': 0,
               # t1c (decisão registrada): saida limpa do ensaio dry-dispatch
               # (fluxo real ate o dispatch_validated, SEM buy).
               'dry_dispatch_validated': 0,
               # v22x36y (decisão registrada): saida limpa do runner pelo
               # endpoint de shutdown do stop-server (ENCERRAR_RUNNER).
               'shutdown_endpoint': 0}


_ERRNOS_REDE = frozenset({
    errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ECONNREFUSED,
    errno.ECONNRESET, errno.ETIMEDOUT, errno.ENETDOWN, errno.ECONNABORTED,
})


def _causa_session_failed(exc):
    """Causa da queda de sessao para o cycle-log: rede, auth ou outra.

    OSError generico (PermissionError, disco cheio) NAO e rede: so os
    tipos de conexao/DNS/timeout ou OSError com errno de rede."""
    if isinstance(exc, (ConnectionError, TimeoutError, asyncio.TimeoutError,
                        socket.gaierror, socket.herror, ConnectionClosed,
                        httpx.TransportError)):
        return 'session_failed_rede'
    if isinstance(exc, OSError) and exc.errno in _ERRNOS_REDE:
        return 'session_failed_rede'
    if isinstance(exc, InvalidStatus):
        status = exc.response.status_code
        if status >= 500 or status == 429:
            return 'session_failed_rede'
        return 'session_failed_auth'
    for classe in type(exc).__mro__:
        if classe.__module__.split('.')[0] == 'aiohttp' and classe.__name__ == 'ClientError':
            return 'session_failed_rede'
    return 'session_failed_outro'


def _emit(status, **extra):
    safe = {k: v for k, v in extra.items() if k in ('orders_sent', 'orders_unknown',
                                                     'code', 'refusals', 'feed_diag',
                                                     'error_diag', 'persist_degraded',
                                                     'startup_drain', 'fields')}
    print(json.dumps(dict(status=status, **safe), allow_nan=False, sort_keys=True))
    return SAFE_STATUS.get(status, 1)


# Teto do aguardo pos-settle do ensaio 4 (segundos): bounded sempre; o kill
# do controlador vem bem antes (gatilho = linha E4_GATE). Sem ordem nem novo
# ciclo durante o aguardo; o STOP gracioso continua honrado.
E4_AWAIT_MAX_SECONDS = 900


def _sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as fh:
        for chunk in iter(lambda: fh.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def _e4_flush_validated_memory(work_root, log):
    """Flush + VALIDACAO do payload de memoria ANTES do gate (v17, Driver
    05:14:53 achado 4): persiste o snapshot de recusas, rele e revalida
    pelo normalize (round-trip) e devolve o sha256 do arquivo gravado.
    Qualquer falha propaga (fail-closed: sem gate sem memoria comprovada)."""
    from engine.storage.forex_demo_memory_json import (
        load_memory_snapshot, snapshot_refusal_log, save_memory_snapshot)
    persist_dir = work_root / 'refusals'
    save_memory_snapshot(persist_dir, snapshot_refusal_log(log))
    snap = load_memory_snapshot(persist_dir, conta='DEMO', kind='refusals')
    if snap is None:
        raise ValueError('e4_memory_not_persisted')
    return _sha256_file(persist_dir / 'DEMO' / 'refusals.memory.json')


def _resumo_resultados_memoria(work_root, symbol, *, extra_symbols=None):
    """v22x36f (decisão registrada item 4): resumo CURTO dos resultados
    liquidados DEMO p/ o pacote de memoria (acerto/erro por agente +
    ultimos resultados do par). Leitura da loja agents-memory;
    qualquer falha = {} (sem o campo, nunca quebra a coleta)."""
    try:
        from engine.data.agent_learning import (agent_hit_stats,
                                                controle_resumo,
                                                sessao_gmt, similar_ops)
        from engine.agents.directional_contract import AGENT_IDS
        stats = agent_hit_stats(Path(work_root) / 'agents-memory',
                                AGENT_IDS, extra_symbols=extra_symbols)
        _cons = None
        if os.environ.get('ODT_MEMORIA_CONSOLIDADA') == '1':
            # Opt-in: resumo diario por agente e por par (derivado, nunca
            # apaga registro), gravado em agents-memory/consolidado e
            # lido junto da memoria normal.
            from engine.data.agent_learning import (
                consolidado_diario, consolidado_para_prompt,
                grava_consolidado_diario)
            _c = consolidado_diario(Path(work_root) / 'agents-memory',
                                    AGENT_IDS, extra_symbols=extra_symbols)
            grava_consolidado_diario(Path(work_root) / 'agents-memory', _c)
            _cons = consolidado_para_prompt(_c, symbol=symbol)
        _res = {
            # v22x36f (decisão registrada): sinais Tokei/Raiden/Atlas na
            # memoria (informativo, nunca afrouxa gate).
            'controles': controle_resumo(
                Path(work_root) / 'agents-memory', symbol=symbol,
                extra_symbols=extra_symbols),
            'agents': {a: {'hits': h, 'misses': m}
                       for a, (h, m) in sorted(stats.items())
                       if h + m > 0},
            'symbol': symbol,
            # v22x36f itens 2/4 (decisão registrada): cruzada por moeda +
            # sessao GMT atual primeiro nas semelhantes.
            'similar': [{'result': op['result'],
                         'regime': op.get('regime')}
                        for op in similar_ops(
                            Path(work_root) / 'agents-memory',
                            symbol=symbol, limit=5,
                            extra_symbols=extra_symbols,
                            sessao=sessao_gmt(time.time()),
                            incluir_moeda=True)],
        }
        if _cons:
            _res['consolidado_diario'] = _cons
        return _res
    except Exception as _exc:
        from engine.data.falha_memoria import registra_falha
        registra_falha('resumo_memoria', _exc)
        return {}


def _e4_memory_context_provider(*, enabled, pre_snapshot, snapshot_sha256,
                                live_summary, results_summary=None):
    """v18 (registro:55): provedor REAL de memoria ligado ao
    Orchestrator quando --e4-memory-enabled esta ON. Sem ele o
    orchestrator BLOQUEIA todo agente com memory_enabled
    (orchestrator.py:268-274) e a flag derruba votos em vez de carregar
    memoria. Fonte: snapshot demo_json_v1 pre-kill + recusas vivas da
    sessao. Default OFF inalterado: devolve None e nada e ligado.
    v22x36f (decisão registrada item 4): results_summary ADITIVO (resultados
    liquidados no pacote); None = contrato byte-identico."""
    if not enabled:
        return None
    from engine.storage.forex_demo_memory_json import (
        DemoJsonRefusalMemoryContext)
    return DemoJsonRefusalMemoryContext(
        pre_snapshot=pre_snapshot, snapshot_sha256=snapshot_sha256,
        live_summary=live_summary, results_summary=results_summary)


def _cycle_line_identity():
    """v19 (registro:50 + decisão registrada): TODA linha de ciclo carrega
    a identidade da tentativa (run_id do env ODT_RUN_ID + pid). Sem ela
    o controlador IGNORA a linha (fail-closed): voto antigo da tentativa
    1 NUNCA satisfaz o consumo da tentativa 2."""
    return {'run_id': os.environ.get('ODT_RUN_ID'), 'pid': os.getpid()}


def _e4_reopen_blocks_buy(args):
    """v19 (registro:50): na tentativa de reabertura
    (--e4-reopen-ready) o fluxo para DEPOIS da reanalise (votos + consumo
    de memoria registrados); BUY novo e estruturalmente proibido."""
    return bool(getattr(args, 'e4_reopen_ready', False))


# v20/v21 (decisão registrada; registro:55 achado 4): coleta de votos
# NUNCA cega — a excecao generica vira diagnostico estruturado no
# cycle-log. SEM mensagem livre: str(exc) pode carregar token sem rotulo
# (as chaves reais vem do Windows Vault, nao de env conhecida). So
# classe, modulo, agente, status HTTP e frames arquivo:linha:funcao.
def _vote_collection_diag(exc, tb_limit=6):
    frames = ['{0}:{1}:{2}'.format(os.path.basename(f.filename), f.lineno,
                                   f.name)
              for f in traceback.extract_tb(exc.__traceback__)[-tb_limit:]]
    status = getattr(getattr(exc, 'response', None), 'status_code', None)
    if type(status) is not int:
        status = None
    return dict(error_type=type(exc).__name__,
                error_module=type(exc).__module__,
                agent=getattr(exc, '_odt_agent', None),
                http_status=status,
                traceback=frames)


# decisão registrada (a): o debate estourava o teto de 512 tokens raciocinando
# (finish=length, content vazio, invalid_response 2 de 2 bordas). Teto
# proprio SO para o papel debate; os demais papeis seguem no teto do
# cliente. Valor inicial a medir no soak (latencia e finish).
TETO_TOKENS_PAPEL = {'multiround_debate': 2048}


def reserva_fallback_pct(environ=None):
    """Opt-in ODT_RESERVA_FALLBACK_PCT (10..90, default ausente = legado):
    fatia maxima do tempo restante do ciclo que UMA rota pode gastar quando
    ainda ha rota de fallback depois dela. Invalido = None."""
    environ = os.environ if environ is None else environ
    try:
        v = float(environ.get('ODT_RESERVA_FALLBACK_PCT', ''))
    except ValueError:
        return None
    return v if 10.0 <= v <= 90.0 else None


def prazo_com_reserva(restante_s, to_rota_s, pct, ha_fallback):
    """Prazo da rota: com pct ligado e fallback depois, no maximo pct% do
    restante (o resto fica reservado ao fallback); sem fallback depois ou
    sem prazo do ciclo, nada muda. Nunca devolve mais que o prazo atual."""
    if pct is None or not ha_fallback or restante_s is None:
        return to_rota_s
    teto = max(0.0, restante_s) * pct / 100.0
    return teto if to_rota_s is None else min(to_rota_s, teto)


def _pares_env_agente(env, nome_env, conv):
    """Parser comum 'agente=valor,...' dos opt-ins por agente. Agente
    fora de _LLM_AGENT_IDS ou valor invalido = ValueError."""
    env = os.environ if env is None else env
    raw = (env.get(nome_env) or '').strip()
    out = {}
    if not raw:
        return out
    for par in raw.split(','):
        nome, sep, val = par.partition('=')
        nome = nome.strip()
        if not sep or nome not in _LLM_AGENT_IDS:
            raise ValueError(nome_env + ': agente invalido')
        out[nome] = conv(val.strip())
    return out


def _conv_tokens(v):
    n = int(v)
    if not 64 <= n <= 8192:
        raise ValueError('tokens fora de 64..8192')
    return n


def _conv_esforco(v):
    if v not in ('none', 'low', 'medium', 'high'):
        raise ValueError('reasoning_effort invalido')
    return v


def tetos_tokens_por_agente(env=None):
    """Opt-in ODT_TETO_TOKENS_AGENTE='agente=N,...' (default ausente =
    {}). So REDUZ o max_tokens do cliente para aquele agente (protege o
    TPM/OTPM); nunca sobe acima do que o cliente ja usa."""
    return _pares_env_agente(env, 'ODT_TETO_TOKENS_AGENTE', _conv_tokens)


def esforco_por_agente(env=None):
    """Opt-in ODT_ESFORCO_AGENTE='agente=low|none|medium|high,...'
    (reasoning_effort por agente; default ausente = {})."""
    return _pares_env_agente(env, 'ODT_ESFORCO_AGENTE', _conv_esforco)


def motivo_voto(voto):
    """Motivo curto e de vocabulario fechado de UM voto, derivado so dos
    campos que o voto ja carrega (status, reason_code, invalid_motivo,
    falha_clara, rota_real). Opt-in ODT_MOTIVO_VOTO=1 (campo aditivo
    'motivo'; default ausente = linha identica). Nunca texto livre."""
    def _ok(x):
        return (type(x) is str and 0 < len(x) <= 64
                and all(c.isalnum() or c in '_:.-' for c in x))
    st = voto.get('status')
    rc = voto.get('reason_code')
    rc = rc if _ok(rc) else 'sem_codigo'
    if st == 'available':
        rota = voto.get('rota_real')
        return 'voto_ok:' + rota if _ok(rota) else 'voto_ok'
    partes = [rc]
    mot = voto.get('invalid_motivo')
    if _ok(mot):
        partes.append(mot)
    fc = voto.get('falha_clara')
    if _ok(fc):
        partes.append(fc)
    return ':'.join(partes)


def timeouts_por_agente(env=None):
    """Opt-in ODT_TIMEOUT_AGENTE='agente=segundos,...' (default ausente =
    {} = timeout unico do cliente, identico ao legado). Agente fora de
    _LLM_AGENT_IDS ou segundos fora de 0.1..120 = ValueError (nunca
    ignora em silencio: erro de digitacao nao pode virar timeout padrao
    sem aviso)."""
    env = os.environ if env is None else env
    raw = (env.get('ODT_TIMEOUT_AGENTE') or '').strip()
    out = {}
    if not raw:
        return out
    for par in raw.split(','):
        nome, sep, val = par.partition('=')
        nome = nome.strip()
        if not sep or nome not in _LLM_AGENT_IDS:
            raise ValueError('ODT_TIMEOUT_AGENTE: agente invalido')
        v = float(val)
        if not (0.1 <= v <= 120.0):
            raise ValueError('ODT_TIMEOUT_AGENTE: segundos fora de 0.1..120')
        out[nome] = v
    return out


# i249 (issue #249 parte 2, ordem 10:45:13): timeout POR PROVEDOR na
# coleta de votos. Um provedor lento nao pode nem estourar a borda nem
# ser cortado cedo demais pelo teto unico de 25s; um rapido nao pode
# ficar esperando ate o teto.
# O conjunto abaixo e o MESMO que a coleta itera no orquestrador
# (_FOREX_SPECIALISTS + synthesis + favor + contra): agente ausente do
# mapa ficaria SEM wait_for, entao o mapa cobre TODOS com o default e a
# env so sobrescreve (a env, por design do parser, aceita apenas os
# agentes LLM de _LLM_AGENT_IDS).
def _mapa_timeout_coleta(env=None, default_s=25.0):
    """Mapa efetivo de timeout da coleta: {agente: segundos}.

    Env ausente/vazia = o scalar legado (25.0) - devolvido como scalar
    para o runner passar EXATAMENTE o mesmo valor de hoje (byte-identico).
    Env valida = dict com o default (25.0) para TODOS os agentes
    elegiveis da coleta + o override da env. Env INVALIDA = o ValueError
    do parser SOBE (strict, nunca engolido aqui)."""
    override = timeouts_por_agente(env)
    if not override:
        return default_s
    from engine.agents.synthesis import _FOREX_SPECIALISTS
    mapa = {a: default_s for a in (*_FOREX_SPECIALISTS, 'synthesis',
                                   'favor', 'contra')}
    mapa.update(override)
    return mapa
# v22x37zz28c (decisão registrada): thinking OFF no template, so no debate e so
# em rota nvidia (outras rotas nao conhecem o parametro).
KWARGS_TEMPLATE_PAPEL = {'multiround_debate': {'enable_thinking': False,
                                               'thinking': False}}
# v22x37zz28d (decisão registrada): prefixo /no_think no system do debate, so nvidia.
PREFIXO_SYSTEM_PAPEL = {'multiround_debate': '/no_think\n'}
# v22x37zz28d: provedor que tenta PRIMEIRO no papel (opt-in por env
# ODT_DEBATE_GROQ_PRIMEIRO=1; so reordena, nvidia segue de fallback).
PROVEDOR_PRIMEIRO_PAPEL = {'multiround_debate': 'groq'}


def aplica_top_n_real(simbolos, environ):
    """Top-N REAL (opt-in): ODT_LLM_TOP_N_REAL=<N> (1..25). Mantem so os
    N primeiros do ranking da borda como candidatos ao LLM. Ausente,
    invalido ou N >= tamanho = lista intacta (identico ao legado). Nao
    reordena nada; so corta a cauda, e quem corta e o ranking ja
    existente."""
    try:
        bruto = (environ.get('ODT_LLM_TOP_N_REAL') or '').strip()
        if not bruto.isdigit() or not 1 <= int(bruto) <= 25:
            return simbolos
        return list(simbolos)[:int(bruto)]
    except Exception:
        return simbolos


def marca_top_n_sombra(safe, rank_borda, environ):
    """Top-N em SOMBRA (decisão registrada): ODT_LLM_TOP_N_SOMBRA=<N>, default
    off. Em toda linha de ciclo com symbol na ordem da borda grava
    rank_borda (1-based) e top2_teria_cortado (rank > N; o nome fica
    top2 para N=2). Nao muda fluxo, ordem nem voto: o LLM roda igual.
    A medicao offline cruza com approved: linha aprovada com
    top2_teria_cortado=true = o 3o+ teria entrado."""
    try:
        bruto = (environ.get('ODT_LLM_TOP_N_SOMBRA') or '').strip()
        if not bruto.isdigit() or int(bruto) < 1:
            return
        sym = safe.get('symbol')
        pos = rank_borda.get(str(sym)) if sym is not None else None
        if pos is None:
            return
        safe['rank_borda'] = pos
        safe['top_n_sombra'] = int(bruto)
        safe['top2_teria_cortado'] = pos > int(bruto)
    except Exception:
        return


def _loga_llm_model_arg(llm_model, provedores):
    """Registra na partida o --llm-model real e os provedores montados
    (nomes, nunca chave), sempre, para o Driver anotar o argumento."""
    try:
        sys.stderr.write('ODT_LLM_MODEL_ARG llm_model=%s provedores=%s\n'
                         % (llm_model, ','.join(provedores or ())))
        sys.stderr.flush()
    except Exception:
        pass


_CADEIA_AVISADA = set()
_CADEIA_LIGADA = ('1', 'true', 'yes', 'on')


def _avisa_rota_ignorada(provider, model, llm_model):
    """WARNING uma vez por sessao por rota da cadeia ignorada (nao existe
    nos clientes montados). Mostra o --llm-model real (nome de modelo,
    nunca chave). Rota ignorada nao pode ser silenciosa."""
    chave = (str(provider), str(model))
    if chave in _CADEIA_AVISADA:
        return
    _CADEIA_AVISADA.add(chave)
    import logging
    logging.getLogger('odt.cadeia').warning(
        'ODT_POLICY_CADEIA: rota %s/%s ignorada (nao existe nos clientes '
        'montados); --llm-model real=%s', chave[0], chave[1], llm_model)


_CADEIA_NEWS_PADRAO = (
    # Issue #275 (decisão registrada 09/12): cadeia propria
    # do analyst_news — gpt-oss-20b -> gpt-oss-120b -> gemini-3.5-flash-lite
    # -> openrouter lightning. FREE TIER apenas; nvidia FORA da cadeia do
    # analyst_news (ReadTimeout cronico provado no DRY). Modelo removido no
    # provider NAO foi a causa do voto vazio (hipotese descartada 09/12).
    ('groq', 'openai/gpt-oss-20b'),
    ('groq', 'openai/gpt-oss-120b'),
    ('gemini', 'gemini-3.5-flash-lite'),
    ('openrouter', 'nvidia/nemotron-3.5-lightning:free'),
)


def _news_cadeia_on(environ):
    """ODT_NEWS_CADEIA ligada? Ausente/'0'/false/no/off = False (legado
    byte-identico: sem cadeia propria, sem failover de 200 invalido)."""
    return (environ.get('ODT_NEWS_CADEIA') or '').strip().lower() in (
        _CADEIA_LIGADA)


def _cadeia_news_da_env(environ, provedores, models_per_client,
                        llm_model=None):
    """Issue #275 (decisão registrada 09/12): ODT_NEWS_CADEIA=1 devolve a
    cadeia propria do analyst_news (_CADEIA_NEWS_PADRAO) filtrada as
    rotas com cliente montado; rota ausente e avisada, nunca silenciosa.
    Cadeia vazia = None. Desligada = None (legado byte-identico).
    Sobrepoe a entrada analyst_news de ODT_POLICY_CADEIA, se houver."""
    if not _news_cadeia_on(environ):
        return None
    existentes = {(str(p), m) for p, ms in zip(provedores,
                                                models_per_client)
                  for m in ms}
    for r in _CADEIA_NEWS_PADRAO:
        if r not in existentes:
            _avisa_rota_ignorada(r[0], r[1], llm_model)
    cad = [r for r in _CADEIA_NEWS_PADRAO if r in existentes]
    return cad or None


def _cadeia_papeis_da_env(environ, provedores, models_per_client,
                          llm_model=None):
    """Pacote 5 (decisão registrada): ODT_POLICY_CADEIA=<caminho de JSON do
    ModelPolicy, sem segredo>. Ausente/vazio = None (ordem legada
    byte-identica). Presente: so papeis LISTADOS na politica ganham
    cadeia, e so com rotas cujo provedor existe nos clientes montados
    (rota desconhecida e ignorada); JSON invalido = ModelPolicyError
    (falha alto no boot, a config foi pedida de forma explicita). Devolve
    {papel: [(provedor, modelo), ...]}; so nomes, nunca chave."""
    caminho = (environ.get('ODT_POLICY_CADEIA') or '').strip()
    if caminho.lower() in ('', '0', 'false', 'no', 'off'):
        return None
    if caminho.lower() in _CADEIA_LIGADA:
        # '1'/true/yes/on = JSON padrao do checkout; caminho explicito
        # continua valendo.
        caminho = str(Path(__file__).resolve().parents[1] / 'docs'
                      / 'politica_cadeia_pacote5.json')
    from engine.agents.model_policy import ModelPolicy
    try:
        pol = ModelPolicy.from_json_file(caminho)
    except OSError:
        from engine.agents.model_policy import ModelPolicyError
        raise ModelPolicyError(
            'ODT_POLICY_CADEIA: arquivo nao encontrado ou ilegivel: %s'
            % caminho) from None
    existentes = {(str(p), m) for p, ms in zip(provedores,
                                                models_per_client)
                  for m in ms}
    out = {}
    for papel in _LLM_AGENT_IDS:
        if not pol.has_role(papel):
            continue
        cad = [(r.provider, r.model) for r in pol.chain_for(papel)
               if (r.provider, r.model) in existentes]
        for r in pol.chain_for(papel):
            if (r.provider, r.model) not in existentes:
                _avisa_rota_ignorada(r.provider, r.model, llm_model)
        if cad:
            out[papel] = cad
    return out or None


class _FailoverLlmClient:
    """v20 (decisão registrada): o provedor de IA NUNCA derruba a coleta.
    - 429: retry curto com backoff na MESMA combinacao; esgotando, marca
      (chave,modelo) e cai para a proxima — cota de free tier nao para o
      fluxo;
    - 401/403: chave invalida, proxima chave SEM retry;
    - 5xx/rede: 1 retry com backoff, depois proxima combinacao;
    - timeout: sem retry, proxima combinacao;
    - ValueError/QuotaExceeded/BudgetExceeded passam INTACTOS (sao
      absorvidos por voto no base.py: invalid_response/quota_exceeded);
    - esgotadas TODAS as combinacoes: ModelUnavailable — voto
      indisponivel COM motivo; um agente sem cota nao derruba os outros.
    Chaves NUNCA em log: a rota e identificada por INDICE."""

    def __init__(self, clients, models, *, provider, retries_429=2,
                 retries_5xx=1, backoff_s=(0.5, 1.5), sleep=None,
                 models_per_client=None, cooldown_429_s=None,
                 anel_papeis=False):
        if not clients or not models:
            raise ValueError('clients e models nao podem ser vazios')
        self._clients = list(clients)
        self._models = list(models)
        # v22h (decisão registrada): cadeia de provedores (Ultra -> Gemini
        # Flash free -> OpenRouter free -> Groq) — cada provedor tem
        # SEUS modelos. Kwarg ADITIVO: default None = a MESMA lista de
        # modelos para todos os clientes (legado byte-identico).
        # route_models (ADITIVO): (key_idx, modelo_pedido, modelo_real)
        # por SUCESSO — OpenRouter free e roteador (Driver 12:05):
        # sem o modelo devolvido o p50/p95 mistura modelos.
        self.route_models = []
        if models_per_client is None:
            self._models_per_client = [list(models)
                                       for _ in self._clients]
        else:
            if (len(models_per_client) != len(self._clients)
                    or any(not m or any(type(x) is not str or not x.strip()
                                        for x in m)
                           for m in models_per_client)):
                raise ValueError('models_per_client invalido')
            self._models_per_client = [list(m)
                                       for m in models_per_client]
        self.provider = provider
        self._retries_429 = int(retries_429)
        self._retries_5xx = int(retries_5xx)
        self._backoff = tuple(backoff_s)
        self._sleep = sleep or asyncio.sleep
        self._exhausted = set()
        # v22x37h (decisão registrada): cooldown de rota apos 429 esgotado.
        # None = legado (rota esgotada ate o fim do processo). (lo, hi)
        # = a rota volta apos uniform(lo, hi) s, ou o Retry-After do
        # provedor se maior (teto 300 s). 401/403 NAO tem cooldown.
        self._cooldown_429_s = (tuple(float(x) for x in cooldown_429_s)
                                if cooldown_429_s else None)
        self._cooldown_ate = {}
        # v22x37h (decisão registrada, opcao B): anel de papeis. False = legado
        # (todos os papeis na mesma ordem de provedores).
        self._anel_papeis = bool(anel_papeis)
        self.cooldowns_429 = 0
        # medidor local de cota (pacote 5); None = legado.
        self.medidor = None
        self.uso_por_idx = {}
        self.secoes_por_idx = {}
        self.cached_por_idx = {}
        self.ratelimit_por_idx = {}
        self.medidor_pulos = 0
        self._rng_cd = random.Random()
        # v22x37f P2 (decisão registrada): prazo (monotonic) do ciclo ate o candle
        # virar. None = sem prazo (legado byte-identico).
        self._deadline_mono = None
        self.deadline_cortes = 0
        # v22j: ultima rota com SUCESSO (base do fallback de modelo).
        self._last_route = None
        # Log de rotas por tentativa: (key_idx, model, latencia_s, outcome,
        # error_type, status) — NUNCA contem chave nem prompt (decisão registrada).
        self.calls_log = []
        # Pacote 5: (ki, modelo, status HTTP, uso) das respostas invalidas.
        self.invalidas_log = []
        # v22x37zz28o: (t_ini, t_fim) monotonic por tentativa, na ordem do calls_log.
        self.calls_t = []
        # v22x36h (decisão registrada): rota associada ao AGENTE e
        # tamanho do prompt por tentativa (agent, prompt_chars, key_idx,
        # model, outcome) — ADITIVO, NUNCA contem o prompt em si.
        self.calls_meta = []
        # Uso por agente (ODT_USO_POR_AGENTE): copia do last_uso de cada
        # chamada OK, chaveada pelo papel (o last_uso e compartilhado).
        self.uso_por_agente = {}
        # v22x4 hotfix 9b (decisão registrada): corpos REDIGIDOS de HTTP 400
        # colhidos dos clientes ((key_idx, model, body)) - diagnostico
        # do Driver, mergeado no llm_routes do cycle-log.
        self.bodies_log = []

    def _cliente_do_papel(self, ki, agent):
        """Clone do cliente com teto de tokens proprio do papel (so
        quando o teto do papel e MAIOR que o do cliente). O clone e
        separado: nenhuma mutacao do cliente compartilhado com as
        chamadas concorrentes dos outros papeis. Cliente sem _max_tokens
        inteiro (fakes, legado) volta intacto."""
        client = self._clients[ki]
        teto = TETO_TOKENS_PAPEL.get(agent)
        atual = getattr(client, '_max_tokens', None)
        precisa_teto = (teto is not None and type(atual) is int
                        and not isinstance(atual, bool) and atual < teto)
        rp = getattr(self, 'route_providers', None)
        prov = (rp[ki] if type(rp) is list and 0 <= ki < len(rp)
                else None)
        ctk = (KWARGS_TEMPLATE_PAPEL.get(agent)
               if prov == 'nvidia'
               and hasattr(client, '_chat_template_kwargs') else None)
        pfx = (PREFIXO_SYSTEM_PAPEL.get(agent)
               if prov == 'nvidia'
               and hasattr(client, '_system_prefixo') else None)
        try:
            _to = timeouts_por_agente().get(agent)
        except ValueError:
            _to = None   # valor invalido nunca derruba a chamada
        if _to is not None and not hasattr(client, '_request_timeout_s'):
            _to = None
        try:
            _tk = tetos_tokens_por_agente().get(agent)
            _ef = esforco_por_agente().get(agent)
        except ValueError:
            _tk = _ef = None
        # Teto efetivo com a env = min(env, cliente, teto fixo do papel):
        # nunca maior que o do cliente, e o teto fixo do papel (que sobe o
        # cliente no legado) nao sobe nada quando a env esta valida.
        if _tk is not None:
            if type(atual) is int and not isinstance(atual, bool):
                precisa_teto = False   # env valida: o legado nao sobe
                _tk = min(_tk, atual, teto if teto is not None else atual)
                if _tk >= atual:
                    _tk = None   # nada a reduzir: cliente intacto
            else:
                _tk = None   # cliente sem _max_tokens inteiro = intacto
        if _ef is not None and not hasattr(client, '_reasoning_effort'):
            _ef = None
        if (not precisa_teto and ctk is None and pfx is None
                and _to is None and _tk is None and _ef is None):
            return client
        cache = self.__dict__.setdefault('_clones_papel', {})
        chave = (ki, agent, _to, _tk, _ef)
        if chave not in cache:
            import copy
            clone = copy.copy(client)
            if _to is not None:
                clone._request_timeout_s = _to
            if _tk is not None:
                clone._max_tokens = _tk
            if _ef is not None:
                clone._reasoning_effort = _ef
            if precisa_teto and _tk is None:
                clone._max_tokens = teto
            if ctk is not None:
                clone._chat_template_kwargs = dict(ctk)
            if pfx is not None:
                clone._system_prefixo = pfx
            cache[chave] = clone
        return cache[chave]

    def _backoff_for(self, attempt):
        return self._backoff[min(attempt, len(self._backoff) - 1)]

    @staticmethod
    def _retry_after_s(exc):
        """Retry-After em segundos (inteiro/decimal) do 429; data HTTP
        ou ausente = None. Nunca levanta."""
        try:
            hdrs = getattr(getattr(exc, 'response', None), 'headers', None)
            raw = hdrs.get('retry-after') if hdrs is not None else None
            v = float(str(raw).strip())
            return v if math.isfinite(v) and v > 0 else None
        except Exception:
            return None

    def _marca_cooldown_429(self, key, exc):
        if self._cooldown_429_s is None:
            return
        lo, hi = self._cooldown_429_s
        dur = self._rng_cd.uniform(lo, hi)
        ra = self._retry_after_s(exc)
        if ra is not None:
            dur = max(dur, min(ra, 300.0))
        self._cooldown_ate[key] = time.monotonic() + dur
        self.cooldowns_429 += 1

    def _rota_em_cooldown(self, key):
        """True = esgotada e ainda dentro do cooldown (ou sem cooldown:
        esgotada para sempre). Cooldown vencido devolve a rota."""
        if key not in self._exhausted:
            return False
        ate = self._cooldown_ate.get(key)
        if ate is not None and time.monotonic() >= ate:
            self._exhausted.discard(key)
            del self._cooldown_ate[key]
            return False
        return True

    _MIN_CALL_S = 1.0
    _DEADLINE_STALE_S = 30.0

    def set_deadline(self, deadline_mono):
        """v22x37f P2: prazo monotonic da coleta do ciclo (None limpa)."""
        if deadline_mono is None:
            self._deadline_mono = None
        elif (type(deadline_mono) in (int, float)
              and not isinstance(deadline_mono, bool)
              and math.isfinite(deadline_mono)):
            self._deadline_mono = float(deadline_mono)

    def _restante_s(self):
        d = self._deadline_mono
        if d is None:
            return None
        r = d - time.monotonic()
        if r < -self._DEADLINE_STALE_S:
            # prazo velho de ciclo anterior: nao vale para outras chamadas
            self._deadline_mono = None
            return None
        return r

    @staticmethod
    def _timeout_rota_s(agent):
        """v22x37zz28o (decisão registrada): teto por rota da sintese (opt-in
        ODT_SINTESE_TIMEOUT_ROTA_S, segundos). Issue #275 (decisão
        registrada 09/12): teto por rota do analyst_news (opt-in
        ODT_NEWS_TIMEOUT_ROTA_S; ~8s recomendado). Ausente ou invalido =
        None (legado, sem teto extra)."""
        if agent == 'synthesis':
            env = 'ODT_SINTESE_TIMEOUT_ROTA_S'
        elif agent == 'analyst_news':
            env = 'ODT_NEWS_TIMEOUT_ROTA_S'
        elif agent == 'multiround_debate':
            # Issue #270 (decisão registrada 09/12): timeout curto ~8s por
            # elo do debate multi-rodada antes de cair pro proximo free.
            env = 'ODT_MULTIRROUND_TIMEOUT_ROTA_S'
        else:
            return None
        try:
            v = float(os.environ.get(env, ''))
        except ValueError:
            return None
        return v if 0.5 <= v <= 60.0 else None

    def rota_real_por_papel(self):
        """v22x37zz28o: ultima rota com sucesso por papel (provider/modelo).
        So nomes, nunca chave nem prompt."""
        rp = getattr(self, 'route_providers', None)
        out = {}
        for lg, mt in zip(self.calls_log, self.calls_meta):
            if lg[3] != 'ok' or not mt[0]:
                continue
            ki, m = lg[0], lg[1]
            prov = (str(rp[ki]) if type(rp) is list and 0 <= ki < len(rp)
                    else str(ki))
            if (os.environ.get('ODT_VOTOS_LOG_REAL') == '1'
                    and str(m).startswith(prov + '/')):
                # modelo ja carrega o prefixo do provedor: so rotulo de log
                out[mt[0]] = str(m)
            else:
                out[mt[0]] = prov + '/' + str(m)
        return out

    def _ha_rota_depois(self, agent, ki, m, rotas):
        """True se, na ordem de tentativa deste papel, ainda ha rota
        elegivel (fora de cooldown) depois de (ki, m)."""
        try:
            seq = [(k, mm) for k in self._ordem_ki(agent)
                   for mm in self._modelos_do_papel(k, agent)
                   if (k, mm) in rotas and not self._rota_em_cooldown((k, mm))]
            return (ki, m) in seq and seq.index((ki, m)) < len(seq) - 1
        except Exception:
            return False

    def _ordem_ki(self, agent):
        """Ordem de tentativa das chaves. Legado: 0..n-1. Com anel de
        papeis (opcao B): provedores em rodizio, o papel i comeca no
        provedor i % G e segue o anel; dentro do provedor mantem a
        ordem original. So muda a ORDEM: nenhuma rota e criada, nenhum
        gate ou voto muda; rota em cooldown e pulada no laco."""
        cadeia = self._cadeia_do_papel(agent)
        rp = getattr(self, 'route_providers', None)
        if (agent == 'multiround_debate' and cadeia is None
                and _multiround_cadeia_on(os.environ)):
            # Issue #270 (decisão registrada 09/12): com a env do papel e
            # SEM ODT_POLICY_CADEIA, o anel NUNCA joga o debate no fim do
            # rodizio (openrouter primeiro = a causa (a) do DRY): ordem de
            # montagem = a cadeia AI_PROVIDERS_CHAIN do launcher.
            return list(range(len(self._clients)))
        if cadeia is not None and type(rp) is list and len(rp) == len(
                self._clients):
            # Cadeia do ModelPolicy: provedores na ordem da 1a aparicao na
            # cadeia; provedores fora da cadeia ficam no fim (reserva), na
            # ordem original. So muda a ORDEM; nenhuma rota e criada.
            nomes = [str(x) for x in rp]
            vistos = list(dict.fromkeys(p for (p, _m) in cadeia))
            ordem = [ki for pv in vistos for ki in range(len(nomes))
                     if nomes[ki] == pv]
            return ordem + [ki for ki in range(len(nomes))
                            if ki not in ordem]
        ordem = self._primeiro_do_papel(agent, self._ordem_ki_base(agent))
        # Opt-in ODT_RESERVA_FALLBACK_PCT: depois da 1a rota, o Groq (rapido)
        # vem antes dos demais fallbacks. So sem cadeia do ModelPolicy
        # (a cadeia decidida sempre manda).
        if reserva_fallback_pct() is not None and len(ordem) > 1 and (
                type(rp) is list and len(rp) == len(self._clients)):
            resto = ordem[1:]
            return ([ordem[0]] + [k for k in resto if str(rp[k]) == 'groq']
                    + [k for k in resto if str(rp[k]) != 'groq'])
        return ordem

    def _primeiro_do_papel(self, agent, ordem):
        rp = getattr(self, 'route_providers', None)
        # v22x37zz28o (decisão registrada): sintese com groq/gemini primeiro e
        # nvidia de fallback (opt-in ODT_SINTESE_RAPIDA_PRIMEIRO=1).
        if (agent == 'synthesis'
                and os.environ.get('ODT_SINTESE_RAPIDA_PRIMEIRO') == '1'
                and type(rp) is list and len(rp) == len(self._clients)):
            return ([k for k in ordem if str(rp[k]) in ('groq', 'gemini')]
                    + [k for k in ordem if str(rp[k]) not in ('groq', 'gemini')])
        pref = PROVEDOR_PRIMEIRO_PAPEL.get(agent)
        if (pref is None or os.environ.get('ODT_DEBATE_GROQ_PRIMEIRO') != '1'
                or type(rp) is not list or len(rp) != len(self._clients)):
            return ordem
        return ([k for k in ordem if str(rp[k]) == pref]
                + [k for k in ordem if str(rp[k]) != pref])

    def _ordem_ki_base(self, agent):
        n = len(self._clients)
        if not self._anel_papeis or agent not in _LLM_AGENT_IDS:
            return list(range(n))
        rp = getattr(self, 'route_providers', None)
        if type(rp) is list and len(rp) == n:
            nomes = [str(x) for x in rp]
        else:
            nomes = [str(i) for i in range(n)]
        provs = list(dict.fromkeys(nomes))
        ini = _LLM_AGENT_IDS.index(agent) % len(provs)
        provs = provs[ini:] + provs[:ini]
        return [ki for pv in provs for ki in range(n) if nomes[ki] == pv]

    def _marca_rl(self, client):
        """Headers de rate limit da tentativa que acabou de fechar no
        calls_log (so valores whitelisted de _extrai_ratelimit)."""
        try:
            rl = getattr(client, 'last_ratelimit', None)
            if type(rl) is dict and rl:
                self.ratelimit_por_idx[len(self.calls_log) - 1] = dict(rl)
        except Exception:
            pass

    def telemetria_por_papel(self):
        """Por papel e provedor: chamadas, ok, 429, latencia media.
        Deriva de calls_log/calls_meta (paralelos). Sem chave/prompt."""
        rp = getattr(self, 'route_providers', None)
        out = {}
        for lg, mt in zip(self.calls_log, self.calls_meta):
            ki, lat, outc, status = lg[0], lg[2], lg[3], lg[5]
            papel = mt[0] or 'desconhecido'
            prov = (str(rp[ki]) if type(rp) is list and 0 <= ki < len(rp)
                    else str(ki))
            d = out.setdefault(papel, {}).setdefault(
                prov, dict(chamadas=0, ok=0, n429=0, lat_s=0.0,
                           invalidas=0, sem_http=0))
            if lg[4] == 'DeadlineCiclo' or (
                    os.environ.get('ODT_MEDIDOR_SKIP_SEM_HTTP') == '1'
                    and str(lg[4]).startswith('MedidorCota:')):
                # Pacote 5: deadline nao fez HTTP: nao e chamada.
                d['sem_http'] += 1
                continue
            d['invalidas'] += 1 if outc == 'invalid' else 0
            d['chamadas'] += 1
            d['ok'] += 1 if outc == 'ok' else 0
            d['n429'] += 1 if status == 429 else 0
            d['lat_s'] = round(d['lat_s'] + float(lat or 0.0), 3)
        return out

    # Pacote 5 (decisão registrada): cadeia de (provedor, modelo) por papel, vinda
    # do ModelPolicy via ODT_POLICY_CADEIA. None = legado byte-identico.
    cadeia_papeis = None

    def _cadeia_do_papel(self, agent):
        cp = self.cadeia_papeis
        if type(cp) is not dict or agent not in cp:
            return None
        return cp[agent] or None

    def _modelos_do_papel(self, ki, agent):
        """Modelos do cliente ki; com cadeia do papel, os modelos listados
        na cadeia (desse provedor) vem primeiro, na ordem da cadeia, e os
        demais depois na ordem original. Sem cadeia = lista original."""
        base = self._models_per_client[ki]
        cadeia = self._cadeia_do_papel(agent)
        rp = getattr(self, 'route_providers', None)
        if cadeia is None or type(rp) is not list or not (0 <= ki < len(rp)):
            return base
        prov = str(rp[ki])
        pref = [m for (p, m) in cadeia if p == prov and m in base]
        pref = list(dict.fromkeys(pref))
        return pref + [m for m in base if m not in pref]

    def _rotas(self, agent=None):
        if self._cadeia_do_papel(agent) is None:
            return [(ki, m) for ki in range(len(self._clients))
                    for m in self._models_per_client[ki]]
        return [(ki, m) for ki in self._ordem_ki(agent)
                for m in self._modelos_do_papel(ki, agent)]

    @property
    def last_route_label(self):
        # v22x4 (Driver 02:19): provedor/modelo da rota REAL da ultima
        # tentativa (para o sink de invalid_response; NUNCA chave).
        ra = getattr(self, 'last_attempt_route', None)
        if ra is None:
            return None
        ki, m = ra
        prov = None
        rp = getattr(self, 'route_providers', None)
        if type(rp) is list and 0 <= ki < len(rp):
            prov = rp[ki]
        return (str(prov) if prov else str(ki)) + '/' + str(m)

    async def complete_after_invalid(self, system, user, model,
                                     *, agent=None):
        # v22j (decisão registrada): apos invalid_response, o fallback de
        # MODELO tenta as rotas DEPOIS da ultima que respondeu — ADITIVO,
        # nao muda complete(). Esgotadas: ModelUnavailable (o voto
        # absorve como model_unavailable, motivo proprio).
        rotas = self._rotas(agent)
        inicio = 0
        if self._last_route in rotas:
            inicio = rotas.index(self._last_route) + 1
        return await self._tenta_rotas(system, user, model, rotas[inicio:],
                                       agent=agent)

    async def complete(self, system, user, model, *, agent=None):
        return await self._tenta_rotas(system, user, model,
                                       self._rotas(agent), agent=agent)

    async def _tenta_rotas(self, system, user, model, rotas, *, agent=None):
        from engine.agents.model_adapter import ModelUnavailable
        _news_teto_total = None
        if agent == 'analyst_news' and _news_cadeia_on(os.environ):
            # Issue #275 (decisão registrada 09/12): teto TOTAL da cadeia
            # do analyst_news (ODT_NEWS_TIMEOUT_CADEIA_S, segundos) - o
            # timeout de ~8s vale POR ELO e a cadeia nunca segura o ciclo.
            try:
                _tv = float(os.environ.get('ODT_NEWS_TIMEOUT_CADEIA_S', ''))
            except ValueError:
                _tv = None
            if type(_tv) is float and 0.5 <= _tv <= 120.0:
                _news_teto_total = _tv
        _news_inicio = time.monotonic()
        last_type = None
        last_status = None
        for ki in self._ordem_ki(agent):
            client = self._cliente_do_papel(ki, agent)
            for m in self._modelos_do_papel(ki, agent):
                if (ki, m) not in rotas:
                    continue
                if self._rota_em_cooldown((ki, m)):
                    continue
                if (_news_teto_total is not None
                        and time.monotonic() - _news_inicio
                        >= _news_teto_total):
                    # Issue #275: teto total da cadeia do analyst_news
                    # estourado - corta ANTES de gastar a proxima rota
                    # (voto 'model_unavailable', nunca news_stale).
                    raise ModelUnavailable(
                        'teto total da cadeia do analyst_news',
                        provider=self.provider, model=model)
                _med = getattr(self, 'medidor', None)
                _rp = getattr(self, 'route_providers', None)
                _rid = None
                _resv_est = None
                if (_med is not None and type(_rp) is list
                        and 0 <= ki < len(_rp) and str(_rp[ki]) == 'groq'):
                    # medidor local (pacote 5): rota Groq que estouraria o
                    # limite diario do modelo e pulada SEM chamar; segue a
                    # proxima rota (vizinho com cota).
                    _est = ((len(system) + len(user)) // 3
                            + int(getattr(client, '_max_tokens', 0) or 0))
                    if os.environ.get('ODT_MEDIDOR_RESERVA') == '1':
                        # pacote 7: conta o que chamadas concorrentes ja
                        # reservaram (check e registro ficavam separados
                        # por await). OFF = pode() legado.
                        _ok_m, _mot = _med.pode_reserva(m, _est)
                        _resv_est = _est
                    else:
                        _ok_m, _mot = _med.pode(m, _est)
                    if not _ok_m:
                        self.medidor_pulos += 1
                        _t = time.monotonic()
                        self.calls_log.append(
                            (ki, m, 0.0, 'error', 'MedidorCota:' + _mot, None))
                        self.calls_t.append((_t, _t))
                        self.calls_meta.append(
                            (agent, len(system) + len(user), ki, m, 'error'))
                        last_type = 'MedidorCota'
                        continue
                attempt = 0
                while True:
                    started = time.monotonic()
                    _rest = self._restante_s()
                    if _rest is not None and _rest < self._MIN_CALL_S:
                        # v22x37f P2: o candle vai virar - nao gasta rota
                        # (o voto absorve como model_unavailable).
                        self.deadline_cortes += 1
                        self.calls_log.append(
                            (ki, m, 0.0, 'error', 'DeadlineCiclo', None))
                        self.calls_t.append((started, time.monotonic()))
                        self.calls_meta.append(
                            (agent, len(system) + len(user), ki, m, 'error'))
                        raise ModelUnavailable(
                            'deadline do ciclo: candle virando',
                            provider=self.provider, model=model)
                    if _resv_est is not None:
                        _rid = _med.reserva(m, _resv_est)
                    _redigida = getattr(client, '_openrouter_trade_fallback', False) is True
                    try:
                        # v22x4 (Driver 02:19): rota REAL da tentativa
                        # registrada ANTES da chamada - o sink de
                        # invalid_response logava o modelo PEDIDO pelo
                        # agente (rotulo da config), nao a rota.
                        self.last_attempt_route = (ki, m)
                        _to_rota = self._timeout_rota_s(agent)
                        if _to_rota is not None:
                            _to_rota = (_to_rota if _rest is None
                                        else min(_rest, _to_rota))
                        else:
                            _to_rota = _rest
                        _pct_res = reserva_fallback_pct()
                        if _pct_res is not None:
                            _to_rota = prazo_com_reserva(
                                _rest, _to_rota, _pct_res,
                                self._ha_rota_depois(agent, ki, m, rotas))
                        if _to_rota is None:
                            result = await client.complete(system, user, m)
                        else:
                            result = await asyncio.wait_for(
                                client.complete(system, user, m),
                                timeout=_to_rota)
                        _b400 = getattr(client, '_last_400_body', None)
                        if _b400:
                            self.bodies_log.append((ki, m, _b400))
                            client._last_400_body = None
                        self.calls_log.append(
                            (ki, m, round(time.monotonic() - started, 3),
                             'ok', None, None))
                        self.calls_t.append((started, time.monotonic()))
                        self._marca_rl(client)
                        self.calls_meta.append(
                            (agent, (client.last_uso['prompt_chars'] if _redigida
                                     else len(system) + len(user)), ki, m, 'ok'))
                        self.route_models.append(
                            (ki, m, getattr(client, '_last_response_model',
                                            None)))
                        self._last_route = (ki, m)
                        # v22x37zz27: uso da chamada (so numeros/hash).
                        try:
                            from engine.agents.prompts import secoes_chars
                            if not _redigida:
                                self.secoes_por_idx[len(self.calls_log) - 1] = (
                                    secoes_chars(system, user))
                        except Exception:
                            pass  # medicao nunca derruba a chamada
                        self.last_uso = getattr(client, 'last_uso', None)
                        if agent and type(self.last_uso) is dict:
                            self.uso_por_agente[str(agent)] = dict(self.last_uso)
                        _u0 = self.last_uso or {}
                        if type(_u0.get('cached_tokens')) is int:
                            self.cached_por_idx[len(self.calls_log) - 1] = (
                                _u0['cached_tokens'])
                        if (type(_u0.get('prompt_tokens')) is int
                                and type(_u0.get('completion_tokens')) is int):
                            # usage por chamada (indice no calls_log): so
                            # numeros, para o llm_routes calibrar chars/token.
                            self.uso_por_idx[len(self.calls_log) - 1] = (
                                _u0['prompt_tokens'],
                                _u0['completion_tokens'])
                        if (getattr(self, 'medidor', None) is not None
                                and type(getattr(self, 'route_providers',
                                                 None)) is list
                                and str(self.route_providers[ki]) == 'groq'):
                            _u = self.last_uso or {}
                            _pt, _ct = (_u.get('prompt_tokens'),
                                        _u.get('completion_tokens'))
                            if type(_pt) is int and type(_ct) is int:
                                _tk = _pt + _ct
                            else:
                                _tk = ((len(system) + len(user)) // 3
                                       + int(getattr(client, '_max_tokens',
                                                     0) or 0))
                            if _rid is not None:
                                self.medidor.libera(_rid)
                                _rid = None
                            self.medidor.registra(m, _tk)
                            self.medidor.sincroniza(
                                m, getattr(client, 'last_ratelimit', None))
                        return result
                    except OpenRouterContextUnavailable:
                        # Não gera tráfego, não gasta cota e não mascara falha
                        # como abstenção com presença no quorum.
                        last_type = 'OpenRouterContextUnavailable'
                        last_status = None
                        self.calls_log.append((ki, m, 0.0, 'skip', last_type, None))
                        self.calls_t.append((started, time.monotonic()))
                        self.calls_meta.append((agent, 0, ki, m, 'skip'))
                        break
                    except Exception as exc:
                        if _rid is not None:
                            _med.libera(_rid)
                            _rid = None
                        # Erros de CONTRATO/dados passam intactos (o voto
                        # absorve com motivo proprio no base.py).
                        from engine.agents.llm import (QuotaExceeded,
                                                       BudgetExceeded)
                        if isinstance(exc, ValueError):
                            # Pacote 5 (decisão registrada): a tentativa que
                            # voltou HTTP mas sem voto util (sem content,
                            # finish=length, schema) entra no registro
                            # ANTES de repropagar.
                            self.calls_log.append(
                                (ki, m, round(time.monotonic() - started, 3),
                                 'invalid', 'ValueError',
                                 getattr(client, 'last_http_status', None)))
                            self.calls_t.append((started, time.monotonic()))
                            self._marca_rl(client)
                            self.calls_meta.append(
                                (agent, len(system) + len(user), ki, m,
                                 'invalid'))
                            self.invalidas_log.append(
                                (ki, m, getattr(client, 'last_http_status',
                                                None),
                                 getattr(client, 'last_uso', None)))
                        if (isinstance(exc, ValueError)
                                and agent == 'analyst_news'
                                and _news_cadeia_on(os.environ)):
                            # Issue #275 (decisão registrada 09/12): 200 com
                            # conteudo invalido CONTA COMO FALHA e dispara o
                            # failover — a rota seguinte tenta (o registro
                            # 'invalid' acima ja ficou, com status http).
                            # Esgotadas as rotas, o ModelUnavailable do fim
                            # vira voto 'model_unavailable' — falha do LLM
                            # separada de news_stale no log.
                            last_type = 'Invalid200'
                            last_status = getattr(client, 'last_http_status',
                                                  None)
                            break
                        if isinstance(exc, (ValueError, QuotaExceeded,
                                            BudgetExceeded)):
                            raise
                        status = getattr(getattr(exc, 'response', None),
                                         'status_code', None)
                        last_type = type(exc).__name__
                        last_status = status
                        _b400 = getattr(client, '_last_400_body', None)
                        if _b400:
                            self.bodies_log.append((ki, m, _b400))
                            client._last_400_body = None
                        self.calls_log.append(
                            (ki, m, round(time.monotonic() - started, 3),
                             'error', last_type, status))
                        self.calls_t.append((started, time.monotonic()))
                        self._marca_rl(client)
                        self.calls_meta.append(
                            (agent, len(system) + len(user), ki, m, 'error'))
                        if status in (401, 403):
                            # v21 (registro:55 achado 6): 401/403 =
                            # chave invalida — pula a chave INTEIRA
                            # (todos os modelos dela), nao so a rota.
                            for _m in self._models:
                                self._exhausted.add((ki, _m))
                            break  # proxima chave, sem retry
                        if status == 429 and getattr(
                                client, '_last_429_otpm', False):
                            # Pacote 5: OTPM = parametrizacao errada
                            # (max_tokens acima do limite do modelo):
                            # sem retry, sem cooldown, sem marcar cota
                            # esgotada; proxima rota.
                            self.otpm_recusas = getattr(
                                self, 'otpm_recusas', 0) + 1
                            break
                        if status == 429:
                            _r2 = self._restante_s()
                            if (_r2 is not None and _r2 < self._backoff_for(
                                    attempt) + self._MIN_CALL_S):
                                # v22x37f P2: sem folga p/ backoff+retry;
                                # proxima rota sem marcar cota esgotada.
                                break
                            if attempt < self._retries_429:
                                attempt += 1
                                await self._sleep(self._backoff_for(attempt - 1))
                                continue
                            self._exhausted.add((ki, m))  # cota: proxima rota
                            self._marca_cooldown_429((ki, m), exc)
                            break
                        if status is not None and 500 <= status < 600:
                            if attempt < self._retries_5xx:
                                attempt += 1
                                await self._sleep(self._backoff_for(attempt - 1))
                                continue
                            break
                        break  # rede/timeout/outros: proxima combinacao
        rotas = sum(len(ms) for ms in self._models_per_client)
        raise ModelUnavailable(
            'provedor de IA sem rota: {0} combinacoes chave/modelo '
            'esgotadas (ultimo={1}, status={2})'.format(
                rotas, last_type, last_status),
            provider=self.provider, model=model)


async def _aguarda_feed_pronto(pronto, timeout_s, *,
                               utc=time.time, sleep=asyncio.sleep):
    """v22j (decisão registrada): espera pronto() responder True ATE
    timeout_s ANTES de contar feed_unavailable — o pump leva ~15s
    para bootar (Driver 12:47). So consulta estado local em memoria,
    SEM polling extra na rede. Falha de leitura = nao pronto
    (fail-closed). Retorna o epoch da resposta pronta ou None no
    timeout."""
    if type(timeout_s) not in (int, float) or timeout_s <= 0:
        return None
    fim = utc() + timeout_s
    # Teto de PASSOS alem do relogio: relogios de teste podem congelar
    # (o harness pinado nao avanca o clock quando sleep==1) — sem o
    # teto o loop nunca sai.
    passos = int(timeout_s / 0.5) + 2
    for _ in range(passos):
        if utc() >= fim:
            break
        try:
            if pronto():
                return utc()
        except Exception:
            return None
        await sleep(min(0.5, fim - utc()))
    return None


def _sink_invalid_response(work_root, llm):
    """v22j (Driver 12:47): devolve o callback on_invalid_response —
    persiste 1 linha JSONL por corpo bruto rejeitado pelo parser,
    SANITIZADO (qualquer chave conhecida removida) com TETO DE 4 KB
    POR CORPO e rotacao do arquivo em 1 MB (mantem so a geracao
    anterior; decisão registrada: sem crescer o disco). NUNCA derruba o
    ciclo: qualquer falha vira no-op."""
    segredos = []
    for c in getattr(llm, '_clients', []) or []:
        k = getattr(c, 'api_key', None)
        if type(k) is str and k:
            segredos.append(k)
    destino = work_root / 'invalid-responses.jsonl'

    def _sink(role, model, raw):
        try:
            if str(model).startswith('openrouter/'):
                raw = '[resposta OpenRouter omitida]'
            texto = raw if type(raw) is str else repr(raw)
            for s in segredos:
                texto = texto.replace(s, '***')
            linha = dict(ts=datetime.now(timezone.utc).isoformat(),
                         role=str(role), model=str(model),
                         body=texto.replace('\n', ' ')[:4096])
            try:
                if destino.stat().st_size >= 1048576:
                    destino.replace(destino.with_suffix('.jsonl.1'))
            except OSError:
                pass
            with open(destino, 'a', encoding='utf-8') as fh:
                fh.write(json.dumps(linha, ensure_ascii=True,
                                    allow_nan=False, sort_keys=True) + '\n')
        except Exception:
            pass
    return _sink


def _atlas_ajuste_consolidado(records, result, usd_context, symbol, *,
                              max_age_s=120, utc=time.time,
                              currency_context=None, work_root=None):
    """v22w (assistente item 5): ajuste Atlas LIGADO neste caminho —
    confianca consolidada = media das confiancas disponiveis do lado
    vencedor (mesmo calculo do orchestrator), apply_role_confidence com
    max_adjustment 0.05 (teto do engine, nunca calibrado). Sem lado
    vencedor ou usd invalido = None (o registro segue no formato
    legado com motivo exato). NUNCA levanta."""
    if result not in ('CALL', 'PUT') or type(records) is not dict:
        return None
    win = [r.get('confidence') for r in records.values()
           if type(r) is dict and r.get('status') == 'available'
           and r.get('action') == result]
    win = [c for c in win
           if type(c) in (int, float) and not isinstance(c, bool)]
    if not win or type(usd_context) is not dict:
        return None
    try:
        from engine.agents.forex_role_pipeline import apply_role_confidence
        teto = 0.05
        # v22x36f (decisão registrada, Atlas calibra): o ajuste maximo e
        # calibrado pelo acerto historico dos ajustes (fator [0.5,1.0]
        # sobre o teto 0.05, NUNCA acima). Flag ODT_ATLAS_CALIBRA=1,
        # default OFF = 0.05 fixo (legado). Fail-closed = teto.
        if (os.environ.get('ODT_ATLAS_CALIBRA') or '').strip() == '1' \
                and work_root is not None:
            try:
                from engine.data.agent_learning import (
                    atlas_fator_calibrado)
                teto = 0.05 * atlas_fator_calibrado(
                    Path(work_root) / 'agents-memory')
            except Exception:
                teto = 0.05
        # v22x36f (assistente): indices Stooq SOMADOS ao ajuste USD
        # com peso aprendido baixo [0, 0.3] (neutro 0.15), SEMPRE
        # dentro do teto calibrado (clamp no atlas_context). Opt-in
        # ODT_STOOQ_FNG=1; sem dados/score = so o ajuste USD (legado).
        indices_context = indices_peso = None
        if (os.environ.get('ODT_STOOQ_FNG') or '') == '1' \
                and work_root is not None:
            try:
                from engine.data.stooq_fng import risk_on_score
                from engine.data.agent_learning import (
                    atlas_indices_peso)
                _score = risk_on_score(work_root, fetch_fn=_fetch_nulo)
                if (type(_score) in (int, float)
                        and math.isfinite(_score)):
                    indices_context = {'score': _score}
                    indices_peso = atlas_indices_peso(
                        Path(work_root) / 'agents-memory')
            except Exception:
                indices_context = indices_peso = None
        return apply_role_confidence(
            enabled=True, usd_context=usd_context, symbol=symbol,
            direction=result, confidence=sum(win) / len(win),
            max_adjustment=teto, as_of_epoch=utc(), max_age_s=max_age_s,
            currency_context=currency_context,
            indices_context=indices_context, indices_peso=indices_peso)
    except Exception as _exc:
        from engine.data.falha_memoria import registra_falha
        registra_falha('atlas_ajuste', _exc)
        return None


def _atlas_aplicado(readings, ajuste=None):
    """t1e (registro:26 item 2, decisão registrada): valor APLICADO do
    Atlas no registro. v22w (assistente item 5): com `ajuste` (dict do
    apply_role_confidence) o valor REAL do ajuste e registrado;
    sem `ajuste` o formato legado segue (ajuste 0.0 + motivo exato).
    NUNCA inventa ajuste a partir do probe."""
    leitura = (readings.get('analyst_context_score')
               if type(readings) is dict else None)
    if type(leitura) is not dict:
        return None
    disponivel = leitura.get('available') is True
    motivo = leitura.get('reason')
    if type(motivo) is not str or not motivo:
        motivo = 'leitura_sem_motivo'
    aplicado = dict(leitura)
    if type(ajuste) is dict:
        # v22w: ajuste REAL (pos-direcao consolidada) neste caminho
        aplicado['adjustment'] = ajuste.get('adjustment')
        aplicado['adjusted_confidence'] = ajuste.get('adjusted_confidence')
        aplicado['reason'] = (ajuste.get('reason')
                              if type(ajuste.get('reason')) is str
                              else 'ajuste_aplicado')
        if disponivel:
            aplicado['leitura_reason'] = motivo
        aplicado['rationale'] = (
            'Ajuste pos-direcao consolidada aplicado neste caminho '
            '(v22w); motivo exato: ' + str(aplicado['reason']))
        return aplicado
    aplicado['adjustment'] = 0.0
    aplicado['adjusted_confidence'] = None
    aplicado['reason'] = (motivo if not disponivel
                          else 'ajuste_nao_aplicado_neste_caminho')
    if disponivel:
        aplicado['leitura_reason'] = motivo
    aplicado['rationale'] = (
        'Ajuste pos-direcao consolidada nao aplicado neste caminho '
        '(fila pos-t1: Atlas ativo no app final); motivo exato: '
        + aplicado['reason'])
    return aplicado


def _ref_noticia(source, ref_id, title, scope):
    """1b: 1 ref {source, id, title?} tipada e limitada; sem id/source
    validos a noticia NAO vira ref (nunca inventada)."""
    if type(source) is not str or not source:
        return None
    if type(ref_id) is not str or not ref_id:
        return None
    ref = dict(source=source[:100], id=ref_id[:300])
    if type(title) is str and title:
        ref['title'] = title[:200]
    if type(scope) is str and scope:
        ref['scope'] = scope[:100]
    return ref


def _input_refs_fumi(contexts):
    """1b (decisão registrada): ids/titulos das noticias que ENTRARAM no
    input do agente, para a prova sair no proprio voto. Fonte = pacote
    projetado (contexts['analyst_news']['forex_news_packet']), NUNCA
    o output do LLM; pacote ausente/vazio = None (linha byte-identica
    ao contrato v22j). news_items <=5, global_news_items <=3 (limites
    do proprio pacote em local_source_context.forex_context)."""
    if type(contexts) is not dict:
        return None
    ctx = contexts.get('analyst_news')
    if type(ctx) is not dict:
        return None
    packet = ctx.get('forex_news_packet')
    if type(packet) is not dict:
        return None
    refs = []
    items = packet.get('news_items')
    if type(items) is list:
        for item in items[:5]:
            if type(item) is not dict:
                continue
            ref = _ref_noticia(item.get('source'), item.get('link'),
                               item.get('title'), None)
            if ref:
                refs.append(ref)
    globais = packet.get('global_news_items')
    if type(globais) is list:
        for g in globais[:3]:
            if type(g) is not dict:
                continue
            payload = g.get('payload')
            titulo = payload.get('title') if type(payload) is dict else None
            ref = _ref_noticia(g.get('source'), g.get('source_ref'),
                               titulo, g.get('consumption_scope'))
            if ref:
                refs.append(ref)
    return refs or None


def _snapshot_inputs_numericos(contexts, papel, agente):
    """Snapshot leve dos inputs por borda (decisao 04:40:38/04:41:05):
    projeta as source_keys do papel numerico no contexto da coleta;
    returns vira returns_n (contagem) para a linha ficar leve. So
    numeros publicos de mercado; NUNCA segredos."""
    if type(contexts) is not dict:
        return None
    ctx = contexts.get(papel)
    keys = getattr(agente, 'source_keys', None)
    if type(ctx) is not dict or not keys:
        return None
    snap = {}
    for k in keys:
        v = ctx.get(k)
        if k == 'returns' and type(v) in (list, tuple):
            snap['returns_n'] = len(v)
        elif type(v) in (int, float) and not isinstance(v, bool):
            snap[k] = v
        elif type(v) is dict:
            snap[k] = {kk: vv for kk, vv in v.items()
                       if type(vv) in (int, float) and not isinstance(vv, bool)}
    return snap or None


def _export_votes_jsonl(work_root, cycle_id, collected, *, agents=None,
                        contexts=None, ajuste=None, utc=time.time):
    """v22j (decisão registrada, item 3): EXPORT JSONL compacto da MESMA
    fonte do journal (collected['records']) — 1 linha por ciclo com
    direcao, confianca, razao, modelo e latencia por voto; rotacao
    diaria UTC (um arquivo por dia, sem segunda escrita pesada).
    Fail-closed: qualquer falha de escrita NUNCA derruba o ciclo.
    update1 (passo 3, Quadro 30/11): kwarg `ajuste` (dict do
    apply_role_confidence via _atlas_ajuste_consolidado, pos-direcao).
    Com `ajuste` a linha registra o ajuste REAL do Atlas e SUBSTITUI a
    linha legada do MESMO cycle_id (1 linha por ciclo preservada;
    _busca_votes_export casa a 1a ocorrencia). Sem `ajuste` o formato
    legado segue byte-identico (ciclos sem direcao)."""
    try:
        records = (collected.get('records')
                   if type(collected) is dict else None)
        if type(records) is not dict or not records:
            return
        modelos = {}
        latencias = {}
        diags = {}
        invalidos = {}
        motivos_inv = {}
        origens_inv = {}
        provedores_inv = {}
        usos_prov = {}
        agentes_map = {}
        rotas_reais = {}
        for ag in (agents or []):
            if not rotas_reais:
                _cl = getattr(ag, 'client', None)
                _fn = getattr(getattr(_cl, 'inner', _cl),
                              'rota_real_por_papel', None)
                try:
                    rotas_reais = _fn() if callable(_fn) else {}
                except Exception:
                    rotas_reais = {}
            nome = getattr(ag, 'name', None)
            if nome is not None:
                modelos[nome] = getattr(ag, 'model', None)
                # v22j: latencia mora no ATRIBUTO do agente (retorno
                # do voto fica byte-identico).
                latencias[nome] = getattr(ag, 'last_latency_s', None)
                # submotivo da abstencao no ATRIBUTO aditivo last_diag
                # (mesmo padrao da latencia; record byte-identico).
                diags[nome] = getattr(ag, 'last_diag', None)
                # v22x37r: CLASSE do erro de parse (so o nome, nunca
                # prompt/resposta/chave), atributo aditivo do agente.
                invalidos[nome] = getattr(ag, 'last_invalid_class', None)
                motivos_inv[nome] = getattr(ag, 'last_invalid_motivo', None)
                origens_inv[nome] = getattr(ag, 'last_invalid_origem', None)
                provedores_inv[nome] = getattr(ag, 'last_invalid_provedor', None)
                usos_prov[nome] = getattr(ag, 'last_uso_provedor', None)
                agentes_map[nome] = ag
        # v22l (Driver 17:31, smoke e1496b6): records normalizados
        # guardam 'action' (nao 'direction') e NAO guardam rationale
        # — a razao mora no dict 'rationales' do collected (mesma
        # fonte do journal). Sem este encaixe o export saia
        # direction=null/rationale=null. Fallbacks 'direction'/
        # 'rationale' no record mantem o contrato do teste v22j
        # (byte-identico) sem mudar voto.
        rationales = collected.get('rationales')
        votos = {}
        for papel in sorted(records):
            rec = records[papel]
            if type(rec) is not dict:
                continue
            if type(rationales) is dict and papel in rationales:
                razao = rationales.get(papel)
            else:
                razao = rec.get('rationale')
            acao = rec.get('action')
            votos[str(papel)] = dict(
                direction=(acao if acao is not None
                           else rec.get('direction')),
                confidence=rec.get('confidence'),
                rationale=(razao[:200] if type(razao) is str else razao),
                model=modelos.get(papel),
                latency_s=latencias.get(papel),
                status=rec.get('status'),
                reason_code=rec.get('reason_code'))
            # v22x37zz24: rationale cortada em 500 (tamanho original), so se houve.
            _trc = getattr(agentes_map.get(papel), 'last_rationale_truncada_de', None)
            if type(_trc) is int and not isinstance(_trc, bool) and _trc > 500:
                votos[str(papel)]['rationale_truncada_de'] = _trc
            # Diagnostico aditivo (decisao 04:41:05): chaves EXTRAS so
            # quando ha valor - sem diag/contextos a linha sai
            # byte-identica ao contrato v22j.
            _inv = invalidos.get(papel)
            if (type(_inv) is str and _inv.isidentifier() and len(_inv) <= 64
                    and rec.get('reason_code') == 'invalid_response'):
                votos[str(papel)]['invalid_class'] = _inv
                # v22x37v: motivo FIXO (lista fechada), nunca texto de erro.
                _mot = motivos_inv.get(papel)
                if (type(_mot) is str and _mot.replace('_', '').isalnum()
                        and len(_mot) <= 32):
                    votos[str(papel)]['invalid_motivo'] = _mot
                # v22x37w: origem so identificadores (arquivo:funcao:linha).
                _org = origens_inv.get(papel)
                if (type(_org) is str and len(_org) <= 120
                        and all(c.isalnum() or c in '_.:=<>-' for c in _org)):
                    votos[str(papel)]['invalid_origem'] = _org
                # v22x37z: forma do retorno do provedor (tokens/contagens).
                _dp = provedores_inv.get(papel)
                if type(_dp) is dict and _dp:
                    _dpl = {}
                    for _k, _v in _dp.items():
                        if (type(_k) is str and _k.replace('_', '').isalnum()
                                and (_v is None or type(_v) in (bool, int)
                                     or (type(_v) is str and len(_v) <= 24
                                         and _v.replace('_', '').isalnum()))):
                            _dpl[_k] = _v
                    if _dpl:
                        votos[str(papel)]['invalid_provedor'] = _dpl
                        if _dpl.get('finish') == 'length':
                            # v22x37zz28d: falha clara (decisão registrada).
                            votos[str(papel)]['falha_clara'] = (
                                str(papel) + '_finish_length')
            # v22x37zz28o: rota REAL (provider/modelo) do voto; 'model' acima
            # e o modelo configurado do agente.
            if (votos[str(papel)].get('status') == 'available'
                    and type(rotas_reais.get(papel)) is str):
                votos[str(papel)]['rota_real'] = rotas_reais[papel]
                if os.environ.get('ODT_VOTOS_LOG_REAL') == '1':
                    # assistente 30/11: 'model' grava o modelo REAL da chamada;
                    # o configurado fica em model_configurado.
                    votos[str(papel)]['model_configurado'] = (
                        votos[str(papel)].get('model'))
                    votos[str(papel)]['model'] = rotas_reais[papel]
            # v22x37zz27: uso da ultima chamada OK (so numeros/hash).
            _us = usos_prov.get(papel)
            if type(_us) is dict and _us:
                _usl = {}
                for _k, _v in _us.items():
                    if (type(_k) is str and _k.replace('_', '').isalnum()
                            and (_v is None or type(_v) in (bool, int)
                                 or (type(_v) is str and len(_v) <= 24
                                     and _v.replace('_', '').isalnum()))):
                        _usl[_k] = _v
                if _usl:
                    votos[str(papel)]['uso_provedor'] = _usl
            if os.environ.get('ODT_MOTIVO_VOTO') == '1':
                votos[str(papel)]['motivo'] = motivo_voto(votos[str(papel)])
            detalhe = diags.get(papel)
            if type(detalhe) is dict and detalhe:
                votos[str(papel)]['reason_detail'] = detalhe
                snap = _snapshot_inputs_numericos(contexts, papel,
                                                  agentes_map.get(papel))
                if snap:
                    votos[str(papel)]['input_snapshot'] = snap
            # 1b (decisão registrada): input_refs do agente - ids/titulos das
            # noticias que entraram no input. Chave aditiva SO no voto
            # analyst_news e SO com pacote real; sem pacote a linha sai
            # byte-identica ao contrato v22j.
            if papel == 'analyst_news':
                refs = _input_refs_fumi(contexts)
                if refs:
                    votos[str(papel)]['input_refs'] = refs
        # t1d (decisão registrada, item 2): Tokei (gate: liberou/bloqueou
        # + motivo) e Atlas (modificador de confianca) entram no export
        # num bloco SEPARADO dos 9 votantes CALL/PUT, na MESMA linha
        # (mesma cycle_id) — controles registrados, nunca como voto.
        readings = collected.get('role_readings')
        controles = {}
        if type(readings) is dict:
            for papel in ('entry_timer', 'analyst_context_score'):
                leitura = readings.get(papel)
                if type(leitura) is dict:
                    # t1e (registro:26 item 2, decisão registrada):
                    # Atlas registra o valor APLICADO (ajuste 0 + motivo
                    # exato quando nao aplicado); Tokei segue a leitura
                    # do gate. NUNCA inventar ajuste do probe.
                    # update1 (passo 3): com `ajuste` (pos-direcao) o
                    # valor REAL e registrado neste caminho tambem.
                    controles[papel] = (
                        _atlas_aplicado(readings, ajuste=ajuste)
                        if papel == 'analyst_context_score' else leitura)
        if os.environ.get('ODT_VOTOS_LOG_REAL') == '1':
            # Raiden (analyst_volatility) e filtro: registra como controle
            # em TODO ciclo, mesmo sem voto (status + motivo numerico).
            _kt = votos.get('analyst_technical')
            if (type(_kt) is dict and _kt.get('status') != 'available'):
                # Kairo: motivo NUMERICO da abstencao (scores call/put) e os
                # indicadores usados; so log, nunca altera voto.
                _kt['ausencia_detalhe'] = _technical_absence_detail(
                    contexts)
                _kctx = (contexts or {}).get('analyst_technical') \
                    if type(contexts) is dict else None
                _kind = (_kctx or {}).get('indicators') \
                    if type(_kctx) is dict else None
                if type(_kind) is dict:
                    _kt['indicadores_usados'] = {
                        str(k): v for k, v in _kind.items()
                        if type(k) is str and type(v) in (int, float)
                        and not isinstance(v, bool)}
            _rv = votos.get('analyst_volatility')
            if type(_rv) is dict:
                controles['analyst_volatility'] = dict(
                    nome='Raiden', status=_rv.get('status'),
                    reason_code=_rv.get('reason_code'),
                    reason_detail=_rv.get('reason_detail'))
            else:
                controles['analyst_volatility'] = dict(
                    nome='Raiden', status='ausente_no_record')
        _resumo = None
        if os.environ.get('ODT_VOTOS_LOG_REAL') == '1':
            # Linha-resumo do ciclo: par, direcao+confianca+modelo por voto,
            # abstencoes com motivo e filtros. Quorum/desfecho so existem
            # depois dos gates (ver cycle-log do mesmo cycle_id).
            _par = str(cycle_id).split(':')[0]
            _pv = []
            for _p in sorted(votos):
                _v = votos[_p]
                if _v.get('direction') in ('CALL', 'PUT'):
                    _pv.append('%s=%s@%s[%s]' % (
                        _p, _v.get('direction'), _v.get('confidence'),
                        _v.get('model')))
                else:
                    _pv.append('%s=ABST(%s)' % (_p, _v.get('reason_code')))
            _fl = ['%s=%s' % (_k, (_c or {}).get('status', (_c or {}).get(
                'block', '?'))) for _k, _c in sorted(controles.items())
                if type(_c) is dict]
            _resumo = '%s | %s | filtros: %s' % (
                _par, '; '.join(_pv), ', '.join(_fl))
        dia = datetime.fromtimestamp(utc(), timezone.utc).date()
        linha = dict(cycle_id=str(cycle_id),
                     ts=datetime.now(timezone.utc).isoformat(),
                     votes=votos,
                     controles=controles)
        if type(collected.get('memory_summaries')) is dict:
            linha['memory_summaries'] = collected['memory_summaries']
        if _resumo is not None:
            linha['resumo'] = _resumo
        # v22x36f-2 (decisão registrada): regime + indicadores do Kairo na
        # linha do ciclo (aditivo, so quando presentes) - a memoria
        # de liquidacao grava esses campos e a semelhanca passa a
        # usar par+direcao+regime quando houver amostra.
        if type(contexts) is dict:
            for per in contexts.values():
                if type(per) is not dict:
                    continue
                _reg = per.get('regime')
                _ind = per.get('indicators')
                if ('regime' not in linha
                        and type(_reg) is str and _reg
                        and type(_ind) is dict and _ind):
                    linha['regime'] = _reg
                    linha['indicators'] = {str(k): v for k, v in _ind.items()
                                           if type(k) is str
                                           and type(v) in (int, float)
                                           and not isinstance(v, bool)}
                # v22x36f grafico 2/4: sinais do estudo + ultima vela
                # (aditivos, so existem com ODT_GRAFICO=1 no contexto
                # do Kairo; captura independente do regime).
                _cs = per.get('chart_signals')
                _cl = per.get('chart_last_candle')
                if 'chart_signals' not in linha and type(_cs) is dict and _cs:
                    linha['chart_signals'] = {str(k): v for k, v in _cs.items()
                                              if type(k) is str
                                              and v in (-1, 0, 1)}
                if 'chart_last_candle' not in linha and type(_cl) is dict and _cl:
                    linha['chart_last_candle'] = {str(k): v for k, v in _cl.items()
                                                  if type(k) is str
                                                  and type(v) in (int, float)
                                                  and not isinstance(v, bool)}
        _path = work_root / ('votes-utc-%s.jsonl' % dia.isoformat())
        _txt = json.dumps(linha, ensure_ascii=True,
                          allow_nan=False, sort_keys=True) + '\n'
        if type(ajuste) is dict:
            # update1 (passo 3): re-escrita pos-direcao SUBSTITUI a
            # linha do MESMO cycle_id (mantem posicao e as demais
            # linhas); sem linha previa ou falha de leitura = append.
            try:
                _prev = _path.read_text(encoding='utf-8').splitlines(
                    keepends=True)
            except OSError:
                _prev = None
            _substituiu = False
            if _prev:
                for _i, _l in enumerate(_prev):
                    try:
                        _d = json.loads(_l)
                    except ValueError:
                        continue
                    if (type(_d) is dict
                            and str(_d.get('cycle_id')) == str(cycle_id)):
                        _prev[_i] = _txt
                        _path.write_text(''.join(_prev),
                                         encoding='utf-8')
                        _substituiu = True
                        break
            if not _substituiu:
                with open(_path, 'a', encoding='utf-8') as fh:
                    fh.write(_txt)
        else:
            with open(_path, 'a', encoding='utf-8') as fh:
                fh.write(_txt)
    except Exception as _exc:
        from engine.data.falha_memoria import registra_falha
        registra_falha('votes_jsonl', _exc)




def _busca_votes_export(work_root, *, cycle_id=None, symbol=None,
                        entry_s=None, decided_at, settled_at):
    """v22x22 (decisão registrada): localiza a linha REAL do export
    votes-*.jsonl do ciclo que abriu o contrato. Match exato por
    cycle_id quando conhecido (ciclo normal); no drain/reconcile o
    cycle_id nao esta em escopo, entao casa (symbol, entry_s) - o
    anchor do candle NUNCA e inventado."""
    dias = sorted({datetime.fromtimestamp(int(decided_at), timezone.utc).date(),
                   datetime.fromtimestamp(int(settled_at), timezone.utc).date()})
    sufixo = (':%d' % int(entry_s)) if type(entry_s) is int else None
    for dia in dias:
        # #57 (decisao registrada): writer novo grava votes-utc-*; o
        # fallback votes-* (legado) preserva o match de contratos
        # abertos antes do rename. Arquivo novo tem precedencia.
        linhas = []
        for _nome in ('votes-utc-%s.jsonl', 'votes-%s.jsonl'):
            try:
                linhas = (Path(work_root) / (_nome % dia.isoformat())
                          ).read_text(encoding='utf-8').splitlines()
                break
            except OSError:
                continue
        for ln in linhas:
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if type(d) is not dict:
                continue
            cid_log = str(d.get('cycle_id') or '')
            if cycle_id is not None and cid_log == str(cycle_id):
                return d
            if (sufixo is not None and type(symbol) is str
                    and cid_log.startswith(symbol + ':')
                    and cid_log.endswith(sufixo)):
                return d
    return None


def _side_receipt_enabled(args):
    return (_conta_args(args) == 'DEMO'
            and os.environ.get('ODT_DEMO_SIDE_RECEIPT') == '1')


def _conta_args(args):
    """v22x37zl: conta do run (DEMO/REAL) pelo expected_env."""
    return 'REAL' if getattr(args, 'expected_env', 'demo') == 'real' else 'DEMO'


def _prov_conta(conta):
    """v22x37zl: proveniencia propria por conta (DEMO/REAL)."""
    return 'real_verified' if conta == 'REAL' else 'demo_verified'


def _persist_agent_settlement_memories_core(work_root, *, symbol, direction,
        decided_at, cid, result, profit, settled_at, code_hash,
        cycle_id=None, entry_s=None, log_cycle=None, extra_symbols=None,
        conta='DEMO'):
    """v22x22 (decisão registrada): memorias individuais dos agentes no
    settlement CONFIRMADO (ciclo normal e drain/--reconcile-only).
    Fonte = export votes-*.jsonl REAL do ciclo (9 votos + controles,
    exatamente como exportado; controle NUNCA vira voto). Identidade
    'op:<cid>:<agente>' em work_root/agents-memory/DEMO/ torna o
    reconcile idempotente; payload divergente na mesma identidade =
    conflito (fail-closed), nunca sobrescrita. Ausencia do export =
    log honesto (agent_memory_votes_unavailable), sem memoria
    fabricada."""
    from engine.storage.forex_agent_settlement_json import (
        save_agent_settlement)
    linha = _busca_votes_export(work_root, cycle_id=cycle_id, symbol=symbol,
                                entry_s=entry_s, decided_at=decided_at,
                                settled_at=settled_at)
    # decisão registrada: troca por payout muda o par comprado, o cycle_id
    # segue o par original. Resultado vai ao par COMPRADO (ops e Beta);
    # a memoria dos votantes do par original vai marcada 'troca_payout
    # de->para' e a licao diz troca por payout, nunca acerto/erro puro no
    # par original. Sem votos (sem quorum) nada e atribuido; a troca
    # fica registrada no log com origem e destino.
    _troca = None
    if type(cycle_id) is str and type(symbol) is str:
        _par_ciclo = cycle_id.split(':', 1)[0]
        if _par_ciclo and _par_ciclo != symbol:
            _troca = (_par_ciclo, symbol)
    _log_troca = ({'par_trocado_de': _troca[0],
                   'par_trocado_para': _troca[1]} if _troca else {})
    if linha is None:
        if callable(log_cycle):
            log_cycle(symbol=symbol, direction=direction, approved=True,
                      gate_reason='agent_memory_votes_unavailable',
                      **_log_troca,
                      contract_id=int(cid))
        return []
    op_id = 'op:%d' % int(cid)
    ids = []
    votos = linha.get('votes')
    controles = linha.get('controles')
    for agente, payload in sorted((votos or {}).items()):
        if type(payload) is not dict:
            continue
        rec = dict(schema_version=1, memory_id=op_id + ':' + str(agente),
                   conta=conta, operation_id=op_id, contract_id=int(cid),
                   cycle_id=str(linha['cycle_id']), symbol=symbol,
                   direction=direction, decided_at=int(decided_at),
                   settled_at=int(settled_at), result=result,
                   profit=float(profit), agent=str(agente),
                   agent_kind='vote', vote=payload, control=None,
                   provenance=_prov_conta(conta), code_hash=code_hash)
        if _troca:
            rec['troca_payout'] = '%s->%s' % _troca
        # v22x36f-2 (decisão registrada): regime/indicadores do ciclo (chaves
        # aditivas do export) entram na memoria; export antigo sem
        # elas = campo ausente, nunca inventado.
        if type(linha.get('regime')) is str and linha.get('regime'):
            rec['regime'] = linha['regime']
        if type(linha.get('indicators')) is dict and linha.get('indicators'):
            rec['indicators'] = linha['indicators']
        # v22x36f grafico 2/4: campos aditivos do estudo de grafico.
        if type(linha.get('chart_signals')) is dict and linha.get('chart_signals'):
            rec['chart_signals'] = linha['chart_signals']
        if type(linha.get('chart_last_candle')) is dict and linha.get('chart_last_candle'):
            rec['chart_last_candle'] = linha['chart_last_candle']
        save_agent_settlement(work_root / 'agents-memory', rec,
                              extra_symbols=extra_symbols)
        ids.append(rec['memory_id'])
    for agente, payload in sorted((controles or {}).items()):
        if type(payload) is not dict:
            continue
        # hotfix 30/11 (decisão registrada, causa PROVADA): com ODT_VOTOS_LOG_REAL=1
        # (perfil do launcher, 01:52) o export f2866cb6 (29/11 23:42) copia
        # Raiden para controles EM TODO ciclo; Raiden tambem ja vem em votes
        # (records). Os dois caem na mesma identidade op:<cid>:analyst_volatility
        # com payloads diferentes = agent_memory_conflict fail-closed em todo
        # settlement (em 23/11 nem o codigo nem a flag existiam). A copia de
        # controle e subconjunto do voto ja persistido: quando o agente tem
        # voto no ciclo, a copia e pulada (o voto, mais rico, fica). Demais
        # controles (entry_timer, analyst_context_score) seguem inalterados.
        if type(votos) is dict and agente in votos:
            continue
        rec = dict(schema_version=1, memory_id=op_id + ':' + str(agente),
                   conta=conta, operation_id=op_id, contract_id=int(cid),
                   cycle_id=str(linha['cycle_id']), symbol=symbol,
                   direction=direction, decided_at=int(decided_at),
                   settled_at=int(settled_at), result=result,
                   profit=float(profit), agent=str(agente),
                   agent_kind='control', vote=None, control=payload,
                   provenance=_prov_conta(conta), code_hash=code_hash)
        if _troca:
            rec['troca_payout'] = '%s->%s' % _troca
        save_agent_settlement(work_root / 'agents-memory', rec,
                              extra_symbols=extra_symbols)
        ids.append(rec['memory_id'])
    if callable(log_cycle):
        log_cycle(symbol=symbol, direction=direction, approved=True,
                  gate_reason='agent_memory_settled',
                  contract_id=int(cid), memorias=len(ids), **_log_troca)
    # v22x36f-6 (decisão registrada item a): licao pos-operacao gravada a
    # cada liquidacao (regra deterministica; LLM barata opcional
    # fica para etapa posterior - a REGRA nunca falta). Texto curto:
    # o que deu certo/errado + contexto (par, regime, indicadores,
    # votos). Idempotente pela identidade 'lic:<op>'.
    try:
        from engine.data.agent_learning import append_lesson
        votos_dir = [str(v.get('direction')) for v in (votos or {}).values()
                     if type(v) is dict
                     and v.get('direction') in ('CALL', 'PUT')]
        ind = linha.get('indicators') if type(linha.get('indicators')) is dict else {}
        licao = dict(operation_id=op_id, symbol=symbol,
                     direction=direction, result=result,
                     profit=float(profit), settled_at=int(settled_at),
                     regime=(linha.get('regime')
                             if type(linha.get('regime')) is str else None),
                     votes_call=votos_dir.count('CALL'),
                     votes_put=votos_dir.count('PUT'),
                     indicators={str(k): v for k, v in ind.items()
                                 if type(v) in (int, float)
                                 and not isinstance(v, bool)})
        ganhou = result == 'win'
        if _troca:
            licao['lesson'] = (
                'troca por payout %s->%s: votos do par de origem, '
                'liquidado no par comprado %s %s %+.2f; regime %s; '
                'votos %dC-%dP'
                % (_troca[0], _troca[1], symbol,
                   'acertou' if ganhou else 'errou', float(profit),
                   licao['regime'] or 'sem-regime',
                   licao['votes_call'], licao['votes_put']))[:240]
        else:
            licao['lesson'] = (
                '%s %s %s %+.2f; regime %s; votos %dC-%dP; adx %s rsi %s'
                % (symbol, direction,
                   'acertou' if ganhou else 'errou', float(profit),
                   licao['regime'] or 'sem-regime',
                   licao['votes_call'], licao['votes_put'],
                   ind.get('adx_14', ind.get('adx')), ind.get('rsi_14')))[:240]
        append_lesson(work_root / 'agents-memory', licao)
    except Exception as _exc:
        from engine.data.falha_memoria import registra_falha
        registra_falha('licao', _exc)
    return ids


async def _await_com_stop(coro, stop_flag, poll_s=0.5):
    # v22x36zk (decisão registrada): o watch do ENCERRAR_RUNNER so SETA
    # o stop_flag - awaits longos fora das esperas fatiadas (sonda +
    # reconnect/backoff, coleta pos-candle) nunca o consultavam e o
    # dry f30d9141 ficou 134s vivo apos o ENCERRAR. Corrida entre a
    # tarefa e o flag: no stop, cancela a tarefa e avisa o chamador
    # (True), que quebra o laco do ciclo. Cancelamento NUNCA vira
    # retentativa (o _session_reconnect ja re-levanta CancelledError).
    # Sem tocar a guarda fail-closed SOCKET_INVALID.
    task = asyncio.ensure_future(coro)
    while True:
        if stop_flag.get('stop'):
            task.cancel()
            try:
                await asyncio.wait({task}, timeout=5)
            except Exception:
                pass
            return None, True
        done, _pend = await asyncio.wait({task}, timeout=poll_s)
        if done:
            return task.result(), False


async def _sleep_fatiado(duracao, stop_flag, sleep):
    # v22x36zg (Driver 23:33): dorme em fatias de 1s checando o
    # stop_flag - o ENCERRAR_RUNNER (watch de 1s) cancela a espera do
    # candle DE VERDADE (saida <10s; antes o await longo seguia ate o
    # fim e a arvore ficava viva ~120s). Duracao total preservada;
    # sentinelas sagradas INTOCADAS.
    # Fatia de 0.5s (NUNCA 1.0): os relogios fake dos testes tratam
    # d==1 como poll de sentinela e NAO avançam o relogio - 0.5
    # preserva o avanço total (duracao somada) byte-equivalente.
    restante = duracao
    while restante > 0 and not stop_flag['stop']:
        fatia = min(restante, 0.5)
        await sleep(fatia)
        restante -= fatia


# Falha de memoria nao derruba mais a liquidacao ja aplicada: registra
# agent_memory_persist_failed (so tipo e motivo curto, sem dados), segue
# settled e conta. Com MEMORIA_FALHAS_HALT falhas SEGUIDAS a excecao
# sobe (caminho antigo: manual_review_unknown, rc 3). Sucesso zera a
# serie. O storage continua fail-closed para chave de voto desconhecida.
MEMORIA_FALHAS_HALT = 3
_MEMORIA_FALHAS = {'seguidas': 0, 'total': 0}


def _motivo_falha_memoria(exc):
    nome = type(exc).__name__
    if isinstance(exc, ValueError):
        msg = ''.join(c for c in str(exc)[:60]
                      if c.isalnum() or c in '_-:>. ')
        return nome + ':' + msg
    return nome


def _persist_agent_settlement_memories(work_root, *, symbol, direction,
        decided_at, cid, result, profit, settled_at, code_hash,
        cycle_id=None, entry_s=None, log_cycle=None, extra_symbols=None,
        conta='DEMO'):
    """Fronteira da persistencia de memoria (ver bloco acima). Mesma
    assinatura e retorno do corpo."""
    try:
        ids = _persist_agent_settlement_memories_core(
            work_root, symbol=symbol, direction=direction,
            decided_at=decided_at, cid=cid, result=result, profit=profit,
            settled_at=settled_at, code_hash=code_hash, cycle_id=cycle_id,
            entry_s=entry_s, log_cycle=log_cycle,
            extra_symbols=extra_symbols, conta=conta)
    except Exception as exc:
        _MEMORIA_FALHAS['seguidas'] += 1
        _MEMORIA_FALHAS['total'] += 1
        if callable(log_cycle):
            try:
                log_cycle(symbol=symbol, direction=direction, approved=True,
                          gate_reason='agent_memory_persist_failed',
                          contract_id=int(cid),
                          memoria_motivo=_motivo_falha_memoria(exc),
                          memoria_falhas_seguidas=_MEMORIA_FALHAS['seguidas'],
                          memoria_falhas_total=_MEMORIA_FALHAS['total'])
            except Exception as _exc2:
                from engine.data.falha_memoria import registra_falha
                registra_falha('log_cycle_memoria', _exc2)
        if _MEMORIA_FALHAS['seguidas'] >= MEMORIA_FALHAS_HALT:
            raise
        return []
    _MEMORIA_FALHAS['seguidas'] = 0
    return ids



def _timing_etapas(ciclo_t0=None, anchor_mono=None, coleta_t0=None,
                   coleta_fim=None, decisao_t0=None, decisao_fim=None,
                   fases=None):
    """v22j (decisão registrada, item 2): timing do ciclo por etapa, so com
    o que foi MEDIDO de fato (ausente = etapa nao alcancada; nunca
    inventa zero)."""
    etapas = dict(fases) if type(fases) is dict else {}
    if (type(ciclo_t0) in (int, float)
            and type(anchor_mono) in (int, float)):
        etapas['espera_candle_s'] = round(anchor_mono - ciclo_t0, 3)
    if (type(coleta_t0) in (int, float)
            and type(coleta_fim) in (int, float)):
        etapas['coleta_s'] = round(coleta_fim - coleta_t0, 3)
    if (type(decisao_t0) in (int, float)
            and type(decisao_fim) in (int, float)):
        etapas['decisao_s'] = round(decisao_fim - decisao_t0, 3)
    if (type(ciclo_t0) in (int, float)
            and type(decisao_fim) in (int, float)):
        etapas['ciclo_total_s'] = round(decisao_fim - ciclo_t0, 3)
    return etapas


def _smoke_routes(calls_log):
    return [dict(key_index=ki, model=m, latency_s=lat, outcome=out,
                 error_type=et, status_code=st)
            for (ki, m, lat, out, et, st) in (calls_log or [])]


def _technical_absence_detail(contexts):
    """v22 (registro:20, diagnostico ADITIVO): POR QUE o technical se
    absteve — distingue input ausente/invalido da regra de alinhamento
    (score >= 2 em exatamente UM lado). Read-only sobre o MESMO contexto
    da coleta; NUNCA altera voto, quorum ou gate."""
    ctx = (contexts or {}).get('analyst_technical')
    if not isinstance(ctx, dict):
        return 'no_context'
    indicators = ctx.get('indicators')
    if not isinstance(indicators, dict) or not indicators:
        return 'no_indicators'   # <50 candles fechados ou calculo invalido
    try:
        from engine.agents.analysts import _score_side, _validate_indicators
        from engine.models import Direction
        if not _validate_indicators(indicators):
            return 'invalid_indicators'
        call = _score_side(Direction.CALL, indicators)
        put = _score_side(Direction.PUT, indicators)
        scores = 'call=%d,put=%d' % (call, put)
        if call >= 2 and put >= 2:
            return 'tie_both_eligible:' + scores
        if call < 2 and put < 2:
            return 'score_below_threshold:' + scores
        return 'voted_unexpected:' + scores   # nao deveria constar ausente
    except Exception:
        return 'detail_unavailable'


def _smoke_vote_report(view, calls_log, provider, gate_reason=None,
                       team=None, contexts=None, timing=None,
                       route_models=None):
    """v20 (decisão registrada + 07:00:37): relatorio do smoke de 1 ciclo de
    votos (SEM ordem). Por agente: status/voto/confianca/motivo. Por rota:
    INDICE da chave (nunca a chave), modelo, latencia, desfecho e tipo de
    erro (timeout/401/429/vazio...). Tudo sanitizado.
    v21 (registro:50 achados 1 e 3): a razao PRIMARIA do record bruto
    vence a do envelope (nunca 'stale'/'missing' quando ha motivo real) e
    memory_enabled vem do time real (nao de default)."""
    raw = view.get('records') or {}
    mem = ({getattr(a, 'name', None): bool(getattr(a, 'memory_enabled',
                                                  False)) for a in team}
           if team else {})
    agents = []
    for e in view['envelope'].agents:
        reason = e.reason_code
        rec = raw.get(e.id)
        if type(rec) is dict and rec.get('reason_code'):
            reason = rec['reason_code']
        entry = dict(agent=e.id, status=e.status, action=e.action,
                     confidence=e.confidence, reason_code=reason)
        if team is not None:
            entry['memory_enabled'] = mem.get(e.id, False)
        if (contexts is not None and e.id == 'analyst_technical'
                and e.status != 'available'):
            # v22b: detail em QUALQUER ausencia (a coleta marca 'missing'
            # quando o voto veio None; o motivo exato fica no detail).
            entry['detail'] = _technical_absence_detail(contexts)
        agents.append(entry)
    report = dict(provider=provider, orders=False, demo_only=True,
                  agents=agents, routes=_smoke_routes(calls_log))
    recv = (view.get('received_mono') or {}) if type(view) is dict else {}
    recv = [v for v in recv.values()
            if type(v) in (int, float) and not isinstance(v, bool)]
    if recv:
        # v22c (decisão registrada): duracao REAL da coleta medida no smoke
        # (span dos recebimentos reais; esperado caber nos 60s com a
        # paralelizacao — NAO e prova de coleta em candle real de 60s).
        report['coleta_span_s'] = round(max(recv) - min(recv), 1)
    # v22d (registro:41): inicio/fim da coleta, janela e duracao total
    # (coleta_span_s so media spans dos votos; omitia a espera ate o 1o).
    if type(timing) is dict:
        report.update({k: timing[k] for k in
                       ('collection_start_ts', 'collection_end_ts',
                        'window_start_ts', 'window_end_ts')})
        report['coleta_total_s'] = round(
            timing['collection_end_ts'] - timing['collection_start_ts'], 1)
    if gate_reason is not None:
        report['gate_reason'] = gate_reason
    if route_models:
        # v22l (Driver 17:27): rota REAL por sucesso — (indice da chave,
        # modelo pedido, modelo que respondeu de fato, ex.: roteador
        # OpenRouter). Sem chave nem prompt. Chave so existe quando o
        # runner entrega route_models; relatorios antigos intactos.
        report['route_models'] = [list(r) for r in route_models]
    return report


# v21 (registro:50 achado 1): os 6 agentes LLM do time — o criterio
# do smoke e 6/6 LLM available; numericos/papeis sao reportados a parte.
_LLM_AGENT_IDS = ('favor', 'contra', 'analyst_news', 'multiround_debate',
                  'risk_debate', 'synthesis')


def _smoke_llm_gate(report):
    """Criterio do smoke: TODOS os 6 agentes LLM available. Retorna
    (ok, llm_status, outros_status) — numericos/papeis NAO reprovam."""
    agents = {a['agent']: a for a in (report.get('agents') or [])}
    llm = {a: (agents.get(a) or {}).get('status') for a in _LLM_AGENT_IDS}
    outros = {k: v.get('status') for k, v in agents.items()
              if k not in _LLM_AGENT_IDS}
    return all(s == 'available' for s in llm.values()), llm, outros


def _candle_close_epoch(view):
    """Epoch de FECHAMENTO do ultimo candle fechado (None se indisponivel)
    — base da ancoragem do ciclo (registro:35). v22d (registro:19
    achado 1 + contrato): o snapshot REAL nao tem chave pronta — deriva de
    candle_batch.closed[-1]; Candle.epoch e a ABERTURA, entao fecha em
    epoch+granularity_s. Nunca inventa epoch (fail-closed = None)."""
    if type(view) is dict:
        batch = view.get('candle_batch')
        closed = getattr(batch, 'closed', None)
        if closed:
            last = closed[-1]
            ep = getattr(last, 'epoch', None)
            gr = getattr(last, 'granularity_s', None)
            if (type(ep) in (int, float) and not isinstance(ep, bool)
                    and type(gr) in (int, float) and not isinstance(gr, bool)):
                return ep + gr
        ep = view.get('last_candle_close_epoch')
        if type(ep) in (int, float) and not type(ep) is bool:
            return ep
    return None


def _candle_fechado_por_ticks(feed, fecha_alvo):
    """Candle fix 1.1.0 (DEMO): fallback do fechamento da vela pelos
    ticks do proprio feed quando a confirmacao da API atrasa alem do
    deadline (candle_close_unconfirmed; lag 48-118s no PC em 09/12).
    Regras do dono:
    - 'ticks': minuto coberto E virada provada por tick alem do
      fechamento (candle_local.pronto_epoch) — a vela fecha e a
      origem fica registrada (deriv/ticks);
    - 'no_ticks': sem tick no minuto — NUNCA inventa vela vazia; o
      chamador pula so aquele par com motivo logado;
    - 'parcial': ticks so DENTRO do minuto, virada nao provada — vela
      parcial NUNCA vira ancora/sinal/trade (critico na virada dos
      15 min, onde o bot entra).
    Retorna dict(status, candle, ultimo_tick_epoch, fecha_alvo);
    candle so existe em 'ticks'. NUNCA migra para assinatura: usa os
    ticks que o feed ja guarda (deque local, sem rede)."""
    from engine.data.candle_ticks_sombra import candle_local
    out = {'status': 'no_ticks', 'candle': None,
           'ultimo_tick_epoch': None, 'ultimo_tick_dentro': None,
           'fecha_alvo': fecha_alvo}
    if type(fecha_alvo) not in (int, float) or isinstance(fecha_alvo, bool):
        return out
    brutos = list(getattr(feed, 'ticks', None) or ())
    epochs = [t[0] for t in brutos
              if type(t) in (tuple, list) and len(t) >= 2
              and type(t[0]) in (int, float) and not isinstance(t[0], bool)]
    if epochs:
        out['ultimo_tick_epoch'] = max(epochs)
        dentro = [e for e in epochs if fecha_alvo - 60 <= e < fecha_alvo]
        if dentro:
            out['ultimo_tick_dentro'] = max(dentro)
    local = candle_local(brutos, fecha_alvo - 60)
    if local is None:
        return out
    if local.get('pronto_epoch') is None:
        out['status'] = 'parcial'
        return out
    out['status'] = 'ticks'
    out['candle'] = local
    out['candle']['ultimo_tick_dentro'] = out['ultimo_tick_dentro']
    return out


def _overlay_candles_fallback(view, symbol, registro, log, now_epoch=None):
    """Candle fix 1.1.0 (DEMO): sobrepoe ao candle_batch do SNAPSHOT as
    velas fechadas por ticks (registro do run), sem tocar o feed real:
    vela ticks injetada no batch do feed pararia o feed em
    candle_revised quando a vela oficial chegasse (merge por epoch),
    e a vela ticks NUNCA vai para o banco (o DB guarda so candles
    oficiais). Quando a vela da Deriv chega para o mesmo minuto, ela
    PREVALECE e o registro cede; a divergencia (close do candle ticks a
    >1s da borda OU close diferente do oficial) vira candle_divergente,
    logada UMA unica vez por minuto. A ancora do slot e o MESMO epoch
    antes e depois — sem trade duplicado no mesmo slot."""
    if type(view) is not dict or not registro:
        return
    batch = view.get('candle_batch')
    closed = list(getattr(batch, 'closed', None) or ())
    por_ep = {}
    for c in closed:
        ep = getattr(c, 'epoch', None)
        if type(ep) in (int, float) and not isinstance(ep, bool):
            por_ep[ep] = c
    novas = []
    for (sym, abertura), local in list(registro.items()):
        if sym != symbol:
            continue
        api = por_ep.get(abertura)
        if api is not None:
            from engine.data.candle_ticks_sombra import compara
            d = compara(local, api)
            dentro = local.get('ultimo_tick_dentro')
            gap_close_s = (round(abertura + 60 - dentro, 3)
                           if type(dentro) in (int, float)
                           and not isinstance(dentro, bool) else None)
            if ((gap_close_s is not None and gap_close_s > 1.0)
                    or d.get('d_close') not in (None, 0)):
                log(symbol=symbol, approved=False,
                    gate_reason='candle_divergente', cycle_id=None,
                    abertura=abertura, origem_antes='ticks',
                    close_ticks=local.get('close'),
                    close_deriv=getattr(api, 'close', None),
                    gap_close_ticks_s=gap_close_s, comparacao=d)
            del registro[(sym, abertura)]
            continue
        novas.append((abertura, local))
    if not novas:
        return
    from engine.models import Candle as _Candle
    feitas = [_Candle(symbol=symbol, granularity_s=60, epoch=int(a),
                      open=float(v['open']), high=float(v['high']),
                      low=float(v['low']), close=float(v['close']))
              for a, v in novas]
    merged = tuple(sorted(closed + feitas, key=lambda c: c.epoch))
    try:
        view['candle_batch'] = dataclasses.replace(batch, closed=merged)
    except TypeError:
        import copy as _copy
        copia = _copy.copy(batch)
        copia.closed = merged
        view['candle_batch'] = copia
    if type(now_epoch) in (int, float) and not isinstance(now_epoch, bool):
        # candle_age_s do snapshot veio do batch SEM a vela do overlay;
        # recalcula contra o fechamento mais novo visivel no ciclo.
        ultimo = merged[-1]
        fecha = getattr(ultimo, 'epoch', 0) + getattr(
            ultimo, 'granularity_s', 60)
        view['candle_age_s'] = max(0, now_epoch - fecha)


class _FeedCandlesFallback:
    """Candle fix 1.1.0 (DEMO): proxy do feed que aplica
    _overlay_candles_fallback em TODO snapshot lido pelo ciclo (espera
    do close, reserva, dispatch) — a vela fechada por ticks fica
    coerente em todos os gates de ancora/virada sem tocar o feed real.
    Atributos e metodos passam direto (ticks, batch, stop, etc.)."""

    def __init__(self, inner, symbol, registro, log):
        self._inner = inner
        self._symbol = symbol
        self._registro = registro
        self._log = log

    def __getattr__(self, nome):
        return getattr(self._inner, nome)

    def snapshot(self, now_epoch, now_mono):
        view = self._inner.snapshot(now_epoch, now_mono)
        _overlay_candles_fallback(view, self._symbol, self._registro,
                                  self._log, now_epoch=now_epoch)
        return view


def _cycle_candle_rolled(anchor_epoch, current_epoch):
    """v21 (registro:35/07:42:45): o ciclo EXPIRA quando o candle
    vira (decisão registrada: 'expira em candle novo'). Sem ancora (None)
    nao ha como provar virada — outros gates de snapshot cobrem."""
    return (anchor_epoch is not None and current_epoch is not None
            and current_epoch != anchor_epoch)


TOLERA_1_CANDLE_DEMO = True
TOLERA_1_CANDLE_PRAZO_S = 8


def _candle_roll_tolerado(anchor_epoch, current_epoch, now_utc, entry_s,
                          habilitado=None):
    """decisão registrada (opcao A, so DEMO): tolera NO MAXIMO 1 roll de candle
    (o de E-60) quando a decisao ainda esta pronta ate E-8. Retorna a
    idade do candle usado (now - ancora) ou None se nao tolerado. Zero
    roll, 2+ rolls, sem ancora, ou depois de E-8: None (gate recusa)."""
    if habilitado is None:
        habilitado = TOLERA_1_CANDLE_DEMO
    if not habilitado:
        return None
    for v in (anchor_epoch, current_epoch, now_utc, entry_s):
        if type(v) not in (int, float) or isinstance(v, bool):
            return None
    if current_epoch - anchor_epoch != CANDLE_PERIODO_S:
        return None
    if now_utc > entry_s - TOLERA_1_CANDLE_PRAZO_S:
        return None
    return round(float(now_utc) - float(anchor_epoch), 3)


def _candle_roll_tolerado_reserva(anchor_epoch, current_epoch, now_utc,
                                  entry_s, decisao_ts=None):
    """Gate da RESERVA (tail): o prazo E-8 mede a decisao PRONTA, nao o
    despertar do tail. O tail espera de proposito ate perto da borda
    (frescor da intent), entao medir pelo relogio do tail recusava todo
    roll de 1 candle com feed saudavel, mesmo com decisao pronta muito
    antes do prazo. Sem decisao_ts valido e anterior ao agora, vale o
    relogio atual (legado fail-closed). 2+ rolls seguem recusados."""
    ref = now_utc
    if (type(decisao_ts) in (int, float)
            and not isinstance(decisao_ts, bool)
            and type(now_utc) in (int, float)
            and float(decisao_ts) <= float(now_utc)):
        ref = decisao_ts
    return _candle_roll_tolerado(anchor_epoch, current_epoch, ref, entry_s)


def _smoke_journal(conn, symbol, gate_reason, details, writer=None):
    """v21 (registro:50 achado 2): o smoke grava journal no banco em
    TODA saida (quorum ou nao) — a evidencia de banco nao pode depender
    de haver sinal. Falha na gravacao NAO derruba o smoke (journaled
    False no relatorio)."""
    if writer is None:
        from engine.storage.db import log_journal as writer
    try:
        writer(conn, 'v20_smoke_cycle',
               dict(symbol=symbol, gate_reason=gate_reason, **details))
        return True
    except Exception:
        return False


def _wrap_agent_analyze(agents):
    """Atribuicao de agente SEM tocar no engine pinado: o runner envolve
    analyze_direction e carimba o nome na excecao que escapar — o catch
    generico passa a saber QUEM levantou."""
    for agent in agents:
        orig = getattr(agent, 'analyze_direction', None)
        if orig is None:
            continue  # analistas sombra nao votam direcao; nada a envolver
        name = getattr(agent, 'name', None)

        async def wrapped(candidate, context, _orig=orig, _name=name):
            try:
                return await _orig(candidate, context)
            except Exception as exc:
                try:
                    exc._odt_agent = _name
                except Exception:
                    pass
                raise

        agent.analyze_direction = wrapped
    return agents


def _aplica_fator_numerico(policy_weights, versao, work_root, contexts,
                           *, extra_symbols=None, symbol=None):
    """v22x36f etapa 7 (decisão registrada): o peso do Kairo no select e
    multiplicado por clamp(media dos pesos dos indicadores ATIVOS no
    voto atual, 0.5, 1.0) - REDUTOR apenas: o lado que sobe
    duplicaria os mesmos acertos ja contados no peso por agente
    (etapa 3); a reducao penaliza votos puxados por indicadores que
    andam errando sem contar duas vezes. NUNCA muda presenca no
    quorum nem gate. Flag ODT_APRENDIZADO_NUMERICO=1 (default OFF =
    policy inalterada). Fail-closed: qualquer falha = policy igual."""
    if os.environ.get('ODT_APRENDIZADO_NUMERICO') != '1':
        return policy_weights, versao
    try:
        from engine.data.numeric_learning import (
            pesos_features_tecnicas, technical_feature_signals)
        from engine.agents.analysts import forex_technical_direction
        ctx = (contexts or {}).get('analyst_technical')
        if type(ctx) is not dict:
            return policy_weights, versao
        indicators = ctx.get('indicators')
        candidato = type('Candidate', (), dict(
            signal=type('Signal', (), dict(symbol=ctx.get('symbol')))(),
            duration_s=ctx.get('duration_s')))()
        voto = forex_technical_direction(candidato, ctx)
        if voto is None:
            return policy_weights, versao
        direction = voto[0].value
        sinais = technical_feature_signals(indicators, direction)
        if sinais is None:
            return policy_weights, versao
        # v22x36f (decisão registrada): os sinais do grafico entram na
        # MESMA media do fator redutor (clamp [0.5,1.0]) - sem dupla
        # contagem: o lado que sobe continua so no peso por agente;
        # aqui so REDUZ quando as features aprendidas andam errando.
        chart = ctx.get('chart_signals')
        if type(chart) is dict:
            from engine.data.numeric_learning import chart_feature_signals
            grafico = chart_feature_signals(
                chart, direction, ctx.get('chart_last_candle'))
            if grafico is not None:
                sinais = dict(sinais, **grafico)
        pesos = pesos_features_tecnicas(
            Path(work_root) / 'agents-memory', extra_symbols=extra_symbols,
            priors=(_priors_base(work_root, symbol)
                    if type(symbol) is str else None))
        ativos = [float(pesos[f]['weight']) for f, s in sinais.items()
                  if s != 0 and type(pesos.get(f)) is dict]
        if not ativos:
            return policy_weights, versao
        fator = max(0.5, min(1.0, sum(ativos) / len(ativos)))
        if fator == 1.0:
            return policy_weights, versao
        saida = []
        for agente, peso in policy_weights:
            if agente == 'analyst_technical':
                try:
                    novo = float(peso) * fator
                    peso = ('%.4f' % novo).rstrip('0').rstrip('.') or '1'
                    if peso in ('-0', ''):
                        peso = '1'
                except (TypeError, ValueError):
                    pass
            saida.append((agente, peso))
        return tuple(saida), versao
    except Exception as _exc:
        from engine.data.falha_memoria import registra_falha
        registra_falha('peso_numerico_neutro', _exc)
        return policy_weights, versao


def _aplica_peso_scorecard_ciclo(policy_weights, versao, conn, work_root, *,
                                 symbol, conta, extra_symbols=None):
    """item 5 (fiacao): multiplicador por par do scorecard (piso ativo 0,5)
    sobre o peso de politica, DEPOIS do fator numerico. Flag
    ODT_APRENDIZADO_LLM=1 (default OFF = policy inalterada, nenhuma funcao
    do modulo e chamada). Peso final = base*sqrt(mult), clamp [0,5; 2,0],
    versao igual (peso_scorecard). Fail-closed: qualquer falha = policy e
    versao originais."""
    if os.environ.get('ODT_APRENDIZADO_LLM') != '1':
        return policy_weights, versao
    try:
        decisoes = _decisoes_scorecard(
            conn, work_root, broker='deriv', product='options',
            environment=conta.lower(), provenance=_prov_conta(conta),
            extra_symbols=extra_symbols, conta=conta)
        scores = _score_decisions(decisoes)
        return _aplica_peso_scorecard(
            policy_weights, versao, scores, symbol=symbol)
    except Exception as _exc:
        from engine.data.falha_memoria import registra_falha
        registra_falha('peso_scorecard_neutro', _exc)
        return policy_weights, versao


def _regime_do_ciclo(contexts):
    """Regime do ciclo: o 1o str nao vazio em contexts[*]['regime'] (mesmo
    padrao de _banda96_vol). Sem regime = None."""
    for per in (contexts or {}).values():
        if type(per) is not dict:
            continue
        reg = per.get('regime')
        if type(reg) is str and reg:
            return reg
    return None


def _regime_para_selecao_3b(pk3, symbol):
    """Item 14: regime do par para a selecao 3B (fonte pk_3b['contexts']).
    str nao-vazia passa; qualquer outra coisa = None (sem regime, comportamento
    byte-identico ao anterior). Valor invalido NAO e filtrado aqui: str passa
    e o montar_candidatos/stake_final falham fechado (fail-closed)."""
    ctx = (pk3.get('contexts') or {}).get(symbol) or {}
    reg = ctx.get('regime')
    return reg if (type(reg) is str and reg) else None


def _aplica_peso_regime_ciclo(policy_weights, versao, conn, work_root, *,
                              contexts, conta, extra_symbols=None):
    """item 17 (fiacao): multiplicador por regime (agente+regime, amostra
    minima 30, piso ativo 0,5) sobre o peso de politica, DEPOIS do peso do
    scorecard. Flag ODT_APRENDIZADO_LLM=1 (default OFF = policy inalterada,
    nenhuma funcao do modulo e chamada). Regime ausente/invalido = policy
    inalterada SEM ler o journal. Peso final = recebido*sqrt(mult), clamp
    [0,5; 2,0], versao igual. Fail-closed: qualquer falha = policy e versao
    originais."""
    if os.environ.get('ODT_APRENDIZADO_LLM') != '1':
        return policy_weights, versao
    try:
        regime = _regime_do_ciclo(contexts)
        if regime not in ('trend', 'sideways', 'volatile'):
            return policy_weights, versao
        decisoes = _decisoes_regime(
            conn, work_root, broker='deriv', product='options',
            environment=conta.lower(), provenance=_prov_conta(conta),
            extra_symbols=extra_symbols, conta=conta)
        return _aplica_peso_regime(
            policy_weights, versao, decisoes, regime=regime)
    except Exception as _exc:
        from engine.data.falha_memoria import registra_falha
        registra_falha('peso_regime_neutro', _exc)
        return policy_weights, versao


TOLERA_1_CANDLE_PRAZO_LLM_S = 12
TETO_FALLBACK_S = 12
TETO_FALLBACK_LEGADO_S = 8
# Issue #268 (decisão registrada 09/12): teto do cancelamento ANTECIPADO do
# pipeline quando ja existe candidato com voto da borda (frente a: reservar
# o candidato do forcado cedo, sem depender do timer_e8). Evidencia 09/12
# (producao, commit 356cad03): 6h30 sem entrada - 26 ciclos seguidos com o
# candidato do FALLBACK_FORCADO vetado em collection_deadline_missed: o
# timer E-12 disparava o fallback e o passo de coleta reusada so chegava
# ~E-4.3 (preambulo medido 6.5-7.7s), dentro do guard E-5. Medicao do A/B
# (ciclos 01:29 vs 02:29): partindo de E-20 a coleta reusada cai ~E-12
# (folga ~7s sobre o guard E-5) e a reserva conclui ~E-6 (folga ~6s sobre
# a borda). Guard E-5 e teto E-12/E-8 seguem intactos como rede.
TETO_FALLBACK_ANTECIPADO_S = 20
# Issue #249 (ordem do dono): medida da coleta na mesma vela -
# cobertura_janela segura ate restam ~= 12s; p90 da coleta medida = 36,8s.
# Abaixo de 12s a recoleta nao cabe, mas o voto JA coletado ainda pode ser
# reusado se passar pelos gates existentes.
ORCAMENTO_MIN_COLETA_S = 12.0


def _teto_fallback_s(habilitado=None, env=None):
    """decisão registrada (item 2): teto do pipeline/fallback da borda. Evidencia
    02:45: decisao em E-8, cotacao+reserva levaram 6 s e o despacho saiu
    com 0,09 s de atraso (margem ~2 s). So com a env ODT_TETO_FALLBACK_E12=1
    (o launcher do soak injeta) E a tolerancia DEMO ativa o teto sobe para
    E-12; sem a env (testes, dry avulso) segue o E-8 legado."""
    if habilitado is None:
        habilitado = TOLERA_1_CANDLE_DEMO
    if env is None:
        env = os.environ
    if habilitado and env.get('ODT_TETO_FALLBACK_E12') == '1':
        return TETO_FALLBACK_S
    return TETO_FALLBACK_LEGADO_S


def _fallback_sem_orcamento(restam_borda_s, candidato_fallback,
                            orcamento_min_coleta_s=ORCAMENTO_MIN_COLETA_S):
    """Issue #249 (DEMO): decide o fallback pelo orcamento da coleta.

    Com orcamento insuficiente, reusa o voto da borda se o candidato
    valido existir; sem candidato, desiste com motivo auditavel. A
    borda ultrapassada prevalece e nunca despacha. Sem intent/HALT.
    """
    try:
        resta = float(restam_borda_s)
    except (TypeError, ValueError):
        resta = None
    if resta is not None and resta < 0:
        return 'fallback_fora_da_borda'
    if resta is not None and resta < float(orcamento_min_coleta_s):
        if candidato_fallback is None:
            return 'fallback_sem_orcamento'
    return None




def _diag_sano(d):
    """Sanitiza um dict de diagnostico para o cycle-log: so chaves
    identificador e valores int/bool/None ou texto curto sem espaco/URL/
    caminho (nunca segredo nem corpo de erro). Dict aninhado e descartado."""
    if type(d) is not dict:
        return None
    out = {}
    for k, v in d.items():
        if type(k) is not str or not k.replace('_', '').isalnum():
            continue
        if v is None or type(v) in (bool, int) or (
                type(v) is float and v == v and abs(v) != float('inf')):
            out[k] = v
        elif (type(v) is str and len(v) <= 64
                and all(c.isalnum() or c in '_.:=<>-' for c in v)):
            out[k] = v
    return out


_CT_SOMBRA_FALHAS = {'n': 0}
_FASES_LOG_FALHAS = {'n': 0}
_RESUMO_ESTADO = {}
_RESUMO_CTL = {'pend': None, 'falhas': 0, 'root': None, 'recuperado': False}
_RESUMO_ORFAO = 'resumo_pendente.json'
_FILA_ESTADO = {'chave': None, 'ult': None, 'suprimidas': 0}
FILA_HEARTBEAT_S = 60.0


def _fila_borda_emitir(estado, chave, agora, heartbeat_s=FILA_HEARTBEAT_S):
    """Log de fila_borda so na MUDANCA de estado (chave) + 1 heartbeat por
    minuto. Retorna (emitir, suprimidas_desde_a_ultima_linha)."""
    if estado['chave'] != chave or estado['ult'] is None \
            or agora - estado['ult'] >= heartbeat_s:
        sup = estado['suprimidas']
        estado.update(chave=chave, ult=agora, suprimidas=0)
        return True, sup
    estado['suprimidas'] += 1
    return False, 0



def _resumo_persiste(entry_s):
    """Grava a borda pendente em disco (atomico) para recuperar apos kill."""
    root = _RESUMO_CTL['root']
    if root is None:
        return False
    try:
        d = Path(root)
        tmp = d / (_RESUMO_ORFAO + '.tmp')
        tmp.write_text(json.dumps(dict(entry_s=entry_s, ts=int(time.time()))),
                       encoding='utf-8')
        os.replace(tmp, d / _RESUMO_ORFAO)
        return True
    except Exception:
        _RESUMO_CTL['falhas'] += 1
        return False


def _resumo_limpa():
    root = _RESUMO_CTL['root']
    if root is None:
        return False
    try:
        (Path(root) / _RESUMO_ORFAO).unlink()
        return True
    except FileNotFoundError:
        return False
    except Exception:
        _RESUMO_CTL['falhas'] += 1
        return False


def _resumo_recupera(root, log):
    """No boot: se sobrou borda pendente de um processo morto (kill, queda),
    grava o resumo dela como 'interrompido' (so o que se sabe: entry_s e a
    hora; pares desconhecidos) e remove o arquivo. Uma vez por processo."""
    _RESUMO_CTL['root'] = root
    if _RESUMO_CTL['recuperado']:
        return False
    _RESUMO_CTL['recuperado'] = True
    arq = Path(root) / _RESUMO_ORFAO
    try:
        dado = json.loads(arq.read_text(encoding='utf-8'))
        es = int(dado['entry_s'])
    except FileNotFoundError:
        return False
    except Exception:
        _RESUMO_CTL['falhas'] += 1
        _resumo_limpa()
        return False
    try:
        log(symbol=None, approved=False, gate_reason='resumo_ciclo',
            cycle_id=None, entry_s=es, pares={}, traded=False,
            desfecho='interrompido', pipe_cancelado=False,
            fallback_tentado=False, recuperado_no_boot=True)
    except Exception:
        _RESUMO_CTL['falhas'] += 1
    _resumo_limpa()
    return True


def _resumo_fecha_parada(log, desfecho):
    """Parada/HALT/erro: fecha a borda pendente sem abrir janela nova."""
    pend = _RESUMO_CTL['pend']
    if pend is None:
        return False
    try:
        _resumo_emite(log, pend, desfecho)
        return True
    except Exception:
        _RESUMO_CTL['falhas'] += 1
        _RESUMO_CTL['pend'] = None
        return False


def _resumo_emite(log, entry_s, desfecho, traded=False, pipe_cancelado=False,
                  fallback_tentado=False):
    """Resumo final da borda (quorum por par + desfecho). Emite no maximo
    uma vez por borda pendente; saidas antecipadas sao fechadas na abertura
    da janela seguinte com desfecho 'saida_antecipada'."""
    _RESUMO_CTL['pend'] = None
    _resumo_limpa()
    log(symbol=None, approved=False, gate_reason='resumo_ciclo',
        cycle_id=None, entry_s=entry_s, pares=dict(_RESUMO_ESTADO),
        traded=bool(traded), desfecho=str(desfecho),
        pipe_cancelado=bool(pipe_cancelado),
        fallback_tentado=bool(fallback_tentado))


def _candle_ticks_sombra_log(feed, symbol, fecha_alvo, anchor_candle,
                             entry_s, agora, log):
    """ODT_CANDLE_TICKS=1 (sombra): compara o candle montado dos ticks com o
    da API para o minuto que fecha em fecha_alvo. So log; nao decide."""
    from engine.data.candle_ticks_sombra import candle_local, compara
    abertura = fecha_alvo - 60
    local = candle_local(getattr(feed, 'ticks', ()), abertura)
    batch = getattr(feed, 'batch', None)
    api = None
    for c in reversed(list(getattr(batch, 'closed', None) or ())):
        if getattr(c, 'epoch', None) == abertura:
            api = c
            break
    log(symbol=symbol, approved=False, gate_reason='candle_ticks_sombra',
        cycle_id=None, abertura=abertura, fecha_alvo=fecha_alvo,
        api_confirmou=anchor_candle is not None
        and anchor_candle >= fecha_alvo,
        local=local, comparacao=compara(local, api),
        local_pronto_lag_s=(round(local['pronto_epoch'] - fecha_alvo, 3)
                            if local and local.get('pronto_epoch') else None),
        api_lag_s=round(agora - fecha_alvo, 3), restam_s=round(
            entry_s - agora, 3))


def _borda_encerra_e8_ativa(env=None):
    """assistente 30/11: com ODT_BORDA_ENCERRA_E8=1 a borda que ja passou do teto
    (E-8, ou E-12 com ODT_TETO_FALLBACK_E12) e marcada como processada em vez
    de reentrar na fila (dry 8e30eaed: 16 reentradas por borda, cada uma com
    COLETA_DEADLINE de 0,25 s, sem desfecho). Sem a env = legado byte-identico."""
    import os as _os
    env = _os.environ if env is None else env
    return str(env.get('ODT_BORDA_ENCERRA_E8', '')).strip() == '1'


def _borda_passou_do_teto(entry_s, agora, teto_s):
    """True quando faltam <= teto_s segundos para a borda (ou ela ja passou)."""
    return float(agora) >= float(entry_s) - float(teto_s)

def _prazo_llm_s(anchor_candle, entry_s, now_utc, habilitado=None):
    """decisão registrada (F3): segundos restantes para as LLMs da coleta.
    Legado: virada do candle + CANDLE_ROLL_MARGEM_S. Com a tolerancia de
    1 roll ativa (DEMO) o prazo sobe para E-12 (decisao pronta ate E-8),
    limitado a anchor+2*candle-1 (2 rolls seguem recusados)."""
    legado = (anchor_candle + CANDLE_PERIODO_S
              + CANDLE_ROLL_MARGEM_S - now_utc)
    if habilitado is None:
        habilitado = TOLERA_1_CANDLE_DEMO
    if not habilitado or type(entry_s) not in (int, float) \
            or isinstance(entry_s, bool):
        return legado
    alvo = min(entry_s - TOLERA_1_CANDLE_PRAZO_LLM_S,
               anchor_candle + 2 * CANDLE_PERIODO_S - 1)
    return max(legado, alvo - now_utc)


def _codigo_selecao(exc):
    """decisão registrada (F2): codigo curto e fixo do SelectionError
    (invalid_confidence, invalid_directional_envelope...). Outras
    excecoes: so a classe (nunca str(exc) de origem externa)."""
    try:
        from engine.agents.directional_selection import SelectionError
        if isinstance(exc, SelectionError):
            return str(exc)[:80]
    except Exception:
        pass
    return None


def _confianca_6casas(valor):
    """decisão registrada (F1): a confianca que entra no select deve ser
    multipla de 0.000001 e ficar em [0, 1] (select() levanta
    invalid_confidence com 0.8931818181818183 e derruba o ciclo todo).
    Arredonda a 6 casas e limita a 0..1. None/nao numerico/NaN: None."""
    if (type(valor) not in (int, float) or isinstance(valor, bool)
            or not math.isfinite(valor)):
        return None
    return round(min(max(float(valor), 0.0), 1.0), 6)


def _wrap_numeric_learning(agents, work_root, *, extra_symbols=None,
                           symbol=None):
    """v22x36f etapa 7 (decisão registrada, ordem 12:40, confirmada 12:59):
    Kairo aprende o peso de cada indicador quando
    ODT_APRENDIZADO_NUMERICO=1 (default OFF = voto byte-identico).
    NUNCA afrouxa gate: elegibilidade e direcao intactas, so a
    CONFIANCA e modulada em [0.3, 0.9] e o detalhe vai ao diag
    ('numeric_learning', aditivo). Raiden/Tokei nunca recebem peso.
    Kwarg ADITIVO symbol (estudo de base, decisão registrada): prior da
    taxa historica por sinal/hora no Beta; sem cache = neutro.
    Fail-closed: qualquer falha = voto legado inalterado."""
    if os.environ.get('ODT_APRENDIZADO_NUMERICO') != '1':
        return agents
    try:
        from engine.data.numeric_learning import (
            confidence_ajustada, pesos_features_tecnicas,
            technical_feature_signals)
        pesos = pesos_features_tecnicas(
            Path(work_root) / 'agents-memory', extra_symbols=extra_symbols,
            priors=(_priors_base(work_root, symbol)
                    if type(symbol) is str else None))
    except Exception:
        return agents
    if os.environ.get('ODT_ANTI_OVERFIT') == '1':
        # Fase 1 anti_overfit (decisão registrada, desenho aprovado): encolhe para 1.0
        # o peso cuja taxa recente (50 ops) diverge do historico. So modula;
        # falha = pesos originais. OFF por padrao = byte-identico.
        try:
            from engine.application.forex_demo_anti_overfitting import (
                modula_pesos)
            from engine.data.numeric_learning import feature_hit_stats
            pesos = modula_pesos(pesos, feature_hit_stats(
                Path(work_root) / 'agents-memory',
                extra_symbols=extra_symbols, ultimas_n=50))
        except Exception:
            pass
    try:
        from engine.data.agent_learning import agente_fator_redutor
        fator_azathoth = agente_fator_redutor(
            Path(work_root) / 'agents-memory', 'timemachine',
            extra_symbols=extra_symbols)
    except Exception:
        fator_azathoth = 1.0
    for agent in agents:
        inner = getattr(agent, 'inner', None)
        nome = getattr(inner, 'name', None)
        if nome not in ('analyst_technical', 'timemachine'):
            continue
        fn = getattr(agent, 'direction_fn', None)
        if not callable(fn):
            continue
        if nome == 'timemachine':
            # v22x36f Azathoth calibra (decisão registrada): margem extra
            # 0.05*(1-fator) sobre o threshold - so APERTA o corte
            # quando o MC anda errando, NUNCA afrouxa; fator 1.0 sem
            # amostra = legado byte-identico.
            margem = 0.05 * (1.0 - fator_azathoth)

            def wrapped_mc(candidate, context, *, diag=None, _fn=fn,
                           _m=margem):
                try:
                    out = _fn(candidate, context, diag=diag,
                              margin_extra=_m)
                    if type(diag) is dict and _m > 0:
                        diag['azathoth_calibracao'] = {'margin_extra': _m}
                    return out
                except TypeError:
                    return _fn(candidate, context, diag=diag)

            agent.direction_fn = wrapped_mc
            continue

        def wrapped(candidate, context, *, diag=None, _fn=fn, _p=pesos):
            out = _fn(candidate, context, diag=diag)
            try:
                if (type(out) is dict
                        and out.get('direction') in ('CALL', 'PUT')
                        and type(context) is dict):
                    indicators = context.get('indicators')
                    sinais = technical_feature_signals(
                        indicators, out['direction'])
                    # v22x36f grafico 2/4 + 13c: sinais do estudo de
                    # grafico entram na mesma modulacao de confianca
                    # (pesos aprendidos, nunca direcao/elegibilidade).
                    chart = context.get('chart_signals')
                    if type(chart) is dict:
                        from engine.data.numeric_learning import (
                            chart_feature_signals)
                        grafico = chart_feature_signals(
                            chart, out['direction'],
                            context.get('chart_last_candle'))
                        if grafico is not None:
                            sinais = dict(sinais or {}, **grafico)
                    if sinais is not None:
                        base = out.get('confidence')
                        nova = _confianca_6casas(
                            confidence_ajustada(base, sinais, _p))
                        if nova is not None and nova != base:
                            out = dict(out, confidence=nova)
                            if type(diag) is dict:
                                diag['numeric_learning'] = {
                                    'base': base, 'ajustada': nova,
                                    'sinais': sinais}
            except Exception:
                pass  # fail-closed: devolve o voto legado inalterado
            return out

        agent.direction_fn = wrapped
    return agents


def _e4_mark_memory_usage(votes, memory_used):
    """Marca memory_context_used por agente no dict de votos do cycle-log
    (decisão registrada, prova 3). memory_used=None (flag OFF) => nenhuma
    chave adicionada (default do build inalterado)."""
    if memory_used is None or type(votes) is not dict:
        return votes
    for aid, entry in votes.items():
        if type(entry) is dict:
            entry['memory_context_used'] = aid in memory_used
    return votes


async def _e4_await_kill_gate(work_root, stop_flag, sleep, *, utc=time.time,
                              monotonic=time.monotonic, drain_report=None,
                              memory_enabled=False, memory_version='off',
                              settled=None, flush_memory=None):
    """Gate atomico do ENSAIO 4 (opt-in --e4-await-after-settle, default OFF).

    Chamado ANTES do cleanup final (v17, registro:45 achado 3: app
    VIVO apos o flush — sessao/feeds/DB ainda abertos — e o que dono
    descreveu: fechar o app com a memoria salva). Com a evidencia ja
    gravada (SQLite + espelho ops + memoria FLUSHADA E VALIDADA antes
    desta linha), emite UMA linha JSON type=E4_GATE no stdout (vai para o
    log da tentativa via stream wrapper) e AGUARDA: o controlador mata a
    arvore VIVA nesse instante (kill real pos-settlement, registro:33).
    NUNCA novo ciclo, NUNCA ordem, NUNCA retry de buy aqui: so espera STOP
    (saida graciosa, mesmo status settled) ou o teto bounded. Teto por
    time.monotonic (achado 2: utc so carimba). run_id vem do env
    ODT_RUN_ID da tentativa. settled (quando dict) correlaciona op/
    ledger/gate do MESMO contrato liquidado: contract_id, symbol, stake,
    conta=DEMO, sha256 do espelho ops e da memoria persistida."""
    drain = drain_report if type(drain_report) is list else []
    line = dict(
        type='E4_GATE', status='settled',
        awaiting_kill=True,
        memory_enabled=bool(memory_enabled), memory_version=memory_version,
        memory_flushed=True,
        run_id=os.environ.get('ODT_RUN_ID'), pid=os.getpid(),
        ts_epoch=utc(),
        startup_drain_settled=all(
            type(e) is dict and e.get('result') == 'settled' for e in drain),
        startup_drain_count=len(drain))
    if type(settled) is dict:
        line.update(settled)
    if flush_memory is not None:
        # Persiste/valida ANTES de emitir; sha entra na linha do gate.
        line['memory_sha256'] = flush_memory()
    print(json.dumps(line, allow_nan=False, sort_keys=True))
    deadline = monotonic() + E4_AWAIT_MAX_SECONDS
    while not stop_flag['stop'] and monotonic() < deadline:
        if _parada_solicitada(work_root):
            stop_flag['stop'] = True
            break
        await sleep(2)


def _motivo_pausa_gate(work_root):
    """Predicado UNICO do gate de PAUSAR (hotfix 4): sentinela do dono
    (STOP_DONO/STOP/HALT_SISTEMA) ou PAUSA_NORMAL -> motivo auditavel;
    None = segue. Fonte unica usada pelo gate incondicional do tail de
    compra e pelo gate re-lido por contrato da orquestracao multi 3B
    (o dono/assistente)."""
    _sent = _parada_solicitada(work_root)
    if _sent is not None:
        return ('stop_dono' if _sent == 'STOP_DONO'
                else 'stop' if _sent == 'STOP' else 'halt_sistema')
    if (work_root / 'PAUSA_NORMAL').exists():
        return 'pausa_normal'
    return None


# Regra 20: o candidato cortado por DECISAO da politica multi-par e
# MEDIDO como sombra (mesma perna, o 2o vira sombra; teto_pares_borda
# so aparece em seam explicito de teste/dry e em historico). Proibido/
# invalido NUNCA vira
# sombra: sintetico proibido e fora do universo nao se medem.
_MOTIVOS_SOMBRA_DECISAO_3B = frozenset(
    {'teto_pares_borda', 'perna_repetida', 'direcao_oposta_par',
     'par_ja_em_operacao',
     # Itens 1/21 (ordem registrada 03/12): interruptor B - decisao
     # CALL/PUT em volatilidade extrema vira sombra medida, nao entrada.
     'vol_extrema_sombra'})


def _registrar_sombra_recusados_3b(recusados):
    """Filtra os recusados por DECISAO da borda multi (perna repetida,
    par ja em operacao; teto so em seam/historico) para registro
    como sombra da regra 20. So registro, ZERO efeito em dinheiro: o recusado nunca
    vira reserva nem BUY (invariante travada na lib por
    test_recusados_e_sombras_nao_viram_reserva). Proibido/invalido
    NUNCA entra. Retorna [{'symbol','direction','motivo'}]."""
    out = []
    for r in (recusados or ()):
        m = r.get('motivo')
        if m in _MOTIVOS_SOMBRA_DECISAO_3B and type(r.get('symbol')) is str \
                and r.get('direction') in ('CALL', 'PUT'):
            out.append(dict(symbol=r['symbol'],
                            direction=r['direction'], motivo=m))
    return out


def _persist_sombra_decisao_3b(conn, *, symbol, direction, epoch, motivo):
    """Sombra de DECISAO 3B no MESMO livro do medidor de acerto
    (scripts/acerto_direcional.py): 1 signal + 1 decision approved=1,
    stake 0, reasons '<VERSION>:sombra_3b_<motivo>' - contada SEPARADA
    POR MOTIVO. Idempotente por (par, borda): decisao ja gravada na
    janela nao duplica (mesma trava de reabertura do dispatch). NUNCA
    reserva/ordem; conta SEMPRE explicita DEMO (runner DEMO-only)."""
    if motivo not in _MOTIVOS_SOMBRA_DECISAO_3B:
        raise ValueError('motivo_sombra_invalido')
    if _ja_decidiu_borda(conn, symbol=symbol, epoch_ini=epoch,
                         epoch_fim=epoch):
        return None
    with _tx(conn):
        cur = conn.execute(
            'INSERT INTO signals(symbol,epoch,regime,indicators,conta)'
            " VALUES(?,?,?,?,'DEMO')", (symbol, epoch, 'live', '{}'))
        sid = cur.lastrowid
        conn.execute(
            'INSERT INTO decisions(signal_id,direction,payout,duration_s,'
            "approved,stake,reasons,conta) VALUES(?,?,?,900,1,0,?,'DEMO')",
            (sid, direction, 0.0,
             '["' + VERSION + ':sombra_3b_' + motivo + '"]'))
        did = cur.lastrowid
    return sid, did


_BORDA_CONF_3B_DDL = """CREATE TABLE IF NOT EXISTS borda_confianca_3b (
    proposal_id TEXT PRIMARY KEY,
    decision_id INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    direction TEXT NOT NULL,
    confianca_bruta REAL NOT NULL,
    decided_epoch INTEGER NOT NULL
)"""


def _grava_confianca_borda_3b(conn, *, proposal_id, decision_id, symbol,
                              direction, confianca_bruta, decided_epoch):
    """Item B lote 1: confianca BRUTA da selecao 3B por decisao, 1 linha
    por proposal_id (INSERT OR IGNORE = idempotente). Fora da tx da
    compra: falha vira registra_falha e NUNCA afeta decisao nem ciclo
    (mesmo padrao do medidor de acerto). A linha so entra no mapa
    isotonico quando a ordem ligada a decision_id liquida won/lost."""
    try:
        with _tx(conn):
            conn.execute(_BORDA_CONF_3B_DDL)
            conn.execute(
                'INSERT OR IGNORE INTO borda_confianca_3b'
                '(proposal_id,decision_id,symbol,direction,confianca_bruta,'
                'decided_epoch) VALUES(?,?,?,?,?,?)',
                (str(proposal_id), int(decision_id), str(symbol),
                 str(direction), float(confianca_bruta), int(decided_epoch)))
    except Exception as _exc_conf3b:
        from engine.data.falha_memoria import registra_falha
        registra_falha('borda_confianca_3b', _exc_conf3b)

_PAYOUT_COMPRADO_DDL = """CREATE TABLE IF NOT EXISTS payout_comprado_journal (
    contract_id INTEGER PRIMARY KEY,
    decision_id INTEGER,
    cotado REAL NOT NULL,
    comprado REAL NOT NULL,
    divergente INTEGER NOT NULL,
    recorded_epoch INTEGER NOT NULL
)"""


_PAYOUT_AVISO_DDL = """CREATE TABLE IF NOT EXISTS payout_comprado_aviso (
    contract_id INTEGER PRIMARY KEY,
    payload TEXT NOT NULL,
    entregue INTEGER NOT NULL DEFAULT 0
)"""


def _entrega_aviso_payout_demo(conn, contrato, log_event):
    # SQLite serializa a emissao do mesmo contrato. O destino recebe uma
    # chave estavel, mas nao deduplica: queda apos append pode repetir.
    with _tx(conn):
        row = conn.execute(
            'SELECT payload FROM payout_comprado_aviso WHERE contract_id=? AND entregue=0',
            (contrato,)).fetchone()
        if row is None:
            return
        log_event(json.loads(row[0]))
        conn.execute('UPDATE payout_comprado_aviso SET entregue=1 WHERE contract_id=?',
                     (contrato,))


def _recupera_avisos_payout_demo(conn, log_event):
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                            "AND name='payout_comprado_aviso'").fetchone():
            return
        pendentes = conn.execute('SELECT contract_id FROM payout_comprado_aviso '
                                 'WHERE entregue=0 ORDER BY contract_id').fetchall()
        for contrato, in pendentes:
            try:
                _entrega_aviso_payout_demo(conn, contrato, log_event)
            except Exception as exc:
                from engine.data.falha_memoria import registra_falha
                registra_falha('payout_comprado_recuperacao', exc)
    except Exception as exc:
        from engine.data.falha_memoria import registra_falha
        registra_falha('payout_comprado_recuperacao', exc)


def _registra_payout_comprado(conn, utc, raw2, contract_id, *, log_event,
                              conta='DEMO', dados_aviso=None):
    """Uma medicao por contrato; para DEMO, persiste a primeira divergencia
    antes do aviso e nao interfere na decisao ou no settlement."""
    try:
        poc = json.loads(raw2).get('proposal_open_contract')
        if type(poc) is not dict:
            return
        _pay = poc.get('payout')
        _buy = poc.get('buy_price')
        if (type(_pay) not in (int, float) or isinstance(_pay, bool)
                or type(_buy) not in (int, float) or isinstance(_buy, bool)
                or not _buy > 0):
            return
        row = conn.execute(
            'SELECT oi.decision_id, d.payout FROM order_intents oi'
            ' JOIN decisions d ON d.id = oi.decision_id'
            ' WHERE oi.contract_id = ?', (int(contract_id),)).fetchone()
        m = mede_payout_comprado(None if row is None else row[1],
                                 comprado=float(_pay) / float(_buy))
        if m is None:
            return
        contrato = int(contract_id)
        try:
            with _tx(conn):
                conn.execute(_PAYOUT_COMPRADO_DDL)
                conn.execute(
                    'INSERT OR IGNORE INTO payout_comprado_journal'
                    '(contract_id,decision_id,cotado,comprado,divergente,'
                    'recorded_epoch) VALUES(?,?,?,?,?,?)',
                    (int(contract_id),
                     None if row is None else int(row[0]),
                     m['payout_cotado'], m['payout_comprado'],
                     1 if m['divergente'] else 0, int(utc())))
                if m['divergente'] and conta == 'DEMO':
                    payload = dict(dados_aviso or {}, **m, contract_id=contrato,
                                   payout_aviso_id=f'DEMO:payout:{contrato}')
                    conn.execute(_PAYOUT_AVISO_DDL)
                    conn.execute(
                        'INSERT OR IGNORE INTO payout_comprado_aviso (contract_id,payload) VALUES (?,?)',
                        (contrato, json.dumps(payload, allow_nan=False)))
        except Exception as _exc_j:
            from engine.data.falha_memoria import registra_falha
            registra_falha('payout_comprado_journal', _exc_j)
            return
        if m['divergente']:
            if conta == 'DEMO':
                _entrega_aviso_payout_demo(conn, contrato, log_event)
            else:
                log_event(m)
    except Exception as _exc11:
        from engine.data.falha_memoria import registra_falha
        registra_falha('payout_comprado_medicao', _exc11)


def _ops_calibracao_3b(conn):
    """Item B lote 1: ops liquidadas (won/lost) com a confianca bruta da
    selecao 3B - a fonte do mapa isotonico. Origem UNICA: so ordens
    executadas de decisoes conta='DEMO' (a separacao de origem do item A
    vale aqui - proxy paper NUNCA entra: posicao paper nao passa pelo
    tail de compra e nao tem linha no livro nem ordem ligada). Tabela
    ausente ou erro de leitura = [] (sem mapa: a confianca segue BRUTA
    rotulada e o comportamento anterior fica byte-identico, fail-closed)."""
    try:
        with _tx(conn):
            conn.execute(_BORDA_CONF_3B_DDL)
            _rows = conn.execute(
                'SELECT c.confianca_bruta, o.status FROM borda_confianca_3b c'
                ' JOIN decisions d ON d.id = c.decision_id'
                ' JOIN orders o ON o.decision_id = c.decision_id'
                " WHERE d.conta = 'DEMO' AND o.status IN ('won','lost')").fetchall()
    except Exception as _exc_ops3b:
        from engine.data.falha_memoria import registra_falha
        registra_falha('borda_confianca_3b_leitura', _exc_ops3b)
        return []
    return [{'confidence': float(_r[0]),
             'result': ('win' if _r[1] == 'won' else 'loss')}
            for _r in _rows]


def _revisao_semanal_talvez(conn, work_root, agora_ts, *, log_cycle=None):
    """Item C (lote A-B-C): relatorio semanal de domingo, in-app.
    Na primeira borda de domingo (BRT) da semana, gera a revisao da
    semana (fonte: espelhos de operacao em work_root/'ops' - o mesmo
    livro do relatorio de desempenho), grava no journal
    (kind='revisao_semanal') e marca engine_state
    'revisao_semanal:<ano>-W<semana>' (re-run na mesma semana = no-op).
    NADA e aplicado: o relatorio so le e propoe (revisao_semanal).
    Na primeira borda de SEGUNDA (BRT) sem o relatorio da semana que
    fechou, alerta no status: journal kind='revisao_semanal_atrasada'
    (uma vez por semana faltante, marca propria em engine_state). O
    alerta NAO gera o relatorio atrasado - fail-closed, a omissao
    sobe para o dono em vez de ser escondida.
    REPLAY: fixtures com relogio injetado (ex: golden 3B) pinam
    ODT_GOLDEN_REPLAY=1 e aqui e no-op total - replay de borda
    historica nao emite relatorio nem alerta da semana atual e o
    digest pre-cirurgia fica byte-identico. Decisao do dono (03/12):
    NUNCA detectar replay por relogio - se o ciclo vivo atrasar ou o
    PC ficar parado e voltar, o relatorio de domingo NAO pode sumir
    calado; sem a flag, data atrasada/adiantada no vivo gera normal
    (domingo) ou alerta (segunda).
    Fora do caminho de decisao: qualquer falha vira registra_falha +
    journal de erro e o ciclo segue intacto."""
    if os.environ.get('ODT_GOLDEN_REPLAY') == '1':
        return None  # replay explicito (golden/fixtures): no-op total
    try:
        from engine.data.revisao_semanal import FUSO_BRT_S, revisar
        from engine.storage.db import (get_engine_state, log_journal,
                                       set_engine_state)
        _gb = time.gmtime(int(agora_ts) + FUSO_BRT_S)
        if _gb.tm_wday == 0:  # 0 = segunda (BRT, sem horario de verao)
            _ant = time.strftime('%G-W%V', time.gmtime(
                int(agora_ts) + FUSO_BRT_S - 86400))  # semana que fechou
            _chave_ant = 'revisao_semanal:%s' % _ant
            _chave_alerta = 'revisao_semanal_atrasada:%s' % _ant
            if (get_engine_state(conn, _chave_ant) is not None
                    or get_engine_state(conn, _chave_alerta) is not None):
                return None  # relatorio existe, ou alerta ja emitido
            log_journal(conn, 'revisao_semanal_atrasada',
                        {'semana': _ant})
            set_engine_state(conn, _chave_alerta, str(int(agora_ts)))
            if callable(log_cycle):
                log_cycle(symbol=None, approved=False,
                          gate_reason='revisao_semanal_atrasada')
            return None
        if _gb.tm_wday != 6:  # 6 = domingo (BRT, sem horario de verao)
            return None
        _semana = time.strftime('%G-W%V', _gb)
        _chave = 'revisao_semanal:%s' % _semana
        if get_engine_state(conn, _chave) is not None:
            return None  # idempotente: 1 relatorio por semana
        from engine.data.revisao_semanal import secoes_medicao
        from engine.reporting_desempenho import carregar_ops
        _rel = revisar(carregar_ops(work_root / 'ops'), int(agora_ts))
        # Medicao somente-leitura no mesmo relatorio (breakeven, flags,
        # criterio, carimbo, raio-x): nada aplicado, decisao e do dono.
        _rel['medicao'] = secoes_medicao(conn, os.environ)
        log_journal(conn, 'revisao_semanal',
                    {'semana': _semana, 'relatorio': _rel})
        set_engine_state(conn, _chave, str(int(agora_ts)))
        if callable(log_cycle):
            log_cycle(symbol=None, approved=False,
                      gate_reason='revisao_semanal')
        return _rel
    except Exception as _exc_rev:
        from engine.data.falha_memoria import registra_falha
        registra_falha('revisao_semanal', _exc_rev)
        try:
            from engine.storage.db import log_journal
            log_journal(conn, 'revisao_semanal_erro',
                        {'motivo': type(_exc_rev).__name__})
        except Exception as _exc_jrn:
            registra_falha('revisao_semanal_journal', _exc_jrn)
        return None


def _parada_solicitada(work_root):
    """v22x3 (decisão registrada): STOP_DONO (alias legado STOP) e a
    sentinela sagrada do PARAR TUDO - so o dono cria/remove.
    HALT_SISTEMA e parada automatica do sistema (arquivo com motivo,
    o Driver pode limpar apos diagnosticar). Os dois param o runner;
    retorna o nome do arquivo presente ou None."""
    for nome in ('STOP_DONO', 'STOP', 'HALT_SISTEMA'):
        if (work_root / nome).exists():
            return nome
    return None


def _utc_ms():
    return int(time.time() * 1000)


_STAKE_RE = re.compile(r'[0-9]{1,6}(\.[0-9]{1,2})?')


def _stake_config_ler(work_root):
    """v22x36f (registroitem 1): (stake_ativo, pendente) do
    odt-config.json; ausente/invalido = ('1', None) - default legado.
    NUNCA lanca: config quebrada nao derruba o ciclo."""
    try:
        cfg = json.loads((Path(work_root) / 'odt-config.json').read_text(
            encoding='utf-8'))
    except (OSError, ValueError):
        return '1', None
    if type(cfg) is not dict:
        return '1', None
    ativo = cfg.get('stake_usd')
    pend = cfg.get('stake_usd_pendente')
    return ((ativo if type(ativo) is str and _STAKE_RE.fullmatch(ativo)
             else '1'),
            (pend if type(pend) is str and _STAKE_RE.fullmatch(pend)
             else None))


def _stake_config_gravar(work_root, *, ativo=None, promover=None,
                         rejeitar=False):
    """Atomico: promover move pendente->stake_usd; rejeitar so limpa o
    pendente; ativo grava direto (uso do launcher/instalador)."""
    caminho = Path(work_root) / 'odt-config.json'
    try:
        cfg = json.loads(caminho.read_text(encoding='utf-8'))
        if type(cfg) is not dict:
            cfg = {}
    except (OSError, ValueError):
        cfg = {}
    if promover is not None:
        cfg['stake_usd'] = promover
        cfg.pop('stake_usd_pendente', None)
    if rejeitar:
        cfg.pop('stake_usd_pendente', None)
    if ativo is not None:
        cfg['stake_usd'] = ativo
    tmp = caminho.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(cfg, allow_nan=False, sort_keys=True),
                   encoding='utf-8')
    tmp.replace(caminho)


_LIM_DIA = 'limite_perda_diaria_usd'
_LIM_SES = 'limite_perda_sessao_usd'
_AVISO_LIMITE = 'limite de perda menor que 1 entrada'


def _limites_cfg_ler(work_root):
    """item 9: odt-config.json como dict ({} se ausente/invalido). NUNCA lanca."""
    try:
        cfg = json.loads((Path(work_root) / 'odt-config.json').read_text(
            encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return cfg if type(cfg) is dict else {}


def _limite_texto_valido(valor):
    if type(valor) is not str or not _STAKE_RE.fullmatch(valor):
        return False
    try:
        return parse_limite_usd(valor) > 0
    except Exception:
        return False

def _limites_config_gravar(work_root, chave, *, promover=None, limpar=False):
    """item 9: atomico (.json.tmp + replace). Rele o arquivo logo antes de
    gravar e mexe SO na chave do limite; o pendente sai sempre."""
    caminho = Path(work_root) / 'odt-config.json'
    cfg = _limites_cfg_ler(work_root)
    if promover is not None:
        cfg[chave] = promover
    if limpar:
        cfg.pop(chave, None)
    cfg.pop(chave + '_pendente', None)
    tmp = caminho.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(cfg, allow_nan=False, sort_keys=True),
                   encoding='utf-8')
    tmp.replace(caminho)


def _cfg_com_limites(cfg, ses, dia):
    """item 9: ForexCfg NOVO (frozen, nunca muta) com os avisos recalculados."""
    avisos = tuple(a for a in cfg.avisos if a != _AVISO_LIMITE) + avisos_limites(
        cfg.stake_usd, ses, dia)
    return dataclasses.replace(cfg, limite_perda_sessao_usd=ses,
                               limite_perda_diaria_usd=dia, avisos=avisos)

def _forex_cfg_com_ativos(cfg, work_root):
    """item 9 (D1): o limite ATIVO do odt-config.json vence o env; o env vale
    sem chave ativa. Valor do arquivo que conflita com limite do OUTRO tipo no
    env e IGNORADO (+ alerta). Sem work_root = cfg inalterado."""
    if work_root is None:
        return cfg
    arq = _limites_cfg_ler(work_root)
    atual = {_LIM_DIA: cfg.limite_perda_diaria_usd,
             _LIM_SES: cfg.limite_perda_sessao_usd}
    mudou = False
    for chave, outra in ((_LIM_DIA, _LIM_SES), (_LIM_SES, _LIM_DIA)):
        valor = arq.get(chave)
        if not _limite_texto_valido(valor):
            continue
        if atual[outra] is not None:
            _alerta_stake(work_root, 'limite de perda do arquivo ignorado '
                          '(exclusividade com o limite do ambiente): '
                          + chave, role='limit_watch')
            continue
        atual[chave] = parse_limite_usd(valor)
        mudou = True
    if not mudou:
        return cfg
    return _cfg_com_limites(cfg, atual[_LIM_SES], atual[_LIM_DIA])

def _aplica_limites_pendentes(work_root, risk, *, real_conta, alerta):
    """item 9: valida e promove limites de perda pendentes do painel.
    Limpezas ('') primeiro. Recusa = so tira o pendente + alerta. Aplica
    trocando risk.forex_cfg por um ForexCfg NOVO. Devolve [(chave, resultado]]."""
    arq = _limites_cfg_ler(work_root)
    origem = arq.get('origem')
    chaves = [c for c in (_LIM_DIA, _LIM_SES) if (c + '_pendente') in arq]
    chaves.sort(key=lambda c: arq[c + '_pendente'] != '')
    saida = []
    for chave in chaves:
        pend = arq[chave + '_pendente']
        outra = _LIM_SES if chave == _LIM_DIA else _LIM_DIA
        motivo = None
        if pend != '' and not _limite_texto_valido(pend):
            motivo = 'formato'
        elif real_conta and origem != 'humano':
            motivo = 'real_sem_humano'
        elif pend != '' and getattr(risk.forex_cfg, outra) is not None:
            motivo = 'exclusividade'
        if motivo is not None:
            _limites_config_gravar(work_root, chave)
            alerta(work_root, 'limite de perda recusado (' + motivo + '): ' + chave)
            saida.append((chave, 'recusado_' + motivo))
            continue
        atual = risk.forex_cfg
        novo = None if pend == '' else parse_limite_usd(pend)
        dia = novo if chave == _LIM_DIA else atual.limite_perda_diaria_usd
        ses = novo if chave == _LIM_SES else atual.limite_perda_sessao_usd
        risk.forex_cfg = _cfg_com_limites(atual, ses, dia)
        if pend == '':
            _limites_config_gravar(work_root, chave, limpar=True)
            alerta(work_root, 'limite de perda desligado: ' + chave)
            saida.append((chave, 'limpo'))
        else:
            _limites_config_gravar(work_root, chave, promover=pend)
            alerta(work_root, 'limite de perda atualizado: ' + chave + ' ' + pend)
            saida.append((chave, 'aplicado'))
    return saida


def _derive_local_key(pin):
    """Chave local ESTAVEL derivada do PIN (HMAC de dominio fixo). Mesma
    conta -> mesma chave em qualquer subida; conta diferente -> chave
    diferente. Unidirecional: o PIN nunca e persistido."""
    if type(pin) is not str or not pin:
        raise ValueError('pin_required')
    return hmac.new(b'omnidayt-demo-local-key-v1', ('deriv:demo:' + pin).encode(),
                    hashlib.sha256).digest()


def _sanitize_exc(exc, *, roots=()):
    """Traceback sanitizado: classe, arquivo:linha do frame mais interno,
    errno/winerror e caminho RELATIVO do arquivo do erro. Nunca mensagem
    livre da excecao (pode carregar segredo, token ou dado de conta)."""
    import traceback as _tb
    frames = _tb.extract_tb(exc.__traceback__) if exc.__traceback__ else []

    def _rel(p):
        if not isinstance(p, str) or not p:
            return None
        try:
            ap = os.path.abspath(p)
            for root in roots:
                rp = os.path.abspath(str(root))
                if ap == rp or ap.startswith(rp + os.sep):
                    return os.path.relpath(ap, rp)
        except Exception:
            pass
        return os.path.basename(p)

    diag = {'exception': type(exc).__name__}
    if frames:
        site = _rel(frames[-1].filename)
        if site:
            diag['site'] = site + ':' + str(frames[-1].lineno)
    errno = getattr(exc, 'errno', None)
    if type(errno) is int:
        diag['errno'] = errno
    winerror = getattr(exc, 'winerror', None)
    if type(winerror) is int:
        diag['winerror'] = winerror
    path = _rel(getattr(exc, 'filename2', None) or getattr(exc, 'filename', None))
    if path:
        diag['path'] = path
    return diag


class _RefusalAggregator:
    """Dedupe com contagem exata: agrega recusas repetidas e persiste no
    maximo 1 lote a cada 5s. PermissionError na persistencia NAO derruba o
    ciclo: as contagens seguem em memoria (record contabiliza antes de
    persistir) e o relatorio marca persist_degraded."""
    FLUSH_INTERVAL_S = 5

    def __init__(self, inner, *, monotonic):
        self._inner = inner
        self._monotonic = monotonic
        self._pending = {}
        self._last_flush = None
        self.persist_degraded = False

    def record(self, *, reason):
        self._pending[reason] = self._pending.get(reason, 0) + 1
        now = self._monotonic()
        if (self._last_flush is None
                or now - self._last_flush >= self.FLUSH_INTERVAL_S):
            self.flush()

    def flush(self):
        self._last_flush = self._monotonic()
        pending, self._pending = self._pending, {}
        for reason in sorted(pending):
            try:
                self._inner.record_batch(reason=reason, times=pending[reason])
            except PermissionError:
                self.persist_degraded = True

    def total(self):
        return self._inner.total() + sum(self._pending.values())

    def summary(self):
        merged = self._inner.summary()
        for reason, n in self._pending.items():
            merged[reason] = merged.get(reason, 0) + n
        return {k: merged[k] for k in sorted(merged)}

    @property
    def authority(self):
        return 'none'



def _windows_token(service, username):
    async def provider():
        from keyring.backends.Windows import WinVaultKeyring
        return WinVaultKeyring().get_password(service, username)
    return provider


def _http_client():
    import ssl
    import httpx
    return httpx.AsyncClient(verify=ssl.create_default_context(), trust_env=False,
                             follow_redirects=False, timeout=10)


# v22m2f4: motivos de close que sao do PROPRIO cliente (websockets
# keepalive) — seguros de logar; qualquer outro vira so comprimento.
_CLOSE_REASONS_CONHECIDOS = frozenset({'keepalive ping timeout'})


def _sanitize_pump_error(exc, phase, symbol, feeds, *, pong_s=None,
                        pingpong=None, tick_gap_s=None):
    # Diagnostico SANITIZADO: classe da excecao, fase, codigos de close/HTTP,
    # simbolo e razoes internas do feed. NUNCA URL, token, corpo de frame ou
    # texto livre de excecao de rede (pode ecoar dado privado do servidor).
    info = dict(exception=type(exc).__name__, phase=phase)
    if type(symbol) is str and (symbol in PAIRS
                                or symbol in SYNTHETIC_SYMBOLS):
        info['symbol'] = symbol
    # f9t (Driver 09:31, teste 5 09:24:41): websockets 17 deprecou
    # exc.code/.reason (propriedades com warning que retornam IntEnum
    # CloseCode) — o guard 'type(code) is int' REJEITAVA o IntEnum e o
    # close_code sumia do JSON final. Le rcvd/sent PRIMEIRO e aceita
    # IntEnum (isinstance), gravando int puro.
    code = None
    reason = None
    for _frame in (getattr(exc, 'rcvd', None), getattr(exc, 'sent', None)):
        if _frame is not None:
            code = getattr(_frame, 'code', None)
            reason = getattr(_frame, 'reason', None)
            break
    if code is None:
        code = getattr(exc, 'code', None)
    if reason is None:
        reason = getattr(exc, 'reason', None)
    if isinstance(code, int) and not isinstance(code, bool):
        info['close_code'] = int(code)
    response = getattr(exc, 'response', None)
    status = getattr(response, 'status_code', None)
    if type(status) is int and not isinstance(status, bool):
        info['http_status'] = status
    stopped = {s: f.stopped_reason for s, f in feeds.items()
               if getattr(f, 'stopped_reason', None)}
    if stopped:
        info['feed_stopped'] = stopped
    # v22m2f3 (decisão registrada): RESUMO do ultimo frame da Deriv por feed
    # antes do silencio/falha (campos de protocolo apenas; sem payload).
    last = {s: f.last_frame for s, f in feeds.items()
            if getattr(f, 'last_frame', None)}
    if last:
        info['last_frames'] = last
    # v22m2f4 (decisão registrada item 3): close REASON do WebSocket SOMENTE
    # quando e um motivo de protocolo conhecido (distingue morte por
    # keepalive ping timeout); texto livre do servidor NUNCA vaza, so o
    # comprimento (regra legada test_aceite1_fixes_driver).
    if type(reason) is str and reason:
        if reason in _CLOSE_REASONS_CONHECIDOS:
            info['close_reason'] = reason
        else:
            info['close_reason_len'] = len(reason)
    if type(pong_s) in (int, float) and not isinstance(pong_s, bool) \
            and math.isfinite(pong_s):
        info['last_pong_rtt_s'] = round(float(pong_s), 3)
    # f9t (decisão registrada item 2): contagem de pings enviados/pongs
    # recebidos da conexao (_ContaPingPongConnection) e gap do ultimo
    # tick no momento da falha.
    if pingpong is not None:
        _p, _g = pingpong
        if type(_p) is int and not isinstance(_p, bool) and _p >= 0:
            info['pings_enviados'] = _p
        if type(_g) is int and not isinstance(_g, bool) and _g >= 0:
            info['pongs_recebidos'] = _g
    if type(tick_gap_s) in (int, float) and not isinstance(tick_gap_s, bool) \
            and math.isfinite(tick_gap_s):
        info['tick_gap_s'] = round(float(tick_gap_s), 3)
    # v22m2f4 (decisão registrada item 2): evento resubscribe por feed.
    resub = {s: f.last_resubscribe for s, f in feeds.items()
             if getattr(f, 'last_resubscribe', None)}
    if resub:
        info['feed_resubscribe'] = resub
    # v22m2f6 (decisão registrada): gap de tick por reconexao + duplicados
    # bloqueados — a revisao da (b) confere o ciclo cortado sem tick
    # repetido e sem lacuna escondida.
    gaps = {s: f.last_gap for s, f in feeds.items()
            if getattr(f, 'last_gap', None)}
    if gaps:
        info['feed_gaps'] = gaps
    dups = {s: f.dups_blocked for s, f in feeds.items()
            if getattr(f, 'dups_blocked', 0)}
    if dups:
        info['feed_dups_blocked'] = dups
    return info


def _msg_curta_deriv(msg, limite=80):
    """v22x37g (decisão registrada, log-only): message de erro da Deriv, curta e
    REDIGIDA: sem URL, sem sequencias longas (token/chave), 80 chars."""
    try:
        import re as _re
        t = ' '.join(str(msg).split())
        t = _re.sub(r"https?://\S+", "<url>", t)
        t = _re.sub(r"[A-Za-z0-9_\-]{24,}", "<red>", t)
        return t[:limite]
    except Exception:
        return ''


FEED_DIAG_PERIODICO_S = 300


def _snapshot_diag_feed(diag, feeds, agora_mono):
    """v22x37h (decisão registrada, log-only): retrato do diag VIVO do feed,
    sem exigir queda. So contadores numericos do heartbeat de API, idade
    por par parado e frames/bytes. NUNCA payload nem str(exc)."""
    info = {}
    try:
        for _k in ('api_ping_enviados', 'api_pong_ok',
                   'api_ultimo_pong_epoch', 'api_error_total',
                   'snapshot_retry_total'):
            _v = (diag or {}).get(_k)
            if type(_v) in (int, float) and not isinstance(_v, bool):
                info[_k] = _v
        info.update(_diag_pares_feed(feeds, agora_mono))
    except Exception:
        return {}
    return info


async def _feed_diag_periodico(feeds, stop_flag, *, monotonic, sleep,
                               log_cycle, diag, intervalo_s=None):
    """v22x37h: a cada intervalo (5 min) grava no cycle-log o retrato
    do feed, mesmo em sessao saudavel sem reconexao. Somente leitura."""
    _iv = FEED_DIAG_PERIODICO_S if intervalo_s is None else intervalo_s
    try:
        while not stop_flag.get('stop'):
            await _sleep_fatiado(_iv, stop_flag, sleep)
            if stop_flag.get('stop'):
                break
            _snap = _snapshot_diag_feed(diag, feeds, monotonic())
            if _snap:
                log_cycle(approved=False, gate_reason='feed_diag_periodico',
                          **_snap)
    except asyncio.CancelledError:
        raise
    except Exception:
        return


def _diag_pares_feed(feeds, agora_mono, stale_s=20.0):
    """v22x37f (decisão registrada, log-only): idade do ultimo tick por par
    PARADO (> stale_s) e totais de frames/bytes da conexao no instante da
    falha. Mostra a escada de pares mortos antes do watchdog global.
    So numeros e simbolos (PAIRS/SINTETICOS); NUNCA payload."""
    info = {}
    try:
        idade = {}
        frames = 0
        nbytes = 0
        for _s, _f in (feeds or {}).items():
            if type(_s) is not str or not (_s in PAIRS
                                           or _s in SYNTHETIC_SYMBOLS
                                           or _s.startswith('frx')):
                continue
            _fr = getattr(_f, 'frames', 0)
            _by = getattr(_f, 'bytes', 0)
            if type(_fr) is int and not isinstance(_fr, bool):
                frames += _fr
            if type(_by) is int and not isinstance(_by, bool):
                nbytes += _by
            _lm = getattr(_f, 'last_mono', None)
            if type(_lm) in (int, float) and not isinstance(_lm, bool):
                _age = agora_mono - _lm
                if math.isfinite(_age) and _age > stale_s:
                    idade[_s] = round(float(_age), 1)
            else:
                idade[_s] = None
        if idade:
            info['feed_idade_pares'] = idade
        info['feed_conn_frames'] = frames
        info['feed_conn_bytes'] = nbytes
    except Exception:
        return {}
    return info


def _diag_socket_feed(ws):
    """f9x (decisão registrada): estado/close do socket do feed no caminho
    de SILENCIO de ticks (o supervisor cancela a tentativa com o socket
    possivelmente ABERTO e mudo). Sanitizado como _sanitize_pump_error:
    so estado, codigo numerico e razao de protocolo conhecida (texto
    livre vira comprimento). NUNCA payload."""
    info = {}
    _st = getattr(ws, 'state', None)
    _nome = getattr(_st, 'name', None)
    if type(_nome) is str and _nome:
        info['feed_socket_state'] = _nome.lower()
    code = None
    reason = None
    for _frame in (getattr(ws, 'close_rcvd', None),
                   getattr(ws, 'close_sent', None),
                   getattr(ws, 'rcvd', None),
                   getattr(ws, 'sent', None)):
        if _frame is not None:
            code = getattr(_frame, 'code', None)
            reason = getattr(_frame, 'reason', None)
            break
    if code is None:
        code = getattr(ws, 'close_code', None)
    if reason is None:
        reason = getattr(ws, 'close_reason', None)
    if isinstance(code, int) and not isinstance(code, bool):
        info['close_code'] = int(code)
    if type(reason) is str and reason:
        if reason in _CLOSE_REASONS_CONHECIDOS:
            info['close_reason'] = reason
        else:
            info['close_reason_len'] = len(reason)
    return info


def _feeds_stop_diag(feeds):
    """v22x36k diag (assistente): os feeds com Stop (stopped_reason),
    a requisicao de subscribe (msg_type/req_id) e a resposta crua que
    causou o Stop - a causa PROVADA, nao a suposta. Sanitizado: so symbol,
    reason, chaves da requisicao e o resumo do frame. NUNCA payload de tick."""
    out = []
    for sym, f in (feeds or {}).items():
        if not getattr(f, 'stopped_reason', None):
            continue
        item = {'symbol': sym, 'stopped_reason': f.stopped_reason}
        reqs = getattr(f, 'last_subscribe_requests', None)
        if reqs:
            item['subscribe_requests'] = [
                {k: v for k, v in r.items()
                 if k in ('ticks_history', 'ticks', 'subscribe', 'req_id',
                          'symbol', 'style', 'count', 'granularity', 'end',
                          'start', 'adjust_start_time')}
                for r in reqs if type(r) is dict]
        resp = getattr(f, 'last_stop_response', None)
        if resp is not None:
            item['stop_response'] = resp
        out.append(item)
    return out


async def _feed_pump(feeds, stop_flag, connect=None, *, monotonic=time.monotonic,
                     utc=time.time, refresh_s=CANDLE_REFRESH_S, poll_s=RECV_POLL_S,
                     diag=None, close_sync_s=CANDLE_CLOSE_SYNC_S,
                     pre_entry_refresh_s=PRE_ENTRY_REFRESH_S,
                     ping_interval=None, ping_timeout=None,
                     api_ping_s=None, api_pong_timeout_s=None,
                     borda_fn=None, reconecta_antes_borda_s=None,
                     borda_estado=None, ws_url=None,
                     subscribe_lote=None, subscribe_lote_s=None,
                     subscribe_jitter_s=None, sleep=None, rng=None):
    from websockets.asyncio.client import connect as _connect
    connect = connect or _connect
    sleep = sleep or asyncio.sleep
    import random as _random
    _rng = rng if rng is not None else _random
    # v22x36zp (decisão registrada): pacing da rajada de subscribe.
    # None = rajada legada byte-identica; validacao fail-fast no resto.
    if subscribe_lote is not None and (
            type(subscribe_lote) is not int or subscribe_lote <= 0
            or type(subscribe_lote_s) not in (int, float)
            or isinstance(subscribe_lote_s, bool)
            or subscribe_lote_s <= 0
            or type(subscribe_jitter_s) not in (int, float)
            or isinstance(subscribe_jitter_s, bool)
            or subscribe_jitter_s < 0):
        raise ValueError('subscribe pacing invalido')
    # v22x36zo (decisão registrada): endpoint injetavel para o smoke
    # discriminador; None = PUBLIC_OPTIONS_WS (legado byte-identico).
    url = PUBLIC_OPTIONS_WS if ws_url is None else ws_url
    # open_timeout 25 (nao 10): alinha com os caminhos publicos provados
    # (diagnostico/pilot usam 25); 10s derrubava o pump em redes lentas.
    # v22m (decisão registrada): keepalive ADITIVO — ping_interval/
    # ping_timeout default None = comportamento legado byte-identico;
    # o runner passa 3/5 (fallback 10/5 se a Deriv derrubar por excesso)
    # para detectar conexao morta em ~5s em vez de so no timeout de recv.
    # v22x36f (decisão registrada): api_ping_s = heartbeat de NIVEL DE API
    # ({"ping":1}, req_id=5) a cada N s no laco de recv - o keepalive de
    # protocolo prova o SOCKET; so o pong da API prova que o servidor
    # atende requisicoes (padrao do incidente: CONNECTED e nada servido).
    # borda_fn + reconecta_antes_borda_s = troca proativa da conexao sadia
    # pouco antes da borda de entrada (uma por borda). Todos default None
    # = legado byte-identico.
    phase = 'connect'
    symbol = None
    try:
        async with connect(url, open_timeout=25, close_timeout=5,
                           max_size=262144, ping_interval=ping_interval,
                           ping_timeout=ping_timeout,
                           compression=None, proxy=None) as ws:
            try:
                # v15 : agenda de pregão PRIMEIRO, antes de qualquer dado
                # de mercado — trading_times (hoje + 3 dias UTC, cobre o fim de
                # semana) cruzado com active_symbols, com frescor (TTL 600s no
                # feed) e refresh a cada 300s ou na troca de dia UTC. Sem as
                # respostas (timeout bounded) segue sem agenda: fail-closed
                # (tolerancia e gap legitimo desligados, gates recusam).
                phase = 'schedule'
                # Verificacao por GERACAO (Driver v15): cada rodada de consulta usa
                # req_ids NOVOS e correlacionados; resposta de geracao velha nao se
                # mistura com a nova; os feeds so recebem a aplicacao ATOMICA de
                # agenda-do-dia + active_symbols da MESMA geracao, com o frescor da
                # prova mais velha das duas fontes. Durante a janela do refresh a
                # prova ANTERIOR continua valendo ate o proprio TTL (registro:
                # candles intercalados na janela nao podem derrubar o pump); uma
                # geracao incompleta expira sozinha pelo TTL (fail-closed).
                sched = {'gen': 0, 'tt': {}, 'active': None, 'days': {},
                         'active_rid': None, 'requested_at': None, 'base_day': None}

                async def send_schedule():
                    sched['gen'] += 1
                    gen = sched['gen']
                    base_day = datetime.fromtimestamp(utc(), timezone.utc).date()
                    sched['base_day'] = base_day
                    sched['days'] = {}
                    sched['tt'] = {}
                    sched['active'] = None
                    for i in range(4):
                        rid = gen * 16 + i
                        day = (base_day - timedelta(days=i)).isoformat()
                        sched['days'][rid] = day
                        await ws.send(json.dumps(dict(trading_times=day, req_id=rid),
                                                 allow_nan=False))
                    sched['active_rid'] = gen * 16 + 4
                    await ws.send(json.dumps(
                        dict(active_symbols='brief', req_id=sched['active_rid']),
                        allow_nan=False))
                    sched['requested_at'] = utc()

                def apply_schedule():
                    # Atomico por geracao: sem agenda DO DIA ou sem active da mesma
                    # geracao, nada aplica (a prova velha ja foi invalidada).
                    active = sched['active']
                    if active is None or active['gen'] != sched['gen']:
                        return
                    today = sched['base_day'].isoformat()
                    for sym, feed in feeds.items():
                        tt = sched['tt'].get(sym)
                        if (tt is None or tt['gen'] != sched['gen']
                                or not any(d == today for d, _iv in tt['days'])):
                            continue
                        try:
                            feed.apply_market_schedule(
                                days=tt['days'],
                                active_open=active['map'].get(sym),
                                now_epoch=min(tt['at'], active['at']))
                        except Exception:
                            pass  # agenda ruim = nao verificada (fail-closed)

                def handle_schedule_message(data):
                    if data.get('msg_type') == 'trading_times':
                        if data.get('req_id') not in sched['days']:
                            return False  # geracao velha/fora do pedido: ignorar
                        for sym, dv in parse_trading_times_day(
                                data, expected=sched['days']).items():
                            entry = sched['tt'].setdefault(
                                sym, {'gen': sched['gen'], 'days': [], 'at': utc()})
                            entry['days'].append(dv)
                        apply_schedule()
                        return True
                    if data.get('msg_type') == 'active_symbols':
                        if data.get('req_id') != sched['active_rid']:
                            return False
                        parsed = parse_active_symbols(data, req_id=sched['active_rid'])
                        if parsed:
                            sched['active'] = {'gen': sched['gen'], 'map': parsed,
                                               'at': utc()}
                        apply_schedule()
                        return True
                    return False

                await send_schedule()
                # Referencia de relogio do servidor VALIDADA ANTES das
                # assinaturas (Driver, delta tick_age v2): o pedido `time` entra
                # no handshake; as assinaturas SO sao enviadas depois da
                # resposta validada (sem await/barreira, um tick adiantado com
                # offset None manteria a queda original). Timeout = fail-closed
                # (ValueError, fase 'subscribe'); cancelamento propaga.
                await ws.send(json.dumps(public_time_request(), allow_nan=False))
                pending = set(sched['days']) | {sched['active_rid']}
                time_ok = False
                schedule_deadline = monotonic() + 10
                # Do-while: ao menos UMA drenagem acontece antes de avaliar o
                # prazo (relógios de teste podem avançar em saltos maiores que a
                # janela inteira); o fail-closed sem resposta de time se mantém.
                first_drain = True
                while True:
                    if not first_drain and ((not pending and time_ok)
                                            or stop_flag['stop']
                                            or monotonic() >= schedule_deadline):
                        break
                    first_drain = False
                    try:
                        raw = await asyncio.wait_for(
                            ws.recv(), max(0.1, schedule_deadline - monotonic()))
                    except asyncio.TimeoutError:
                        break
                    try:
                        data = json.loads(raw)
                    except ValueError:
                        continue
                    if type(data) is not dict:
                        continue
                    rid = data.get('req_id')
                    if data.get('msg_type') == 'time' and rid == 4:
                        # Valida correlacao/identidade e mede o offset em TODOS
                        # os feeds (mesmo relogio local); resposta invalida =
                        # StreamStopped (fail-closed) antes de qualquer assinatura.
                        for f in feeds.values():
                            f.ingest_time(raw, received_epoch=utc())
                        time_ok = True
                        continue
                    if handle_schedule_message(data):
                        pending.discard(rid)
                        continue
                    if data.get('msg_type') not in ('trading_times', 'active_symbols'):
                        # Nada alem de agenda+time pode chegar no handshake:
                        # frame fora de ordem (ex.: tick antes de assinatura) =
                        # violacao de protocolo, fail-closed.
                        raise ValueError('handshake_unexpected_frame:' + str(data.get('msg_type')))
                if stop_flag['stop']:
                    return
                if not time_ok:
                    raise ValueError('server_time_handshake')
                phase = 'subscribe'
                total_envios = 2 * len(feeds)
                enviados = 0
                for feed in feeds.values():
                    candle_req, tick_req = feed.requests()
                    await ws.send(json.dumps(candle_req, allow_nan=False))
                    await ws.send(json.dumps(tick_req, allow_nan=False))
                    enviados += 2
                    # v22x36zp: pausa com jitter ENTRE lotes (nunca apos
                    # o ultimo envio); None = rajada legada de uma vez.
                    if (subscribe_lote is not None
                            and enviados % subscribe_lote == 0
                            and enviados < total_envios):
                        await sleep(subscribe_lote_s
                                    + _rng.uniform(0, subscribe_jitter_s))
                last_refresh = monotonic()
                # Refresh sincronizado com o FECHAMENTO (Driver 17:15, opcao A): um
                # refresh logo apos cada minuto cheio (close+2s) faz o ultimo candle
                # fechado ter idade pequena de verdade — e o que o binder de
                # reserva/dispatch mede (candle_asof<=60s); com a cadencia de 30s
                # por fase, a barra fechada tinha 60-90s na borda e o binder
                # recusava ~metade das janelas. Um refresh extra 3s antes de cada
                # janela de entrada (multiplos de 900s) cobre o momento da decisao.
                # A cadencia de 30s segue para a metrica de canal (recebimento<=60s).
                next_close = (int(utc()) // 60) * 60 + 60 + close_sync_s
                next_pre_entry = ((int(utc()) // DURATION_S) * DURATION_S
                                  + DURATION_S - pre_entry_refresh_s)
                while next_pre_entry <= utc():
                    next_pre_entry += DURATION_S
                # Retentativa do refresh pos-fechamento (achado 4 do Driver na
                # v13): o broker real as vezes repete a barra ANTERIOR no refresh
                # de close+2s; sem retentativa a barra nova so chegaria na
                # cadencia de 30s e o dispatch na borda falharia. Bounded: poucas
                # tentativas, e o runner falha fechado se a barra nao chegar.
                close_target = None
                close_retry_at = None
                close_retries = 0
                # v22x36f: estado do heartbeat de API e da troca proativa
                # pre-borda (so usados com os params v22x36f ligados).
                # borda_estado (dict injetado) PERSISTE a marca da ultima
                # borda trocada ENTRE tentativas do supervisor - sem ela
                # cada pump novo religaria e derrubaria de novo na mesma
                # borda (churn edge-60s..borda).
                api_ping_proximo = (monotonic() + api_ping_s
                                    if api_ping_s is not None else None)
                api_ping_pendente = None
                # O handshake validado (time+agenda) vale como 1a prova
                # de servidor atendendo; cada pong req_id=5 a renova.
                ultimo_pong_mono = monotonic()
                borda_ja_trocada = (borda_estado.get('ultima')
                                    if borda_estado is not None else None)
                if api_ping_s is not None and diag is not None:
                    diag['api_ping_enviados'] = 0
                    diag['api_pong_ok'] = 0
                phase = 'recv'
                while not stop_flag['stop']:
                    try:
                        raw = await asyncio.wait_for(ws.recv(), poll_s)
                    except asyncio.TimeoutError:
                        raw = None
                    # Agenda: refresh a cada 300s ou na troca de dia UTC (TTL de
                    # confianca 600s no feed; Driver v15).
                    now_u = utc()
                    if api_ping_s is not None:
                        # v22x36f: pong do ping ANTERIOR alem do prazo =
                        # servidor mudo (nao atende a API) - derruba a
                        # tentativa para o reconnect supervisionado. A
                        # verificacao roda em TODA iteracao (nao so na
                        # hora do proximo ping) e um ping pendente NUNCA
                        # e sobrescrito por outro envio.
                        if (api_ping_pendente is not None
                                and monotonic() - api_ping_pendente > (
                                    api_pong_timeout_s
                                    if api_pong_timeout_s is not None
                                    else api_ping_s)):
                            raise _FeedApiPongAusente('api_pong_ausente')
                        if monotonic() >= api_ping_proximo:
                            if api_ping_pendente is None:
                                await ws.send(json.dumps(
                                    dict(ping=1, req_id=5),
                                    allow_nan=False))
                                api_ping_pendente = monotonic()
                                if diag is not None:
                                    diag['api_ping_enviados'] = diag.get(
                                        'api_ping_enviados', 0) + 1
                            api_ping_proximo = monotonic() + api_ping_s
                    if (borda_fn is not None
                            and reconecta_antes_borda_s is not None):
                        # v22x36f ajuste (decisão registrada): a T-60s da
                        # borda faz CHECAGEM DE SAUDE e SO reconecta se
                        # FALHAR - derrubar conexao sadia cria risco de
                        # buraco justo na coleta. Saudavel = tick recente
                        # (<= FEED_BORDA_TICK_MAX_AGE_S) E, com o
                        # heartbeat ligado, pong/handshake recente
                        # (<= 2*api_ping_s). A marca da borda vale para
                        # os DOIS desfechos (UMA checagem por borda, sem
                        # churn entre tentativas do supervisor).
                        try:
                            _borda = borda_fn()
                        except Exception:
                            _borda = None
                        if (type(_borda) in (int, float)
                                and not isinstance(_borda, bool)
                                and _borda != borda_ja_trocada):
                            _ate_borda = _borda - now_u
                            if 0 < _ate_borda <= reconecta_antes_borda_s:
                                borda_ja_trocada = _borda
                                if borda_estado is not None:
                                    borda_estado['ultima'] = _borda
                                _ultimos = [
                                    getattr(_f, 'last_mono', None)
                                    for _f in feeds.values()]
                                _ultimos = [
                                    _x for _x in _ultimos
                                    if type(_x) in (int, float)
                                    and not isinstance(_x, bool)]
                                _tick_idade = (monotonic() - max(_ultimos)
                                               if _ultimos else None)
                                _pong_idade = (
                                    monotonic() - ultimo_pong_mono
                                    if api_ping_s is not None else 0.0)
                                _sadia = (
                                    _tick_idade is not None
                                    and _tick_idade
                                    <= FEED_BORDA_TICK_MAX_AGE_S
                                    and _pong_idade
                                    <= 2 * (api_ping_s or 0))
                                if diag is not None:
                                    diag['borda_saude_tick_idade_s'] = (
                                        _tick_idade)
                                    diag['borda_saude_pong_idade_s'] = (
                                        _pong_idade)
                                    diag['borda_saude_ok'] = bool(_sadia)
                                if not _sadia:
                                    raise _FeedReconexaoProativa(
                                        'pre_borda')
                    if (sched['requested_at'] is None
                            or now_u - sched['requested_at'] >= 300
                            or datetime.fromtimestamp(now_u, timezone.utc).date() != sched['base_day']):
                        await send_schedule()
                    # Candles sao one-shot (sem subscribe): sem refresh periodico o
                    # ultimo candle fechado envelhece e o snapshot morre em ~1 min.
                    due = False
                    if monotonic() - last_refresh >= refresh_s:
                        last_refresh = monotonic()
                        due = True
                    if now_u >= next_close:
                        while next_close <= now_u:
                            next_close += 60
                        due = True
                        close_target = (int(now_u - close_sync_s) // 60) * 60
                        close_retry_at = now_u + CLOSE_SYNC_RETRY_S
                        close_retries = CLOSE_SYNC_MAX_RETRIES
                    if (close_target is not None and close_retry_at is not None
                            and now_u >= close_retry_at):
                        # A barra do fechamento alvo ja chegou em TODOS os feeds?
                        fresh = True
                        for feed in feeds.values():
                            batch = getattr(feed, 'batch', None)
                            last = batch.closed[-1] if batch is not None and batch.closed else None
                            if last is None or int(last.epoch) + int(last.granularity_s) < close_target:
                                fresh = False
                                break
                        if fresh or close_retries <= 0:
                            close_target = None
                            close_retry_at = None
                        else:
                            close_retries -= 1
                            close_retry_at = now_u + CLOSE_SYNC_RETRY_S
                            due = True
                    if now_u >= next_pre_entry:
                        while next_pre_entry <= now_u:
                            next_pre_entry += DURATION_S
                        due = True
                    if due:
                        phase = 'subscribe'
                        # Re-medir o offset do servidor junto do refresh (o PC
                        # pode derivar de novo — o dono/assistente).
                        await ws.send(json.dumps(public_time_request(), allow_nan=False))
                        for feed in feeds.values():
                            if stop_flag['stop']:
                                return
                            candle_req, _tick_req = feed.requests()
                            await ws.send(json.dumps(candle_req, allow_nan=False))
                        phase = 'recv'
                    if raw is None:
                        continue
                    try:
                        data = json.loads(raw)
                    except ValueError:
                        continue
                    if type(data) is not dict:
                        continue
                    if data.get('error') is not None:
                        # v22x36f (Driver 11:43): frames de erro da API
                        # eram engolidos AQUI sem registro - o motivo da
                        # queda nao aparecia em lugar nenhum. Sanitizado
                        # (codigo + msg_type, NUNCA texto livre), contagem
                        # no diag; o fluxo segue como antes (continue).
                        _mercado_fechado_registra(data, feeds)
                        if diag is not None:
                            _err = data.get('error')
                            diag['api_error_total'] = diag.get(
                                'api_error_total', 0) + 1
                            if type(_err) is dict:
                                diag['api_error_ultimo'] = dict(
                                    code=str(_err.get('code')),
                                    msg_type=str(data.get('msg_type')))
                                # v22x37g: message curta redigida da Deriv
                                # (chave separada: api_error_ultimo fica
                                # byte-identico).
                                diag['api_error_msg_ultimo'] = \
                                    _msg_curta_deriv(_err.get('message'))
                        continue
                    if handle_schedule_message(data):
                        continue
                    if data.get('ping') == 'pong':
                        # v22x36f: pong do heartbeat de API. So o req_id=5
                        # (o nosso) limpa o pendente; pong de outro req_id
                        # nao vale como prova do heartbeat v22x36f.
                        if data.get('req_id') == 5:
                            api_ping_pendente = None
                            ultimo_pong_mono = monotonic()
                            if diag is not None:
                                diag['api_pong_ok'] = diag.get(
                                    'api_pong_ok', 0) + 1
                                diag['api_ultimo_pong_epoch'] = utc()
                        continue
                    kind = data.get('msg_type')
                    if kind == 'time':
                        # Referencia de relogio do servidor: vale para todos os
                        # feeds (mesmo relogio local, mesma conexao publica).
                        for f in feeds.values():
                            f.ingest_time(raw, received_epoch=utc())
                        continue
                    echo = data.get('echo_req')
                    symbol = (data.get('tick', {}).get('symbol') if kind == 'tick'
                              else echo.get('ticks_history') if type(echo) is dict else None)
                    if type(symbol) is not str or symbol not in feeds:
                        continue
                    if stop_flag['stop']:
                        return
                    now = utc()
                    mono = monotonic()
                    phase = 'parse'
                    if kind == 'tick':
                        feeds[symbol].ingest_tick(raw, received_epoch=now, monotonic_now=mono)
                    elif kind == 'candles':
                        # parse_candles exige receipt tz-aware; epoch cru e recusado.
                        try:
                            feeds[symbol].ingest_candles(
                                data,
                                datetime.fromtimestamp(now, timezone.utc))
                        except ValueError:
                            # v22x37h (decisão registrada): invalid_candles apos
                            # gap longo = UM retry do snapshot count=100 na
                            # MESMA conexao; segunda falha para igual.
                            _rq = feeds[symbol].retry_snapshot_unico()
                            if _rq is None:
                                raise
                            if diag is not None:
                                diag['snapshot_retry_total'] = diag.get(
                                    'snapshot_retry_total', 0) + 1
                            await ws.send(json.dumps(_rq, allow_nan=False))
                    phase = 'recv'
            except asyncio.CancelledError:
                if diag is not None:
                    # f9y (Driver ressalva 11:57): captura ANTES do
                    # cleanup do async with - depois do __aexit__ o
                    # socket ja mostra o close do PROPRIO encerramento
                    # (CLOSED/1011), nao o estado real no silencio
                    # (ABERTO e mudo). Sanitizado, sem payload.
                    diag.update(_diag_socket_feed(ws))
                    diag.update(_diag_pares_feed(feeds, monotonic()))
                raise

    except Exception as exc:
        if diag is not None:
            # v22x37f: o clear() apagava os contadores do heartbeat de
            # API; preserva so os numericos (log-only).
            _api_keep = {_k: diag[_k] for _k in (
                'api_ping_enviados', 'api_pong_ok',
                'api_ultimo_pong_epoch', 'feed_socket_state',
                'api_error_total', 'api_error_ultimo',
                'api_error_msg_ultimo', 'snapshot_retry_total')
                if _k in diag}
            diag.clear()
            diag.update(_api_keep)
            # v22m2f4 (decisão registrada item 3): RTT do ultimo pong, se a
            # conexao chegou a abrir (distingue morte por ping timeout).
            _ws = locals().get('ws')
            # f9t: contagens ping/pong (conexao contadora, aditiva) e
            # gap do ultimo tick; getattr com None = ausente como antes.
            _ultimos = [getattr(_f, 'last_mono', None) for _f in feeds.values()]
            _ultimos = [_x for _x in _ultimos
                        if type(_x) in (int, float)
                        and not isinstance(_x, bool)]
            _gap = (monotonic() - max(_ultimos)) if _ultimos else None
            diag.update(_sanitize_pump_error(
                exc, phase, symbol, feeds,
                pong_s=getattr(_ws, 'latency', None),
                pingpong=(getattr(_ws, 'pings_enviados', None),
                          getattr(_ws, 'pongs_recebidos', None)),
                tick_gap_s=_gap))
            diag.update(_diag_pares_feed(feeds, monotonic()))
        raise


def _conta_pingpong_connection_class():
    """f9t (decisão registrada item 2): ClientConnection que conta pings
    enviados e pongs recebidos. O keepalive da biblioteca chama o
    metodo PUBLICO ping(), entao a subclasse enxerga tudo sem mudar
    comportamento. Import lazzy: o modulo nao importa websockets fora
    do pump."""
    cache = getattr(_conta_pingpong_connection_class, '_cls', None)
    if cache is not None:
        return cache
    from websockets.asyncio.client import ClientConnection

    class _Conta(ClientConnection):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.pings_enviados = 0
            self.pongs_recebidos = 0

        async def ping(self, data=None):
            self.pings_enviados += 1
            fut = await super().ping(data)

            def _conta(_f):
                if not _f.cancelled() and _f.exception() is None:
                    self.pongs_recebidos += 1
            fut.add_done_callback(_conta)
            return fut

    _conta_pingpong_connection_class._cls = _Conta
    return _Conta


def _connect_contando():
    # f9t: connect da biblioteca com a conexao CONTADORA
    # (aditivo; so entra no caminho --feed-reconnect on)
    import functools
    from websockets.asyncio.client import connect as _connect_lib
    return functools.partial(
        _connect_lib,
        create_connection=_conta_pingpong_connection_class())


def _conta_tolerante_connection_class(tick_age_fn, *, tick_max_age_s=10.0):
    """v22x36b (decisão registrada): pong ausente com tick FRESCO (<=10s)
    NAO derruba a conexao nem fecha a entrada - o ping segue em
    paralelo (contado em pong_ausente_tolerado) e quem reconecta e o
    watchdog de tick. Tick velho (>10s) ou sem tick: falha normal
    (1011 keepalive ping timeout), igual a biblioteca. ADITIVO: so
    entra no caminho --feed-reconnect-infinito; a classe contadora
    (pino f9t) e o caminho 3/5 ficam byte-identicos."""
    base = _conta_pingpong_connection_class()

    class _ContaTolerante(base):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.pong_ausente_tolerado = 0

        async def keepalive(self):
            assert self.ping_interval is not None
            latency = 0.0
            try:
                while True:
                    await asyncio.sleep(self.ping_interval - latency)
                    pong_received = await self.ping()
                    if self.ping_timeout is not None:
                        try:
                            async with asyncio.timeout(self.ping_timeout):
                                latency = await pong_received
                        except asyncio.TimeoutError:
                            idade = tick_age_fn()
                            if (type(idade) in (int, float)
                                    and not isinstance(idade, bool)
                                    and idade <= tick_max_age_s):
                                # tick fresco: NAO derruba; o proximo
                                # ping ja e a verificacao em paralelo
                                self.pong_ausente_tolerado += 1
                                latency = 0.0
                                continue
                            from websockets.frames import CloseCode
                            async with self.send_context():
                                self.protocol.fail(
                                    CloseCode.INTERNAL_ERROR,
                                    'keepalive ping timeout')
                            raise AssertionError(
                                'send_context() should wait for '
                                'connection_lost()')
            except Exception:
                self.logger.error('keepalive ping failed', exc_info=True)

    return _ContaTolerante


def _connect_tolerante(feeds, *, monotonic=time.monotonic):
    """v22x36b (decisão registrada): connect do caminho infinito com a
    conexao TOLERANTE a pong ausente. A idade do tick e a MESMA
    leitura do diag do pump (last_mono dos feeds). ADITIVO."""
    import functools
    from websockets.asyncio.client import connect as _connect_lib

    def _idade_tick():
        ultimos = [getattr(f, 'last_mono', None) for f in feeds.values()]
        ultimos = [x for x in ultimos
                   if type(x) in (int, float) and not isinstance(x, bool)]
        return (monotonic() - max(ultimos)) if ultimos else None

    return functools.partial(
        _connect_lib,
        create_connection=_conta_tolerante_connection_class(_idade_tick))


class _ConnectIPv4Primeiro:
    """v22x34 (decisão registrada): o DNS do host resolve fe80::1
    (IPv6 local) e a conexao morre em timeout. Tenta AF_INET
    primeiro; SOMENTE falha de rede (OSError: gaierror, recusada,
    timeout) cai para o connect padrao (AF_UNSPEC, IPv6 incluso).
    TLS/SNI/Host inalterados - muda APENAS a familia de enderecos."""

    def __init__(self, connect_lib, uri, kw):
        self._connect_lib = connect_lib
        self._uri = uri
        self._kw = kw
        self._cm = None

    async def __aenter__(self):
        import socket as _socket
        try:
            self._cm = self._connect_lib(self._uri,
                                         family=_socket.AF_INET,
                                         **self._kw)
            return await self._cm.__aenter__()
        except OSError:
            self._cm = self._connect_lib(self._uri, **self._kw)
            return await self._cm.__aenter__()

    async def __aexit__(self, *exc):
        return await self._cm.__aexit__(*exc)


def _connect_ipv4_primeiro(connect):
    """v22x34 (decisão registrada): envolve o connect do feed com a
    tentativa IPv4-primeiro. ADITIVO: so no caminho que ja recebe o
    connect injetado (--feed-reconnect on); o pump cru segue
    byte-identico."""
    def _factory(uri, **kw):
        return _ConnectIPv4Primeiro(connect, uri, kw)
    return _factory


class _FeedTickSilence(TimeoutError):
    """v22m2f3 (decisão registrada): silencio de tick alem do watchdog com a
    conexao de pe. Recuperavel: derruba so a tentativa do pump para o
    reconnect com o MESMO backoff/limite de tempo; NUNCA cancelamento."""


class _FeedApiPongAusente(Exception):
    """v22x36f (decisão registrada): pong do heartbeat de API ({"ping":1},
    req_id=5) ausente alem do prazo - o socket pode estar de pe (keepalive
    de protocolo ok) mas o servidor NAO atende a API (padrao observado no
    incidente: CONNECTED e nada servido). Recuperavel: derruba so a
    tentativa do pump para o reconnect; NUNCA cancelamento."""


class _FeedReconexaoProativa(Exception):
    """v22x36f (decisão registrada): troca PROATIVA da conexao sadia pouco
    antes da borda de entrada - a reconexao refaz a assinatura de candles
    (backfill do historico no subscribe) e chega a borda com socket novo.
    Recuperavel: derruba so a tentativa do pump; NUNCA cancelamento."""


def _erro_rede_transitorio(exc):
    """v22x34 (decisão registrada): falha de REDE do feed e TRANSITORIA -
    reconexao infinita com backoff, NUNCA escalacao rc6/HALT so por
    rede. Cobre DNS (gaierror), conexao (ConnectionError), timeout,
    falha de handshake websocket e o silencio de ticks (socket zumbi,
    subclasse de TimeoutError). O que NAO e rede (bug, dado invalido)
    segue fail-closed pela escalacao original."""
    if isinstance(exc, OSError):
        return True
    try:
        from websockets.exceptions import WebSocketException
    except Exception:
        return False
    return isinstance(exc, WebSocketException)


async def _feed_pump_supervised(feeds, stop_flag, *, pump=None, policy=None,
                                max_attempts=3, monotonic=time.monotonic,
                                sleep=asyncio.sleep, diag=None,
                                pump_kwargs=None, max_total_s=None,
                                rng=None, watchdog_s=None,
                                watchdog_first_s=30.0,
                                estavel_s=60.0,
                                pre_reconnect=None,
                                on_reconnect=None,
                                dead_escalacao_s=None,
                                rate_limit_piso_s=None,
                                borda_fn=None, borda_margem_s=None,
                                espera_critica_s=None, par_stale_s=None):
    """v22m (decisão registrada, spec 18:17): reconexao EM PROCESSO do pump
    publico, sem derrubar o runner. O pump de UMA tentativa (_feed_pump,
    pinado, intacto) roda sob supervisao: falha de conexao -> backoff
    curto da ReconnectPolicy canonica (engine/deriv/reconexao.py) ->
    pump novo do zero (agenda/geracao/frescor recomecam no proprio
    pump). Esgotadas as tentativas: a excecao original sobe e o runner
    segue fail-closed como hoje (_pump_done -> stop_flag). Cancelamento
    (parada pedida) NUNCA vira retentativa: propaga na hora. Com
    keepalive 3/5 no connect, morte detectada em ~5s + backoff 1/2/4s:
    reconexao tipica <10s. ADITIVO: o runner so usa este caminho com a
    flag --feed-reconnect ligada; sem a flag, _start_pump segue com o
    pump cru."""
    from engine.deriv.reconexao import ReconnectPolicy, _causa_eh_cancel
    if rate_limit_piso_s is not None and (
            type(rate_limit_piso_s) not in (int, float)
            or isinstance(rate_limit_piso_s, bool)
            or rate_limit_piso_s <= 0):
        raise ValueError('rate_limit_piso_s invalido')
    pump = pump or _feed_pump
    policy = policy or ReconnectPolicy(base_delay=1.0, max_delay=4.0,
                                       max_attempts=max_attempts,
                                       max_total_s=max_total_s, rng=rng)
    kwargs = dict(pump_kwargs or {})
    tentativa = 0
    primeira_falha_mono = None
    episodio = 1
    # f9u/f9x (Driver revisao f9t; decisão registrada + 10:10:38 + 11:37:24):
    # 'estavel' = estavel_s de TICKS SAUDAVEIS: a janela comeca no 1o
    # tick apos a (re)conexao e qualquer gap de tick alem do limite do
    # watchdog ZERA a contagem (recomeca no proximo tick). Tempo de
    # conexao/handshake NAO conta. f9x: o reset e PROATIVO - a cada tick
    # observado com a janela ja >= estavel_s e episodio aberto, zera o
    # relogio/orcamento ALI MESMO e registra episode_reset; a falha que
    # encerra a janela (ex.: silencio de ticks) ja encontra o orcamento
    # cheio. Avaliar o reset no momento da falha era inalcancavel: o
    # watchdog so levanta _FeedTickSilence com a idade do ultimo tick ja
    # alem do limite (Driver 11:36; teste 5 f9u caiu 11:33:38 com ~18
    # min de ticks sem zerar). Sem watchdog ligado nao ha amostragem:
    # nao zera (fechado).
    tick_run_inicio = None
    ultimo_tick_obs = None
    # v22x34 (incidente registrado): referencia GLOBAL
    # do ultimo tick observado pelo supervisor, NAO zerada por
    # tentativa. Sem ela, o reset_para_reconnect (last_mono=None) na
    # tentativa >1 derruba a referencia da escalacao para
    # inicio_supervisor: uma falha de connect (ex.: DNS) 40s apos o
    # ultimo tick media ~25 min "sem tick" (boot do supervisor) e
    # escalava feed_pump_failed com tick FRESCO - HALT com contrato
    # aberto. A escalacao mede tempo sem tick de verdade: ultimo tick
    # vivo da tentativa, senao o ultimo observado em qualquer
    # tentativa, senao (nunca houve tick) o boot.
    ultimo_tick_global = None
    houve_falha = False
    # v22m2f3 (decisão registrada): trilha LOCAL por tentativa (append, nunca
    # sobrescrever): o diag.clear() do pump a cada falha nao a apaga;
    # o diag so recebe o REBIND da mesma lista.
    trilha = []
    # f9x (decisão registrada): resets PROATIVOS de episodio (por tick) -
    # lista LOCAL rebatida no diag como a trilha (o diag.clear() do
    # pump nao a apaga).
    resets = []
    # v22x3 (decisão registrada): escalacao por TEMPO SEM TICK - mesmo no
    # modo infinito, dead_escalacao_s sem tick vivo sobe a excecao
    # (rc6 fail-closed) e o watchdog de PROCESSO relanca o runner
    # inteiro (socket/TLS/DNS novos). None = legado byte-identico.
    inicio_supervisor = monotonic()

    async def _tentativa():
        nonlocal tick_run_inicio, ultimo_tick_obs, primeira_falha_mono
        nonlocal ultimo_tick_global
        tick_run_inicio = None
        ultimo_tick_obs = None
        if diag is not None:
            diag['reconnect_attempt'] = tentativa
        coro = pump(feeds, stop_flag, diag=diag, **kwargs)
        if watchdog_s is None:
            return await coro
        # v22m2f3 (decisão registrada): watchdog de tick — sem tick por
        # watchdog_s (apos o 1o; watchdog_first_s de graca para o 1o)
        # derruba a tentativa para o reconnect. DISPARA no corte induzido
        # (e ele que inicia a reconexao medida no teste); SUSPENSO nas
        # pausas propositais (stop_flag ligado: o pump encerra sozinho).
        task = asyncio.ensure_future(coro)
        inicio = monotonic()
        try:
            while True:
                if stop_flag.get('stop'):
                    return await task
                ultimo = max((getattr(f, 'last_mono', None)
                              for f in feeds.values()
                              if getattr(f, 'last_mono', None) is not None),
                             default=None)
                # f9u: janela de ticks da tentativa - comeca no 1o tick;
                # gap alem do limite RECOMECA a janela neste tick.
                if ultimo is not None and ultimo != ultimo_tick_obs:
                    if tick_run_inicio is None:
                        tick_run_inicio = ultimo
                    elif ultimo - ultimo_tick_obs > watchdog_s:
                        tick_run_inicio = ultimo
                    elif primeira_falha_mono is not None and \
                            ultimo - tick_run_inicio >= estavel_s:
                        # f9x (decisão registrada): reset PROATIVO por tick
                        resets.append(dict(
                            evento='episode_reset',
                            episodio=episodio,
                            tentativas_zeradas=tentativa - 1,
                            janela_ticks_s=round(ultimo - tick_run_inicio,
                                                 3)))
                        primeira_falha_mono = None
                    ultimo_tick_obs = ultimo
                    ultimo_tick_global = ultimo
                # v22x37f detector por par (decisão registrada): DESLIGADO por
                # padrao (par_stale_s None). Ligado, par que JA ticou nesta
                # conexao e ficou > par_stale_s mudo derruba a tentativa
                # para reconectar cedo (o watchdog global so dispara com
                # TODOS mudos). Nao afrouxa gate: so antecipa o reconnect.
                if par_stale_s is not None and ultimo is not None:
                    _agora = monotonic()
                    if any(type(getattr(f, 'last_mono', None))
                           in (int, float)
                           and _agora - f.last_mono > par_stale_s
                           for f in feeds.values()):
                        task.cancel()
                        try:
                            await task
                        except asyncio.CancelledError:
                            pass
                        raise _FeedTickSilence('par_stale')
                ref = inicio if ultimo is None else ultimo
                limite = watchdog_first_s if ultimo is None else watchdog_s
                restante = limite - (monotonic() - ref)
                if restante <= 0:
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                    raise _FeedTickSilence('tick_silence')
                done, _pend = await asyncio.wait({task},
                                                 timeout=min(restante, 1.0))
                if done:
                    return task.result()
        except asyncio.CancelledError:
            task.cancel()
            raise

    while True:
        tentativa += 1
        inicio_tentativa = monotonic()
        try:
            if tentativa > 1:
                # v22m2f3 (decisão registrada): conexao nova = subscription id
                # nova; limpa o estado de CONEXAO do feed ANTES de religar
                # (fake feeds de teste sem o metodo passam reto).
                for _f in feeds.values():
                    _reset = getattr(_f, 'reset_para_reconnect', None)
                    if callable(_reset):
                        _reset()
                # v22q (decisão registrada): toda reconexao refaz o aquecimento
                # M1 (historico) ANTES do pump novo — decidir so com tick
                # novo deixaria os agentes frios de novo. Hook injetavel
                # (default OFF = legado; _aquece_feeds nunca levanta).
                if pre_reconnect is not None:
                    await pre_reconnect()
            resultado = await _tentativa()
            if diag is not None and trilha:
                diag['reconnect_attempts'] = trilha
                diag['feeds_stop'] = _feeds_stop_diag(feeds)
                diag['episode_resets'] = resets
            return resultado
        except BaseException as exc:
            if isinstance(exc, asyncio.CancelledError) or \
                    _causa_eh_cancel(exc):
                raise
            agora = monotonic()
            if dead_escalacao_s is not None and \
                    not _erro_rede_transitorio(exc):
                _ult = max((getattr(_f, 'last_mono', None)
                            for _f in feeds.values()
                            if getattr(_f, 'last_mono', None) is not None),
                           default=None)
                _ref = (_ult if _ult is not None
                        else (ultimo_tick_global
                              if ultimo_tick_global is not None
                              else inicio_supervisor))
                if agora - _ref > dead_escalacao_s:
                    if diag is not None:
                        diag['feed_dead_escalacao_s'] = dead_escalacao_s
                        trilha.append(dict(
                            attempt=tentativa,
                            elapsed_s=round(
                                agora - (primeira_falha_mono or agora), 3),
                            error_class=type(exc).__name__,
                            phase=(diag or {}).get('phase'),
                            wait_s=None))
                        diag['reconnect_attempts'] = trilha
                        diag['feeds_stop'] = _feeds_stop_diag(feeds)
                        diag['reconnect_episodio'] = episodio
                    raise
            if primeira_falha_mono is None:
                # f9x (decisão registrada): o episodio zera PROATIVAMENTE a
                # cada tick (em _tentativa): chegar aqui sem relogio
                # aberto = 1a falha do runner ou orcamento JA zerado
                # por estavel_s de ticks continuos - a falha abre
                # episodio NOVO com o orcamento cheio. Sem janela de
                # ticks fechada o relogio NUNCA zera (fail-closed).
                primeira_falha_mono = agora
                tentativa = 1
                if houve_falha:
                    episodio += 1
                houve_falha = True
            if not policy.should_retry(tentativa, exc):
                # f9t (Driver 09:31): o diag.clear() do pump na falha
                # apaga a trilha e o raise terminal NAO reatavava — o
                # JSON final do teste 5 perdeu a trilha. Reata SEMPRE,
                # incluindo a falha TERMINAL (wait_s=None).
                if diag is not None:
                    trilha.append(dict(
                        attempt=tentativa,
                        elapsed_s=round(agora - primeira_falha_mono, 3),
                        error_class=type(exc).__name__,
                        phase=(diag or {}).get('phase'),
                        wait_s=None))
                    diag['reconnect_attempt'] = tentativa
                    diag['reconnect_episodio'] = episodio
                    diag['reconnect_attempts'] = trilha
                    diag['feeds_stop'] = _feeds_stop_diag(feeds)
                    diag['episode_resets'] = resets
                raise
            # v22m2f (decisão registrada): limite de TEMPO TOTAL
            # (nao de tentativas) quando configurado; esgotado -> sobe
            # a excecao original (fail-closed rc6) como hoje.
            if policy.tempo_esgotado(agora - primeira_falha_mono):
                if diag is not None:
                    trilha.append(dict(
                        attempt=tentativa,
                        elapsed_s=round(agora - primeira_falha_mono, 3),
                        error_class=type(exc).__name__,
                        phase=(diag or {}).get('phase'),
                        wait_s=None))
                    diag['reconnect_attempt'] = tentativa
                    diag['reconnect_episodio'] = episodio
                    diag['reconnect_attempts'] = trilha
                    diag['feeds_stop'] = _feeds_stop_diag(feeds)
                    diag['episode_resets'] = resets
                raise
            espera = policy.next_delay(tentativa)
            # v22x4 (decisão registrada): backoff consciente de rate limit -
            # falha na fase connect ou HTTP 429 no handshake = Deriv
            # limitando; piso maior em vez do backoff curto (1-4s) que
            # martela o endpoint e piora o bloqueio. None = legado
            # byte-identico. Sanitizado: so codigos, nunca texto livre.
            if rate_limit_piso_s is not None:
                _rl = diag or {}
                if (_rl.get('http_status') == 429
                        or _rl.get('phase') == 'connect'):
                    espera = max(espera, rate_limit_piso_s)
            # v22x36f (decisão registrada): backoff CONSCIENTE DA BORDA -
            # o teto vira min(backoff, segundos ate a borda - margem) para
            # a reconexao acontecer ANTES da janela de entrada (causa
            # provada da borda perdida no incidente: backoff no teto de
            # 60s cruzava a borda M15). None = legado byte-identico. O cap
            # entra ANTES do log da queda: o wait_s registrado e o final.
            if borda_fn is not None and borda_margem_s is not None:
                try:
                    _borda = borda_fn()
                except Exception:
                    _borda = None
                if (type(_borda) in (int, float)
                        and not isinstance(_borda, bool)):
                    _teto_borda = _borda - borda_margem_s - time.time()
                    if _teto_borda > 0:
                        espera = min(espera, max(1.0, _teto_borda))
                    # v22x36g (decisão registrada): backoff CURTO na janela critica.
                    # O piso de 30s (connect) e o teto acima nao valem dentro
                    # de [E-110, E+15]: com _teto_borda<=0 o cap nao agia e
                    # uma falha de connect no dry deixou ~111s sem feed.
                    # Dentro da janela: espera <= espera_critica_s, exceto
                    # HTTP 429 (limite real da Deriv). None = legado.
                    if espera_critica_s is not None:
                        _ate = _borda - time.time()
                        if ((_ate <= borda_margem_s + 50.0
                                or _ate >= DURATION_S - 15.0)
                                and (diag or {}).get('http_status') != 429):
                            espera = min(espera, espera_critica_s)
            # v22w (decisão registrada): hook por queda (log local do
            # runner; NUNCA str(exc)). Callback quebrado nao afeta a
            # reconexao.
            if on_reconnect is not None:
                try:
                    # v22x3 (decisão registrada): close code/motivo e
                    # ping/pong da queda no hook (do diag sanitizado;
                    # NUNCA texto livre).
                    _queda = dict(attempt=tentativa, episodio=episodio,
                                  error_class=type(exc).__name__,
                                  phase=(diag or {}).get('phase'),
                                  wait_s=round(espera, 3))
                    for _k in ('close_code', 'close_reason',
                               'http_status', 'last_pong_rtt_s',
                               'tick_gap_s', 'pings_enviados',
                               'pongs_recebidos', 'feed_resubscribe',
                               'feed_gaps', 'feed_dups_blocked',
                               'feed_stopped', 'api_ping_enviados',
                               'api_pong_ok', 'api_ultimo_pong_epoch',
                               'feed_socket_state', 'feed_idade_pares',
                               'feed_conn_frames', 'feed_conn_bytes',
                               'api_error_total', 'api_error_ultimo',
                               'api_error_msg_ultimo', 'snapshot_retry_total', 'feeds_stop'):
                        _v = (diag or {}).get(_k)
                        if _v is not None:
                            _queda[_k] = _v
                    # v22x37g: causa PROVADA do Stop (requests + forma do
                    # frame, sanitizado) direto dos feeds da tentativa.
                    try:
                        _fs = _feeds_stop_diag(feeds)
                        if _fs:
                            _queda['feeds_stop'] = _fs
                    except Exception:
                        pass
                    on_reconnect(_queda)
                except Exception:
                    pass
            if diag is not None:
                diag['reconnect_wait_s'] = espera
                # v22m2f (Driver 21:34 item 2): diagnostico POR
                # TENTATIVA — classe do erro + fase + espera, NUNCA
                # str(exc) de provedor. v22m2f3: append na trilha LOCAL
                # + rebind (o diag.clear() do pump nao a apaga mais).
                trilha.append(dict(
                    attempt=tentativa,
                    elapsed_s=round(monotonic() - primeira_falha_mono, 3),
                    error_class=type(exc).__name__,
                    phase=(diag or {}).get('phase'),
                    wait_s=round(espera, 3)))
                diag['reconnect_attempts'] = trilha
                diag['feeds_stop'] = _feeds_stop_diag(feeds)
                diag['episode_resets'] = resets
                diag['reconnect_episodio'] = episodio
            await sleep(espera)
            if stop_flag.get('stop'):
                # Driver v22m (test_08): parada pedida DURANTE o backoff
                # NUNCA reconecta — sobe a excecao original.
                raise exc


class _RelogioDeriv:
    """v22n (decisão registrada): offset do relogio local vs SERVIDOR Deriv.
    medir(): 1 leitura de hora do servidor (fonte injetada: _time_message
    da sessao ou o server_time do handshake do delta); offset =
    servidor - ponto MEDIO local (descarta meia latencia de ida+volta).
    Recalculo periodico por medir_se_vencido (RECALC_S, relogio
    MONOTONICO — nunca o corrigido). Falha na medida: mantem o ultimo
    offset (0.0 ate a primeira medida = relogio local intacto) e NUNCA
    derruba o ciclo. O offset e logado a cada medida (o dono: 'loga o
    offset'). utc_corrigido() = utc() + offset_s; janela de 5s e bordas
    do ciclo usam o corrigido (wiring no run(), atras de flag)."""

    RECALC_S = 300.0

    def __init__(self, medidor, *, utc, monotonic, offset_inicial=None):
        # medidor: async () -> epoch inteiro do servidor (ex.: le
        # _time_message da sessao e devolve obj['time']).
        if not callable(medidor):
            raise ValueError('medidor invalido')
        self._medidor = medidor
        self._utc = utc
        self._monotonic = monotonic
        self.offset_s = 0.0
        self._ultima_medida_mono = None
        self.medidas = 0
        if offset_inicial is not None:
            # v22n wiring (decisão registrada): a medida INICIAL pode reusar
            # o server_offset_s do handshake do feed (sem leitura
            # extra); o recalculo periodico (300s monotonico) segue
            # pelo medidor.
            self.offset_s = float(offset_inicial)
            self._ultima_medida_mono = self._monotonic()

    def utc_corrigido(self):
        return self._utc() + self.offset_s

    async def medir(self, log=None):
        try:
            t0 = self._utc()
            servidor = await self._medidor()
            t1 = self._utc()
            if type(servidor) is not int:
                return False
            self.offset_s = servidor - (t0 + t1) / 2.0
            self._ultima_medida_mono = self._monotonic()
            self.medidas += 1
            if log is not None:
                log(json.dumps(dict(clock_sync='offset_s',
                                    offset_s=round(self.offset_s, 3)),
                               allow_nan=False, sort_keys=True))
            return True
        except Exception:
            return False  # mantem o ultimo offset; nunca derruba

    async def medir_se_vencido(self, log=None):
        if (self._ultima_medida_mono is None
                or self._monotonic() - self._ultima_medida_mono
                >= self.RECALC_S):
            return await self.medir(log=log)
        return False


async def _session_reconnect(session, *, policy=None, max_attempts=3,
                             sleep=asyncio.sleep, diag=None):
    """v22m (decisão registrada, spec 18:17): reconnect+reauth da sessao
    PRIVADA em processo. connect_and_verify refaz token->REST->WS com
    geracao nova (a sessao ja e reentrante por desenho); bounded pela
    ReconnectPolicy canonica (1/2/4s, alvo <10s); esgotado sobe a
    ultima excecao (fail-closed como hoje). Cancelamento (puro ou
    empacotado) NUNCA vira retentativa."""
    from engine.deriv.reconexao import ReconnectPolicy, _causa_eh_cancel
    policy = policy or ReconnectPolicy(base_delay=1.0, max_delay=4.0,
                                       max_attempts=max_attempts)
    tentativa = 0
    while True:
        tentativa += 1
        try:
            if diag is not None:
                diag['session_reconnect_attempt'] = tentativa
            await session.connect_and_verify()
            return
        except BaseException as exc:
            if isinstance(exc, asyncio.CancelledError) or \
                    _causa_eh_cancel(exc):
                raise
            if not policy.should_retry(tentativa, exc):
                raise
            espera = policy.next_delay(tentativa)
            if diag is not None:
                diag['session_reconnect_wait_s'] = espera
            await sleep(espera)


async def _post_reconnect_gate(conn, session, *, diag=None,
                               simbolos_ativos=None):
    """v22m (decisão registrada): GATE de reconciliacao pos-reconnect.
    SEM ORDEM NOVA ate broker e memoria baterem:
    - portfolio SEMPRE (1 chamada barata): contrato aberto no broker
      que a memoria NAO conhece = divergencia na hora.
    - proposal_open_contract SO com ordem/proposta em voo
      (order_intents bought_unrecorded com contract_id): POC aberto =
      bate com a memoria; POC vendido/qualquer outro estado =
      divergencia (a conciliacao profunda segue pelo drain no restart).
    - BLOQUEIO ESTRUTURAL (alerta de contrato do Driver 18:47): intent
      'unknown'/'uncertain' ou bought_unrecorded SEM contract_id NUNCA
      e lido como 'portfolio vazio = sem ordem' — segue BLOQUEADO
      ('diverged'); nao ha o que reconciliar sem recibo/contrato.
    Retorna 'ok' | 'diverged' (pausa + alerta, NUNCA ordem nova) |
    'failed' (consulta falhou: fail-closed). NUNCA reenvia nem
    abandona ordem — so LE e decide. 'ok' significa APENAS
    'reconciliado': liberar ordem nova exige a exposicao conciliada
    E os gates de risco normais do ciclo; POC open NAO significa
    exposicao encerrada (contrato aberto CONTA como exposicao)."""
    try:
        if simbolos_ativos is None:
            bloqueados = conn.execute(
                "SELECT COUNT(*) FROM order_intents"
                " WHERE state IN ('unknown','uncertain')"
                " OR (state='bought_unrecorded' AND contract_id IS NULL)"
                ).fetchone()[0]
        else:
            # issue 70 fatia 2b (criterio do dono): unknown/uncertain de
            # par FORA do universo ativo = par ja bloqueado pelo launcher
            # (segue bloqueado, NAO derruba o reconnect). Escopo ilegivel
            # conta como ativo (fail-closed). bought_unrecorded SEM
            # contract_id segue GLOBAL: dinheiro possivel, nunca excluido.
            _ativos = frozenset(simbolos_ativos)
            bloqueados = sum(
                1 for (_sc,) in conn.execute(
                    "SELECT scope FROM order_intents"
                    " WHERE state IN ('unknown','uncertain')")
                if (_simbolo_do_scope(_sc) is None
                    or _simbolo_do_scope(_sc) in _ativos))
            bloqueados += conn.execute(
                "SELECT COUNT(*) FROM order_intents"
                " WHERE state='bought_unrecorded' AND contract_id IS NULL"
                ).fetchone()[0]
        if bloqueados:
            if diag is not None:
                diag['gate_blocked_intents'] = bloqueados
            return 'diverged'
        raw, _rid = await session._portfolio_message()
        obj = json.loads(raw)
        portfolio = obj.get('portfolio')
        if type(portfolio) is not dict \
                or type(portfolio.get('contracts')) is not list:
            # Driver v22m (test_04 malformed_portfolio): resposta
            # malformada do broker = leitura NAO confiavel, fail-closed.
            return 'failed'
        abertos_broker = set()
        for c in portfolio['contracts']:
            if type(c) is not dict or type(c.get('contract_id')) is not int:
                # Contrato malformado NUNCA vira 'portfolio vazio'.
                return 'failed'
            abertos_broker.add(c['contract_id'])
        rows = conn.execute(
            "SELECT contract_id FROM order_intents"
            " WHERE state='bought_unrecorded'"
            " AND contract_id IS NOT NULL").fetchall()
        em_voo = {r[0] for r in rows if type(r[0]) is int}
        desconhecidos = abertos_broker - em_voo
        # Driver v22m (test_04 missing): contrato da MEMORIA ausente do
        # portfolio do broker TAMBEM diverge — o broker 'esquecer' uma
        # ponta nunca libera ordem nova.
        faltantes = em_voo - abertos_broker
        if diag is not None:
            diag['gate_broker_open'] = len(abertos_broker)
            diag['gate_in_flight'] = len(em_voo)
            diag['gate_unknown'] = len(desconhecidos)
            diag['gate_missing'] = len(faltantes)
        if desconhecidos or faltantes:
            return 'diverged'
        for cid in sorted(em_voo):
            raw2, _rid2 = await session._proposal_open_contract_message(cid)
            poc = (json.loads(raw2).get('proposal_open_contract') or {})
            if poc.get('contract_id') != cid:
                # Driver v22m (test_04 wrong_poc_id): POC de OUTRO
                # contrato nao prova nada sobre o nosso.
                return 'diverged'
            # Driver v22m (test_04 sold/contradictory): status e is_sold
            # precisam contar a MESMA historia — so open+0 e em aberto.
            aberto = (poc.get('status') == 'open'
                      and poc.get('is_sold') == 0)
            if not aberto:
                return 'diverged'
        return 'ok'
    except Exception:
        return 'failed'


def _ram_self_kb():
    # v22u (assistente item 3): working set ATUAL do proprio processo em
    # KiB, sem spawn e sem dep nova. Win64 EXIGE restype/argtypes
    # explicitos (padrao do _rss_kb_windows do news_runtime). Falha = 0
    # (sem medicao), NUNCA levanta.
    try:
        # POSIX: /proc/self/statm campo 2 = paginas residentes ATUAIS
        with open('/proc/self/statm', 'r', encoding='ascii') as _fh:
            paginas = int(_fh.read().split()[1])
        return paginas * (os.sysconf('SC_PAGE_SIZE') // 1024)
    except (OSError, IndexError, ValueError, AttributeError):
        pass
    try:
        import ctypes
        from ctypes import wintypes

        class _PMC(ctypes.Structure):
            _fields_ = [('cb', wintypes.DWORD),
                        ('PageFaultCount', wintypes.DWORD),
                        ('PeakWorkingSetSize', ctypes.c_size_t),
                        ('WorkingSetSize', ctypes.c_size_t),
                        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                        ('QuotaPagedPoolUsage', ctypes.c_size_t),
                        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                        ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                        ('PagefileUsage', ctypes.c_size_t),
                        ('PeakPagefileUsage', ctypes.c_size_t)]

        get_current = ctypes.windll.kernel32.GetCurrentProcess
        get_info = ctypes.windll.psapi.GetProcessMemoryInfo
        # windll compartilhado: restaura as assinaturas ao sair
        antes = [(f, f.restype, f.argtypes) for f in (get_current, get_info)]
        try:
            get_current.restype = wintypes.HANDLE
            get_current.argtypes = []
            get_info.restype = wintypes.BOOL
            get_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC),
                                 wintypes.DWORD]
            counters = _PMC()
            counters.cb = ctypes.sizeof(_PMC)
            ok = get_info(get_current(), ctypes.byref(counters), counters.cb)
        finally:
            for f, r, at in antes:
                f.restype = r
                f.argtypes = at
        if not ok:
            return 0
        return int(counters.WorkingSetSize // 1024)
    except (OSError, AttributeError, ValueError):
        return 0


def _ram_self_amostra(work_root, *, utc=time.time):
    # v22u (assistente item 3): medidor RAM in-process (ctypes psapi no
    # Windows, /proc no POSIX), SEM spawn de processo — substitui a
    # amostragem PowerShell Get-CIM por amostra que acumulava RAM no
    # supervisor ate o GC (achado Driver 23:00). CSV proprio
    # (runner-ram-metrics.csv) p/ nao disputar o arquivo do supervisor.
    kb = _ram_self_kb()
    if not kb:
        return None
    destino = work_root / 'runner-ram-metrics.csv'
    novo = not destino.exists()
    with open(destino, 'a', encoding='utf-8') as fh:
        if novo:
            fh.write('ts_epoch,pid,ws_mb\n')
        fh.write('%d,%d,%.1f\n' % (int(utc()), os.getpid(), kb / 1024.0))
    return kb


def _perfil_demo96_ativo(args, conta_confirmada=None):
    """Perfil DEMO 96/dia ativo = flag explicita --perfil-demo-96 E
    conta DEMO confirmada em runtime (guarda Driver / dono
    22:49:20). Em REAL ou sem confirmacao a flag e IGNORADA
    (fail-closed): piso 1.75 e limites 30/dia / 5%/dia voltam."""
    return (bool(getattr(args, 'perfil_demo_96', False))
            and conta_confirmada == 'DEMO')


def _quorum_dir_telemetria(records):
    """v22x37zz28o (so log): votos direcionais CALL/PUT disponiveis entre
    os 8 votantes (fora os 3 filtros de direcao)."""
    if type(records) is not dict:
        return 0
    return len([k for k, r in records.items()
                if k not in ('analyst_volatility', 'entry_timer',
                             'analyst_context_score')
                and type(r) is dict and r.get('status') == 'available'
                and r.get('action') in ('CALL', 'PUT')])


def _votos_disponiveis_demo96(records):
    """decisão registrada: quantidade de votos CALL/PUT disponiveis. Zero =
    nenhuma compra pelo caminho no_quorum do DEMO 96."""
    if type(records) is not dict:
        return 0
    return len([r for r in records.values()
                if type(r) is dict and r.get('status') == 'available'
                and r.get('action') in ('CALL', 'PUT')])


def _lado_forcado_demo96(records, team=None):
    """v22x4 (decisão registrada + 02:21:08): lado da entrada forcada do
    perfil DEMO 96 e o motivo do desempate. Ordem: (1) maioria dos
    votos disponiveis; (2) empate = maior soma de CONFIANCA por lado;
    (3) persistindo empate ou ZERO votos = p_call do TimeMachine
    (sempre calcula; p_call >= 0.5 = CALL). Sem p_call do TimeMachine
    = (None, motivo) fail-closed. Retorna (lado, motivo)."""
    if type(records) is not dict:
        records = {}
    call = [r for r in records.values()
            if type(r) is dict and r.get('status') == 'available'
            and r.get('action') == 'CALL']
    put = [r for r in records.values()
           if type(r) is dict and r.get('status') == 'available'
           and r.get('action') == 'PUT']
    if len(call) > len(put):
        return 'CALL', 'maioria'
    if len(put) > len(call):
        return 'PUT', 'maioria'
    if call and put:
        # empate em QUANTIDADE: desempata pela soma de confianca
        sc = sum(float(r['confidence']) for r in call
                 if type(r.get('confidence')) in (int, float))
        sp = sum(float(r['confidence']) for r in put
                 if type(r.get('confidence')) in (int, float))
        if sc > sp:
            return 'CALL', 'confianca'
        if sp > sc:
            return 'PUT', 'confianca'
    # empate total ou zero votos: TimeMachine (p_call do MC, presente
    # no last_diag do agente mesmo quando ele abstem).
    tm = None
    for ag in (team or []):
        if getattr(ag, 'name', None) == 'timemachine':
            tm = ag
            break
    diag = getattr(tm, 'last_diag', None) if tm is not None else None
    p_call = (diag or {}).get('p_call') if type(diag) is dict else None
    if type(p_call) in (int, float) and 0.0 <= float(p_call) <= 1.0:
        return ('CALL' if float(p_call) >= 0.5 else 'PUT'), 'timemachine'
    return None, 'sem_sinal'  # fail-closed: nenhum sinal utilizavel


def _payout_override_demo(args, symbols, feeds, *, utc, monotonic,
                          conta_confirmada=None):
    ok, _motivo, _cands = _payout_override_diag(
        args, symbols, feeds, utc=utc, monotonic=monotonic,
        conta_confirmada=conta_confirmada)
    return ok


def _payout_override_diag(args, symbols, feeds, *, utc, monotonic,
                          conta_confirmada=None):
    # v22x4 hotfix 9b (decisão registrada; Driver 03:00): override com
    # DIAGNOSTICO - devolve (aplicado, motivo, candidatos) para o
    # cycle-log mostrar por que o piso duro venceu no caso real
    # (payout 1.71 recusado as 03:00 apesar do perfil demo 96).
    # motivo: 'flag_off' | 'conta_nao_demo' | 'universo_vazio' |
    # 'erro_leitura' | 'par_acima_piso' | 'aplicado'.
    # candidatos: 'frxEURUSD=1.71,frxGBPUSD=None,...' (sanitizado).
    def _cand_str(cands):
        partes = []
        _dir = _payout_direcao_on()
        for c in (cands or []):
            v = c.get('payout')
            _t = '%s=%s' % (c.get('symbol'),
                            'None' if v is None else v)
            if _dir:
                _t += '(c%s/p%s)' % (c.get('payout_call'),
                                      c.get('payout_put'))
            partes.append(_t)
        _txt = ','.join(partes)
        # P0: com a flag, sem corte de 240 (limite alto so de seguranca)
        return _txt[:4000] if _dir else _txt[:240]
    # universo lido ANTES do early-return: o diagnostico mostra os
    # payouts dos pares mesmo com flag off / conta nao confirmada
    # (decisão registrada - o veto 03:00 precisava desta visao).
    try:
        cands = _candidatos_universo(list(symbols or ()), feeds,
                                     utc=utc, monotonic=monotonic)
    except Exception:
        cands = None
    if not _perfil_demo96_ativo(args, conta_confirmada):
        motivo = ('conta_nao_demo'
                  if getattr(args, 'perfil_demo_96', False)
                  else 'flag_off')
        return False, motivo, _cand_str(cands or [])
    if cands is None:
        return False, 'erro_leitura', ''
    if not cands:
        return False, 'universo_vazio', ''
    ok = all(c['payout'] is None or c['payout'] < MIN_PAYOUT_TOTAL
             for c in cands)
    return ok, ('aplicado' if ok else 'par_acima_piso'), _cand_str(cands)


def _payout_override_demo_impl(args, symbols, feeds, *, utc, monotonic,
                               conta_confirmada=None):
    """v22x3 (decisão registrada): de madrugada o payout pode ficar abaixo
    de 1.75 em TODOS os pares. No perfil DEMO com conta confirmada,
    se NENHUM candidato do universo tem payout conhecido >= piso, o
    par operado (melhor ranking da borda) entra mesmo assim, marcado
    payout_abaixo_piso=sim. Fora de DEMO: piso duro (retorna False).
    Falha de leitura = False (nunca afrouxa por engano).
    v22x4 (gate registrado): a conta confirmada vem
    do caller (auth verificado em runtime pela API), NUNCA hardcoded;
    sem confirmacao = fail-closed."""
    if not _perfil_demo96_ativo(args, conta_confirmada):
        return False
    try:
        cands = _candidatos_universo(list(symbols or ()), feeds,
                                     utc=utc, monotonic=monotonic)
    except Exception:
        return False
    if not cands:
        return False
    return all(c['payout'] is None or c['payout'] < MIN_PAYOUT_TOTAL
               for c in cands)


def _payout_direcao_on():
    """decisão registrada (P0+P1'): payout por direcao. ON = sonda CALL+PUT,
    payout do candidato = MENOR entre CALL e PUT (qualquer direcao
    votada passa no piso), log completo sem corte. Default legado."""
    return os.environ.get('ODT_PAYOUT_DIRECAO') == '1'


def _ranking_payout_dir(candidatos, ranked, n=10):
    """P0: payout CALL, PUT, minimo e idade (s) dos n melhores."""
    por = {c.get('symbol'): c for c in (candidatos or [])}
    out = []
    for r in (ranked or [])[:n]:
        c = por.get(r.get('symbol')) or {}
        def _f(x):
            return None if x is None else float(x)
        out.append(dict(symbol=r.get('symbol'),
                        call=_f(c.get('payout_call')),
                        put=_f(c.get('payout_put')),
                        minimo=_f(c.get('payout')),
                        idade_call_s=c.get('idade_call_s'),
                        idade_put_s=c.get('idade_put_s')))
    return dict(payout_dir_top=out)


def _payout_dec(p):
    if (type(p) in (int, float, Decimal)
            and not isinstance(p, bool)):
        try:
            return Decimal(str(p))
        except Exception:
            return None
    return None


def _candidatos_universo(symbols, feeds, *, utc, monotonic):
    """v22x (commit 6, decisão registrada): universo completo no FORMATO DO
    SELETOR - lista de candidatos, um dict por par:
    {symbol, payout, feed_ok}. payout = gross payout observado no feed
    (Decimal) ou None quando ausente/invalido; feed_ok = snapshot
    fresco e disponivel pelo gate de frescor do runner. Par sem prova
    NUNCA derruba a lista (feed_ok=False, payout=None). E o shape de
    entrada do seletor-ativo (asset_ranker: broker_open ~ feed_ok) -
    o seletor consome esta lista sem retrabalho."""
    out = []
    for s in (symbols or []):
        payout = None
        feed_ok = False
        velho = False
        feed = (feeds or {}).get(s)
        if feed is not None:
            try:
                view = feed.snapshot(utc(), monotonic())
                feed_ok = bool(_snapshot_available(view))
            except Exception:
                feed_ok = False
            p = getattr(feed, '_odt_gross_payout', None)
            if (os.environ.get('ODT_SONDA_PAYOUT_ROD') == '1'
                    and p is not None):
                # v22x37zz28: payout mais velho que 600 s = ausente.
                from engine.data.payout_rodizio import payout_velho
                if payout_velho(getattr(feed, '_odt_payout_ts', None),
                                utc()):
                    p = None
                    velho = True
            if (type(p) in (int, float, Decimal)
                    and not isinstance(p, bool)):
                try:
                    payout = Decimal(str(p))
                except Exception:
                    payout = None
        _c = dict(symbol=s, payout=payout, feed_ok=feed_ok)
        if velho:
            _c['payout_velho'] = True
        if _payout_direcao_on():
            # P0+P1': CALL (sonda legada) e PUT; payout = minimo dos
            # dois. Falta um lado (ou velho) = payout None (fail-closed).
            _call = payout
            _put = None
            _ic = _ip = None
            try:
                from engine.data.payout_rodizio import payout_velho
                _agora = float(utc())
                if feed is not None:
                    _ts_c = getattr(feed, '_odt_payout_ts', None)
                    _ts_p = getattr(feed, '_odt_payout_ts_put', None)
                    if type(_ts_c) in (int, float):
                        _ic = round(_agora - _ts_c, 1)
                    if type(_ts_p) in (int, float):
                        _ip = round(_agora - _ts_p, 1)
                    _put = _payout_dec(
                        getattr(feed, '_odt_gross_payout_put', None))
                    if _put is not None and payout_velho(_ts_p, _agora):
                        _put = None
                        _c['payout_velho'] = True
            except Exception:
                _put = None
            _c['payout_call'] = _call
            _c['payout_put'] = _put
            _c['idade_call_s'] = _ic
            _c['idade_put_s'] = _ip
            _c['payout'] = (min(_call, _put)
                            if _call is not None and _put is not None
                            else None)
        out.append(_c)
    return out


def _diag_borda_a(candidatos, *, demo_relax_piso, min_payout):
    """v22x37zz28 log A (so log): contagens e razao de exclusao por par.
    Razoes: feed_stale, payout_velho, sem_payout, payout_abaixo_piso."""
    excl = {}
    feed_n = pay_n = ok_n = 0
    for c in candidatos:
        feed_n += 1 if c.get('feed_ok') else 0
        pay_n += 1 if c.get('payout') is not None else 0
        if not c.get('feed_ok'):
            excl[c['symbol']] = 'feed_stale'
        elif c.get('payout') is None:
            excl[c['symbol']] = ('payout_velho' if c.get('payout_velho')
                                 else 'sem_payout')
        elif not (demo_relax_piso or c['payout'] >= min_payout):
            excl[c['symbol']] = 'payout_abaixo_piso'
        else:
            ok_n += 1
    return dict(candidatos_n=len(candidatos), feed_ok_n=feed_n,
                payout_ok_n=pay_n, elegiveis_n=ok_n, excluidos=excl)



def _janela_contrato_ativa(janela, now_epoch):
    """v22x36g (decisão registrada): True se o instante (epoch UTC) cai na
    janela diaria GMT de indisponibilidade ja provada neste processo
    ((de, ate) em 'HH:MM:SS'). Janela que cruza meia-noite tratada.
    Fail-open: formato inesperado = sem bloqueio (a sonda decide)."""
    if not (type(janela) is tuple and len(janela) in (2, 3)):
        return False
    de, ate = janela[0], janela[1]
    if not (type(de) is str and type(ate) is str
            and re.fullmatch(r'\d{2}:\d{2}:\d{2}', de)
            and re.fullmatch(r'\d{2}:\d{2}:\d{2}', ate)):
        return False
    _d = int(de[0:2]) * 3600 + int(de[3:5]) * 60 + int(de[6:8])
    _a = int(ate[0:2]) * 3600 + int(ate[3:5]) * 60 + int(ate[6:8])
    agora = int(now_epoch) % 86400
    if _d <= _a:
        return _d <= agora < _a
    return agora >= _d or agora < _a


def _janela_deriv_forex_fechada(symbol, duration_s, now_epoch):
    """v22x37h (decisão registrada): regra conhecida da Deriv - contrato
    forex (frx*) com duracao < 5h e recusado entre 21:00:00 e 23:59:59
    UTC. True = pular a borda ANTES de qualquer compra/sonda (janela,
    nao erro). Nao altera gate nem duracao; simbolo nao-frx = False."""
    if not (type(symbol) is str and symbol.startswith('frx')):
        return False
    if not (type(duration_s) is int and duration_s < 5 * 3600):
        return False
    # 21:00:00 a 23:59:59 inclusive = [75600, 86400) segundos do dia UTC.
    return 75600 <= int(now_epoch) % 86400 < 86400


def forca_pares_dry(environ, dry_dispatch, conta, symbols, entry_s):
    """v22x37zz28r (decisão registrada): ODT_DRY_FORCA_PARES=frxA,frxB opt-in so
    para dry sem compra. Ausente = None (legado byte-identico). Presente:
    exige --dry-dispatch E conta DEMO confirmada, senao [] (fail-closed).
    Devolve UM par por borda, rotativo (entry_s//900), so pares que estao
    no universo; nenhum valido = []."""
    raw = environ.get('ODT_DRY_FORCA_PARES')
    if raw is None or raw.strip() == '':
        return None
    if not dry_dispatch or conta != 'DEMO':
        return []
    wanted = [x.strip() for x in raw.split(',') if x.strip()]
    pares = [x for x in wanted if x in symbols]
    if not pares or type(entry_s) not in (int, float):
        return []
    return [pares[int(entry_s // 900) % len(pares)]]


def _ordem_borda_ciclo(args, symbols, feeds, *, utc, monotonic,
                       work_root=None, log_cycle=None, conn=None, ranking_borda=None):
    """Ordem da borda do ciclo. Prioridade: par validado do DRY
    (--par-validado-dry, v22x2 Driver 00:30 - fail-closed: so o par
    validado, ausente = sem despacho) > fallback de par (v22w) >
    universo na ordem dada."""
    _pv = getattr(args, 'par_validado_dry', None)
    if _pv is not None:
        return [_pv] if _pv in symbols else []
    if getattr(args, 'feed_fallback_par', False):
        # v22x36j (decisão registrada): perfil demo 96 relaxa o piso do
        # SELETOR (a conta DEMO confirmada e exigida no gate de
        # decisao; aqui o relaxamento so amplia quem chega a borda).
        return _ordem_pares_com_fallback(
            symbols, feeds, utc=utc, monotonic=monotonic,
            demo_relax_piso=bool(getattr(args, 'perfil_demo_96', False)),
            work_root=work_root, log_cycle=log_cycle, conn=conn,
            ranking_borda=ranking_borda)
    return list(symbols)


def _ordem_pares_com_fallback(symbols, feeds, *, utc, monotonic,
                              min_payout=MIN_PAYOUT_TOTAL,
                              demo_relax_piso=False, work_root=None,
                              log_cycle=None, conn=None, ranking_borda=None):
    """v22w (decisão registrada): fallback simples de par (DEMO).
    Se o feed do par operado morrer, a borda tenta os demais pares
    candidatos com snapshot FRESCO e gross_payout comprovado >=
    min_payout; par alternativo sem uma das duas provas fica de fora
    (fail-closed). O operado (1o de symbols) entra SEMPRE primeiro - os
    gates da borda decidem o destino dele e o log registra. v22x: a
    prova por par sai de _candidatos_universo (formato do seletor).
    v22x36j (decisão registrada): na DEMO o piso NAO e duro - com
    demo_relax_piso (perfil demo 96) o alternativo entra com snapshot
    FRESCO + payout conhecido MESMO abaixo de 1.75 (o melhor ranking
    da borda; a marcacao payout_abaixo_piso fica no gate de decisao,
    que tambem e quem exige a conta DEMO confirmada em runtime). Fora
    da DEMO o piso segue DURO aqui (fail-closed)."""
    candidatos = _candidatos_universo(symbols, feeds, utc=utc,
                                      monotonic=monotonic)
    if not candidatos:
        return []
    _diag_a = _diag_borda_a(candidatos, demo_relax_piso=demo_relax_piso,
                            min_payout=min_payout)
    # itens 3+10: avaliacao par x hora EM SOMBRA - avalia, persiste
    # tighten-only e marca; NUNCA recusa nem reordena. Atras da mesma
    # flag do ranking (default OFF); falha = sem marca.
    if (os.environ.get('ODT_APRENDIZADO_LLM') == '1'
            and work_root is not None and conn is not None):
        try:
            from engine.data.journal_ops import ops_liquidadas
            from engine.application.par_hora_sombra_ciclo import (
                ciclo as _ciclo_sombra)
            _res_sombra = _ciclo_sombra(
                work_root, ops_liquidadas(conn), candidatos,
                agora=utc(), payout=None)
            candidatos = _res_sombra['candidatos']
            if log_cycle is not None:
                log_cycle(
                    par_hora_sombra_marcados=sum(
                        1 for _c in _res_sombra['candidatos']
                        if _c.get('par_hora_sombra')))
        except Exception:
            pass

    def _alternativo_ok(c):
        return (c['feed_ok'] and c['payout'] is not None
                and (demo_relax_piso or c['payout'] >= min_payout))

    # v22x36f (decisão registrada item 4, aprovado 12:40/12:52, correcao
    # 12:54): com a flag ligada o ranking ESCOLHE o melhor par dos 25
    # a cada borda (0.5 payout + 0.3 sinal Kairo + 0.2 historico;
    # neutro sem amostra) - NAO ha par fixo: o par operado e o 1o do
    # ranking e os gates da borda (janela, feed fresco, payout piso,
    # quorum, Tokei, Raiden) seguem aplicados a cada par tentado. Par
    # com janela bloqueada GMT (trading_times) ou feed velho fica
    # fora; nenhum par elegivel = sem borda (fail-closed). Opt-in
    # ODT_APRENDIZADO_LLM=1 (default OFF = ordem legada
    # byte-identica, operado primeiro). Fail-closed: qualquer falha
    # = ordem legada.
    alternativos = [c for c in candidatos[1:] if _alternativo_ok(c)]
    if (os.environ.get('ODT_APRENDIZADO_LLM') == '1'
            and work_root is not None):
        try:
            from engine.data.forex_pair_ranking import (
                historico_com_amostra_minima, janela_bloqueada,
                rank_candidates)
            from engine.data.pair_memory import pair_stats
            from engine.agents.analysts import _score_side
            from engine.models import Direction
            tm = time.gmtime(utc())
            elegiveis = [c for c in candidatos
                         if _alternativo_ok(c)
                         and not janela_bloqueada(utc(), tm_gmt=tm)]
            # v22x36ze (decisão registrada): nenhum par elegivel no
            # ranking NAO zera a borda - cai na ordem legada e tenta o
            # par operado padrao; a regra do dono de US$1 a cada 15
            # min vem primeiro (os gates da borda seguem aplicados).
            if not elegiveis and log_cycle is not None:
                try:
                    log_cycle(symbol=None, approved=False,
                              gate_reason='ranking_sem_elegivel_ordem_legada',
                              cycle_id=None, **_diag_a)
                except Exception:
                    pass
            if elegiveis:
                historico = {}
                sinais = {}
                for c in elegiveis:
                    s = c['symbol']
                    try:
                        historico[s] = historico_com_amostra_minima(
                            pair_stats(
                                str(Path(work_root) / 'pair-memory'), s))
                    except Exception:
                        historico[s] = None
                    try:
                        feed = (feeds or {}).get(s)
                        view = (feed.snapshot(utc(), monotonic())
                                if feed is not None else None)
                        closed = (list(view['candle_batch'].closed)
                                  if type(view) is dict
                                  and view.get('candle_batch') else [])
                        if len(closed) >= 50:
                            full = compute_indicators(closed)
                            sinais[s] = max(0, min(3, max(
                                _score_side(Direction.CALL, full),
                                _score_side(Direction.PUT, full))))
                    except Exception:
                        pass
                # v22x36f calibracao de vol no ranking (decisão registrada,
                # fila 13:48): fator REDUTOR pela vol realizada da
                # janela longa M1 (cache do Azathoth longo), so sob
                # ODT_APRENDIZADO_NUMERICO=1; sem cache = fator 1.0.
                vol = None
                if (os.environ.get('ODT_APRENDIZADO_NUMERICO') or '') == '1':
                    try:
                        from engine.data.forex_pair_ranking import (
                            fator_vol_ranking)
                        vol = {}
                        for c in elegiveis:
                            r = _azathoth_returns_longo(
                                work_root, c['symbol'])
                            if type(r) is list:
                                f = fator_vol_ranking(r)
                                if f < 1.0:
                                    vol[c['symbol']] = f
                    except Exception:
                        vol = None
                ranked = rank_candidates(
                    elegiveis, sinais=sinais, historico=historico, vol=vol)
                # v22x36h fix pre-ranking (decisão registrada): log da lista e da
                # pontuacao do ranking e do top2. v22x36k (Driver 17:48):
                # log_cycle chega por parametro (era local do run = NameError
                # silencioso no except mudo); sem except mudo aqui.
                if log_cycle is not None:
                    log_cycle(
                        symbol=None, approved=False,
                        gate_reason='ranking_borda',
                        cycle_id=None,
                        ranking=[{'symbol': r['symbol'],
                                  'score': round(float(r.get('score') or 0), 4)}
                                 for r in ranked[:25]],
                        top2=[r['symbol'] for r in ranked[:2]],
                        **({'top_n_real': len(aplica_top_n_real(
                            [r['symbol'] for r in ranked], os.environ))}
                           if (os.environ.get('ODT_LLM_TOP_N_REAL')
                               or '').strip() else {}),
                        **_diag_a,
                        **(_ranking_payout_dir(candidatos, ranked)
                           if _payout_direcao_on() else {}))
                ordem = aplica_top_n_real(
                    [r['symbol'] for r in ranked], os.environ)
                if ranking_borda is not None:
                    ranking_borda.extend(ordem)
                return ordem
        except Exception as _rank_exc:
            # v22x36k (Driver 17:48): o except externo (fail-closed para a
            # ordem legada) NAO engole o erro em silencio - loga.
            if log_cycle is not None:
                try:
                    log_cycle(symbol=None, approved=False,
                              gate_reason='ranking_borda_erro',
                              cycle_id=None,
                              erro=type(_rank_exc).__name__)
                except Exception:
                    pass
    return ([candidatos[0]['symbol']]
            + [c['symbol'] for c in alternativos])


def _snapshot_available(view):
    """Gate de frescor do runner para o canal de candles POLLADO (refresh 30s).

    O snapshot_status legado exige close_age<=60, incompativel com poll de 30s:
    a idade da ultima barra fechada faz serra de 60-90s conforme a fase do
    poll, sem falha real (repro local 16:49: ca=62s aos 10s de execucao com
    refreshes chegando a cada ~30s; gate vermelho do host 16:44 com
    candle_age 84.99s e ticks saudaveis e o mesmo padrao). Com a chave
    candle_channel_age_s (feeds reais): canal vivo = ultima resposta VALIDA de
    candles recebida ha <=60s; guarda anti-stale/replay: as barras nao podem
    estar paradas ha >120s (1 barra de tolerancia). Sem a chave (fixtures e
    consumidores antigos), cai na semantica legada."""
    if type(view) is not dict:
        return False
    if 'market_status' in view and view.get('market_status') != 'open':
        # Agenda e gate OBRIGATORIO (Driver v15): ausente/divergente/vencida/
        # fechada recusa tambem na reserva e no dispatch, nao so habilita a
        # tolerancia de parse.
        return False
    if 'candle_channel_age_s' not in view:
        return view.get('snapshot_status') == 'available'
    ta = view.get('tick_age_s')
    ch = view.get('candle_channel_age_s')
    cl = view.get('candle_age_s')
    for v in (ta, ch, cl):
        if type(v) not in (int, float) or isinstance(v, bool) or not math.isfinite(v):
            return False
    # Piso de tick_age = -FUTURE_TICK_TOLERANCE_S SOMENTE quando a view traz
    # offset do servidor medido (server_offset_s nao-None): coerente com
    # ingest/snapshot do feed. Sem a chave (fixtures/consumidores antigos) o
    # piso segue 0: tick futuro = replay/relogio adulterado = recusa.
    ta_floor = (-ForexPublicFeed.FUTURE_TICK_TOLERANCE_S
                if view.get('server_offset_s') is not None else 0)
    return ta_floor <= ta <= 60 and 0 <= ch <= 60 and 0 <= cl <= 120


# v22x37q (decisão registrada): persistencia de operacoes com particao diaria,
# SO com --universo-forex-25 (loja registrada no boot). Sem loja o
# comportamento e o legado byte a byte (save_operation em ops/DEMO).
_OPS_LOJAS = {}


def _ops_loja(work_root):
    return _OPS_LOJAS.get(str(work_root))


def _ops_save(work_root, record, extra_symbols=None):
    loja = _ops_loja(work_root)
    if loja is None:
        return save_operation(work_root / 'ops', record,
                              extra_symbols=extra_symbols)
    return loja.save(record, extra_symbols=extra_symbols)


# Estado em memoria do ACK do espelho (epoch do pendente mais antigo ou None):
# lido pela tarefa de saude (thread) sem tocar na conexao SQLite do runner.
_ACK_ESTADO = {'desde': None, 'raizes': set()}


def _ack_espelhos(conn, work_root, *, conta='DEMO', code_hash='0' * 40,
                  extra_symbols=None):
    """ACK duravel do espelho ops/ (o dono): espelho ja gravado ->
    registra o ACK na SQLite; espelho ausente -> reescreve da outbox e so entao
    ACK. Falha de espelho deixa PENDENTE (o drain de startup e este mesmo
    chamado seguinte tentam de novo). NUNCA levanta."""
    try:
        from engine.application.forex_demo_terminal import (
            ack_estado, reconcilia_acks)
        res = reconcilia_acks(
            conn,
            carrega=lambda opid: _ops_load(
                work_root, conta=conta, operation_id=opid,
                extra_symbols=extra_symbols),
            salva=lambda rec: _ops_save(work_root, rec,
                                        extra_symbols=extra_symbols),
            conta=conta, code_hash=code_hash,
            provenance=_prov_conta(conta))
        _ACK_ESTADO['desde'] = ack_estado(conn, time.time())['desde']
        _ACK_ESTADO['raizes'].add(str(work_root))
        return res
    except Exception:
        return None


def _ack_saude_registra(sf, work_root, desde, agora):
    """Escritor da fonte 'ack_espelho' (nunca levanta)."""
    if type(desde) is not int or agora - desde <= 300.0:
        sf.registra(work_root, 'ack_espelho', True, agora=agora)
        return
    sf.registra(work_root, 'ack_espelho', True, agora=float(desde))
    sf.registra(work_root, 'ack_espelho', False, 'ack_pendente', agora=agora)


async def _ops_save_async(work_root, record, extra_symbols=None):
    loja = _ops_loja(work_root)
    if loja is None:
        return save_operation(work_root / 'ops', record,
                              extra_symbols=extra_symbols)
    return await loja.save_async(record, extra_symbols=extra_symbols)


def _ops_load(work_root, *, conta, operation_id, extra_symbols=None):
    loja = _ops_loja(work_root)
    if loja is None:
        return load_operation(work_root / 'ops', conta=conta,
                              operation_id=operation_id,
                              extra_symbols=extra_symbols)
    return loja.load(conta=conta, operation_id=operation_id,
                     extra_symbols=extra_symbols)


def _ops_path(work_root, conta, operation_id):
    loja = _ops_loja(work_root)
    if loja is not None:
        p = loja.path_of(conta, operation_id)
        if p is not None:
            return p
    return (work_root / 'ops' / conta /
            (hashlib.sha256(operation_id.encode('utf-8')).hexdigest()
             + '.json'))


def _ops_count(work_root, conta='DEMO'):
    loja = _ops_loja(work_root)
    if loja is not None:
        return loja.count(conta)
    ops_dir = work_root / 'ops' / conta
    return len(list(ops_dir.glob('*.json'))) if ops_dir.is_dir() else 0


def _ops_registra_loja(work_root, args, abrir=None):
    """So com universo-forex-25. Falha ao abrir = legado (nunca derruba)."""
    if not getattr(args, 'universo_forex_25', False):
        return None
    try:
        from engine.storage.forex_operation_store import OperationStore
        loja = OperationStore(work_root / 'ops')
        loja.abrir()
    except Exception:
        return None
    _OPS_LOJAS[str(work_root)] = loja
    return loja


def _merge_json_file(path, base, updates):
    payload = dict(base)
    if path.exists():
        try:
            payload.update(json.loads(path.read_text(encoding='utf-8')))
        except Exception:
            pass
    payload.update(updates)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(payload, allow_nan=False, sort_keys=True,
                              default=str), encoding='utf-8')
    tmp.replace(path)


_FALHAS_SALDO = {'erro': 0}


def _saldo_json(acao, *args, **kw):
    """Pacote 7 (ODT_SALDO_JSON, OFF): grava o saldo DEMO ja conhecido
    (boot/BUY/settle) em saldo.json, sem request extra. OFF = no-op."""
    if os.environ.get('ODT_SALDO_JSON') != '1':
        return False
    try:
        from engine.ops import saldo_json as _sj
        return getattr(_sj, acao)(*args, **kw)
    except Exception:
        # nunca derruba boot/BUY/settle por causa do saldo.json
        _FALHAS_SALDO['erro'] += 1
        return False


def _settlement_result(status):
    """TIE do parser vira 'neutral' nos pontos de persistencia (a evidencia e
    normalize_operation so conhecem win/loss/neutral; Driver, revisao b3546c5).
    """
    s = str(status).lower()
    return 'neutral' if s == 'tie' else s


def _mirror_matches(mirror, row, result, profit):
    """Espelho so vale quando bate com a DECISAO (symbol/direction/decided_at)
    E com o settlement (result/profit). Conflito = bloqueio, nunca preservar
    em silencio (Driver, revisao b3546c5)."""
    try:
        return (mirror['symbol'] == row[2] and mirror['direction'] == row[4]
                and int(mirror['decided_at']) == int(row[3])
                and mirror['result'] == _settlement_result(result)
                and float(mirror['profit']) == float(profit))
    except Exception:
        return False


def _drain_registra_excecao(work_root, exc):
    """Nunca levanta. Devolve drain_exc_class e drain_exc_site (arquivo:linha
    do ultimo frame, so o nome do arquivo), sem texto de mensagem nem PIN.
    O traceback vai para work_root/diag/drain_tb.txt (pathlib, mkdir
    parents); qualquer falha de escrita e ignorada."""
    import traceback
    out = dict(drain_exc_class=type(exc).__name__, drain_exc_site=None)
    try:
        tb = exc.__traceback__
        while tb is not None and tb.tb_next is not None:
            tb = tb.tb_next
        if tb is not None:
            out['drain_exc_site'] = '%s:%d' % (
                os.path.basename(tb.tb_frame.f_code.co_filename), tb.tb_lineno)
    except Exception:
        pass
    try:
        d = Path(work_root) / 'diag'
        d.mkdir(parents=True, exist_ok=True)
        with open(str(d / 'drain_tb.txt'), 'a', encoding='utf-8') as f:
            f.write(''.join(traceback.format_exception(exc)))
    except Exception:
        pass
    return out


_PRAZO_PROVA_MS = 900000


async def _cancela_tarefas(tarefas):
    """Cancela e espera (cancel + gather) as tasks de retentativa do unknown.
    Idempotente, nunca levanta; task ja concluida e ignorada."""
    pend = [t for t in (tarefas or ()) if not t.done()]
    for t in pend:
        t.cancel()
    if tarefas:
        await asyncio.gather(*tarefas, return_exceptions=True)


async def _reconcilia_boot_intents_pendentes(*, conn, session, now_ms,
                                             log_cycle=None, maximo=8):
    """Boot-reconcile (ordem do dono 14:24:37 + 14:58:07): UMA passada no
    startup sobre intents 'intent' pendentes (contract_id NULL — crash no
    meio do slot ou chave legada ':decision:' da migracao #291), que sem
    isso bloqueiam o par para sempre. Por linha: 1 leitura portfolio + 1
    profit_table READ-ONLY na sessao principal; a Deriv decide —
    liquidada -> settled com o contract_id da prova; nunca existiu ->
    resolved_no_buy (abandonada); qualquer outra forma -> manual_review,
    a linha segue pendente e o par continua bloqueado pela exposure
    (fail-closed). Prazo < 15 min = manual_review sem tocar (a analise ja
    recusa). Idempotente: rodada repetida no boot da o MESMO estado
    (linha terminal = 'noop', zero escrita). Nunca levanta, NUNCA buy,
    NUNCA ordem nova."""
    from engine.application.forex_demo_dispatch_ledger import (
        reconcilia_boot_intent_pendente)
    try:
        rows = conn.execute(
            "SELECT idempotency_key,created_ms FROM order_intents"
            " WHERE state='intent' AND contract_id IS NULL"
            ' ORDER BY created_ms LIMIT ?', (int(maximo),)).fetchall()
    except Exception:
        return []
    out = []
    for key, created_ms in rows:
        res = dict(status='manual_review', motivo='falha_na_reconciliacao')
        try:
            praw, prid = await session._portfolio_message()
            traw, trid = await session._profit_table_message(
                date_from=created_ms // 1000 - 60)
        except Exception:
            pass
        else:
            try:
                res = reconcilia_boot_intent_pendente(
                    conn, key=key, portfolio_raw=praw,
                    portfolio_request_id=prid, profit_raw=traw,
                    profit_request_id=trid, observed_ms=now_ms())
            except Exception:
                pass
        out.append(dict(key=key, result=res.get('status'),
                        motivo=res.get('motivo')))
        if log_cycle is not None:
            try:
                log_cycle(approved=False,
                          gate_reason='boot_reconcile_intent',
                          result=res.get('status'))
            except Exception:
                pass
    if out and log_cycle is not None:
        # Resumo do boot (ordem do dono 15:07:50): contagens por desfecho
        # no log do runner (o painel consome o cycle-log; web/ e da Muse).
        resumo = {'settled': 0, 'abandonada': 0, 'manual_review': 0}
        for e in out:
            if e['result'] == 'settled':
                resumo['settled'] += 1
            elif e['result'] == 'resolved_no_buy':
                resumo['abandonada'] += 1
            elif e['result'] == 'manual_review':
                resumo['manual_review'] += 1
        try:
            log_cycle(approved=False, gate_reason='boot_reconcile_resumo',
                      result='resumo', boot_reconcile=resumo)
        except Exception:
            pass
    return out


async def _reconcilia_unknowns_startup(*, conn, session, ref, now_ms,
                                       symbols=None, log_cycle=None,
                                       env=None, maximo=5, sleep=None,
                                       tarefas=None, _chaves=None):
    """Opt-in ODT_RECONCILIA_UNKNOWN=1 (decisão registrada, fora do perfil).
    UMA passada no startup, so quando existe intent 'unknown' sem contrato:
    por unknown, 1 leitura portfolio + 1 profit_table na sessao principal
    (so leitura, nunca buy/sell, sem loop, no maximo `maximo` unknowns).
    Prova da corretora -> resolved_no_buy com evidencia; senao segue
    unknown (manual_review). Desligado = [] sem tocar em nada. Nunca
    levanta: qualquer falha = manual_review daquele intent.
    Borda (decisão registrada): unknown com menos de 900 s desde a reserva ainda
    nao admite prova: NAO le nem decide ('aguardando_prazo'); se `sleep`
    foi dado agenda EXATAMENTE 1 retentativa (task, sem loop) para quando
    completar o prazo; na retentativa, prazo ainda nao cumprido ou sem
    prova = manual_review definitivo."""
    import os as _os
    from engine.application.forex_demo_dispatch_ledger import (
        reconcilia_unknown_opt_in)
    if (_os.environ if env is None else env).get(
            'ODT_RECONCILIA_UNKNOWN') != '1':
        return []
    try:
        rows = conn.execute(
            "SELECT idempotency_key,scope,decision_id,proposal_id,created_ms"
            " FROM order_intents WHERE state='unknown' AND contract_id IS NULL"
            " ORDER BY created_ms LIMIT ?", (int(maximo),)).fetchall()
        conhecidos = [r[0] for r in conn.execute(
            'SELECT contract_id FROM order_intents'
            ' WHERE contract_id IS NOT NULL').fetchall()]
    except Exception:
        return []
    out = []
    esperar = []
    for key, scope, did, proposal_id, created_ms in rows:
        if _chaves is not None and key not in _chaves:
            continue
        res = dict(status='manual_review', motivo='falha_na_reconciliacao')
        if now_ms() - created_ms < _PRAZO_PROVA_MS:
            if _chaves is None and sleep is not None:
                esperar.append((key, created_ms))
                out.append(dict(result='aguardando_prazo', motivo=None))
            else:
                out.append(dict(result='manual_review',
                                motivo='prazo_nao_cumprido'))
            continue
        try:
            row = conn.execute(
                'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
                'd.duration_s,d.approved,d.stake FROM decisions d'
                ' JOIN signals s ON s.id=d.signal_id WHERE d.id=?',
                (did,)).fetchone()
            if row is None:
                out.append(dict(result='manual_review')); continue
            _fx = frozenset(x for x in (symbols or ())
                            if x.startswith('frx') and x not in PAIRS) or None
            _ex = (frozenset(x for x in (symbols or ())
                             if x not in PAIRS and not x.startswith('frx'))
                   or None)
            ctx = load_or_create_risk_context(
                conn, pair_scopes={x: ref + ':' + _scope_ns(x) + ':' + x
                                   for x in (symbols or sorted(PAIRS))},
                now_ms=now_ms(), extra_symbols=_ex, forex_symbols=_fx)
            binding = ReservedDemoIntent(key, scope, proposal_id, row[2], row,
                                         created_ms, stake_gravado(row))
            praw, prid = await session._portfolio_message()
            traw, trid = await session._profit_table_message(
                date_from=created_ms // 1000 - 60)
            res = reconcilia_unknown_opt_in(
                conn, binding=binding, context=ctx, now_ms=now_ms(),
                portfolio_raw=praw, portfolio_request_id=prid,
                profit_raw=traw, profit_request_id=trid,
                known_contract_ids=conhecidos, env={
                    'ODT_RECONCILIA_UNKNOWN': '1'})
        except Exception:
            pass
        out.append(dict(result=res.get('status'), motivo=res.get('motivo')))
        if log_cycle is not None:
            try:
                log_cycle(approved=False, gate_reason='unknown_reconcilia',
                          result=res.get('status'))
            except Exception:
                pass
    if esperar:
        async def _retentativa(chaves, espera_s):
            try:
                await sleep(espera_s)
                await _reconcilia_unknowns_startup(
                    conn=conn, session=session, ref=ref, now_ms=now_ms,
                    symbols=symbols, log_cycle=log_cycle, env=env,
                    maximo=maximo, _chaves=chaves)
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
        espera = max(0.0, (max(c for _, c in esperar) + _PRAZO_PROVA_MS
                           - now_ms()) / 1000.0) + 1.0
        tarefa = asyncio.ensure_future(_retentativa(
            frozenset(k for k, _ in esperar), espera))
        if tarefas is not None:
            tarefas.append(tarefa)
    return out


def _resolve_orfas_sem_ordem(conn, *, now_ms, prova, pair_scopes,
                             extra_symbols=None, forex_symbols=None,
                             _chaves=None):
    # _chaves (issue 70 fatia 2b launcher): quando nao-None, so as orfas
    # cujas idempotency_keys estao no conjunto sao consideradas (conjunto
    # vazio = nenhuma). None = todas (comportamento anterior).
    """v22x37zz33 (issue 64, B5): intents orfas SEM ordem ('intent'/'unknown'
    com contract_id NULL) viram 'resolved_no_buy' SOMENTE com prova read-only
    de exposicao zerada na corretora (0 contratos em portfolio + 0 candidatos
    em profit_table desde a orfa mais antiga), na MESMA transacao do desfecho
    (persist_demo_corte_no_buy para 'intent'; persist_demo_unknown_resolved_no_buy
    para 'unknown'). Sem prova ou com candidato: NADA e escrito e cada orfa
    segue pendente ('manual_review_unknown') - o audit continua sujo e o
    HALT fail-closed permanece. Nunca retry de buy, nunca ordem nova."""
    rows = conn.execute(
        "SELECT idempotency_key,scope,decision_id,proposal_id,created_ms,state"
        " FROM order_intents WHERE state IN ('intent','unknown')"
        " AND contract_id IS NULL ORDER BY created_ms").fetchall()
    if _chaves is not None:
        rows = [r for r in rows if r[0] in _chaves]
    if not rows:
        return []
    if (type(prova) is not dict
            or prova.get('candidatos_portfolio') != 0
            or prova.get('candidatos_profit_table') != 0):
        return [dict(contract_id=None, result='manual_review_unknown')
                for _r in rows]
    out = []
    for key, scope, did, proposal_id, created_ms, state in rows:
        result = 'manual_review_unknown'
        try:
            row = conn.execute(
                'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
                'd.duration_s,d.approved,d.stake FROM decisions d'
                ' JOIN signals s ON s.id=d.signal_id WHERE d.id=?',
                (did,)).fetchone()
            if row is not None:
                ctx = load_or_create_risk_context(
                    conn, pair_scopes=pair_scopes, now_ms=now_ms,
                    extra_symbols=extra_symbols, forex_symbols=forex_symbols)
                binding = ReservedDemoIntent(key, scope, proposal_id, row[2],
                                             row, created_ms, stake_gravado(row))
                if state == 'intent':
                    persist_demo_corte_no_buy(
                        conn, binding=binding, context=ctx, now_ms=now_ms,
                        extra_symbols=extra_symbols,
                        forex_symbols=forex_symbols)
                else:
                    persist_demo_unknown_resolved_no_buy(
                        conn, binding=binding, context=ctx, now_ms=now_ms,
                        proof={'status': 'no_buy_proven',
                               'no_buy_proven': True,
                               'evidence': {
                                   'reserved_ms': created_ms,
                                   'candidatos_portfolio': 0,
                                   'candidatos_profit_table': 0}})
                result = 'settled'
        except Exception:
            result = 'manual_review_unknown'
        out.append(dict(contract_id=None, result=result))
    return out


def _resolve_intent_orfa_sem_compra(conn, *, decision_id, now_ms,
                                    pair_scopes, extra_symbols=None,
                                    forex_symbols=None, risk_context=None):
    """fix (c) (decisão registrada): a excecao do bloco da borda
    (risk_session_edge_error) acontece SEMPRE antes de qualquer frame
    BUY (o buy so sai com o kernel criado), entao a reserva desta
    decisao NAO tem como ter compra: ela vira resolved_no_buy pela
    MESMA transicao exata do corte da variante
    (persist_demo_corte_no_buy). Sem isso a intent ficava reservada
    ate a reconciliacao de boot e o launcher HALTAVA no fim do
    episodio (terminal_sem_prova). Sem intent pra decisao =
    'sem_intent'; intent fora do estado reservado (unknown/bought/
    terminal) = 'nao_reservada' (NUNCA toca: unknown segue para a
    reconciliacao com prova da corretora); persist falhou (estado
    divergente) = 'falha' e a intent segue pendente (fail-closed:
    audit sujo -> HALT). Nunca retry de buy, nunca ordem nova."""
    oi = conn.execute(
        'SELECT idempotency_key,scope,proposal_id,created_ms,state'
        ' FROM order_intents WHERE decision_id=?', (decision_id,)).fetchone()
    if oi is None:
        return 'sem_intent'
    if oi[4] != 'intent':
        return 'nao_reservada'
    row = conn.execute(
        'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
        'd.duration_s,d.approved,d.stake FROM decisions d'
        ' JOIN signals s ON s.id=d.signal_id WHERE d.id=?',
        (decision_id,)).fetchone()
    if row is None:
        return 'falha'
    ctx = risk_context
    if ctx is None:
        ctx = load_or_create_risk_context(
            conn, pair_scopes=pair_scopes, now_ms=now_ms,
            extra_symbols=extra_symbols, forex_symbols=forex_symbols)
    binding = ReservedDemoIntent(oi[0], oi[1], oi[2], row[2], row, oi[3],
                                 stake_gravado(row))
    try:
        persist_demo_corte_no_buy(
            conn, binding=binding, context=ctx, now_ms=now_ms,
            extra_symbols=extra_symbols, forex_symbols=forex_symbols)
    except Exception:
        return 'falha'
    return 'resolved_no_buy'


# Desfechos INFORMATIVOS do drain de boot (issue 70 fatia 2b launcher):
# par excluido do universo segue monitorado; estes resultados registram
# o acompanhamento e NUNCA bloqueiam o boot (o bloqueio real do par e o
# universo reduzido, decidido pelo launcher).
_DRAIN_RESULTADOS_INFORMATIVOS = frozenset(
    {'par_excluido_bloqueado', 'par_excluido_reconciliado'})


def _drain_boot_bloqueado(drain_report):
    """Boot segue BLOQUEADO por qualquer desfecho nao-settled do drain,
    EXCETO os informativos de par excluido (issue 70 fatia 2b launcher,
    condicao do dono 20:32: o bloqueio do par e o universo reduzido que
    so impede ENTRADA nova — o boot e o monitoramento seguem)."""
    return any(e['result'] != 'settled'
               and e['result'] not in _DRAIN_RESULTADOS_INFORMATIVOS
               for e in drain_report)


async def _drain_unsettled_contracts(*, conn, session, ref, risk, work_root,
                                     utc, now_ms, sleep, stop_flag, refusals,
                                     log_cycle, code_hash, symbols=None,
                                     conta='DEMO'):
    """Startup-drain (roteiro aceite 3, item separado): reconcilia contratos
    bought_unrecorded de execucoes anteriores (corte com contrato em aberto)
    pela profit_table READ-ONLY da Deriv, pelo contract_id gravado no SQLite
    local. Settlement confirmado -> settled com evidencia E save_operation no
    espelho ops/ (mesma persistencia do ciclo normal); inconclusivo ->
    manual_review_unknown; falha de consulta -> failed. Qualquer resultado
    nao-settled BLOQUEIA o ciclo no chamador (exit 3 / recusa). A consulta
    acontece MESMO com o prazo de settlement vencido (reinicio tardio e
    exatamente quando importa reconciliar); o poll so continua dentro do
    prazo. NUNCA retry de buy, nunca nova ordem para compensar. Intents
    reserved sem frame expiram sem ordem (a reserva exige frescor <2s);
    intents unknown sem receipt nao tem o que reconciliar."""
    out = []
    # Persistencia de ops: extras sinteticos so quando o universo os tem
    # (Driver, revisao R_100); forex-only segue o default fechado.
    extra_symbols = (frozenset(s for s in symbols if s not in PAIRS)
                     if symbols else None) or None
    rows = conn.execute(
        "SELECT idempotency_key,scope,decision_id,proposal_id,created_ms,"
        "contract_id FROM order_intents WHERE state='bought_unrecorded'"
        " AND contract_id IS NOT NULL ORDER BY created_ms").fetchall()
    for key, scope, did, proposal_id, created_ms, cid in rows:
        result = 'manual_review_unknown'
        try:
            row = conn.execute(
                'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
                'd.duration_s,d.approved,d.stake FROM decisions d'
                ' JOIN signals s ON s.id=d.signal_id WHERE d.id=?', (did,)).fetchone()
            if row is None:
                out.append(dict(contract_id=cid, result=result))
                continue
            # v22x36i: no risco, frx25 vai em forex_symbols (namespace
            # :forex:) e so os sinteticos em extra_symbols; a persistencia
            # (extra_symbols acima) segue como allowlist unica.
            _fx_drain = frozenset(s for s in (symbols or ())
                                  if s.startswith('frx') and s not in PAIRS) or None
            _ex_risco = (frozenset(s for s in (symbols or ())
                                   if s not in PAIRS and not s.startswith('frx'))
                         or None)
            ctx = load_or_create_risk_context(
                conn, pair_scopes={s: ref + ':' + _scope_ns(s) + ':' + s
                                   for s in (symbols or sorted(PAIRS))},
                now_ms=now_ms(), extra_symbols=_ex_risco,
                forex_symbols=_fx_drain)
            binding = ReservedDemoIntent(key, scope, proposal_id, row[2], row,
                                         created_ms, stake_gravado(row))
            ws, guard = session._verified_transport()
            session_guard = (lambda account, sock=None, g=guard:
                             account == ref and g(account, sock))
            deadline = created_ms / 1000 + DURATION_S + SETTLE_MARGIN_S + 60
            # Consulta SEMPRE ao menos uma vez, mesmo com o prazo vencido
            # (achado 2 do Driver na v13: o while nascia vencido num reinicio
            # tardio e o contrato mais antigo nunca era consultado).
            while not stop_flag['stop']:
                try:
                    raw, rid = await session._profit_table_message(
                        date_from=created_ms // 1000 - 60)
                except Exception:
                    result = 'failed'
                    refusals.record(reason='startup_drain_failed')
                    break
                try:
                    res = parse_demo_profit_table(
                        raw, request_id=rid, contract_id=cid,
                        account_ref=_account_from_scope(scope),
                        reserved_ms=created_ms, observed_ms=now_ms(),
                        **stake_kw(conn, cid))
                except ValueError as exc:
                    if str(exc) == 'settlement_not_due':
                        if utc() >= deadline:
                            break
                        await sleep(SETTLE_POLL_S)
                        continue
                    result = 'failed'
                    refusals.record(reason='settle_recheck_failed')
                    break
                if isinstance(res, DemoSettlementEvidence):
                    apply_demo_profit_table(
                        enabled=True, conn=conn, binding=binding, context=ctx,
                        risk=risk, raw=raw, request_id=rid,
                        observed_ms=now_ms(), session_guard=session_guard,
                        extra_symbols=_ex_risco, forex_symbols=_fx_drain)
                    evidence_dir = work_root / 'evidence'
                    evidence_dir.mkdir(exist_ok=True)
                    _merge_json_file(
                        evidence_dir / ('evidence-' + str(did) + '.json'),
                        dict(schema_version=1, conta=conta, symbol=row[2],
                             direction=row[4], decision_numeric_id=did,
                             environment=conta.lower()),
                        dict(profit_table=json.loads(raw),
                             result=_settlement_result(res.status),
                             profit=str(res.profit),
                             contract_id=cid,
                             drained_at_startup=True))
                    # Mesma persistencia do ciclo normal (achado 5 do ):
                    # espelho ops/ idempotente por contrato, MESMA identidade
                    # deterministica op:<cid> do ciclo (revisao Driver, v15).
                    _ops_save(work_root, dict(
                        schema_version=1,
                        operation_id='op:' + str(cid), conta=conta,
                        symbol=row[2], direction=row[4], decided_at=row[3],
                        result=_settlement_result(res.status), profit=float(res.profit),
                        confidence=None, provenance=_prov_conta(conta),
                        code_hash=code_hash), extra_symbols=extra_symbols)
                    _ack_espelhos(conn, work_root, conta=conta, code_hash=code_hash,
                                  extra_symbols=extra_symbols)
                    # v22x22 (decisão registrada): memorias dos agentes
                    # tambem no reconcile; entry_s derivado da
                    # evidencia (sell_time - duration_s), NUNCA
                    # inventado; o match no export e por
                    # (symbol, entry_s).
                    _entry_s_mem = int((res.sell_time - row[6])
                                       // DURATION_S * DURATION_S)
                    _persist_agent_settlement_memories(
                        work_root, cycle_id=None, symbol=row[2],
                        direction=row[4], decided_at=row[3], cid=cid,
                        result=_settlement_result(res.status),
                        profit=float(res.profit), settled_at=res.sell_time,
                        code_hash=code_hash, entry_s=_entry_s_mem,
                        log_cycle=log_cycle, extra_symbols=extra_symbols,
                        conta=conta)
                    result = 'settled'
                    break
                if res.get('status') != 'pending_settlement':
                    # Inconclusivo definitivo para esta subida: mantem
                    # manual_review_unknown (a proxima subida tenta de novo).
                    break
                if utc() >= deadline:
                    break
                await sleep(SETTLE_POLL_S)
        except Exception as _drain_exc:
            # v22x37zz28s (decisão registrada): o handler NUNCA levanta (antes um
            # open('/tmp/...') fixo falhava no Windows e mascarava a causa).
            _drain_diag = _drain_registra_excecao(work_root, _drain_exc)
            result = 'failed'
            refusals.record(reason='startup_drain_failed')
            try:
                log_cycle(gate_reason='startup_drain_exc', **_drain_diag)
            except Exception:
                pass
        out.append(dict(contract_id=cid, result=result))
        log_cycle(gate_reason='startup_drain', result=result)
    # Ressalva do Driver (v15): intents ja settled cuja PROJECAO ficou para
    # tras (corte entre o apply e a gravacao do espelho ops/evidencia) sao
    # reconciliados aqui. Espelho op:<cid> idempotente (MESMA identidade
    # deterministica do ciclo normal: contrato liquidado normalmente NUNCA e
    # tratado como projecao ausente) + evidencia, SEM re-aplicar risk. A prova
    # LOCAL so vale quando comprova ESTE contrato/conta/decisao E a
    # profit_table gravada re-parseia para ESTE contract_id/resultado
    # (revisao Driver); espelho presente NAO dispensa evidencia valida (e
    # vice-versa). Faltando qualquer um: UMA re-consulta profit_table
    # read-only (sem poll) e reparo do que falta. Falha de reparo = 'failed'
    # (bloqueia o ciclo no chamador).
    settled_rows = conn.execute(
        "SELECT idempotency_key,scope,decision_id,created_ms,contract_id"
        " FROM order_intents WHERE state='settled' AND contract_id IS NOT NULL"
        " ORDER BY created_ms").fetchall()
    for key, scope, did, created_ms, cid in settled_rows:
        op_id = 'op:' + str(cid)
        try:
            mirror = _ops_load(work_root, conta=conta,
                               operation_id=op_id,
                               extra_symbols=extra_symbols)
        except Exception:
            mirror = None  # ilegivel: o save abaixo falha fechado em conflito
        ev_path = work_root / 'evidence' / ('evidence-' + str(did) + '.json')
        try:
            ev = json.loads(ev_path.read_text(encoding='utf-8'))
        except Exception:
            ev = None
        # Prova local VALIDA: vinculo com este contrato/conta/decisao E a
        # leitura gravada re-parseia para este contract_id/resultado.
        # v22x33 (bug das 6 falhas da completa do 5024d87): desde o v22x30
        # a evidencia pode ser 'poc' (fonte principal aprovada, dono
        # 11:12:16) - antes so 'profit_table' era aceita aqui, e o reparo
        # de projecao de um settlement POC caia SEMPRE na re-consulta de
        # rede (startup_drain_failed se ela falha, com o contrato ja
        # reconciliado). A fonte gravada manda no parser.
        ev_ok = False
        ev_fonte = None
        if (type(ev) is dict and ev.get('conta') == conta
                and ev.get('decision_numeric_id') == did
                and ev.get('result') in ('win', 'loss', 'neutral', 'tie')
                and ev.get('profit') is not None
                and ('contract_id' not in ev or ev.get('contract_id') == cid)):
            if type(ev.get('poc')) is dict:
                ev_fonte = ('poc', parse_demo_poc_settlement)
            elif type(ev.get('profit_table')) is dict:
                ev_fonte = ('profit_table', parse_demo_profit_table)
        if ev_fonte is not None:
            try:
                res_ev = ev_fonte[1](
                    json.dumps(ev[ev_fonte[0]], allow_nan=False),
                    request_id=ev[ev_fonte[0]].get('req_id'),
                    contract_id=cid, account_ref=_account_from_scope(scope),
                    reserved_ms=created_ms, observed_ms=now_ms(),
                    **stake_kw(conn, cid))
                ev_ok = (isinstance(res_ev, DemoSettlementEvidence)
                         and _settlement_result(res_ev.status)
                         == _settlement_result(ev['result'])
                         and str(res_ev.profit) == str(ev['profit']))
            except Exception:
                ev_ok = False
        row = conn.execute(
            'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
            'd.duration_s,d.approved,d.stake FROM decisions d'
            ' JOIN signals s ON s.id=d.signal_id WHERE d.id=?', (did,)).fetchone()
        if row is None:
            refusals.record(reason='startup_drain_failed')
            out.append(dict(contract_id=cid, result='failed',
                            projection_repair=True))
            log_cycle(gate_reason='startup_drain_projection', result='failed')
            continue
        if mirror is not None and ev_ok:
            if _mirror_matches(mirror, row, ev['result'], ev['profit']):
                continue  # projecao completa E consistente: ciclo normal cai AQUI
            # Espelho valido em FORMATO mas em conflito com a decisao/prova:
            # BLOQUEIA, sem preservar em silencio (Driver, revisao b3546c5).
            refusals.record(reason='startup_drain_failed')
            out.append(dict(contract_id=cid, result='failed',
                            projection_repair=True))
            log_cycle(gate_reason='startup_drain_projection', result='failed')
            continue
        result = 'failed'
        try:
            if mirror is None and ev_ok:
                # Reparo SEM rede: a evidencia local VALIDADA comprova o
                # settlement; so o espelho ficou para tras.
                _ops_save(work_root, dict(
                    schema_version=1, operation_id=op_id, conta=conta,
                    symbol=row[2], direction=row[4], decided_at=row[3],
                    result=_settlement_result(ev['result']),
                    profit=float(ev['profit']),
                    confidence=None, provenance=_prov_conta(conta),
                    code_hash=code_hash), extra_symbols=extra_symbols)
                _merge_json_file(
                    ev_path,
                    dict(schema_version=1, conta=conta, symbol=row[2],
                         direction=row[4], decision_numeric_id=did,
                         environment=conta.lower()),
                    dict(projection_repair=True))
                result = 'settled'
            else:
                raw, rid = await session._profit_table_message(
                    date_from=created_ms // 1000 - 60)
                res = parse_demo_profit_table(
                    raw, request_id=rid, contract_id=cid,
                    account_ref=_account_from_scope(scope),
                    reserved_ms=created_ms, observed_ms=now_ms(),
                    **stake_kw(conn, cid))
                if (isinstance(res, DemoSettlementEvidence)
                        and mirror is not None
                        and not _mirror_matches(mirror, row, res.status,
                                                res.profit)):
                    # Espelho presente em conflito com a resposta do broker:
                    # BLOQUEIA, sem sobrescrever nem declarar completo.
                    pass
                elif isinstance(res, DemoSettlementEvidence):
                    evidence_dir = work_root / 'evidence'
                    evidence_dir.mkdir(exist_ok=True)
                    _merge_json_file(
                        evidence_dir / ('evidence-' + str(did) + '.json'),
                        dict(schema_version=1, conta=conta, symbol=row[2],
                             direction=row[4], decision_numeric_id=did,
                             environment=conta.lower()),
                        dict(profit_table=json.loads(raw),
                             result=_settlement_result(res.status),
                             profit=str(res.profit),
                             contract_id=cid,
                             drained_at_startup=True,
                             projection_repair=True))
                    if mirror is None:
                        _ops_save(work_root, dict(
                            schema_version=1, operation_id=op_id, conta=conta,
                            symbol=row[2], direction=row[4], decided_at=row[3],
                            result=_settlement_result(res.status), profit=float(res.profit),
                            confidence=None, provenance=_prov_conta(conta),
                            code_hash=code_hash), extra_symbols=extra_symbols)
                    result = 'settled'
        except Exception:
            result = 'failed'
        if result != 'settled':
            refusals.record(reason='startup_drain_failed')
        out.append(dict(contract_id=cid, result=result, projection_repair=True))
        log_cycle(gate_reason='startup_drain_projection', result=result)
    # v22x37zz33 (issue 64, B5): orfas sem ordem ('intent'/'unknown' com
    # contract_id NULL) - reserva nunca sai de 'intent' fora do dispatch e
    # unknown sem receipt nao tem contrato a reconciliar. Com a prova
    # read-only de exposicao zerada (portfolio + profit_table SEM candidato
    # desde a orfa mais antiga), cada orfa vira resolved_no_buy na MESMA
    # transacao do desfecho e o boot segue SEM derrubar o sistema. Prova
    # indisponivel ou com candidato = pendente (rc 3 / audit sujo -> HALT
    # fail-closed, como antes).
    # issue 70 fatia 2b (criterio do dono): orfa de par FORA do universo
    # ativo (par bloqueado por manual_review, excluido pelo launcher via
    # --excluir-symbols) NAO entra na janela da prova nem no desfecho:
    # segue pendente (o bloqueio do par e exatamente isso) sem derrubar o
    # boot nem poluir a prova das orfas ATIVAS. Escopo ilegivel = ativa
    # (fail-closed, comportamento anterior).
    _universo_o = frozenset(symbols or sorted(PAIRS))
    _orfa_rows = conn.execute(
        "SELECT idempotency_key,scope,created_ms FROM order_intents"
        " WHERE state IN ('intent','unknown')"
        " AND contract_id IS NULL").fetchall()
    _ativas_o = []
    _excluidas_o = []
    for _k_o, _sc_o, _cms_o in _orfa_rows:
        _sym_o = _simbolo_do_scope(_sc_o)
        if _sym_o is None or _sym_o in _universo_o:
            _ativas_o.append((_k_o, _cms_o))
        else:
            _excluidas_o.append((_k_o, _sym_o, _cms_o))
    _fx_o = (frozenset(x for x in (symbols or ())
                       if x.startswith('frx') and x not in PAIRS) or None)
    _ex_o = (frozenset(x for x in (symbols or ())
                       if x not in PAIRS and not x.startswith('frx'))
             or None)
    _scopes_o = {x: ref + ':' + _scope_ns(x) + ':' + x
                 for x in sorted(set(symbols or sorted(PAIRS))
                                 | {_s for _k, _s, _c in _excluidas_o})}

    async def _prova_exposicao_zerada(_desde_ms):
        try:
            _raw_port, _rid_port = await session._portfolio_message()
            _raw_pt, _rid_pt = await session._profit_table_message(
                date_from=int(_desde_ms // 1000) - 60)
            return dict(
                candidatos_portfolio=len(
                    (json.loads(_raw_port).get('portfolio') or {})
                    .get('contracts') or []),
                candidatos_profit_table=len(
                    (json.loads(_raw_pt).get('profit_table') or {})
                    .get('transactions') or []))
        except Exception:
            return None

    _chaves_o = {_k_o for _k_o, _cms_o in _ativas_o}
    _orfa_min = min((_cms_o for _k_o, _cms_o in _ativas_o), default=None)
    if _orfa_min is not None:
        _prova_orfa = await _prova_exposicao_zerada(_orfa_min)
        for _ro in _resolve_orfas_sem_ordem(
                conn, now_ms=now_ms(), prova=_prova_orfa,
                pair_scopes=_scopes_o, extra_symbols=_ex_o,
                forex_symbols=_fx_o, _chaves=_chaves_o):
            out.append(_ro)
            log_cycle(gate_reason='startup_drain_orfa', result=_ro['result'])
    # issue 70 fatia 2b launcher (condicao do dono 20:32): par excluido
    # SEGUE MONITORADO — a exclusao so bloqueia ENTRADA nova. A orfa do
    # par bloqueado e reconciliada assim que a prova read-only de
    # exposicao zerada a cobre (janela desde a orfa MAIS ANTIGA do DB,
    # ativa ou nao): e a reconciliacao PROVADA que desbloqueia o par.
    # Sem prova, segue pendente (bloqueado). O desfecho aqui e
    # INFORMATIVO ('par_excluido_*'): NUNCA bloqueia o boot.
    if _excluidas_o:
        _orfa_min_x = min(_cms_o for _k_o, _sc_o, _cms_o in _orfa_rows)
        _prova_x = await _prova_exposicao_zerada(_orfa_min_x)
        _outs_x = _resolve_orfas_sem_ordem(
            conn, now_ms=now_ms(), prova=_prova_x,
            pair_scopes=_scopes_o, extra_symbols=_ex_o,
            forex_symbols=_fx_o,
            _chaves={_k_o for _k_o, _s_o, _c_o in _excluidas_o})
        for (_k_x, _sym_x, _cms_x), _ro in zip(_excluidas_o, _outs_x):
            _res_x = ('par_excluido_reconciliado'
                      if _ro['result'] == 'settled'
                      else 'par_excluido_bloqueado')
            out.append(dict(contract_id=None, result=_res_x))
            log_cycle(gate_reason='startup_drain_orfa', result=_res_x,
                      symbol=_sym_x)
    return out


def _feed_contexts(agents, feeds, *, h1_candles=None,
                   base_study_map=None, azathoth_returns_map=None,
                   risk_text=None):
    """Contextos por agente a partir dos feeds publicos; ausente -> voto unavailable.
    Kwarg ADITIVO h1_candles (v22x36f grafico H1, decisão registrada): velas
    H1 read-only da Deriv para o mtf_trend; default None = legado.
    Kwarg ADITIVO base_study_map (estudo de base, decisão registrada):
    {symbol: {(hora, sinal): celula}} do cache M15 longo; o resumo
    entra no contexto das 5 LLMs de direcao so sob ODT_GRAFICO=1.
    Kwarg ADITIVO azathoth_returns_map (Azathoth longo, decisão registrada):
    {symbol: [returns M1 ~2 semanas]}; substitui SO o 'returns' do
    contexto do timemachine sob ODT_APRENDIZADO_NUMERICO=1.
    Kwarg ADITIVO risk_text (indices Stooq + F&G, assistente):
    string de contexto risk-on/off GLOBAL injetada nas 5 LLMs de
    direcao (fora das source_keys) so sob ODT_STOOQ_FNG=1;
    informativo, NUNCA instrucao."""
    pool = {}
    for symbol, feed in feeds.items():
        view = feed.snapshot(time.time(), time.monotonic())
        if not _snapshot_available(view):
            continue
        closed = list(view['candle_batch'].closed) if view['candle_batch'] else []
        indicators = {}
        if len(closed) >= 50:
            try:
                full = compute_indicators(closed)
                if all(math.isfinite(v) for v in full.values()):
                    indicators = full
            except (ValueError, KeyError, TypeError, ZeroDivisionError):
                indicators = {}
        returns = [c.close / p.close - 1 for c, p in zip(closed[1:], closed[:-1])
                   if c.close > 0 and p.close > 0]
        # v20 (decisão registrada, PRIORIDADE insumos): wiring real dos
        # especialistas — close do ultimo candle fechado e regime pelo
        # classificador do engine (detect_regime, regras da TAREFA 03;
        # NENHUM limiar novo). gross_payout chega pela sonda read-only de
        # proposal gravada no feed pelo runner (atributo aditivo; fakes
        # pinados sem o atributo seguem com None = abstencao).
        close = None
        if closed:
            last_close = closed[-1].close
            if (type(last_close) in (int, float) and last_close > 0
                    and math.isfinite(last_close)):
                close = float(last_close)
        regime = None
        if indicators and closed:
            try:
                regime = str(detect_regime(closed, indicators).value)
            except (ValueError, KeyError, TypeError, ZeroDivisionError):
                regime = None
        gross_payout = getattr(feed, '_odt_gross_payout', None)
        if (type(gross_payout) not in (int, float) or isinstance(gross_payout, bool)
                or not math.isfinite(gross_payout) or gross_payout <= 1):
            gross_payout = None
        pool[symbol] = dict(indicators=indicators, returns=returns, regime=regime,
                            close=close, gross_payout=gross_payout,
                            duration_s=DURATION_S, granularity_s=60)
        # v22x36f grafico 2/4 (decisão registrada, item 8) + 13c: estudo
        # de grafico calculado por simbolo, atras de ODT_GRAFICO=1
        # (default OFF = contexto legado byte-identico). Fail-closed:
        # qualquer falha = chaves ausentes, nunca derruba o ciclo.
        if (os.environ.get('ODT_GRAFICO') or '') == '1':
            try:
                from engine.signals.chart_study import compute_chart_study
                sinais = compute_chart_study(closed, h1_candles=h1_candles)
                if type(sinais) is dict and sinais:
                    pool[symbol]['chart_signals'] = sinais
                ultima = closed[-1]
                pool[symbol]['chart_last_candle'] = {
                    'open': ultima.open, 'high': ultima.high,
                    'low': ultima.low, 'close': ultima.close}
                # grafico 3/4 (decisão registrada): ~20 velas OHLC compactas
                # para os LLMs de direcao (nao so o resumo).
                pool[symbol]['candles_ohlc'] = [
                    {'o': c.open, 'h': c.high, 'l': c.low, 'c': c.close}
                    for c in closed[-20:]]
            except Exception:
                pool[symbol].pop('chart_signals', None)
                pool[symbol].pop('chart_last_candle', None)
                pool[symbol].pop('candles_ohlc', None)
    contexts = {}
    for agent in agents:
        keys = getattr(agent, 'source_keys', None)
        if not keys:
            continue
        per = {}
        for symbol, values in pool.items():
            for key in keys:
                if key in values and values[key] not in (None, '', [], {}):
                    per.setdefault(key, values[key])
        contexts[agent.name] = per
    # v22x36f estudo de base (decisão registrada): resumo curto do
    # historico longo M15 injetado DIRETO no contexto das 5 LLMs de
    # direcao (fora das source_keys: chave ausente nunca vira voto
    # 'unavailable') - informativo, NUNCA instrucao. Opt-in
    # ODT_GRAFICO=1; sem cache = sem chave (byte-identico).
    if ((os.environ.get('ODT_GRAFICO') or '') == '1'
            and type(base_study_map) is dict):
        for symbol, estudo in base_study_map.items():
            if type(estudo) is not dict or not estudo:
                continue
            try:
                from engine.data.base_study import resumo_base_texto
                resumo = resumo_base_texto(estudo, symbol)
            except Exception:
                continue
            if type(resumo) is not str or not resumo:
                continue
            for nome in ('favor', 'contra', 'multiround_debate',
                         'risk_debate', 'synthesis'):
                ctx = contexts.get(nome)
                if type(ctx) is dict:
                    ctx['base_study_summary'] = resumo
            break
    # v22x36f Azathoth longo (decisão registrada, fila 13:48): o MC do
    # timemachine amostra returns M1 de ~2 semanas (cache diario
    # Deriv read-only) em vez da janela curta do feed. Opt-in
    # ODT_APRENDIZADO_NUMERICO=1; sem cache = returns legado.
    # v22x36f indices + F&G (assistente): contexto risk-on/off
    # global nas 5 LLMs de direcao (fora das source_keys, mesmo
    # padrao do base_study_summary); informativo, NUNCA instrucao.
    # Opt-in ODT_STOOQ_FNG=1; sem texto = sem chave (byte-identico).
    if ((os.environ.get('ODT_STOOQ_FNG') or '') == '1'
            and type(risk_text) is str and risk_text):
        for nome in ('favor', 'contra', 'multiround_debate',
                     'risk_debate', 'synthesis'):
            ctx = contexts.get(nome)
            if type(ctx) is dict:
                ctx['risk_context'] = risk_text
    if ((os.environ.get('ODT_APRENDIZADO_NUMERICO') or '') == '1'
            and type(azathoth_returns_map) is dict):
        ctx = contexts.get('timemachine')
        if type(ctx) is dict and type(ctx.get('returns')) is list:
            for _sym, returns in azathoth_returns_map.items():
                if type(returns) is list and len(returns) >= 30:
                    ctx['returns'] = returns
                    break
    return contexts


# v22p (decisão registrada): o teste 1 exige os 11 agentes de verdade; sem
# pacote de noticias o Fumi (analyst_news, source_key forex_news_packet,
# team.py) vota 'unavailable' POR CONSTRUCAO (base.py: chave ausente).
# Injecao opt-in por env ODT_FOREX_NEWS_DB (default OFF = legado byte-
# identico): le o SQLite do NewsRuntime SOMENTE LEITURA (LocalSourceContext
# abre mode=ro) e injeta o MESMO pacote do app geral
# (forex_prepared_context). DB ausente, simbolo nao-forex ou sem itens =
# sem injecao (fail-closed, Fumi segue 'unavailable' com o motivo exato).
def _fontes_news_para_symbol(symbol):
    """v22w2: fontes de news relevantes para o par; () para simbolo fora
    do padrao frxXXXYYY. v22x36f (item 2): mapa unico no registry
    (currency_news_sources), 8 moedas com banco central oficial."""
    if type(symbol) is not str or len(symbol) < 7:
        return ()
    currencies = {symbol[3:6], symbol[6:9]}
    return currency_news_sources(currencies)


def _fontes_news_vivas(db, now_epoch, sources):
    """v22w2 (Driver 00:07 item 2): conjunto das fontes com coleta VIVA:
    fetched_at <= 1h, NUNCA futuro (relogio adulterado nao conta) e,
    quando o status JSON do NewsRuntime existe (irmao do DB ou
    ODT_FOREX_NEWS_STATUS), ultima coleta HTTP 200/304. Falha real de
    coleta derruba a fonte MESMO com cache fresco no DB; status
    ausente/ilegivel ou fonte sem http_status = sem veto (comportamento
    anterior)."""
    vivas = set()
    if not sources or not db:
        return vivas
    try:
        marks = ','.join('?' * len(sources))
        with closing(sqlite3.connect('file:%s?mode=ro' % db, uri=True)) as c:
            rows = c.execute(
                'SELECT source, max(fetched_at) FROM source_items '
                'WHERE source IN (%s) GROUP BY source' % marks,
                tuple(sources)).fetchall()
    except Exception:
        return vivas
    status_path = (os.environ.get('ODT_FOREX_NEWS_STATUS') or '').strip()
    if not status_path:
        status_path = str(Path(db).parent / 'news_runtime_status.json')
    try:
        from engine.ops.durable_json import read_text_com_retry as _rt_com_retry
        st_sources = (json.loads(_rt_com_retry(status_path, encoding='utf-8')) or {}).get('sources') or {}
    except Exception:
        st_sources = {}
    for src, fetched in rows:
        if fetched is None or fetched > now_epoch + 60:
            continue
        st = st_sources.get(src)
        if type(st) is dict:
            http = st.get('http_status')
            if http is not None and http not in (200, 304):
                continue
        if now_epoch - fetched <= 3600:
            vivas.add(src)
    return vivas


def _injeta_memoria_aprendizado(contexts, work_root, symbol, *,
                                extra_symbols=None):
    """v22x36f (decisão registrada, aprovado 12:39-12:41): memoria do
    aprendizado no prompt das 6 LLMs - historico recente do proprio
    agente + operacoes passadas parecidas (par+direcao+regime quando
    houver amostra; direcao proposta ainda nao existe na coleta,
    entao a secao de semelhantes fica para a leitura do agente).
    Opt-in por env ODT_APRENDIZADO_LLM=1 (default OFF = contexto
    byte-identico; LIGADO no candidato final). Fail-closed: qualquer
    falha NUNCA derruba o ciclo nem altera o contexto."""
    if os.environ.get('ODT_APRENDIZADO_LLM') != '1':
        return
    if type(contexts) is not dict or type(symbol) is not str:
        return
    try:
        from engine.data.agent_learning import (prompt_memoria_texto,
                                                sessao_gmt)
        for papel in _LLM_AGENT_IDS:
            texto = prompt_memoria_texto(
                Path(work_root) / 'agents-memory', papel, symbol=symbol,
                extra_symbols=extra_symbols,
                # v22x36f itens 2/4 (decisão registrada): memoria cruzada por
                # moeda + preferencia pela sessao GMT atual na leitura.
                sessao=sessao_gmt(time.time()), incluir_moeda=True)
            if texto:
                contexts.setdefault(papel, {})['aprendizado_memoria'] = texto
    except Exception as _exc:
        from engine.data.falha_memoria import registra_falha
        registra_falha('memoria_no_prompt', _exc)
        return


async def _mapas_contexto_off_thread(work_root, symbol, *,
                                     grafico_on, numerico_on):
    """v22x36zw (decisão registrada): leitura dos caches base-study/azathoth
    (json.loads de ~1-2MB por par) FORA do loop (to_thread) - no dry
    621f9384 a montagem do contexto na coleta ajudou a travar o loop
    ~7,6s. Flags OFF = {} (kwargs legados byte-identicos)."""
    out = {}
    if grafico_on:
        out['base_study_map'] = {
            symbol: await asyncio.to_thread(
                _carrega_base_study, work_root, symbol)}
    if numerico_on:
        out['azathoth_returns_map'] = {
            symbol: await asyncio.to_thread(
                _azathoth_returns_longo, work_root, symbol)}
    return out


async def _injeta_memoria_off_thread(contexts, work_root, symbol, *,
                                     extra_symbols=None):
    """v22x36zw (decisão registrada): memoria de aprendizado (leituras
    JSON/DB dos 6 papeis) FORA do loop (to_thread). Flag OFF = no-op
    (a funcao interna ja retorna sem tocar no contexto)."""
    await asyncio.to_thread(_injeta_memoria_aprendizado, contexts,
                            work_root, symbol,
                            extra_symbols=extra_symbols)


async def _resumo_aprendizado_off_thread(work_root, symbol, *,
                                         extra_symbols=None):
    """v22x36zw (decisão registrada): resumo de resultados p/ o pacote de
    memoria PRE-COMPUTADO fora do loop (to_thread) - o lambda legado
    rodava a leitura JSON sync DENTRO da coleta. Capturado no inicio
    do ciclo (a memoria so muda em dispatch; conteudo equivalente).
    Flag OFF = None (contrato legado: sem o campo)."""
    if os.environ.get('ODT_APRENDIZADO_LLM') != '1':
        return None
    return await asyncio.to_thread(_resumo_resultados_memoria,
                                   work_root, symbol,
                                   extra_symbols=extra_symbols)


def _eventos_ff_para_symbol(symbol, events, *, limite=10):
    """v22x36f item 9 (decisão registrada): eventos Forex Factory das moedas
    do par dos eventos crus do runtime (cache >=1h) p/ o pacote do
    Fumi. Informativo; lista vazia sem evento valido (nunca fabrica)."""
    if (type(symbol) is not str or len(symbol) < 9
            or type(events) not in (list, tuple)):
        return []
    moedas = {symbol[3:6], symbol[6:9], 'All'}
    saida = []
    for ev in events:
        if type(ev) is not dict:
            continue
        titulo = ev.get('title')
        moeda = ev.get('currency')
        epoch = ev.get('epoch')
        if (type(titulo) is not str or not titulo.strip()
                or moeda not in moedas
                or type(epoch) not in (int, float)
                or isinstance(epoch, bool)):
            continue
        saida.append({'source': 'forex_factory',
                      'title': titulo.strip()[:200], 'currency': moeda,
                      'epoch': int(epoch),
                      'impact': ev.get('impact'),
                      'forecast': ev.get('forecast'),
                      'previous': ev.get('previous')})
        if len(saida) >= limite:
            break
    return saida


def _sentimento_myfxbook(db, symbol):
    """v22x36f item 1 (decisão registrada): sentimento Myfxbook do par no
    pacote do Fumi (contexto retail, INFORMATIVO - nunca voto nem
    gate). Tabela ausente/par fora da whitelist/sem dado fresco =
    None (fail-closed, pacote segue sem o campo)."""
    if type(symbol) is not str or not symbol.startswith('frx'):
        return None
    try:
        import sqlite3 as _sq
        from engine.data.myfxbook_sentiment import (
            create_myfxbook_collector)
        with _sq.connect('file:%s?mode=ro' % db, uri=True) as conn:
            coletor = create_myfxbook_collector(conn, enabled=True)
            if coletor is None:
                return None
            latest = coletor.latest_from_db()
    except Exception:
        return None
    snap = latest.get(symbol[3:])
    if snap is None:
        return None
    return {'symbol': symbol, 'long_pct': snap.long_percentage,
            'short_pct': snap.short_percentage,
            'fetched_at': snap.fetched_at,
            'quality_flags': list(snap.quality_flags),
            'aviso': 'sentimento retail; contexto, nunca probabilidade'}


def _gdelt_contexto(symbol, *, limite=5, window_s=6 * 3600, now=None):
    """v22x36f item 1 (decisão registrada): artigos GDELT Doc recentes que
    citam as moedas do par, como contexto macro do Fumi (INFORMATIVO,
    nunca voto nem gate). Leitura read-only da tabela
    gdelt_doc_articles (ODT_GDELT_DOC_DB); DB ausente/sem artigo = []
    (fail-closed, pacote segue sem o campo)."""
    db = (os.environ.get('ODT_GDELT_DOC_DB') or '').strip()
    if not db or type(symbol) is not str or not symbol.startswith('frx'):
        return []
    if type(now) not in (int, float) or isinstance(now, bool):
        now = time.time()
    moedas = (symbol[3:6], symbol[6:9])
    try:
        import sqlite3 as _sq
        with _sq.connect('file:%s?mode=ro' % db, uri=True) as conn:
            rows = conn.execute(
                'SELECT title, domain, published_epoch FROM '
                'gdelt_doc_articles WHERE published_epoch BETWEEN ? AND ? '
                'AND fetched_at BETWEEN ? AND ? ORDER BY published_epoch '
                'DESC LIMIT 50',
                (int(now) - window_s, int(now), int(now) - 3600,
                 int(now))).fetchall()
    except Exception:
        return []
    saida = []
    for titulo, dominio, publicado in rows:
        if type(titulo) is not str or not titulo.strip():
            continue
        if not any(m in titulo for m in moedas):
            continue
        saida.append({'title': titulo.strip()[:200],
                      'domain': dominio,
                      'published_epoch': publicado,
                      'source': 'gdelt_doc'})
        if len(saida) >= limite:
            break
    return saida


def _fxnewsbias_contexto(symbol):
    """v22x36f item 1 (decisão registrada): viés FXNewsBias das moedas do par
    como contexto do Fumi (INFORMATIVO, summary sem scores brutos).
    Lê o JSON baixado em ODT_FXNEWSBIAS_JSON; arquivo ausente, par
    fora das 8 majors ou dado velho >8h = None (fail-closed)."""
    path = (os.environ.get('ODT_FXNEWSBIAS_JSON') or '').strip()
    if not path or type(symbol) is not str or not symbol.startswith('frx'):
        return None
    try:
        from engine.data.forex_sentiment import (
            AssetClass, MarketDomain, VALID_FOREX_PAIRS,
            build_fxnewsbias_context, parse_fxnewsbias_json)
        with open(path, 'r', encoding='utf-8') as fh:
            payload = parse_fxnewsbias_json(fh.read())
        ctx = build_fxnewsbias_context(
            payload=payload, symbol=symbol[3:],
            market_domain=MarketDomain.BINARY,
            asset_class=AssetClass.FOREX,
            allowed_symbols=VALID_FOREX_PAIRS, enabled=True)
    except Exception:
        return None
    if ctx is None:
        return None
    return {'summary': ctx.summary, 'attribution': ctx.attribution,
            'source_url': ctx.source_url,
            'delay_hours': ctx.delay_hours,
            'aviso': 'vies direcional atrasado; contexto, nunca voto'}


def _calendario_economico(db, symbol, now_epoch):
    """v22x36f item 1 (decisão registrada): eventos do calendario economico
    (tabela economic_calendar_events, feed semanal FF escrito pelo
    motor) das moedas do par, janela [agora-2h, agora+24h], como
    contexto INFORMATIVO do Fumi. Leitura read-only; tabela ausente
    ou sem evento = [] (fail-closed, pacote segue sem o campo)."""
    if type(symbol) is not str or not symbol.startswith('frx'):
        return []
    if type(now_epoch) not in (int, float) or isinstance(now_epoch, bool):
        return []
    moedas = (symbol[3:6], symbol[6:9])
    try:
        import sqlite3 as _sq
        with _sq.connect('file:%s?mode=ro' % db, uri=True) as conn:
            rows = conn.execute(
                'SELECT title, impact, epoch, currency FROM '
                'economic_calendar_events WHERE epoch BETWEEN ? AND ? '
                'AND currency IN (?, ?) ORDER BY epoch LIMIT 10',
                (int(now_epoch) - 7200, int(now_epoch) + 86400,
                 moedas[0], moedas[1])).fetchall()
    except Exception:
        return []
    return [{'title': t, 'impact': i, 'epoch': e, 'currency': c,
             'source': 'economic_calendar'}
            for t, i, e, c in rows]


def _fetch_nulo(_url, **_kw):
    """v22x36zz (decisão registrada): fetch_fn que NUNCA toca a rede - modo
    somente_cache: a borda le so o cache em disco do stooq_fng."""
    return None


_fetch_nulo.somente_cache = True


def _fetch_stooq_respeita_stop(stop_flag):
    """v22x36zz: fetch_fn do refresh stooq em background - antes de
    CADA request verifica o stop; stop = falha neutra e o item e
    pulado, entao o exit nunca espera mais que um request (Stooq 5s;
    serie diaria FRED/Nikkei 20s, so no refresh de fundo)."""
    def fetch(url, **_kw):
        if type(stop_flag) is dict and stop_flag.get('stop'):
            return None
        from urllib.parse import urlparse
        from engine.data.stooq_fng import _get as _stooq_get
        from engine.data.stooq_fng import _get_diaria
        if urlparse(url).hostname in ('fred.stlouisfed.org',
                                       'indexes.nikkei.co.jp'):
            return _get_diaria(url)
        return _stooq_get(url)
    return fetch


def flush_saude_final(work_root, mono=None):
    """Descarrega FINAL das marcas de saude em memoria no shutdown limpo
    (sem o intervalo de 60 s por fonte), para nao perder o ultimo estado
    (inclui agente_<nome>). Sem work_root = nada. NUNCA levanta. #290:
    mono injetado (None = relogio real, comportamento inalterado)."""
    if not work_root:
        return []
    try:
        from engine.data import saude_fontes as _sf
        return _sf.descarrega(work_root, mono=mono, intervalo_s=0)
    except Exception:
        return []


async def _saude_runner_loop(work_root, feeds, stop_flag, *, monotonic,
                             sleep=asyncio.sleep, intervalo_s=60.0,
                             idade_feed_s=120.0):
    """Saude de feed/payout/llm FORA do ciclo de decisao (decisão registrada): a cada
    60 s deriva o feed do ultimo tick em memoria (last_mono) e descarrega as
    marcas em memoria (payout, llm) no arquivo, em thread. Nada aqui e lido
    pelo voto. Desligavel com ODT_SAUDE_RUNNER=0. NUNCA levanta."""
    if (os.environ.get('ODT_SAUDE_RUNNER') or '') == '0' or not work_root:
        return
    try:
        from engine.data import saude_fontes as _sf
    except Exception:
        return
    try:
        while not (type(stop_flag) is dict and stop_flag.get('stop')):
            try:
                agora_m = monotonic()
                ult = max((getattr(f, 'last_mono', None)
                           for f in feeds.values()
                           if getattr(f, 'last_mono', None) is not None),
                          default=None)
                if ult is not None and agora_m - ult <= idade_feed_s:
                    _sf.marca('feed', True)
                await asyncio.to_thread(_sf.descarrega, work_root,
                                        mono=agora_m)
                from engine.ops import erros_log as _el
                await asyncio.to_thread(_el.drena_pendentes, work_root)
                await asyncio.to_thread(_el.verifica_sistema, work_root)
                # ACK do espelho (o dono): so depois do reconcile de startup
                # desta raiz. Sem pendente = OK agora; pendente > 5 min = ATENCAO
                # (erro novo) e > 30 min = FALHA (ultimo_ok parado no inicio).
                if str(work_root) in _ACK_ESTADO['raizes']:
                    await asyncio.to_thread(
                        _ack_saude_registra, _sf, work_root,
                        _ACK_ESTADO.get('desde'), time.time())
                # Fechamento diario do DXY aprox (fora do ciclo, em thread).
                try:
                    from engine.data.stooq_fng import (
                        _DXY_EXP, dxy_fechamento_registra)
                    _ser, _off = {}, []
                    for _sym in _DXY_EXP:
                        _fd = feeds.get(_sym)
                        if _fd is None:
                            _ser = None
                            break
                        _ser[_sym] = list(getattr(_fd, 'ticks', None) or [])
                        _o = getattr(_fd, 'server_offset_s', None)
                        if type(_o) in (int, float):
                            _off.append(float(_o))
                    if _ser:
                        await asyncio.to_thread(
                            dxy_fechamento_registra, work_root, _ser,
                            time.time(), (sum(_off) / len(_off)) if _off else 0.0)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    pass
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await sleep(intervalo_s)
    except asyncio.CancelledError:
        raise
    except Exception:
        return


async def _dxy_semente_fundo(work_root, stop_flag, *, espera_s=30.0,
                             sleep=asyncio.sleep):
    """Semente historica do DXY (Deriv, candles diarios) em tarefa de FUNDO,
    DEPOIS do boot (espera 30 s; nunca no caminho de subida). Nao busca se ja
    ha >= 6 fechamentos. Opt-in ODT_DXY_SEMENTE=1 (perfil do launcher; default
    OFF = nenhuma rede nos testes). NUNCA levanta."""
    if (os.environ.get('ODT_DXY_SEMENTE') or '') != '1' or not work_root:
        return None
    try:
        decorrido = 0.0
        while decorrido < espera_s:
            if type(stop_flag) is dict and stop_flag.get('stop'):
                return None
            await sleep(min(1.0, espera_s - decorrido))
            decorrido += 1.0
        from engine.data.stooq_fng import dxy_semente_deriv
        return await dxy_semente_deriv(work_root)
    except asyncio.CancelledError:
        raise
    except Exception:
        return None


async def _stooq_fng_refresco_loop(work_root, stop_flag, *,
                                   intervalo_s=900.0, sleep=asyncio.sleep,
                                   rodada=None):
    """v22x36zz (decisão registrada): stooq_fng FORA do caminho da borda -
    refresh em background a cada 15min (1a rodada imediata), por item
    e fora do loop; a borda le SOMENTE o cache (somente_cache=True).
    Falha de qualquer item = cache anterior preservado (neutro).
    Coopera com stop entre itens; NUNCA levanta."""
    if (os.environ.get('ODT_STOOQ_FNG') or '') != '1':
        return
    try:
        from engine.data.forex_universe_20261112 import (
            FOREX_UNIVERSE_20261112 as _UNI)
        from engine.data.stooq_fng import (
            contexto_stooq_fng, risk_on_score,
            stooq_indices_vies, vix_referencia)
    except Exception:
        return
    fetch = _fetch_stooq_respeita_stop(stop_flag)
    try:
        while not (type(stop_flag) is dict and stop_flag.get('stop')):
            for passo in (
                    lambda: stooq_indices_vies(work_root, fetch_fn=fetch),
                    lambda: risk_on_score(work_root, fetch_fn=fetch),
                    lambda: vix_referencia(work_root, fetch_fn=fetch)):
                if stop_flag.get('stop'):
                    return
                await asyncio.to_thread(passo)
            for _sym in sorted(_UNI):
                if stop_flag.get('stop'):
                    return
                try:
                    await asyncio.to_thread(
                        contexto_stooq_fng, work_root, _sym,
                        fetch_fn=fetch)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    pass
            if type(rodada) is dict:
                # 1a rodada completa (com ou sem dado): o boot nao precisa
                # esperar mais (fonte morta = neutro, sem bloquear 45s).
                rodada['ok'] = True
            decorrido = 0.0
            while decorrido < intervalo_s:
                if stop_flag.get('stop'):
                    return
                await sleep(min(0.5, intervalo_s - decorrido))
                decorrido = min(intervalo_s, decorrido + 0.5)
    except asyncio.CancelledError:
        raise
    except Exception:
        return


def _risk_context_texto(work_root, *, somente_cache=False):
    """v22x36f (assistente): texto curto do contexto risk-on/off
    GLOBAL para as 5 LLMs de direcao: vies diario dos seis indices
    (SP500/NASDAQ100/DAX/NIKKEI225/DXY/VIX) e score medio (DXY e VIX
    invertidos).
    Opt-in ODT_STOOQ_FNG=1; fail-closed None (sem chave).
    v22x36zz (decisão registrada): somente_cache=True = NENHUM fetch (a
    borda le so o cache; o refresh roda em background no
    _stooq_fng_refresco_loop); cache ausente = None (neutro)."""
    if (os.environ.get('ODT_STOOQ_FNG') or '') != '1':
        return None
    try:
        from engine.data.stooq_fng import (
            risk_on_score, stooq_indices_vies, vix_referencia,
            vix_texto)
        fetch_fn = _fetch_nulo if somente_cache else None
        vies = stooq_indices_vies(work_root, fetch_fn=fetch_fn)
        score = risk_on_score(work_root, fetch_fn=fetch_fn)
        vix = vix_referencia(work_root, fetch_fn=fetch_fn)
        if not vies and score is None and not vix:
            return None
        partes = ['%s %+d' % (k, v) for k, v in sorted(vies.items())]
        txt = ('Contexto de risco global (INFORMATIVO, NAO e '
               'instrucao): indices ' +
               (', '.join(partes) if partes else 'sem dados'))
        if type(score) in (int, float) and math.isfinite(score):
            txt += ' | risk-on score %+.2f' % score
        if vix:
            txt += ' | ' + vix_texto(vix)
        return txt.strip()
    except Exception:
        return None


async def _cot_refresco_loop(work_root, stop_flag, *, intervalo_s=3600.0,
                             sleep=asyncio.sleep):
    """COT semanal (CFTC deafut): checa a cada hora se ha liberacao nova; o
    proprio atualiza() so busca 1x/dia depois da liberacao (calendario oficial).
    Opt-in ODT_COT=1. Fora do loop (to_thread). NUNCA levanta."""
    if (os.environ.get('ODT_COT') or '') != '1':
        return
    try:
        from engine.data.cot_semanal import atualiza
        while not (type(stop_flag) is dict and stop_flag.get('stop')):
            await asyncio.to_thread(atualiza, work_root)
            decorrido = 0.0
            while decorrido < intervalo_s:
                if type(stop_flag) is dict and stop_flag.get('stop'):
                    return
                await sleep(min(1.0, intervalo_s - decorrido))
                decorrido += 1.0
    except asyncio.CancelledError:
        raise
    except Exception:
        return


def _junta_cot(risk_text, work_root):
    """Acrescenta o texto do COT semanal (so cache em disco, validade 8 dias)
    ao texto de risco. Sem flag ODT_COT=1, sem dado ou vencido: inalterado."""
    if (os.environ.get('ODT_COT') or '') != '1':
        return risk_text
    try:
        from engine.data.cot_semanal import carrega, cot_texto
        txt = cot_texto(carrega(work_root))
        if not txt:
            return risk_text
        if type(risk_text) is str and risk_text:
            return risk_text + ' | ' + txt
        return ('Contexto de risco global (INFORMATIVO, NAO e '
                'instrucao): ' + txt)
    except Exception:
        return risk_text


def _junta_dxy(risk_text, feeds, now_epoch):
    """Acrescenta o DXY aprox ao vivo (pares do feed) ao texto de risco.
    Sem os 5 pares frescos (<10s) ou sem historico: texto inalterado."""
    try:
        from engine.data.stooq_fng import (_DXY_EXP, dxy_aprox_live,
                                           dxy_texto)
        series, offs = {}, []
        for sym in _DXY_EXP:
            fd = feeds.get(sym) if isinstance(feeds, dict) else None
            if fd is None:
                _saude_marca('dxy', False, 'par_ausente', None)
                return risk_text
            series[sym] = list(getattr(fd, 'ticks', None) or [])
            off = getattr(fd, 'server_offset_s', None)
            if type(off) in (int, float):
                offs.append(float(off))
        ref = dxy_aprox_live(series, now_epoch,
                             (sum(offs) / len(offs)) if offs else 0.0)
        txt = dxy_texto(ref)
        # Saude do DXY ao vivo: so marca em memoria (descarga periodica).
        _saude_marca('dxy', bool(txt), None if txt else 'sem_pares_frescos',
                     None)
        if not txt:
            return risk_text
        if type(risk_text) is str and risk_text:
            return risk_text + ' | ' + txt
        return ('Contexto de risco global (INFORMATIVO, NAO e '
                'instrucao): ' + txt)
    except Exception:
        return risk_text


def _injeta_stooq_fng(contexts, symbol, work_root, *,
                      somente_cache=False):
    """v22x36f Stooq/F&G (decisão registrada, fila; ordem assistente):
    contexto INFORMATIVO (vies diario Stooq) no
    pacote JA EXISTENTE do Fumi - nunca cria pacote nem muda a
    classificacao de ausencia (Fumi sem noticias segue unavailable).
    Opt-in ODT_STOOQ_FNG=1 (default OFF = byte-identico). Sem flag
    propria no instalador? Flag documentada em docs/v22x36f_flags.md.
    Fail-closed: qualquer falha = pacote inalterado.
    v22x36zz (decisão registrada): somente_cache=True = NENHUM fetch (borda
    le so o cache; refresh em background); ausencia = pacote
    inalterado (neutro)."""
    if type(contexts) is not dict or type(symbol) is not str:
        return None
    if (os.environ.get('ODT_STOOQ_FNG') or '') != '1':
        return None
    try:
        ctx = contexts.get('analyst_news')
        if type(ctx) is not dict:
            return None
        pkt = ctx.get('forex_news_packet')
        if type(pkt) is not dict:
            return None
        from engine.data.stooq_fng import contexto_stooq_fng
        extra = contexto_stooq_fng(
            work_root, symbol,
            fetch_fn=_fetch_nulo if somente_cache else None)
        if type(extra) is dict and extra:
            pkt['stooq_fng'] = extra
            return extra
    except Exception:
        pass
    return None


def _injeta_noticias_forex(contexts, symbol, now_epoch, *, events=None):
    """Pacote forex do NewsRuntime no contexto do analyst_news, ou None.
    Kwarg ADITIVO events (v22x36f item 9, decisão registrada): eventos FF do
    runtime entram como 'calendar_events' no pacote; par sem fonte
    oficial recebe pacote so de calendario (fonte 'forex_factory').
    NUNCA altera a classificacao de ausencia."""
    if type(contexts) is not dict or type(symbol) is not str:
        return None
    if type(now_epoch) not in (int, float) or isinstance(now_epoch, bool):
        return None
    db = os.environ.get('ODT_FOREX_NEWS_DB') or ''
    if not db.strip():
        return None
    # v22w2 (Driver 00:07 item 2): falha REAL de coleta (fonte sem
    # coleta viva: fetch velho/futuro/erro HTTP) = NUNCA injeta o
    # pacote, mesmo com cache fresco no DB - o Fumi vota unavailable
    # com o motivo exato no classificador.
    _sources = _fontes_news_para_symbol(symbol)
    if _sources and not _fontes_news_vivas(db.strip(), int(now_epoch),
                                           _sources):
        return None
    try:
        pkt = LocalSourceContext(db, asset_class='forex').forex_context(
            symbol, int(now_epoch))
    except Exception:
        return None
    evts = _eventos_ff_para_symbol(symbol, events)
    sentimento = _sentimento_myfxbook(db.strip(), symbol)
    gdelt = _gdelt_contexto(symbol)
    vies = _fxnewsbias_contexto(symbol)
    eco = _calendario_economico(db.strip(), symbol, now_epoch)
    if type(pkt) is dict and pkt.get('news_items'):
        if evts:
            pkt['calendar_events'] = evts
        if sentimento is not None:
            pkt['myfxbook_sentiment'] = sentimento
        if gdelt:
            pkt['gdelt_articles'] = gdelt
        if vies is not None:
            pkt['fxnewsbias_context'] = vies
        if eco:
            pkt['economic_calendar'] = eco
        pkt['status'] = 'available'
        contexts.setdefault('analyst_news', {})['forex_news_packet'] = pkt
        return pkt
    # Par sem fonte oficial viva: pacote so de calendario FF
    # (GBP/MXN/PLN nao tem banco central ligado - item 9).
    if evts:
        pacote = {'news_items': [], 'calendar_events': evts,
                  'status': 'available', 'fonte': 'forex_factory'}
        if sentimento is not None:
            pacote['myfxbook_sentiment'] = sentimento
        if gdelt:
            pacote['gdelt_articles'] = gdelt
        if vies is not None:
            pacote['fxnewsbias_context'] = vies
        if eco:
            pacote['economic_calendar'] = eco
        contexts.setdefault('analyst_news', {})['forex_news_packet'] = pacote
        return pacote
    return None


def _classifica_ausencia_news(symbol, now_epoch=None):
    """v22t (o dono/assistente, autorizacao dono): coleta VIVA (fetch
    recente, status 200/304) sem materia publicada <=6h = abstencao
    registrada 'no_fresh_news' (conta como presenca no quorum, SEM voto
    direcional); coleta com falha real (fetch velho/ausente/erro) =
    'news_stale' (fora do quorum). Frescor de 6h inalterado; materia
    futura segue rejeitada no coletor; nada de insumo fabricado."""
    if now_epoch is None:
        now_epoch = time.time()
    if type(now_epoch) not in (int, float) or isinstance(now_epoch, bool):
        return 'news_stale'
    db = (os.environ.get('ODT_FOREX_NEWS_DB') or '').strip()
    if not db or type(symbol) is not str or len(symbol) < 7:
        return 'news_stale'
    currencies = {symbol[3:6], symbol[6:9]}
    sources = currency_news_sources(currencies)
    if not sources:
        return 'news_stale'
    try:
        marks = ','.join('?' * len(sources))
        with closing(sqlite3.connect('file:%s?mode=ro' % db, uri=True)) as c:
            rows = c.execute(
                'SELECT source, max(fetched_at) FROM source_items '
                'WHERE source IN (%s) GROUP BY source' % marks,
                sources).fetchall()
    except Exception:
        return 'news_stale'
    if not rows:
        return 'news_stale'
    # v22w (Driver 23:42, repro 3a04d5df): endurecimento POR FONTE.
    # Caso 1: fetched_at no FUTURO (relogio adulterado) NAO e coleta viva.
    # Caso 3: veto do status HTTP da ultima coleta - o NewsRuntime grava
    # por fonte no status JSON irmao do DB (news_runtime_status.json;
    # override via ODT_FOREX_NEWS_STATUS); erro real DEPOIS de um fetch
    # <1h tira o available. Arquivo ausente/ilegivel ou fonte sem
    # http_status = sem veto (comportamento anterior preservado).
    status_path = (os.environ.get('ODT_FOREX_NEWS_STATUS') or '').strip()
    if not status_path:
        status_path = str(Path(db).parent / 'news_runtime_status.json')
    try:
        from engine.ops.durable_json import read_text_com_retry as _rt_com_retry
        st_sources = (json.loads(_rt_com_retry(status_path, encoding='utf-8')) or {}).get('sources') or {}
    except Exception:
        st_sources = {}
    for src, fetched in rows:
        if fetched is None or fetched > now_epoch + 60:
            continue
        st = st_sources.get(src)
        if type(st) is dict:
            http = st.get('http_status')
            if http is not None and http not in (200, 304):
                continue
        if now_epoch - fetched <= 3600:
            return 'no_fresh_news'
    return 'news_stale'


_RC_FALHA_LLM_NEWS = ('invalid_response', 'invalid_parse',
                      'model_unavailable', 'timeout',
                      'quota_exceeded', 'abstencao_modelo')


def _marca_news_stale(collected, symbol, now_epoch=None):
    """v22q2 (decisão registrada; gate Driver 21:59): Fumi forex com injecao
    ligada e pacote fora das janelas vota unavailable com motivo exato.
    v22t (o dono/assistente): o motivo distingue coleta viva sem materia
    fresca ('no_fresh_news', abstencao que conta presenca no quorum) de
    falha real de coleta ('news_stale', fora do quorum).
    Simbolo sintetico segue com 'no_news_for_synthetic'; voto available
    ou env OFF (legado) ficam intactos."""
    if type(collected) is not dict or type(symbol) is not str:
        return
    if symbol in SYNTHETIC_SYMBOLS:
        return
    if not (os.environ.get('ODT_FOREX_NEWS_DB') or '').strip():
        return
    rec = (collected.get('records') or {}).get('analyst_news')
    if type(rec) is dict and rec.get('status') != 'available':
        if rec.get('reason_code') in _RC_FALHA_LLM_NEWS:
            # Issue #275 (decisão registrada 09/12): falha do LLM
            # (invalid_response/model_unavailable/timeout/quota/abstencao
            # do modelo) NUNCA e reescrita como news_stale — abstencao de
            # feed e falha de modelo ficam separadas no log.
            return
        rec['reason_code'] = _classifica_ausencia_news(symbol, now_epoch)


def _alerta_stake(work_root, corpo, role='stake_watch'):
    """v22x36f (escopo item 5): resultado da validacao do valor da
    entrada vira linha no canal Erros do motor (invalid-responses.jsonl
    -> relay -> odt_erros). NUNCA derruba o ciclo."""
    try:
        destino = Path(work_root) / 'invalid-responses.jsonl'
        try:
            if destino.stat().st_size >= 1048576:
                destino.replace(destino.with_suffix('.jsonl.1'))
        except OSError:
            pass
        with open(destino, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(dict(
                ts=datetime.now(timezone.utc).isoformat(),
                role=role, model='',
                body=str(corpo).replace('\n', ' ')[:4096]),
                allow_nan=False, sort_keys=True) + '\n')
    except Exception:
        pass


def _log_agentes_erro(work_root, erros, fases, pilhas):
    # v22x37h (decisão registrada): cada abstencao por excecao registra
    # agente, CLASSE, fase e pilha (funcao:arquivo:linha). Sem str(exc).
    try:
        destino = Path(work_root) / 'invalid-responses.jsonl'
        with open(destino, 'a', encoding='utf-8') as fh:
            for k, v in sorted((erros or {}).items()):
                fh.write(json.dumps(dict(
                    ts=datetime.now(timezone.utc).isoformat(),
                    role='agente_erro', model='',
                    body=json.dumps(dict(
                        agente=str(k), excecao=str(v),
                        fase=(fases or {}).get(k),
                        pilha=(pilhas or {}).get(k) or []),
                        sort_keys=True)[:4096]),
                    allow_nan=False, sort_keys=True) + '\n')
    except Exception:
        pass


def _maioria_abstida(collected):
    # v22x37h (decisão registrada): abstencoes por excecao em MAIORIA
    # = nenhuma ordem no ciclo (nem quorum forcado do perfil DEMO).
    erros = (collected or {}).get('agent_errors') or {}
    return len(erros) * 2 > len((collected or {}).get('records') or {})


def _bloqueia_maioria_abstida(collected, auth):
    # DEMO verificada nunca bloqueia (regra de entrada em toda borda);
    # qualquer outra conta com maioria abstida por excecao = sem ordem.
    demo = (auth.get('environment') == 'demo'
            and auth.get('verified') is True
            and auth.get('account_type') == 'demo')
    return (not demo) and _maioria_abstida(collected)


def _alerta_agentes(work_root, erros, fases=None):
    # v22x36zi (decisão registrada): mais da metade dos agentes
    # falhando = ALERTA FORTE no painel (canal Erros do motor:
    # invalid-responses.jsonl -> relay -> odt_erros). NUNCA derruba o
    # ciclo; na DEMO a entrada sai mesmo assim (decisão registrada).
    # corpo: nome do agente + classe do erro, NUNCA texto do provedor.
    try:
        corpo = 'agentes_maioria_falha ' + ' '.join(
            '%s=%s%s' % (k, v, ('@' + str(fases[k])) if fases
                         and k in fases else '')
            for k, v in sorted(erros.items()))
        destino = Path(work_root) / 'invalid-responses.jsonl'
        try:
            if destino.stat().st_size >= 1048576:
                destino.replace(destino.with_suffix('.jsonl.1'))
        except OSError:
            pass
        with open(destino, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(dict(
                ts=datetime.now(timezone.utc).isoformat(),
                role='agentes', model='',
                body=corpo[:4096]),
                allow_nan=False, sort_keys=True) + '\n')
    except Exception:
        pass


def _alerta_news_velho(work_root, symbol, now_epoch, estado):
    """v22x36f (escopo item 2): fetch de noticias velho (>1h) ou com
    falha real vira ALERTA no canal Erros do motor (linha em
    invalid-responses.jsonl -> relay -> odt_erros), UMA vez por hora
    por conjunto de fontes. NUNCA derruba o ciclo."""
    try:
        if type(now_epoch) not in (int, float) \
                or isinstance(now_epoch, bool):
            return
        # Sem DB de news configurado a injecao esta OFF (legado) e NAO
        # ha o que alertar - 'news_stale' sem DB e estado normal.
        if not (os.environ.get('ODT_FOREX_NEWS_DB') or '').strip():
            return
        if _classifica_ausencia_news(symbol, now_epoch) != 'news_stale':
            return
        fontes = ','.join(_fontes_news_para_symbol(symbol)) or symbol
        ultimo = (estado or {}).get(fontes)
        if ultimo is not None and now_epoch - ultimo < 3600:
            return
        estado[fontes] = now_epoch
        destino = Path(work_root) / 'invalid-responses.jsonl'
        try:
            if destino.stat().st_size >= 1048576:
                destino.replace(destino.with_suffix('.jsonl.1'))
        except OSError:
            pass
        with open(destino, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(dict(
                ts=datetime.now(timezone.utc).isoformat(),
                role='news_runtime', model='',
                body=('coleta de noticias velha (>1h) ou com falha: '
                      + fontes).replace('\n', ' ')[:4096]),
                allow_nan=False, sort_keys=True) + '\n')
    except Exception:
        pass


# v22p (decisão registrada): o Atlas (analyst_context_score) precisa de
# usd_context real; o stub do runner devolvia None por construcao e o
# voto saia 'usd_unavailable'. Snapshot dos 5 pares FRX via UMA conexao
# publica efemera (ticks_history, style candles, 2 candles M1 por par,
# sem auth): previous = candle fechado, current = candle em formacao
# (close = ultimo preco). Opt-in por env ODT_ATLAS_USD_FEED (default
# OFF = legado byte-identico), no maximo 1 coleta por min_interval_s.
# Qualquer erro, resposta fora do contrato ou epoch divergente = slot
# INALTERADO (fail-closed; o orchestrator derruba contexto velho pelo
# max_age_s=120). NUNCA levanta excecao para o ciclo.
async def _atlas_usd_atualiza(slot, *, monotonic, connect_fn=None,
                              timeout_s=15.0, min_interval_s=55.0):
    """Atualiza slot['ctx'] com o usd_context do proxy 5-pares, ou nada.
    v22x36f item 7 (decisão registrada): com ODT_ATLAS_MOEDAS=1 coleta os 25
    pares e preenche slot['moedas'] (forca por moeda) no MESMO
    snapshot; default OFF = so o proxy USD, byte-identico."""
    if type(slot) is not dict:
        return
    if not (os.environ.get('ODT_ATLAS_USD_FEED') or '').strip():
        return
    agora_mono = monotonic()
    ultimo = slot.get('mono')
    if (type(ultimo) in (int, float) and not isinstance(ultimo, bool)
            and agora_mono - ultimo < min_interval_s):
        return
    if connect_fn is None:
        from websockets.asyncio.client import connect as _connect
        connect_fn = _connect
    moedas_on = (os.environ.get('ODT_ATLAS_MOEDAS') or '').strip() == '1'
    pares = None
    if moedas_on:
        from engine.data.forex_universe_20261112 import (
            FOREX_UNIVERSE_20261112)
        pares = tuple(sorted(FOREX_UNIVERSE_20261112))
    try:
        snapshots = await asyncio.wait_for(
            _atlas_usd_coleta(connect_fn, pairs=pares), timeout=timeout_s)
    except Exception:
        return
    if snapshots is None:
        return
    previous, current = snapshots
    ctx = usd_proxy_context(previous, current)
    if type(ctx) is not dict:
        return
    slot['ctx'] = ctx
    if moedas_on:
        try:
            from engine.data.currency_strength import (
                currency_strength_context)
            mctx = currency_strength_context(previous, current)
            slot['moedas'] = mctx if type(mctx) is dict else None
        except Exception:
            slot['moedas'] = None
    slot['mono'] = agora_mono


async def _atlas_usd_coleta(connect_fn, *, pairs=None):
    """(previous, current) {par: {epoch, close}} de candles M1, ou None.
    Kwarg ADITIVO pairs (v22x36f item 7): universo de pares a coletar;
    default None = FRX_PAIRS (legado byte-identico)."""
    pares = FRX_PAIRS if pairs is None else pairs
    previous = {}
    current = {}
    async with connect_fn(PUBLIC_OPTIONS_WS, open_timeout=25,
                          close_timeout=5, max_size=262144,
                          compression=None, proxy=None) as ws:
        for i, pair in enumerate(pares):
            req = {'ticks_history': pair, 'adjust_start_time': 1,
                   'count': 2, 'end': 'latest', 'granularity': 60,
                   'style': 'candles', 'req_id': i + 1}
            await ws.send(json.dumps(req, allow_nan=False))
            resp = json.loads(await ws.recv())
            if (type(resp) is not dict or resp.get('req_id') != i + 1
                    or resp.get('msg_type') != 'candles'):
                return None
            candles = resp.get('candles')
            if type(candles) is not list or len(candles) < 2:
                return None
            for store, c in ((previous, candles[-2]),
                             (current, candles[-1])):
                if type(c) is not dict:
                    return None
                ep, cl = c.get('epoch'), c.get('close')
                if (type(ep) not in (int, float) or isinstance(ep, bool)
                        or type(cl) not in (int, float)
                        or isinstance(cl, bool)):
                    return None
                store[pair] = {'epoch': ep, 'close': float(cl)}
    if len({v['epoch'] for v in previous.values()}) != 1:
        return None
    if len({v['epoch'] for v in current.values()}) != 1:
        return None
    if not current[pares[0]]['epoch'] > previous[pares[0]]['epoch']:
        return None
    return previous, current


async def _h1_atualiza(slot, symbol, *, monotonic, connect_fn=None,
                       timeout_s=15.0, min_interval_s=1800.0):
    """v22x36f grafico H1 (decisão registrada): velas H1 read-only da Deriv
    (ticks_history, granularity 3600) para o mtf_trend do chart_study.
    Opt-in ODT_GRAFICO=1; no maximo 1 coleta por min_interval_s;
    qualquer erro/contrato fora = slot INALTERADO (fail-closed: o mtf
    segue so M5/M15). NUNCA levanta excecao para o ciclo."""
    if (os.environ.get('ODT_GRAFICO') or '') != '1':
        return
    if type(slot) is not dict or type(symbol) is not str:
        return
    agora_mono = monotonic()
    ultimo = slot.get('mono')
    if (type(ultimo) in (int, float) and not isinstance(ultimo, bool)
            and agora_mono - ultimo < min_interval_s
            and slot.get('symbol') == symbol):
        return
    if connect_fn is None:
        from websockets.asyncio.client import connect as _connect
        connect_fn = _connect
    try:
        velas = await asyncio.wait_for(
            _h1_coleta(connect_fn, symbol), timeout=timeout_s)
    except Exception:
        return
    if not velas:
        return
    slot['candles'] = velas
    slot['symbol'] = symbol
    slot['mono'] = agora_mono


def _ram_sistema_pct():
    """RAM do SISTEMA em uso (%) so para as marcas (Windows:
    GlobalMemoryStatusEx; POSIX: /proc/meminfo). None se indisponivel."""
    try:
        if os.name == 'nt':
            import ctypes

            class _MS(ctypes.Structure):
                _fields_ = [('l', ctypes.c_ulong), ('load', ctypes.c_ulong),
                            ('a', ctypes.c_ulonglong),
                            ('b', ctypes.c_ulonglong),
                            ('c', ctypes.c_ulonglong),
                            ('d', ctypes.c_ulonglong),
                            ('e', ctypes.c_ulonglong),
                            ('f', ctypes.c_ulonglong),
                            ('g', ctypes.c_ulonglong)]
            m = _MS()
            m.l = ctypes.sizeof(_MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return float(m.load)
        d = {}
        with open('/proc/meminfo', 'r', encoding='ascii') as fh:
            for ln in fh:
                k, _, v = ln.partition(':')
                d[k] = int(v.split()[0])
        return round(100.0 * (1 - d['MemAvailable'] / d['MemTotal']), 2)
    except Exception:
        return None


def _marca_base_study(work_root, evento, symbol, **extra):
    """Marcas de tempo/RAM do estudo base M15 (decisão registrada): log
    append-only work/base-study-marcas.jsonl, uma linha por marca
    (epoch, evento, par, ws_mb do processo, ram_sistema_pct e extras
    numericos). So observacao: best effort, NUNCA levanta, nao muda
    nenhuma decisao do ciclo."""
    try:
        _FASE_RAM['fase'] = str(evento)
        _FASE_RAM['symbol'] = str(symbol)
        _ram_fases_inicia(work_root)
    except Exception:
        pass
    try:
        linha = {'epoch': round(time.time(), 3), 'evento': str(evento),
                 'symbol': str(symbol)}
        kb = _ram_self_kb()
        linha['ws_mb'] = round(kb / 1024.0, 1) if kb else None
        linha['ram_sistema_pct'] = _ram_sistema_pct()
        for k, v in extra.items():
            if type(v) in (int, float, bool) or v is None:
                linha[k] = v
        with open(Path(work_root) / 'base-study-marcas.jsonl', 'a',
                  encoding='utf-8') as fh:
            fh.write(json.dumps(linha, allow_nan=False, sort_keys=True)
                     + '\n')
    except Exception:
        return


def _payout_log_append(work_root, symbol, gross, *, utc=time.time):
    """Payout por borda (decisão registrada): log append-only
    work/payouts-borda.jsonl {epoch, symbol, payout_gross,
    payout_liquido}. So observacao: best effort, NUNCA levanta, nao muda
    nenhuma decisao (o valor ja foi gravado no feed pelo chamador)."""
    try:
        if (type(gross) not in (int, float) or isinstance(gross, bool)
                or not math.isfinite(gross)):
            return
        linha = {'epoch': int(utc()), 'symbol': str(symbol),
                 'payout_gross': round(float(gross), 6),
                 'payout_liquido': round(float(gross) - 1.0, 6)}
        with open(Path(work_root) / 'payouts-borda.jsonl', 'a',
                  encoding='utf-8') as fh:
            fh.write(json.dumps(linha, allow_nan=False, sort_keys=True)
                     + '\n')
    except Exception:
        return


def _carimba_payout_ts(feed, utc):
    """v22x37zz28: carimbo do instante em que o payout foi gravado no feed
    (so atributo aditivo, best effort)."""
    try:
        feed._odt_payout_ts = float(utc())
    except Exception:
        pass


def _escolhe_par_troca(candidatos, symbol, piso, excluir=()):
    """1o candidato do ranking com feed ok e payout >= piso, diferente
    do par atual e fora de `excluir` (pares ocupados/janela de contrato).
    Sem candidato = None (o chamador entra marcado no par atual)."""
    for c in candidatos:
        if (c.get('symbol') != symbol
                and c.get('symbol') not in excluir
                and c.get('feed_ok')
                and c.get('payout') is not None
                and c['payout'] >= piso):
            return c['symbol']
    return None


def _par_troca_tem_voto_proprio(aprovados, par, direction):
    """decisão registrada: a troca de par por payout so vale com voto PROPRIO
    da borda no par final, na MESMA direcao. Entrada de fallback sem
    voto (desempate ultimo_candle_fechado) nao conta."""
    try:
        ap = (aprovados or {}).get(par)
    except Exception:
        return False
    if type(ap) is not dict:
        return False
    if ap.get('direction') != direction:
        return False
    if ap.get('desempate') == 'ultimo_candle_fechado':
        return False
    return True


def _sonda_session_factory_demo(args):
    """zz28i: fabrica da sessao DEDICADA da sonda de payout. SO DEMO
    (expected_env == 'demo'); em qualquer outro caso devolve None e a
    sonda segue na sessao principal. Nao muta args, nao le config REAL,
    nao compra: a sessao so e usada para session.proposal."""
    if getattr(args, 'expected_env', None) != 'demo':
        return None
    if getattr(args, 'synthetic_r100', False):
        _fx_extra = _fx_universo = None
        _syn = SYNTHETIC_SYMBOLS
    elif getattr(args, 'universo_forex_25', False):
        from engine.data.forex_universe_20261112 import (
            FOREX_UNIVERSE_20261112)
        _fx_extra = FOREX_UNIVERSE_20261112 - PAIRS
        _fx_universo = FOREX_UNIVERSE_20261112
        _syn = None
    else:
        return None
    _stake = _stake_config_ler(Path(getattr(args, 'work_root', '') or '.'))[0]

    def _fabrica():
        return DemoReadOnlySession(
            token_provider=_windows_token(args.service, args.username),
            account_pin=args.pin, stake=_stake,
            expected_environment='demo', extra_symbols=_syn,
            forex_extra=_fx_extra,
            reserve_universe=(_fx_universo if _fx_universo is not None
                              else _syn))
    return _fabrica


# Teto do aclose da cura no shutdown, 2 sessoes de 5 s cada.
ACLOSE_TIMEOUT_S = 6.0


def _cura_aclose_timeout_log(exc):
    try:
        print(json.dumps({
            'status': 'cura_aclose_timeout',
            'gate_reason': 'invalid_settlement_cura_aclose_timeout',
            'erro_classe': type(exc).__name__,
        }, sort_keys=True, allow_nan=False))
    except Exception:
        pass


def _cura_session_factory_demo(args):
    if getattr(args, 'expected_env', None) != 'demo':
        return None
    _stake = _stake_config_ler(Path(getattr(args, 'work_root', '') or '.'))[0]
    if getattr(args, 'synthetic_r100', False):
        _fx_extra = _fx_universo = None
        _syn = SYNTHETIC_SYMBOLS
    elif getattr(args, 'universo_forex_25', False):
        from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
        _fx_extra = FOREX_UNIVERSE_20261112 - PAIRS
        _fx_universo = FOREX_UNIVERSE_20261112
        _syn = None
    else:
        _fx_extra = _fx_universo = _syn = None

    def _fabrica():
        return DemoReadOnlySession(
            token_provider=_windows_token(args.service, args.username),
            account_pin=args.pin, stake=_stake,
            expected_environment='demo', extra_symbols=_syn,
            forex_extra=_fx_extra,
            reserve_universe=(_fx_universo if _fx_universo is not None
                              else _syn))
    return _fabrica


def _saude_marca(fonte, ok, erro, lat_s):
    """Marca saude em MEMORIA (sem disco, sem lock); nunca levanta."""
    try:
        from engine.data.saude_fontes import marca
        marca(fonte, ok, erro, latencia_s=lat_s)
    except Exception:
        pass


async def _rodizio_payout_loop(session, feeds, symbols, stop_flag, *,
                               utc, monotonic, sleep, comprando, work_root,
                               log_cycle, espera_inicial_s=120.0,
                               sonda_factory=None, contrato_aberto=None):
    """v22x37zz28 (decisão registrada): sonda de payout em RODIZIO fora da
    borda, para o seletor enxergar os 25 pares. So session.proposal
    (sem compra). Pausa de E-100 a E+15 e durante compra em voo, porque
    o proposal troca o recibo da reserva e disputa o lock da sessao.
    Falha de proposal aborta a sessao (reconnect): erro = backoff
    longo e 2 erros seguidos pausam ate a proxima borda."""
    from engine.data.payout_rodizio import (Rodizio, em_pausa_de_borda,
                                            BORDA_S)
    rod = Rodizio([s for s in symbols if s in feeds],
                  pausa_curta=os.environ.get('ODT_SONDA_PAUSA_CURTA') == '1')
    ok_n = erro_n = 0
    em_pausa_log = False
    erros_antes_ok = 0
    guarda_sessao = os.environ.get('ODT_SONDA_GUARDA_SESSAO') == '1'
    ult_log_fechada = -1e9
    # zz28i (decisão registrada): sessao DEDICADA da sonda (opt-in). A sonda nao
    # usa mais a sessao de compra: falha de proposal nao aborta a sessao
    # principal, nao troca recibo nem geracao. Reabre sozinha, com
    # backoff, so fora da janela de borda e fora de compra em voo.
    sp = {'sess': None, 'aberta_em': None, 'prox': 0.0, 'nivel': 0,
          'fechou_log': False, 'pulo_log': -1e9}
    # Opt-in ODT_SONDA_PAUSA_CONTRATO=1 (default OFF = identico): NAO
    # reabre a sessao da sonda enquanto houver contrato aberto. Falha
    # de leitura do estado = conta como aberto (fail-closed). Sessao
    # ja aberta e saudavel segue sondando.
    pausa_contrato = (os.environ.get('ODT_SONDA_PAUSA_CONTRATO') == '1'
                      and callable(contrato_aberto))
    ABRE_BACKOFF_S = (30.0, 60.0, 120.0, 300.0)

    def _log_sessao(gate, **kw):
        try:
            log_cycle(symbol=None, approved=False, gate_reason=gate,
                      cycle_id=None, **kw)
        except Exception:
            pass

    async def _fecha_sonda(motivo, exc=None):
        sess = sp['sess']
        idade = (round(monotonic() - sp['aberta_em'], 1)
                 if sp['aberta_em'] is not None else None)
        sp['sess'] = None
        sp['aberta_em'] = None
        _log_sessao('sonda_sessao_fechou', motivo_fecho=motivo,
                    sessao_idade_s=idade,
                    sonda_t_borda_s=round(utc() % BORDA_S, 1),
                    pipeline_comprando=bool(_comprando_seguro()),
                    probe_codigo=getattr(exc, 'codigo', None),
                    probe_ws_close=getattr(exc, 'ws_close', None),
                    probe_requisito=getattr(exc, 'requisito', None),
                    probe_ws_estado=getattr(exc, 'ws_estado', None),
                    sondas_ok=ok_n, sondas_erro=erro_n)
        if sess is not None:
            try:
                await asyncio.wait_for(sess.close(), 5.0)
            except BaseException as e2:
                if isinstance(e2, asyncio.CancelledError):
                    raise

    def _comprando_seguro():
        try:
            return comprando()
        except NameError:
            return False

    async def _garante_sonda():
        """Devolve a sessao da sonda aberta, ou None (backoff)."""
        sess = sp['sess']
        if sess is not None:
            sa = getattr(sess, 'socket_aberto', None)
            if callable(sa) and not sa():
                await _fecha_sonda('socket_fechado')
                sess = None
            else:
                return sess
        mono_ = monotonic()
        if mono_ < sp['prox']:
            return None
        if pausa_contrato:
            try:
                _aberto = bool(contrato_aberto())
            except Exception:
                _aberto = True
            if _aberto:
                if mono_ - sp['pulo_log'] >= 60.0:
                    sp['pulo_log'] = mono_
                    _log_sessao('sonda_reabertura_pulada_contrato_aberto',
                                sonda_t_borda_s=round(utc() % BORDA_S, 1))
                return None
        try:
            nova = sonda_factory()
            await asyncio.wait_for(nova.connect_and_verify(), 20.0)
        except asyncio.CancelledError:
            raise
        except BaseException as exc:
            _b = ABRE_BACKOFF_S[sp['nivel']]
            sp['nivel'] = min(len(ABRE_BACKOFF_S) - 1, sp['nivel'] + 1)
            sp['prox'] = monotonic() + _b
            _log_sessao('sonda_sessao_abre_erro',
                        probe_classe=type(exc).__name__,
                        probe_codigo=getattr(exc, 'codigo', None),
                        probe_requisito=getattr(exc, 'requisito', None),
                        probe_ws_close=getattr(exc, 'ws_close', None),
                        backoff_s=_b,
                        sonda_t_borda_s=round(utc() % BORDA_S, 1))
            return None
        sp['sess'] = nova
        sp['aberta_em'] = monotonic()
        sp['nivel'] = 0
        _log_sessao('sonda_sessao_abriu',
                    sonda_t_borda_s=round(utc() % BORDA_S, 1),
                    pipeline_comprando=bool(_comprando_seguro()))
        return nova
    lat_soma = 0.0
    giro = 0
    t_ini = monotonic()
    try:
        while not stop_flag.get('stop'):
            await sleep(1.0)
            if monotonic() - t_ini < espera_inicial_s:
                continue
            try:
                if comprando():
                    continue
            except NameError:
                pass
            agora_u = utc()
            mono = monotonic()
            if em_pausa_log and not rod.pausado(mono):
                em_pausa_log = False
                try:
                    log_cycle(symbol=None, approved=False,
                              gate_reason='sonda_rodizio_pausa_fim',
                              cycle_id=None, pausa_s=rod.pausa_s,
                              sonda_t_borda_s=round(agora_u % BORDA_S, 1),
                              sondas_ok=ok_n, sondas_erro=erro_n)
                except Exception:
                    pass
            if em_pausa_de_borda(agora_u) or (agora_u % BORDA_S) >= BORDA_S - 120:
                continue
            if not rod.devido(mono):
                continue
            if guarda_sessao and sonda_factory is None:
                # zz28h: sessao fechada/nao verificada nao e erro de payout.
                # Nao chama proposal, nao conta erro, nao avanca par nem backoff.
                _sa = getattr(session, 'socket_aberto', None)
                _fechada = False
                if callable(_sa):
                    try:
                        _fechada = not _sa()
                    except Exception:
                        _fechada = False
                if _fechada:
                    if mono - ult_log_fechada >= 60.0:
                        ult_log_fechada = mono
                        try:
                            log_cycle(symbol=None, approved=False,
                                      gate_reason='sonda_rodizio_sessao_fechada',
                                      cycle_id=None,
                                      sonda_t_borda_s=round(agora_u % BORDA_S, 1),
                                      sondas_ok=ok_n, sondas_erro=erro_n)
                        except Exception:
                            pass
                    continue
            alvo = session
            if sonda_factory is not None:
                alvo = await _garante_sonda()
                if alvo is None:
                    continue
            sym = rod.proximo_par(mono)
            t0 = monotonic()
            try:
                probe = await asyncio.wait_for(
                    alvo.proposal(symbol=sym, direction='CALL'),
                    QUOTE_TIMEOUT_S)
                gross = float(Decimal(str(probe['payout'])) /
                              Decimal(str(probe['ask_price'])))
                feeds[sym]._odt_gross_payout = gross
                _carimba_payout_ts(feeds[sym], utc)
                _payout_log_append(work_root, sym, gross, utc=utc)
                if _payout_direcao_on():
                    # P0 (decisão registrada): sonda PUT logo apos a CALL, na
                    # mesma sessao; conta 1 envio extra no teto/min.
                    rod.conta_envio(monotonic())
                    probe_p = await asyncio.wait_for(
                        alvo.proposal(symbol=sym, direction='PUT'),
                        QUOTE_TIMEOUT_S)
                    feeds[sym]._odt_gross_payout_put = float(
                        Decimal(str(probe_p['payout'])) /
                        Decimal(str(probe_p['ask_price'])))
                    try:
                        feeds[sym]._odt_payout_ts_put = float(utc())
                    except Exception:
                        pass
                rod.ok(monotonic())
                ok_n += 1
                _saude_marca('payout', True, None, monotonic() - t0)
                if erros_antes_ok:
                    erros_antes_ok = 0
                    try:
                        log_cycle(symbol=sym, approved=False,
                                  gate_reason='sonda_rodizio_retoma_ok',
                                  cycle_id=None,
                                  sonda_t_borda_s=round(utc() % BORDA_S, 1),
                                  sondas_ok=ok_n, sondas_erro=erro_n)
                    except Exception:
                        pass
                lat_soma += monotonic() - t0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                erro_n += 1
                _saude_marca('payout', False, type(exc).__name__,
                             monotonic() - t0)
                if sonda_factory is not None:
                    await _fecha_sonda('erro_proposal', exc)
                rod.erro(monotonic(), BORDA_S - (utc() % BORDA_S) + 15)
                erros_antes_ok += 1
                if rod.pausado(monotonic()) and not em_pausa_log:
                    em_pausa_log = True
                    try:
                        log_cycle(symbol=sym, approved=False,
                                  gate_reason='sonda_rodizio_pausa_inicio',
                                  cycle_id=None, pausa_s=rod.pausa_s,
                                  erro_seq=rod.erro_seq,
                                  probe_codigo=getattr(exc, 'codigo', None),
                                  sonda_t_borda_s=round(utc() % BORDA_S, 1),
                                  sondas_ok=ok_n, sondas_erro=erro_n)
                    except Exception:
                        pass
                try:
                    log_cycle(symbol=sym, approved=False,
                              gate_reason='sonda_rodizio_erro',
                              cycle_id=None,
                              error=type(exc).__name__,
                              # causa mascarada do DemoReadOnlyError (sem segredo)
                              probe_codigo=getattr(exc, 'codigo', None),
                              probe_classe=getattr(exc, 'classe', None),
                              probe_ws_close=getattr(exc, 'ws_close', None),
                              probe_requisito=getattr(exc, 'requisito', None),
                              probe_mensagem=getattr(exc, 'mensagem', None),
                              probe_req_id=getattr(exc, 'req_id', None),
                              probe_ts=getattr(exc, 'ts', None),
                              probe_ws_estado=getattr(exc, 'ws_estado', None),
                              sonda_lat_s=round(monotonic() - t0, 3),
                              sonda_t_borda_s=round(utc() % BORDA_S, 1),
                              sondas_ok=ok_n, sondas_erro=erro_n)
                except Exception:
                    pass
            giro += 1
            if giro % max(1, len(rod.symbols)) == 0:
                try:
                    log_cycle(symbol=None, approved=False,
                              gate_reason='sonda_rodizio_giro', cycle_id=None,
                              sondas_ok=ok_n, sondas_erro=erro_n,
                              lat_media_s=round(lat_soma / ok_n, 3)
                              if ok_n else None)
                except Exception:
                    pass
    finally:
        if sp['sess'] is not None:
            try:
                await asyncio.wait_for(sp['sess'].close(), 5.0)
            except BaseException:
                pass
            sp['sess'] = None


_FASE_RAM = {'fase': 'ocioso', 'symbol': ''}
_RAM_AMOSTRADOR = None


def _rss_kb_pid(pid):
    """Working set (KiB) de um PID (POSIX /proc; Windows psapi). 0 se
    indisponivel. NUNCA levanta."""
    try:
        with open('/proc/%d/statm' % int(pid), 'r', encoding='ascii') as fh:
            return int(fh.read().split()[1]) * (os.sysconf('SC_PAGE_SIZE')
                                                 // 1024)
    except (OSError, IndexError, ValueError, AttributeError):
        pass
    try:
        import ctypes
        from ctypes import wintypes

        class _PMC(ctypes.Structure):
            _fields_ = [('cb', wintypes.DWORD),
                        ('PageFaultCount', wintypes.DWORD),
                        ('PeakWorkingSetSize', ctypes.c_size_t),
                        ('WorkingSetSize', ctypes.c_size_t),
                        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                        ('QuotaPagedPoolUsage', ctypes.c_size_t),
                        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                        ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                        ('PagefileUsage', ctypes.c_size_t),
                        ('PeakPagefileUsage', ctypes.c_size_t)]
        k32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
        fns = (k32.OpenProcess, k32.CloseHandle, psapi.GetProcessMemoryInfo)
        # windll compartilhado: restaura as assinaturas ao sair (finally)
        antes = [(f, f.restype, f.argtypes) for f in fns]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL,
                                    wintypes.DWORD]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD]
        try:
            h = k32.OpenProcess(0x1000 | 0x0010, False, int(pid))
            if not h:
                return 0
            try:
                c = _PMC()
                c.cb = ctypes.sizeof(_PMC)
                if not psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
                    return 0
                return int(c.WorkingSetSize // 1024)
            finally:
                k32.CloseHandle(h)
        finally:
            for f, r, at in antes:
                f.restype = r
                f.argtypes = at
    except Exception:
        return 0


def _pids_filhos_pool():
    """PIDs dos filhos do pool de compute (best effort, so leitura)."""
    try:
        pool = _POOL_COMPUTE
        procs = getattr(pool, '_processes', None) or {}
        return sorted(int(k) for k in list(procs.keys()))
    except Exception:
        return []


def _ram_fases_linha(utc=time.time):
    """Uma amostra: epoch, fase, par, pid do runner e ws_mb, filhos
    do pool (pid:ws_mb), ram_sistema_pct. NUNCA levanta."""
    kb = _ram_self_kb()
    filhos = ['%d:%.1f' % (p, _rss_kb_pid(p) / 1024.0)
              for p in _pids_filhos_pool()]
    return {'epoch': round(utc(), 3), 'fase': _FASE_RAM.get('fase'),
            'symbol': _FASE_RAM.get('symbol'), 'pid': os.getpid(),
            'runner_ws_mb': round(kb / 1024.0, 1) if kb else None,
            'filhos': ' '.join(filhos),
            'ram_sistema_pct': _ram_sistema_pct()}


def _ram_fases_inicia(work_root, intervalo_s=2.0):
    """Amostrador de RAM a cada 2 s (assistente): thread daemon,
    work/ram-fases.jsonl append-only, com a FASE das marcas do estudo
    base. Idempotente por processo; so observacao, NUNCA levanta."""
    global _RAM_AMOSTRADOR
    try:
        if _RAM_AMOSTRADOR is not None:
            return
        import threading
        destino = Path(work_root) / 'ram-fases.jsonl'

        def _loop():
            while True:
                try:
                    with open(destino, 'a', encoding='utf-8') as fh:
                        fh.write(json.dumps(_ram_fases_linha(),
                                            allow_nan=False,
                                            sort_keys=True) + '\n')
                except Exception:
                    pass
                time.sleep(intervalo_s)
        _RAM_AMOSTRADOR = threading.Thread(
            target=_loop, name='ram-fases', daemon=True)
        _RAM_AMOSTRADOR.start()
    except Exception:
        _RAM_AMOSTRADOR = None


async def _estudo_base_atualiza(slot, symbol, work_root, *, monotonic,
                                utc_fn, connect_fn=None, timeout_s=30.0):
    """Estudo de base (decisão registrada): recalculo DIARIO do estudo
    M15 (~52 dias, 5000 velas, read-only Deriv) por par, cache em
    work_root/'base-study'/<symbol>.json {'date','study'}. Opt-in
    (ODT_GRAFICO=1 ou ODT_APRENDIZADO_NUMERICO=1); qualquer falha =
    cache anterior preservado (fail-closed: sem cache = sem prior,
    neutro). NUNCA levanta para o ciclo."""
    if ((os.environ.get('ODT_GRAFICO') or '') != '1'
            and (os.environ.get('ODT_APRENDIZADO_NUMERICO') or '') != '1'):
        return
    if type(slot) is not dict or type(symbol) is not str:
        return
    agora_mono = monotonic()
    ultimo = slot.get('mono')
    if (type(ultimo) in (int, float) and not isinstance(ultimo, bool)
            and agora_mono - ultimo < 3600.0
            and slot.get('symbol') == symbol):
        return
    hoje = utc_fn()[:10] if callable(utc_fn) else None
    if type(hoje) is not str:
        return
    try:
        # v22x36zw (decisão registrada): leitura do cache, compute_base_study
        # (pandas_ta sobre 5000 velas + loop por linha) e o dumps/write
        # sao CPU/IO SINCRONOS - FORA do loop (to_thread). No dry
        # 621f9384 o recalculo com cache frio (work_root novo) travou
        # o loop ~7,6s logo na abertura da borda (CPU 32,8%).
        existente = await asyncio.to_thread(
            _carrega_base_doc, work_root, symbol)
        if type(existente) is dict and existente.get('date') == hoje:
            slot['mono'] = agora_mono
            slot['symbol'] = symbol
            _marca_base_study(work_root, 'cache_hit', symbol)
            return
        _marca_base_study(work_root, 'inicio', symbol)
        _t_col = monotonic()
        velas = await asyncio.wait_for(
            _m15_coleta(connect_fn, symbol), timeout=timeout_s)
        _marca_base_study(work_root, 'coleta_fim', symbol,
                          coleta_s=round(monotonic() - _t_col, 3),
                          velas=(len(velas) if velas else 0))
        if not velas:
            return
        # v22x36zy (decisão registrada): compute em PROCESSO (GIL) com prazo
        # proprio; gravacao em to_thread. Falha/timeout = cache
        # anterior preservado (fail-closed).
        _t_cmp = monotonic()
        estudo = await _compute_estudo_em_processo(velas)
        _marca_base_study(work_root, 'compute_fim', symbol,
                          compute_s=round(monotonic() - _t_cmp, 3),
                          ok=estudo is not None)
        if estudo is None:
            return
        await asyncio.to_thread(
            _grava_base_study_doc, work_root, symbol, hoje, estudo)
        _marca_base_study(work_root, 'gravado', symbol,
                          celulas=len(estudo))
        slot['mono'] = agora_mono
        slot['symbol'] = symbol
        # leveza: solta velas/estudo do par antes do proximo
        del velas, estudo
        try:
            import gc
            gc.collect()
        except Exception:
            pass
    except Exception:
        return


def _grava_base_study_doc(work_root, symbol, hoje, estudo):
    """v22x36zy: gravacao SINCRONA do cache do estudo de base (via
    to_thread). Mesmo conteudo de cache do caminho legado."""
    pasta = Path(work_root) / 'base-study'
    pasta.mkdir(parents=True, exist_ok=True)
    doc = {'date': hoje,
           'study': {'%d|%s' % (hora, nome): cel
                     for (hora, nome), cel in estudo.items()}}
    # gravacao incremental atomica por par (tmp + replace): cache
    # parcial nunca fica truncado. O .tmp nao casa com frx*.json.
    destino = pasta / ('%s.json' % symbol)
    tmp = pasta / ('%s.json.tmp' % symbol)
    tmp.write_text(json.dumps(doc, allow_nan=False, sort_keys=True),
                   encoding='utf-8')
    os.replace(str(tmp), str(destino))


_POOL_COMPUTE = None


def _pool_compute():
    """v22x36zy (decisão registrada): pool de PROCESSOS p/ compute pesado
    (pandas_ta segura o GIL mesmo em thread). Lazy, contexto spawn
    (deterministico no Windows do Driver), 2 workers. O filho importa
    so engine.data.base_study + engine.models (NUNCA o runner)."""
    global _POOL_COMPUTE
    if _POOL_COMPUTE is None:
        import atexit
        import concurrent.futures as _cf
        import multiprocessing as _mp
        # leveza (assistente): 1 worker por padrao (ODT_POOL_COMPUTE_
        # WORKERS, 1..4) e filho reciclado a cada 8 tarefas (libera RAM).
        try:
            _nw = int(os.environ.get('ODT_POOL_COMPUTE_WORKERS') or 1)
        except ValueError:
            _nw = 1
        _nw = min(4, max(1, _nw))
        _kw = {}
        if sys.version_info >= (3, 11):
            _kw['max_tasks_per_child'] = 8
        _POOL_COMPUTE = _cf.ProcessPoolExecutor(
            max_workers=_nw, mp_context=_mp.get_context('spawn'), **_kw)
        atexit.register(_fecha_pool_compute)
    return _POOL_COMPUTE


def _fecha_pool_compute():
    """v22x36zy: shutdown NAO bloqueante do pool (cancel_futures) - o
    runner NUNCA espera processo filho no exit; um compute em curso
    (curto por desenho) termina por conta propria e e descartado."""
    global _POOL_COMPUTE
    pool, _POOL_COMPUTE = _POOL_COMPUTE, None
    if pool is not None:
        try:
            pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass


def _executor_compute():
    """v22x36zy: executor do compute pesado (pool de processos em
    producao; testes injetam None = executor default de threads, com
    o compute mockado visivel no mesmo processo)."""
    return _pool_compute()


async def _compute_estudo_em_processo(velas, *, timeout_s=20.0):
    """v22x36zy (decisão registrada): compute_base_study em PROCESSO com
    prazo proprio. Timeout/falha = None (fail-closed: cache anterior
    preservado; o trabalho abandonado termina sozinho no filho e o
    resultado tardio e descartado). NUNCA levanta."""
    try:
        from engine.data.base_study import compute_base_study
        loop = asyncio.get_running_loop()
        return await asyncio.wait_for(
            loop.run_in_executor(
                _executor_compute(), compute_base_study, velas),
            timeout=timeout_s)
    except asyncio.CancelledError:
        raise
    except Exception:
        return None


async def _prep_cache_com_preco_teto(coro, *, teto_s, restante_s, etapa,
                                     symbol, refusals=None):
    """v22x36zy (decisão registrada): preparo de cache na borda com TETO
    (wait_for no min(teto, restante ate o marco E-5s)). Estourou =
    ABANDONA (o wait_for cancela; fetch/compute sao fail-closed e um
    compute em processo termina sozinho, descartado) e o par segue
    com priors neutros - a borda NUNCA espera o compute e o par NUNCA
    cai por isso. Observavel no stdout (sem URL/segredo)."""
    try:
        return await asyncio.wait_for(
            coro, timeout=min(teto_s, max(0.25, restante_s)))
    except asyncio.CancelledError:
        raise
    except Exception:
        if refusals is not None:
            try:
                refusals.record(reason='cache_prep_deadline')
            except Exception:
                pass
        print(json.dumps(dict(
            type='CACHE_PREP_DEADLINE', etapa=etapa, symbol=symbol,
            teto_s=round(min(teto_s, max(0.25, restante_s)), 3)),
            allow_nan=False, sort_keys=True))
    return None


_FONTES_OFICIAIS = ('ECB', 'FOMC', 'BEA')


def _saude_oficial(work_root, src, ok, erro=None):
    """Painel de saude por fonte oficial (calendario_ecb/fomc/bea). So
    registra; nunca levanta, nunca decide (o gate segue como esta)."""
    if work_root is None:
        return
    try:
        from engine.data.saude_fontes import registra
        registra(work_root, 'calendario_' + src.lower(), ok, erro)
    except Exception:
        pass


async def _refresca_calendario_oficial(official_cal, work_root=None):
    """Refresh das fontes oficiais vencidas (TTL do runtime, 1 req/h por
    fonte). Falha de uma fonte nao derruba as outras nem o ciclo; vira
    ATENCAO/FALHA no painel de saude (work_root opcional, legado = nada)."""
    for src in _FONTES_OFICIAIS:
        if official_cal.get(src) is None:
            try:
                await official_cal.refresh(src)
                _saude_oficial(work_root, src, official_cal.get(src) is not None,
                               None if official_cal.get(src) is not None
                               else 'sem_dados')
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                _saude_oficial(work_root, src, False, type(exc).__name__)
        else:
            _saude_oficial(work_root, src, True)


def _gate_oficial_do_ciclo(official_cal, symbol, utc):
    """Closure da leitura do gate oficial no instante da chamada. Sem
    runtime oficial = None (legado). Cache so (sem rede aqui)."""
    def leitura():
        if official_cal is None:
            return None
        from engine.data.official_calendar_gate import official_gate_from_context
        ctx = {}
        for src in _FONTES_OFICIAIS:
            dados = official_cal.get(src)
            if dados:
                ctx[src] = dados
        return official_gate_from_context(symbol, utc(), ctx)
    return leitura


def _tokei_fator_leitura(work_root, extra_symbols):
    """Read control outcomes. Failure keeps legacy window, with safe log."""
    try:
        from engine.data.agent_learning import tokei_fator_janela
        return tokei_fator_janela(Path(work_root) / 'agents-memory',
                                  extra_symbols=extra_symbols)
    except Exception as exc:
        import logging
        logging.getLogger('odt.cadeia').error(
            'tokei_learning_read_failed exception_class=%s', type(exc).__name__)
        return 1.0


def _payout_total_medio_feeds(feeds):
    """Media do payout TOTAL real observado nos feeds (_odt_gross_payout,
    bruto stake+lucro). Sem cotacao valida = None e o guard cai no
    piso forex_min_payout_total (1.75, o mais estrito; decisao
    registrada)."""
    vals = []
    for feed in (feeds or {}).values():
        try:
            v = float(getattr(feed, '_odt_gross_payout', None))
        except (TypeError, ValueError):
            continue
        if v > 1.0:
            vals.append(v)
    return (sum(vals) / len(vals)) if vals else None


_TOGGLES96_ESTADO = {'atual': None}
_DXY18_ULTIMO = {'entry_s': None}


def _toggles96_ciclo(conn, work_root, entry_s):
    """Itens 1/21 (ordem registrada 03/12): toggles DEMO 96 do Ajustes
    relidos a cada decisao (fail-closed: ausente/invalido = OFF);
    mudanca vai ao journal com de->para, epoch e quem. Falha de
    journal NUNCA derruba o ciclo (padrao medidor)."""
    atual = le_toggles(work_root)
    anterior = _TOGGLES96_ESTADO['atual']
    if anterior is None:
        _TOGGLES96_ESTADO['atual'] = atual
        return atual
    mud = diff_toggles(anterior, atual)
    if mud:
        try:
            from engine.storage.db import log_journal
            log_journal(conn, 'ajustes_demo_toggle', {
                'de_para': {k: [v[0], v[1]] for k, v in mud.items()},
                'quem': 'ajustes-local', 'epoch': int(entry_s)})
        except Exception:
            pass
        _TOGGLES96_ESTADO['atual'] = atual
    return atual


def _banda96_vol(contexts):
    """Item 21: le regime/ATR/close dos contexts no MESMO formato de
    _raiden_vol_gate_leitura e responde se esta na faixa de
    volatilidade extrema (fonte unica do Raiden, sem exigencia de
    historico). Sem dado suficiente = fora da faixa."""
    regime = None
    atr = None
    close = None
    for per in (contexts or {}).values():
        if type(per) is not dict:
            continue
        if regime is None and type(per.get('regime')) is str \
                and per.get('regime'):
            regime = per['regime']
        ind = per.get('indicators')
        if atr is None and type(ind) is dict:
            v = ind.get('atr_14')
            if (type(v) in (int, float)
                    and not isinstance(v, bool) and v > 0):
                atr = float(v)
        c = per.get('close')
        if (close is None and type(c) in (int, float)
                and not isinstance(c, bool) and c > 0):
            close = float(c)
    ratio = (atr / close) if (atr is not None and close) else None
    return banda_vol_alta(regime, ratio)


def _raiden_vol_gate_leitura(contexts, work_root, extra_symbols,
                             feeds=None):
    """Bloqueio tighten-only do Raiden (decisão registrada, desenho
    confirmado): so bloqueia entrada em volatilidade alta quando o
    historico (>=30 trades na faixa) mostra taxa abaixo do breakeven
    com margem. payout real (TOTAL) vem dos feeds; sem cotacao o
    guard cai no piso 1.75. Sem dados = NUNCA bloqueia; falha de
    leitura = None (sem bloqueio, comportamento legado). Soma ao
    guard; nunca libera. Ligado por padrao (sem flag opt-in) na
    cadeia do ciclo."""
    try:
        from engine.data.agent_learning import raiden_guard_vol
        payout_real = _payout_total_medio_feeds(feeds)
        regime = None
        atr = None
        close = None
        for per in (contexts or {}).values():
            if type(per) is not dict:
                continue
            if regime is None and type(per.get('regime')) is str \
                    and per.get('regime'):
                regime = per['regime']
            ind = per.get('indicators')
            if atr is None and type(ind) is dict:
                v = ind.get('atr_14')
                if (type(v) in (int, float)
                        and not isinstance(v, bool) and v > 0):
                    atr = float(v)
            c = per.get('close')
            if (close is None and type(c) in (int, float)
                    and not isinstance(c, bool) and c > 0):
                close = float(c)
        ratio = (atr / close) if (atr is not None and close) else None
        kw = {}
        if payout_real is not None:
            kw['payout_medio'] = payout_real
        return raiden_guard_vol(
            Path(work_root) / 'agents-memory',
            regime_atual=regime, atr_ratio_atual=ratio,
            extra_symbols=extra_symbols, **kw)
    except Exception as exc:
        import logging
        logging.getLogger('odt.cadeia').error(
            'raiden_vol_read_failed exception_class=%s', type(exc).__name__)
        return None


def _carrega_base_doc(work_root, symbol):
    """Documento bruto do cache do estudo de base, ou None."""
    try:
        p = Path(work_root) / 'base-study' / ('%s.json' % symbol)
        doc = json.loads(p.read_text(encoding='utf-8'))
        return doc if type(doc) is dict else None
    except Exception:
        return None


def _carrega_base_study(work_root, symbol):
    """{(hora, sinal): celula} do cache do estudo de base, ou None
    (fail-closed = sem prior, neutro)."""
    doc = _carrega_base_doc(work_root, symbol)
    if type(doc) is not dict or type(doc.get('study')) is not dict:
        return None
    estudo = {}
    try:
        for chave, cel in doc['study'].items():
            hora_s, nome = str(chave).split('|', 1)
            if type(cel) is dict and type(cel.get('rate')) is float:
                estudo[(int(hora_s), nome)] = cel
    except Exception:
        return None
    return estudo or None


def _priors_base(work_root, symbol):
    """{feature: prior_rate} do estudo de base para a hora GMT atual;
    None = neutro (fail-closed)."""
    estudo = _carrega_base_study(work_root, symbol)
    if type(estudo) is not dict:
        return None
    from engine.data.base_study import priors_da_base
    priors = priors_da_base(estudo, (int(time.time()) // 3600) % 24)
    return priors or None


async def _m15_coleta(connect_fn, symbol):
    """~5000 velas M15 fechadas do par (~52 dias), ou None."""
    from engine.models import Candle as _Candle
    if connect_fn is None:
        from websockets.asyncio.client import connect as _connect
        connect_fn = _connect
    req = {'ticks_history': symbol, 'adjust_start_time': 1,
           'count': 5000, 'end': 'latest', 'granularity': 900,
           'style': 'candles', 'req_id': 1}
    async with connect_fn(PUBLIC_OPTIONS_WS, open_timeout=25,
                          close_timeout=5, max_size=4194304,
                          compression=None, proxy=None) as ws:
        await ws.send(json.dumps(req, allow_nan=False))
        resp = json.loads(await ws.recv())
    if type(resp) is not dict or resp.get('msg_type') != 'candles':
        return None
    rows = resp.get('candles')
    if type(rows) is not list or len(rows) < 201:
        return None
    velas = []
    for row in rows[:-1]:
        if type(row) is not dict:
            return None
        try:
            velas.append(_Candle(
                symbol=symbol, granularity_s=900, epoch=int(row['epoch']),
                open=float(row['open']), high=float(row['high']),
                low=float(row['low']), close=float(row['close'])))
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
    return velas if len(velas) >= 200 else None


async def _azathoth_hist_atualiza(slot, symbol, work_root, *, monotonic,
                                  utc_fn, connect_fn=None, timeout_s=90.0):
    """Azathoth longo (decisão registrada, fila 13:48): ~2 semanas de velas M1
    por par (mesma fonte Deriv read-only, paginas de 5000 a 1 req/s),
    cache em disco work_root/'azathoth-hist'/<symbol>.json
    {'date','candles':[[epoch,close],...]}, recalculo DIARIO. Opt-in
    ODT_APRENDIZADO_NUMERICO=1; qualquer falha = cache anterior
    preservado (fail-closed: sem cache = returns legado do feed).
    NUNCA levanta para o ciclo."""
    if (os.environ.get('ODT_APRENDIZADO_NUMERICO') or '') != '1':
        return
    if type(slot) is not dict or type(symbol) is not str:
        return
    agora_mono = monotonic()
    ultimo = slot.get('mono')
    if (type(ultimo) in (int, float) and not isinstance(ultimo, bool)
            and agora_mono - ultimo < 3600.0
            and slot.get('symbol') == symbol):
        return
    hoje = utc_fn()[:10] if callable(utc_fn) else None
    if type(hoje) is not str:
        return
    try:
        # v22x36zw: leitura do cache (~1-2MB JSON) fora do loop.
        existente = await asyncio.to_thread(
            _carrega_azathoth_doc, work_root, symbol)
        if type(existente) is dict and existente.get('date') == hoje:
            slot['mono'] = agora_mono
            slot['symbol'] = symbol
            return
        candles = await asyncio.wait_for(
            _m1_longo_coleta(connect_fn, symbol), timeout=timeout_s)
        if not candles:
            return
        # v22x36zw (decisão registrada): json.dumps + write de ~2 semanas de
        # velas M1 (~1-2MB) e SINCRONO - fora do loop (to_thread).
        await asyncio.to_thread(
            _grava_azathoth_doc, work_root, symbol, hoje, candles)
        slot['mono'] = agora_mono
        slot['symbol'] = symbol
    except Exception:
        return


def _grava_azathoth_doc(work_root, symbol, hoje, candles):
    """v22x36zw: gravacao SINCRONA do cache azathoth longo, via
    to_thread. Mesmo conteudo do caminho legado."""
    pasta = Path(work_root) / 'azathoth-hist'
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / ('%s.json' % symbol)).write_text(
        json.dumps({'date': hoje, 'candles': candles},
                   allow_nan=False), encoding='utf-8')


def _carrega_azathoth_doc(work_root, symbol):
    """Documento bruto do cache do historico longo M1, ou None."""
    try:
        p = Path(work_root) / 'azathoth-hist' / ('%s.json' % symbol)
        doc = json.loads(p.read_text(encoding='utf-8'))
        return doc if type(doc) is dict else None
    except Exception:
        return None


async def _caches_aprendizado_warmup(work_root, symbols, *, monotonic,
                                     utc_fn=None, connect_fn=None,
                                     stop_flag=None, max_paralelo=1):
    """v22x36zx (decisão registrada): PRE-AQUECIMENTO obrigatorio dos caches
    diarios de aprendizado (base-study + azathoth-hist) no boot e na
    virada do dia GMT. O cache e chaveado por data GMT: sem o warm-up,
    a 1a borda apos as 21:00 BRT (00:00 GMT) rodaria com cache frio
    (recalculo por par DENTRO da borda, mesmo em thread). Fetch async +
    compute ja em to_thread (v22x36zw), entao o event loop segue livre
    durante o aquecimento. Falha de um par = cache daquele par frio
    (fail-closed individual; os demais seguem). Flags OFF = cada
    funcao retorna sem fazer nada (no-op). NUNCA levanta para o
    boot/ciclo.
    v22x37a (decisão registrada): max_paralelo>1 aquece ate N pares por vez
    (default 1 = sequencial legado byte-identico). No boot do dry
    9883762b o aquecimento sequencial de 25 pares levou ~7min37s; com
    teto de concorrencia o boot nao segura mais a borda. Fail-closed
    por par e stop-coop preservados."""
    if utc_fn is None:
        utc_fn = lambda: time.strftime('%Y-%m-%d', time.gmtime())

    async def _aquece_par(sym):
        if type(stop_flag) is dict and stop_flag.get('stop'):
            return
        try:
            await _estudo_base_atualiza(
                {}, sym, work_root, monotonic=monotonic,
                utc_fn=utc_fn, connect_fn=connect_fn)
            await _azathoth_hist_atualiza(
                {}, sym, work_root, monotonic=monotonic,
                utc_fn=utc_fn, connect_fn=connect_fn)
        except Exception:
            return

    if not (type(max_paralelo) is int and max_paralelo > 1):
        for sym in (symbols or ()):
            if type(stop_flag) is dict and stop_flag.get('stop'):
                return
            await _aquece_par(sym)
        return
    _sem = asyncio.Semaphore(max_paralelo)

    async def _com_teto(sym):
        if type(stop_flag) is dict and stop_flag.get('stop'):
            return
        async with _sem:
            await _aquece_par(sym)

    await asyncio.gather(
        *[_com_teto(sym) for sym in (symbols or ())],
        return_exceptions=True)


def _azathoth_returns_longo(work_root, symbol):
    """Returns M1 de ~2 semanas do cache do Azathoth longo, ou None
    (fail-closed = returns legado do feed). Minimo 30; teto 25000
    alinhado ao MC (timemachine)."""
    doc = _carrega_azathoth_doc(work_root, symbol)
    if type(doc) is not dict or type(doc.get('candles')) is not list:
        return None
    closes = []
    for par in doc['candles']:
        if (type(par) is list and len(par) == 2
                and type(par[1]) in (int, float)
                and not isinstance(par[1], bool) and par[1] > 0):
            closes.append(float(par[1]))
    if len(closes) < 31:
        return None
    closes = closes[-20160:]
    returns = [c / p - 1.0 for c, p in zip(closes[1:], closes[:-1])]
    return returns if len(returns) >= 30 else None


async def _m1_longo_coleta(connect_fn, symbol, *, alvo=20160,
                           max_paginas=5):
    """Paginas de 5000 velas M1 fechadas voltando no tempo (~2 semanas),
    ritmo 1 req/s. Retorna [[epoch, close], ...] ordenado, ou None."""
    if connect_fn is None:
        from websockets.asyncio.client import connect as _connect
        connect_fn = _connect
    acum = {}
    fim = 'latest'
    for _ in range(max_paginas):
        req = {'ticks_history': symbol, 'adjust_start_time': 1,
               'count': 5000, 'end': fim, 'granularity': 60,
               'style': 'candles', 'req_id': 1}
        async with connect_fn(PUBLIC_OPTIONS_WS, open_timeout=25,
                              close_timeout=5, max_size=8388608,
                              compression=None, proxy=None) as ws:
            await ws.send(json.dumps(req, allow_nan=False))
            resp = json.loads(await ws.recv())
        if type(resp) is not dict or resp.get('msg_type') != 'candles':
            return None
        rows = resp.get('candles')
        if type(rows) is not list or not rows:
            break
        for row in rows[:-1] if fim == 'latest' else rows:
            if type(row) is not dict:
                return None
            try:
                ep, cl = int(row['epoch']), float(row['close'])
            except (KeyError, TypeError, ValueError, OverflowError):
                return None
            if cl > 0:
                acum[ep] = cl
        primeiro = min(int(r['epoch']) for r in rows if type(r) is dict
                       and type(r.get('epoch')) in (int, float))
        if len(acum) >= alvo or len(rows) < 5000:
            break
        fim = primeiro - 60
        await asyncio.sleep(1.0)
    if len(acum) < 31:
        return None
    ordenado = sorted(acum.items())[-alvo:]
    return [[ep, cl] for ep, cl in ordenado]


async def _h1_coleta(connect_fn, symbol):
    """61 velas H1 (60 fechadas + atual) do par, ou None."""
    from engine.models import Candle as _Candle
    req = {'ticks_history': symbol, 'adjust_start_time': 1,
           'count': 61, 'end': 'latest', 'granularity': 3600,
           'style': 'candles', 'req_id': 1}
    async with connect_fn(PUBLIC_OPTIONS_WS, open_timeout=25,
                          close_timeout=5, max_size=262144,
                          compression=None, proxy=None) as ws:
        await ws.send(json.dumps(req, allow_nan=False))
        resp = json.loads(await ws.recv())
    if type(resp) is not dict or resp.get('msg_type') != 'candles':
        return None
    rows = resp.get('candles')
    if type(rows) is not list or len(rows) < 51:
        return None
    velas = []
    for row in rows[:-1]:  # descarta a vela em formacao
        if type(row) is not dict:
            return None
        try:
            velas.append(_Candle(
                symbol=symbol, granularity_s=3600, epoch=int(row['epoch']),
                open=float(row['open']), high=float(row['high']),
                low=float(row['low']), close=float(row['close'])))
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
    if len(velas) < 50:
        return None
    return velas


def _trecho_contiguo_final(rows, granularity_s):
    """Ultimo trecho com passo == granularity_s (corta o gap do FDS)."""
    if type(rows) is not list or type(granularity_s) is not int:
        return None
    trecho = []
    for row in rows:
        ep = row.get('epoch') if type(row) is dict else None
        if type(ep) is not int or isinstance(ep, bool):
            trecho = []
            continue
        if trecho and ep - trecho[-1]['epoch'] != granularity_s:
            trecho = []
        trecho.append(row)
    return trecho or None


# v22p (decisão registrada): o runner comecava FRIO — so acumulava candles
# ao vivo (a assinatura incremental pede count=2 com batch) e o 1o ciclo
# nao tinha insumos (DRY 056 21:14: returns_n=13; Tecnica/Volatilidade
# missing_source=indicators; TimeMachine returns_short; o resto em
# cadeia). Aquecimento opt-in por env ODT_FEED_WARMUP (default OFF =
# legado byte-identico): ANTES do pump, UMA conexao publica efemera
# busca o historico M1 por simbolo (o MESMO candle_request validado do
# feed, sem auth, somente leitura) e ingere pelo merge proprio do feed
# (continuidade, anti-regressao/revisao). Gap de fim de semana TRATADO:
# so o ultimo trecho contiguo (passo 60s) e ingerido — o salto do FDS
# exigiria agenda verificada dos dias anteriores, que o pump so cobre de
# hoje em diante (gap fatal de proposito, Driver v15). O batch do feed
# cap em 100 (merged[-100:]): ~200 pedidos viram os 100 mais recentes,
# suficiente (>=50 p/ indicadores). Sem trecho valido ou qualquer erro =
# feed segue frio (fail-closed = legado). NUNCA levanta.
_CANDLES_PERSISTE_INTERVALO_S = 60.0
_CANDLES_PERSISTE_MAX_M1 = 400
# v22x36zv (decisão registrada): busy_timeout curto - uma espera de lock de
# sqlite NUNCA segura o event loop alem de ~250ms.
_CANDLES_PERSISTE_BUSY_MS = 250


def _aplica_pragmas_conn_runner(conn, *, busy_timeout_ms=_CANDLES_PERSISTE_BUSY_MS):
    """v22x36zv (decisão registrada): WAL (leitores nao bloqueiam o escritor;
    a persistencia de candles usa conexao propria em thread) +
    busy_timeout curto na conexao principal. synchronous=FULL do
    ledger/risco/gates segue intacto (linha explicita na abertura)."""
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA busy_timeout=%d' % int(busy_timeout_ms))


def _agrega_m15(candles):
    """Agrupa candles M1 REAIS em M15 (open do 1o, high/low dos
    extremos, close do ultimo). Grupo parcial = candle em formacao
    (dado real parcial, nunca inventado)."""
    grupos = {}
    for c in candles:
        chave = int(c.epoch) // 900
        g = grupos.get(chave)
        if g is None:
            grupos[chave] = {'epoch': chave * 900, 'open': c.open,
                             'high': c.high, 'low': c.low,
                             'close': c.close}
        else:
            g['high'] = max(g['high'], c.high)
            g['low'] = min(g['low'], c.low)
            g['close'] = c.close
    return [grupos[k] for k in sorted(grupos)]


def _linhas_candles_feed(symbol, feed, *, max_m1=_CANDLES_PERSISTE_MAX_M1):
    """v22x36zv (decisão registrada): extracao do snapshot de UM feed
    (M1 fechados + agregado M15) como linhas Candle - sem DB, sem
    escrita. Compartilhada pelo caminho legado (commit por feed) e
    pelo caminho off-thread (transacao unica por passada)."""
    from engine.models import Candle
    batch = getattr(feed, 'batch', None)
    closed = list(getattr(batch, 'closed', ()) or ())
    if not closed:
        return []
    m1 = closed[-max_m1:]
    linhas = [Candle(symbol=str(symbol), granularity_s=60,
                     epoch=int(c.epoch), open=float(c.open),
                     high=float(c.high), low=float(c.low),
                     close=float(c.close)) for c in m1]
    for g in _agrega_m15(m1):
        linhas.append(Candle(
            symbol=str(symbol), granularity_s=900,
            epoch=int(g['epoch']), open=float(g['open']),
            high=float(g['high']), low=float(g['low']),
            close=float(g['close'])))
    return linhas


def _persiste_candles_feeds(feeds, conn, *, max_m1=_CANDLES_PERSISTE_MAX_M1):
    """Snapshot dos candles M1 fechados de cada feed -> run.sqlite
    (M1 + agregado M15), INSERT OR REPLACE idempotente. Falha = None
    (nunca levanta: o episodio segue como antes)."""
    try:
        from engine.storage.db import insert_candles
        gravados = 0
        for symbol, feed in list(feeds.items()):
            linhas = _linhas_candles_feed(symbol, feed, max_m1=max_m1)
            if not linhas:
                continue
            insert_candles(conn, linhas)
            gravados += len(linhas)
        return gravados
    except Exception:
        return None


def _persiste_candles_off_thread(feeds, db_path, *,
                                 busy_timeout_ms=_CANDLES_PERSISTE_BUSY_MS,
                                 max_m1=_CANDLES_PERSISTE_MAX_M1):
    """v22x36zv (decisão registrada): passada de persistencia para
    rodar EM THREAD (asyncio.to_thread) - conexao dedicada com WAL +
    busy_timeout curto + synchronous=NORMAL (o snapshot e re-derivavel
    do feed e regravado na passada seguinte; durabilidade FULL fica
    para o ledger/risco na conexao principal) e UMA transacao por
    passada (1 executemany + 1 commit; antes 1 commit/fsync por feed,
    ~25x). O custo de commit/fsync NUNCA trava o event loop (dry 3:
    blocos de ~5s derrubavam o feed via ping_timeout=5). Falha = None
    (nunca levanta; mesmo fail-closed do legado)."""
    try:
        import sqlite3 as _sqlite3
        linhas = []
        for symbol, feed in list(feeds.items()):
            linhas.extend(_linhas_candles_feed(symbol, feed,
                                               max_m1=max_m1))
        if not linhas:
            return 0
        conn = _sqlite3.connect(
            str(db_path), timeout=max(int(busy_timeout_ms), 1) / 1000.0)
        try:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute('PRAGMA busy_timeout=%d'
                         % int(busy_timeout_ms))
            conn.execute('PRAGMA synchronous=NORMAL')
            conn.executemany(
                'INSERT OR REPLACE INTO candles'
                ' (symbol, granularity_s, epoch, open, high, low,'
                ' close) VALUES (?, ?, ?, ?, ?, ?, ?)',
                [(c.symbol, c.granularity_s, c.epoch, c.open, c.high,
                  c.low, c.close) for c in linhas])
            conn.commit()
        finally:
            conn.close()
        return len(linhas)
    except Exception:
        return None


async def _candles_persiste_loop(feeds, conn, stop_flag, *,
                                 intervalo_s=_CANDLES_PERSISTE_INTERVALO_S,
                                 dormir=asyncio.sleep,
                                 db_path=None,
                                 busy_timeout_ms=_CANDLES_PERSISTE_BUSY_MS):
    """v22x36b (decisão registrada): grava o 1o snapshot na hora e repete
    a cada intervalo_s ate o stop_flag.
    v22x36zv (decisão registrada): com db_path cada passada roda EM THREAD
    (to_thread + conexao dedicada WAL/busy_timeout curto/transacao
    unica) - o sqlite NUNCA trava o event loop. Sem db_path: caminho
    legado in-loop com a conn do chamador, byte-identico."""
    if db_path is None:
        _persiste_candles_feeds(feeds, conn)
        while not stop_flag.get('stop'):
            await dormir(intervalo_s)
            _persiste_candles_feeds(feeds, conn)
    else:
        await asyncio.to_thread(_persiste_candles_off_thread, feeds,
                                db_path, busy_timeout_ms=busy_timeout_ms)
        while not stop_flag.get('stop'):
            await dormir(intervalo_s)
            await asyncio.to_thread(_persiste_candles_off_thread, feeds,
                                    db_path,
                                    busy_timeout_ms=busy_timeout_ms)


async def _espera_reancora_fallback(entry_s, utc_borda, sleep, parou,
                                    log_uma_vez=None, margem_s=8.0):
    """Aguarda ate entry_s - margem_s (relogio da borda) antes do fallback
    por fila esgotada, somente se um close M1 cair antes do despacho.
    Fatias de 1 s, limitado em iteracoes (clock fake que
    nao avanca nao pode girar). Honra stop. Retorna segundos aguardados
    (estimado pelo relogio) ou 0.0 sem espera."""
    try:
        agora = utc_borda()
        resta = entry_s - margem_s - agora
        # So espera se o candle M1 vai VIRAR antes do despacho (E-2):
        # sem virada a ancora de agora continua valida e o fallback
        # segue imediato (decisadecisão registrada preservada).
        proximo_close = (math.floor(agora / CANDLE_PERIODO_S) + 1) \
            * CANDLE_PERIODO_S
        if proximo_close > entry_s - 2:
            return 0.0
    except Exception:
        return 0.0
    if resta <= 0:
        return 0.0
    if log_uma_vez is not None:
        try:
            log_uma_vez()
        except Exception:
            pass
    ini = utc_borda()
    for _ in range(int(resta) + 3):
        if parou():
            break
        resta = entry_s - margem_s - utc_borda()
        if resta <= 0:
            break
        await sleep(min(resta, 1.0))
    try:
        return max(0.0, utc_borda() - ini)
    except Exception:
        return 0.0


async def _aquece_calendario(calendar, *, log_cycle=None, teto_s=15.0,
                             monotonic_fn=None):
    """Warmup do calendario FF antes da 1a borda. Somente para o runtime
    real (FFCalendarRuntime); fakes/fixtures sem refresh_wait ficam fora.
    Nunca levanta; dict de status para o log."""
    from engine.data.ff_calendar import FFCalendarRuntime
    if not isinstance(calendar, FFCalendarRuntime):
        return None
    mono = monotonic_fn or time.monotonic
    t0 = mono()
    try:
        await asyncio.wait_for(calendar.refresh_wait(teto_s),
                               timeout=teto_s + 2.0)
    except Exception:
        pass
    try:
        eventos = calendar.get()
    except Exception:
        eventos = None
    ok = isinstance(eventos, list) and len(eventos) > 0
    out = dict(calendar_warmup='ok' if ok else 'calendar_unknown',
               dur_s=round(mono() - t0, 3))
    try:
        print(json.dumps(out, allow_nan=False, sort_keys=True))
    except Exception:
        pass
    if not ok and log_cycle is not None:
        try:
            log_cycle(approved=False,
                      gate_reason='calendar_unknown_warmup')
        except Exception:
            pass
    return out


async def _aquece_feeds(feeds, *, utc, connect_fn=None, timeout_s=20.0):
    """Historico M1 recente nos feeds antes do pump; dict symbol->n."""
    aquecidos = {}
    if type(feeds) is not dict or not feeds:
        return aquecidos
    if not (os.environ.get('ODT_FEED_WARMUP') or '').strip():
        return aquecidos
    if connect_fn is None:
        from websockets.asyncio.client import connect as _connect
        connect_fn = _connect
    from engine.data.current_public_contract import candle_request
    try:
        async with connect_fn(PUBLIC_OPTIONS_WS, open_timeout=25,
                              close_timeout=5, max_size=262144,
                              compression=None, proxy=None) as ws:
            for symbol, feed in list(feeds.items()):
                try:
                    cfg = getattr(feed, 'config', None)
                    if cfg is None:
                        continue
                    # v22x3 (decisão registrada): warmup INCREMENTAL na
                    # reconexao - velas ficam em memoria e busca so o
                    # buraco desde o ultimo fechado (menos pressao de
                    # rate limit). Buraco grande/negativo ou estado
                    # inconsistente: fail-closed com warmup COMPLETO.
                    ultimo = (feed.batch.closed[-1].epoch
                              if feed.batch and feed.batch.closed
                              else None)
                    agora = utc()
                    gap_s = (agora - ultimo) if ultimo is not None else None
                    completo = (ultimo is None or gap_s is None
                                or gap_s < 0
                                or gap_s > cfg.count * cfg.granularity_s)
                    if completo:
                        req = candle_request(cfg, req_id=1)
                    else:
                        need = int(gap_s // cfg.granularity_s) + 3
                        if need >= cfg.count:
                            req = candle_request(cfg, req_id=1)
                        else:
                            req = dict(candle_request(cfg, req_id=1),
                                       start=int(ultimo)
                                       + int(cfg.granularity_s),
                                       count=need)
                    for _tent in (0, 1):
                        try:
                            await ws.send(json.dumps(req, allow_nan=False))
                            resp = json.loads(await asyncio.wait_for(
                                ws.recv(), timeout=timeout_s))
                            if type(resp) is not dict:
                                break
                            rows = _trecho_contiguo_final(
                                resp.get('candles'), int(cfg.granularity_s))
                            if not rows:
                                break
                            resp = dict(resp)
                            resp['candles'] = rows
                            feed.ingest_candles(
                                resp, datetime.fromtimestamp(
                                    utc(), timezone.utc))
                            break
                        except Exception as _e:
                            from engine.data.forex_public_feed import (
                                StreamStopped)
                            if (_tent == 0 and not completo
                                    and isinstance(_e, StreamStopped)):
                                # estado inconsistente: limpa o batch e
                                # refaz COMPLETO uma unica vez
                                feed.batch = None
                                feed.stopped_reason = None
                                req = candle_request(cfg, req_id=1)
                                continue
                            raise
                    fechados = len(feed.batch.closed) if feed.batch else 0
                    if fechados:
                        aquecidos[symbol] = fechados
                except Exception:
                    continue
    except Exception:
        return aquecidos
    return aquecidos


def _scope(symbol, evidence_asof_ms, decision_id, signal_id, *,
           memory_version='off', weight_version='fixed1'):
    return dict(broker='deriv', asset_class=_scope_ns(symbol), product='options',
                contract_family='rise_fall', environment='demo', symbol=symbol,
                duration_s=DURATION_S, decision_id=str(decision_id),
                signal_id=str(signal_id), horizon_id='h0',
                evidence_asof_ms=evidence_asof_ms, weight_version=weight_version,
                config_version=VERSION, memory_version=memory_version)


def _policy_weights_selecao(work_root, *, extra_symbols=None,
                            symbol=None):
    """v22x36f (decisão registrada, aprovado 12:40; teto 2.0 pela correcao
    12:57 item 6): pesos aprendidos (Beta encolhido, piso 0.5,
    teto 2.0) no select quando
    ODT_APRENDIZADO_LLM=1 (default OFF = 'fixed1' byte-identico).
    Sem amostra = neutro '1' com versao 'fixed1' (proveniencia
    honesta). Fail-closed: qualquer falha = fixo.

    Ciclo noturno (issue 342): com ODT_CICLO_NOTURNO=1, os pesos da
    versao ativa do cerebro compoem sobre a base (produto com piso
    0,90) e a versao ganha o sufixo '-cerebro'. Sem versao ativa
    valida, a base sai byte-identica."""
    if os.environ.get('ODT_APRENDIZADO_LLM') != '1':
        base, versao = tuple((a, '1') for a in AGENT_IDS), 'fixed1'
    else:
        try:
            from engine.data.agent_learning import (
                pesos_versao, policy_weights_aprendidos_par)
            # v22x36f item 3 (decisão registrada): peso por agente POR PAR
            # (mistura w=(1-a)*global+a*par, a=n/(n+20)) quando ha symbol.
            if type(symbol) is str and symbol:
                base, versao = policy_weights_aprendidos_par(
                    Path(work_root) / 'agents-memory', AGENT_IDS, symbol,
                    extra_symbols=extra_symbols)
            else:
                base, versao = pesos_versao(
                    Path(work_root) / 'agents-memory', AGENT_IDS,
                    extra_symbols=extra_symbols)
        except Exception as _exc:
            from engine.data.falha_memoria import registra_falha
            registra_falha('peso_politica_neutro', _exc)
            base, versao = tuple((a, '1') for a in AGENT_IDS), 'fixed1'
    if os.environ.get('ODT_CICLO_NOTURNO') != '1':
        return base, versao
    try:
        from engine.agents.memory_runtime import (
            compose_nightly_brain_weights, load_nightly_active_weights)
        cerebro = load_nightly_active_weights(work_root,
                                              environment='demo')
        if cerebro is None:
            return base, versao
        return (compose_nightly_brain_weights(base, cerebro,
                                              environment='demo'),
                versao + '-cerebro')
    except Exception as _exc:
        from engine.data.falha_memoria import registra_falha
        registra_falha('peso_cerebro_neutro', _exc)
        return base, versao


def _aplica_piso_cerebro_ciclo(policy_weights, versao):
    """Piso de peso 0,90 depois de todas as rotas (issue 342).

    Com ODT_CICLO_NOTURNO=1, nenhum papel entra no select abaixo de
    0,90, venha o peso da rota Beta, do fator numerico, do scorecard
    ou do regime. Sem a flag, a policy sai byte-identica. Fail-closed:
    qualquer falha devolve a policy recebida."""
    if os.environ.get('ODT_CICLO_NOTURNO') != '1':
        return policy_weights, versao
    try:
        from engine.agents.memory_runtime import apply_nightly_weight_floor
        return (apply_nightly_weight_floor(policy_weights,
                                           environment='demo'), versao)
    except Exception as _exc:
        from engine.data.falha_memoria import registra_falha
        registra_falha('peso_piso_cerebro_neutro', _exc)
        return policy_weights, versao


def _candle_asof_ms(feeds, symbol, now_ms):
    # OPCAO B (Driver/assistente, v14): com canal real (last_candles_rx), o binder
    # mede o RECEBIMENTO da ultima resposta VALIDA de candles — a prova de
    # frescor do canal pollado. A idade REAL da barra fechada NAO mascara
    # dado velho porque o gate do runner (_snapshot_available) revalida
    # canal<=60s, tick<=60s E fechamento<=120s na reserva e no dispatch, e o
    # log carimba recebimento e fechamento separados. Sem canal (dobradilhas
    # legadas), a semantica de fechamento <=60s e preservada.
    feed = feeds[symbol]
    rx = getattr(feed, 'last_candles_rx', None)
    if type(rx) in (int, float) and not isinstance(rx, bool) and math.isfinite(rx):
        return int(rx * 1000)
    batch = getattr(feed, 'batch', None)
    if batch is not None and batch.closed:
        last = batch.closed[-1]
        return (int(last.epoch) + int(last.granularity_s)) * 1000
    # Fallback apenas para feeds de teste sem batch (o real sempre tem batch).
    return now_ms() - 30000


def _broker_stamps(view):
    """Carimbos SEPARADOS para o ciclo-log: idade do recebimento do canal de
    candles (candle_rx_age_s) e idade real do fechamento (candle_close_age_s)."""
    out = {}
    if type(view) is dict:
        for src, dst in (('candle_channel_age_s', 'candle_rx_age_s'),
                         ('candle_age_s', 'candle_close_age_s')):
            v = view.get(src)
            if type(v) in (int, float) and not isinstance(v, bool) and math.isfinite(v):
                out[dst] = round(float(v), 3)
    return out


def _stamps(records, now_ms, received_mono=None, mono_anchor=None,
            candle_expires_ms=None):
    from engine.agents.directional_contract import (
        CYCLE_PREVIOUS_CANDLE_TTL_S)
    out = []
    for role, record in sorted(records.items()):
        if type(record) is dict and record.get('status') == 'available':
            as_of = now_ms
            if received_mono is not None and mono_anchor is not None:
                recv = received_mono.get(role)
                if type(recv) in (int, float) and not isinstance(recv, bool) \
                        and recv <= mono_anchor:
                    as_of = now_ms - int((mono_anchor - recv) * 1000)
            # Janela de frescor real: votos envelhecem como na selecao.
            expires = as_of + CYCLE_PREVIOUS_CANDLE_TTL_S * 1000
            if candle_expires_ms is not None:
                # v22c (registro:41): evidencia do candle ATUAL vale
                # ate o candle VIRAR (borda do candle do ciclo). NUNCA
                # encurta a janela legada; as_of NUNCA reescrito.
                expires = max(expires, candle_expires_ms)
            out.append(SourceStamp(role=role, source_ref='deriv_public_feed_v1',
                                   as_of_ms=as_of, expires_ms=expires))
    return tuple(out)


def _is_market_closed(exc):
    # v22x36 (assistente + Driver): recusa de mercado fechado =
    # ContractBuyValidationError no campo duration (janela de fechamento) ou
    # codigo/mensagem de mercado fechado. market_closed limpo (sem unknown).
    cod = getattr(exc, 'codigo', None) or ''
    campo = getattr(exc, 'campo', None) or ''
    msg = str(exc).lower()
    return (campo == 'duration' or cod in ('MarketIsClosed', 'MarketClosed')
            or ('market' in msg and 'closed' in msg))


# Pares que responderam MarketIsClosed neste episodio (em memoria; um processo
# por episodio). Alimentado pelo pump, lido pelo run() para decidir se o fim
# do pump e mercado fechado provado.
_MERCADO_FECHADO_PARES = set()


def _mercado_fechado_reset():
    _MERCADO_FECHADO_PARES.clear()


def _mercado_fechado_registra(data, feeds):
    # Frame de erro MarketIsClosed cujo simbolo (echo_req ticks/ticks_history)
    # pertence aos feeds do pump. Nunca levanta; nao mexe no diag.
    try:
        err = data.get('error')
        if type(err) is not dict or err.get('code') != 'MarketIsClosed':
            return
        echo = data.get('echo_req')
        if type(echo) is not dict:
            return
        for chave in ('ticks', 'ticks_history'):
            simbolo = echo.get(chave)
            if type(simbolo) is str and simbolo in feeds:
                _MERCADO_FECHADO_PARES.add(simbolo)
                return
    except Exception:
        return


def _feeds_sem_tick(feeds):
    # True so se ha feeds e TODOS tem last_mono presente e None; atributo ausente nao prova nada.
    try:
        if type(feeds) is not dict or not feeds:
            return False
        return all(hasattr(f, 'last_mono') and f.last_mono is None
                   for f in feeds.values())
    except Exception:
        return False


def _mercado_fechado_provado(pares_fechados, pares_feed, sem_tick,
                             probe_result):
    # Fail-closed: so True com sonda 'unknown', nenhum tick e o set de pares
    # fechados IGUAL ao conjunto de pares do feed (mesma fonte, sem numero fixo).
    try:
        if probe_result != 'unknown' or sem_tick is not True:
            return False
        if type(pares_fechados) not in (set, frozenset):
            return False
        if not pares_feed:
            return False
        feed = set(pares_feed)
        if not all(type(s) is str for s in feed):
            return False
        if not all(type(s) is str for s in pares_fechados):
            return False
        return pares_fechados == feed
    except Exception:
        return False


def _mercado_fechado_decide(feeds, probe_result, orders_sent):
    # Decide se o fim do pump e mercado fechado provado e registra a decisao
    # numa linha de log (so quando algum par respondeu MarketIsClosed).
    try:
        if not _MERCADO_FECHADO_PARES:
            return False
        feed = set(feeds)
        sem_tick = _feeds_sem_tick(feeds)
        provado = _mercado_fechado_provado(
            _MERCADO_FECHADO_PARES, feed, sem_tick, probe_result)
        provado = provado and type(orders_sent) is int and orders_sent == 0
        print(json.dumps(
            {'mercado_fechado_decisao': {
                'decisao': 'market_closed' if provado else 'erro',
                'faltando': sorted(feed - _MERCADO_FECHADO_PARES),
                'pares_fechados': len(_MERCADO_FECHADO_PARES),
                'pares_total': len(feed),
                'orders_sent': orders_sent,
                'probe': probe_result,
                'sem_tick': sem_tick}},
            allow_nan=False, sort_keys=True), file=sys.stderr)
        return provado
    except Exception:
        return False


def _diag_exc(exc):
    # v22x4 hotfix 9b (decisão registrada): nenhum except sem log no
    # caminho reserva/ordem - classe SEMPRE; codigo SO de excecoes
    # engine.* (args sao codigos fixos); frames basename:linha. NUNCA
    # str(exc) generica (pode carregar URL/segredo).
    import traceback as _tb
    d = {'gate_erro': type(exc).__name__}
    # v22x36 (assistente): codigo/classe estruturados do erro da Deriv
    # (DemoReadOnlyError/_ErroApi carregam codigo/classe via _diagnostico_de).
    if getattr(exc, 'codigo', None) is not None:
        d['gate_erro_codigo'] = exc.codigo
    if getattr(exc, 'classe', None) is not None:
        d['gate_erro_classe'] = exc.classe
    # Diag estruturado sanitizado da sessao (requisito/ws/janela/campo/
    # mensagem ja filtrados no DemoReadOnlyError) chega ao cycle-log;
    # sem isto a causa fina da reserva recusada era descartada.
    for _attr, _campo in (('requisito', 'gate_erro_requisito'),
                          ('ws_close', 'gate_erro_ws_close'),
                          ('campo', 'gate_erro_campo'),
                          ('janela_de', 'gate_erro_janela_de'),
                          ('janela_ate', 'gate_erro_janela_ate'),
                          ('mensagem', 'gate_erro_mensagem'),
                          ('ws_estado', 'gate_erro_ws_estado')):
        if getattr(exc, _attr, None) is not None:
            d[_campo] = getattr(exc, _attr)
    try:
        if type(exc).__module__.startswith('engine.') and 'gate_erro_codigo' not in d:
            d['gate_erro_codigo'] = str(exc)[:120]
    except Exception:
        pass
    try:
        fr = _tb.extract_tb(exc.__traceback__)
        d['gate_erro_tb'] = ';'.join(
            '%s:%d' % (f.filename.replace('\\', '/').rsplit('/', 1)[-1],
                       f.lineno) for f in fr[-3:])
    except Exception:
        pass
    # v22x18 (decisão registrada, regra de erros do dono): traceback BRUTO
    # COMPLETO em todo gate de excecao (HALT/refused) - frames e linhas
    # de codigo na integra; so a MENSAGEM final e redigida quando nao e
    # um codigo fixo snake_case (str(exc) generica pode carregar
    # URL/segredo - regra do _diag_exc mantida).
    try:
        linhas = _tb.format_exception(type(exc), exc, exc.__traceback__)
        ultima = linhas[-1]
        msg = ultima.split(':', 1)[1].strip() if ':' in ultima else ''
        import re as _re
        if msg and _re.fullmatch(r'[a-z0-9_ ]{1,120}', msg) is None:
            linhas[-1] = ultima.split(':', 1)[0] + ': <redigido>\n'
        d['gate_erro_tb_full'] = ''.join(linhas)
    except Exception:
        pass
    return d



async def _reserva_com_reconnect(tentar, *, reconectar, socket_aberto=None,
                                 log=None):
    """Reserva com sessao de compra morta: reconecta (com gate de
    reconciliacao do chamador) antes se o socket ja esta fechado e
    retenta UMA vez se a cotacao derrubar a sessao. Fail-closed:
    gate divergente ou segunda falha propagam, nunca compra as cegas.
    """
    if socket_aberto is not None and not socket_aberto():
        if await reconectar() != 'ok':
            raise DemoReadOnlyError(classe='ReconnectDivergido')
        if log is not None:
            log('pre_reserva_reconnect_ok')
    try:
        return await tentar()
    except DemoReadOnlyError:
        if await reconectar() != 'ok':
            raise
        if log is not None:
            log('reserva_retry_reconnect_ok')
        return await tentar()

def _corte_dispatch_epoch(environ=None):
    """Opt-in ODT_CORTE_DISPATCH_EPOCH (epoch s). Ausente/vazio = None
    (runner identico). Invalido = -1.0 (fail-closed: nao compra)."""
    raw = (environ if environ is not None else os.environ).get(
        'ODT_CORTE_DISPATCH_EPOCH')
    if raw is None or raw == '':
        return None
    try:
        v = float(raw)
    except ValueError:
        return -1.0
    return v if v == v and v not in (float('inf'), float('-inf')) else -1.0


def _corte_dispatch_ms(corte_s):
    """Corte em epoch ms para o kernel (None = sem corte)."""
    if corte_s is None:
        return None
    return max(1, int(corte_s * 1000))


def _resolve_corte_sem_compra(conn, *, binding, ctx, now_ms, extra_syms,
                              forex_syms, resolve=None):
    """Corte: resolve a reserva SEM ordem (resolved_no_buy). Falha de
    resolucao = False (o chamador escala manual_review, nunca segue)."""
    resolve = resolve or persist_demo_corte_no_buy
    try:
        return resolve(conn, binding=binding, context=ctx, now_ms=now_ms,
                       extra_symbols=extra_syms,
                       forex_symbols=forex_syms) is True
    except Exception as exc:
        # Do not log exception messages: provider data can contain secrets.
        import logging
        logging.getLogger('odt.cadeia').error(
            'resolve_corte_sem_compra_failed exception_class=%s',
            type(exc).__name__)
        return False


_MARGEM_CORTE_1O_GUARD_S = 5.0

_MARGEM_ENVIO_EPISODIO_S = 3.0


def _episodio_sem_margem_envio(deadline_mono, agora_mono, *,
                               margem_s=_MARGEM_ENVIO_EPISODIO_S):
    """Ordem 09:42 09/12 (corrida do HALT terminal_sem_prova): faltando
    menos de margem_s para o FIM do episodio, o runner NAO cria intent.
    O desenho exige a reserva DENTRO dos 1,5s finais antes da borda de
    entrada (frescor da intent no dispatch <2s) e o dispatch sai NA
    borda E, janela [E,E+5s] — com E encostado no fim do episodio o
    runner sai antes de despachar e a intent vira orfa sem compra
    (caso real 09/12: intent criada 1,1s antes da borda alvo do
    episodio 58; o buy NUNCA existiu; o audit derrubou o sistema).
    Sem intent nao ha orfa: a decisao e abortada na propria linha e o
    ciclo segue. Na margem exata a intent ainda e criada."""
    return (deadline_mono - agora_mono) < margem_s


def _descarta_sem_margem_envio(conn, *, binding, ctx, now_ms, extra_syms,
                               forex_syms):
    """Opcao A (ordem 09/12, corrida terminal_sem_prova): no re-check
    pre-buy sem margem de envio, a intent e resolvida SEM ordem pelo
    MESMO caminho do corte — nunca fica orfa e nunca vira compra no
    rabo do episodio. Falha de resolucao = False (o chamador escala
    manual_review, nunca segue). O relogio e avaliado NA CHAMADA
    (now_ms()), nunca capturado — mesmo contrato do hotfix 4."""
    return _resolve_corte_sem_compra(conn, binding=binding, ctx=ctx,
                                     now_ms=now_ms(), extra_syms=extra_syms,
                                     forex_syms=forex_syms)


def _corte_primeiro_guard_s(corte_s):
    """Corte do 1o guard = corte - margem (o guard final da boundary
    segue no corte exato). None = sem corte."""
    return None if corte_s is None else corte_s - _MARGEM_CORTE_1O_GUARD_S


def _corte_dispatch_passou(agora_s, corte_s):
    """True = a compra NAO pode sair (agora >= corte)."""
    return corte_s is not None and agora_s >= corte_s


def _marca_decisao_abortada(conn, decision_id, motivo):
    """v22x4 hotfix 9b (Driver 03:17; decisão registrada): decisao
    aprovada que NAO virou ordem e marcada ABORTADA com motivo na
    PROPRIA linha (append de tag em reasons; NUNCA apaga nada) -
    audit e relancamento nao travam em
    inconclusivo_com_decisao_aprovada. Idempotente. Falha = False
    (log externo decide; nunca derruba o ciclo)."""
    if type(motivo) is not str or not re.fullmatch(r'[a-z_]+', motivo):
        return False
    try:
        with _tx(conn):
            row = conn.execute('SELECT reasons FROM decisions WHERE id=?',
                               (decision_id,)).fetchone()
            if row is None:
                return False
            tag = '"abortada=%s"' % motivo
            reasons = str(row[0]).rstrip()
            if tag in reasons:
                return True
            novo = (reasons[:-1] + ',' + tag + ']'
                    if reasons.endswith(']')
                    else reasons + ',' + tag)
            conn.execute('UPDATE decisions SET reasons=? WHERE id=?',
                         (novo, decision_id))
        return True
    except Exception:
        return False


def _stake_igual_decisao(aplicado, decisao):
    """Stake aplicado (str/num) precisa ser IGUAL ao gravado na decisao, por valor Decimal."""
    try:
        return Decimal(str(aplicado)) == decisao
    except (InvalidOperation, ValueError):
        return False


def _persist_decision(conn, *, symbol, direction, payout, epoch, now_ms,
                      quorum='sim', desempate=None, stake_usd,
                      collected=None):
    # v22x4 (decisão registrada): quorum='nao' marca a entrada forcada do
    # perfil DEMO 96 em reasons (default 'sim' = linha byte-identica).
    if not stake_valido(stake_usd):
        raise ValueError('invalid_stake')
    # decisão registrada: desempate registra a regra que escolheu o lado
    # (maioria/confianca/timemachine) junto da marca quorum=nao.
    if quorum not in ('sim', 'nao'):
        raise ValueError('quorum deve ser sim/nao')
    if desempate is not None and type(desempate) is not str:
        raise ValueError('desempate deve ser str')
    _reasons = (['"' + VERSION + '"'] if quorum == 'sim'
                else ['"' + VERSION + '"', '"quorum=nao"']
                + (['"desempate=' + desempate + '"']
                   if desempate else []))
    with _tx(conn):
        # conta SEMPRE explicita (decisão registrada): runner DEMO-only.
        cur = conn.execute('INSERT INTO signals(symbol,epoch,regime,indicators,conta)'
                           " VALUES(?,?,?,?,'DEMO')",
                           (symbol, epoch, 'live', '{}'))
        sid = cur.lastrowid
        cur = conn.execute(
            "INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons,conta)"
            " VALUES(?,?,?,900,1,?,?,'DEMO')", (sid, direction, float(payout), float(stake_usd), '[' + ','.join(_reasons) + ']'))
        did = cur.lastrowid
        if collected is not None:
            _insere_votos_decisao(conn, sid, collected, direction)
    return sid, did


_WARN_SEM_ABSTAIN = {}
_WARN_SEM_ABSTAIN_MAX = 8


def _votes_tem_abstain(conn):
    """True se votes tem as colunas da v3 (abstain). SEM cache de
    resultado: id() de conexao fechada e reutilizado e vira falso verde
    entre testes; o PRAGMA table_info e barato (uma vez por voto, <=5
    por ciclo). Banco pre-v3 (schema montado na mao, sem migrar) segue
    no INSERT antigo — NUNCA silencioso: WARNING uma vez por conexao
    (em producao so acontece se a migracao v3 falhar; queremos ver).
    _WARN_SEM_ABSTAIN guarda REF FORTE: enquanto referenciada o id() nao
    e reutilizado, entao conexao NOVA (reconexao) tem id diferente e o
    aviso sai 1x de novo — nunca fica mudo. sqlite3.Connection NAO
    aceita weakref (TypeError provado) e close() nao e interceptavel em
    tipo imutavel, entao o registro e LIMITADO a _WARN_SEM_ABSTAIN_MAX
    entradas (FIFO): num app 24h o retido e no maximo 8 objetos de
    conexao fechada (handle C liberado no close), sem crescimento.
    Descarte do FIFO NUNCA silencioso (ordem 09:42 09/12): cada entrada
    descartada loga WARNING, senao o aviso se perde em silencio."""
    cols = {r[1] for r in conn.execute('PRAGMA table_info(votes)')}
    tem = 'abstain' in cols and 'abstain_reason' in cols
    if not tem and id(conn) not in _WARN_SEM_ABSTAIN:
        import logging
        _log = logging.getLogger('odt.panel')
        while len(_WARN_SEM_ABSTAIN) >= _WARN_SEM_ABSTAIN_MAX:
            _WARN_SEM_ABSTAIN.pop(next(iter(_WARN_SEM_ABSTAIN)))
            _log.warning(
                'registro de aviso abstain cheio (%d) — entrada antiga '
                'descartada; aviso pode repetir nessa conexão',
                _WARN_SEM_ABSTAIN_MAX)
        _WARN_SEM_ABSTAIN[id(conn)] = conn
        _log.warning(
            'votes sem coluna abstain — migração v3 não aplicada')
    return tem


def _insere_votos_decisao(conn, sid, collected, direction):
    """Grava os votos dos 11 papeis no signal da decisao de compra.

    Sem isto a operacao liquidada ficava sem agente no export/mediacao
    (sem_agente) e memoria/aprendizado nao consumiam os votos: os
    votos so iam para o signal separado do painel, sem ordem ligada.
    approve=1 somente quando o papel votou na direcao da operacao
    (semantica do scoreboard/mediacao); papel sem registro ou sem
    voto direcional entra como abstencao marcada, nunca inventado.
    Mesma transacao do chamador: decisao e votos nascem juntos.
    """
    records = collected.get('records') if type(collected) is dict else None
    rationales = (collected.get('rationales')
                  if type(collected) is dict else None)
    tem_abstain = _votes_tem_abstain(conn)
    for papel in AGENT_IDS:
        rec = records.get(papel) if type(records) is dict else None
        if type(rec) is not dict:
            rec = {}
        acao = rec.get('action') or rec.get('direction')
        conf = rec.get('confidence')
        razao = (rationales.get(papel)
                 if type(rationales) is dict and papel in rationales
                 else rec.get('rationale'))
        razao = razao[:200] if type(razao) is str else ''
        rc = rec.get('reason_code')
        abstem = acao not in ('CALL', 'PUT')
        if tem_abstain:
            conn.execute(
                'INSERT INTO votes(signal_id,agent_name,approve,'
                "confidence,rationale,conta,abstain,abstain_reason) "
                "VALUES(?,?,?,?,?,'DEMO',?,?)",
                (sid, str(papel), 1 if acao == direction else 0,
                 float(conf) if type(conf) in (int, float)
                 and not isinstance(conf, bool) else 0.0,
                 razao, 1 if abstem else None,
                 (str(rc) if type(rc) is str and rc
                  else 'sem_registro' if not rec
                  else 'sem_voto_direcional') if abstem else None))
        else:
            conn.execute(
                'INSERT INTO votes(signal_id,agent_name,approve,'
                "confidence,rationale,conta) VALUES(?,?,?,?,?,'DEMO')",
                (sid, str(papel), 1 if acao == direction else 0,
                 float(conf) if type(conf) in (int, float)
                 and not isinstance(conf, bool) else 0.0,
                 razao))


def _persist_panel_cycle(conn, *, symbol, epoch, collected, selection):
    """v22m2f7c (decisão registrada, opcao escolhida; Driver 23:58; SEM
    dado ficticio): persiste o painel REAL avaliado do ciclo — 1 signal, os votos reais
    de cada especialista (records/rationals, a MESMA fonte do journal e
    do export v22j) e 1 decision com approved do quorum e stake 0 —
    para o teste 4 (restart de memoria): o baseline de um ciclo real
    sem NENHUMA ordem, quote ou reserva. epoch = fechamento do candle
    ancora do ciclo (real)."""
    with _tx(conn):
        # conta SEMPRE explicita (decisão registrada, regra do dono):
        # este runner e DEMO-only; o caminho REAL nunca passa aqui.
        cur = conn.execute(
            'INSERT INTO signals(symbol,epoch,regime,indicators,conta)'
            " VALUES(?,?,?,?,'DEMO')",
            (symbol, epoch, 'live', '{}'))
        sid = cur.lastrowid
        records = collected.get('records') or {}
        rationales = collected.get('rationales')
        for papel in sorted(records):
            rec = records[papel]
            if type(rec) is not dict:
                continue
            razao = (rationales.get(papel)
                     if type(rationales) is dict and papel in rationales
                     else rec.get('rationale'))
            razao = razao[:200] if type(razao) is str else ''
            acao = rec.get('action')
            if acao is None:
                acao = rec.get('direction')
            conf = rec.get('confidence')
            if _votes_tem_abstain(conn):
                _rc = rec.get('reason_code')
                _abstain = (1 if type(_rc) is str
                            and _rc in _RC_ABSTAIN_PANEL else None)
                conn.execute(
                    'INSERT INTO votes(signal_id,agent_name,approve,'
                    "confidence,rationale,conta,abstain,abstain_reason) "
                    "VALUES(?,?,?,?,?,'DEMO',?,?)",
                    (sid, str(papel), 1 if acao in ('CALL', 'PUT') else 0,
                     float(conf) if type(conf) in (int, float)
                     and not isinstance(conf, bool) else 0.0,
                     razao, _abstain,
                     str(_rc) if _abstain else None))
            else:
                # banco pre-v3 (sem migracao): INSERT antigo, identico
                conn.execute(
                    'INSERT INTO votes(signal_id,agent_name,approve,'
                    "confidence,rationale,conta) VALUES(?,?,?,?,?,'DEMO')",
                    (sid, str(papel), 1 if acao in ('CALL', 'PUT') else 0,
                     float(conf) if type(conf) in (int, float)
                     and not isinstance(conf, bool) else 0.0,
                     razao))
        aprovado = (1 if getattr(selection, 'result', None) in ('CALL', 'PUT')
                    else 0)
        conn.execute(
            'INSERT INTO decisions(signal_id,direction,payout,duration_s,'
            "approved,stake,reasons,conta) VALUES(?,?,?,900,?,0,?,'DEMO')",
            (sid, getattr(selection, 'result', None) or 'NONE', 0.0,
             aprovado, '["' + VERSION + ':panel_db_no_order"]'))
    return sid


def _ja_decidiu_borda(conn, *, symbol, epoch_ini, epoch_fim):
    """v22n f8 (decisão registrada): idempotencia por (ativo, entry_s).

    True quando JA existe decisao gravada para a borda (janela de
    epoch inclusiva): na reabertura (crash/kill) o runner NAO decide
    de novo — com stake real isso poderia virar entrada duplicada.
    Somente leitura; nunca escreve."""
    return conn.execute(
        'SELECT 1 FROM signals s JOIN decisions d ON d.signal_id=s.id'
        ' WHERE s.symbol=? AND s.epoch>=? AND s.epoch<=? LIMIT 1',
        (symbol, epoch_ini, epoch_fim)).fetchone() is not None


# v22x36c (decisão registrada, Driver 03:50): trava de janela da borda.
# Tolerancia escolhida: 5s para CADA lado (10s de janela total). A
# decisao 17:44:58 para a borda M15 das 17:45:00 (caso do Driver) cai
# a 2s ANTES = valida; uma decisao 17:47 para a mesma borda esta
# fora. O dispatch normal ja registra dentro de [-1.5s, ~+0.5s]; 5s
# cobre atraso de quote/IO sem aceitar entrada de outra borda.
JANELA_BORDA_TOLERANCIA_S = 5


def _decisao_dentro_da_janela(decisao_epoch, borda_epoch, *,
                              tolerancia_s=JANELA_BORDA_TOLERANCIA_S):
    """v22x36c (decisão registrada): a decisao SO vale registrada perto da
    borda: ate tolerancia_s ANTES (E-tol..E, dispatch normal que
    antecipa ate 1.5s) ou DEPOIS (E..E+tol, atraso benigno de IO).
    Fora disso = entrada tardia de outra borda = bug: descartar e
    logar. Funcao pura, sem IO."""
    return abs(int(decisao_epoch) - int(borda_epoch)) <= tolerancia_s


def _e8_veredito(resta, *, comprando, universo25, despacho_pronto,
                 passou_limite):
    """Decisao pura do timer E-8: 'espera' (ainda nao passou do E-8, resta
    >= 0: a fronteira exata NAO cancela), 'reavalia' (passou, mas ha compra
    em voo, universo sem timer, ou dispatch pronto dentro do limite),
    'aborta_sem_compra' (dispatch pronto e a compra nao saiu ate o limite
    de janela da borda) ou 'cancela' (passou do E-8 sem dispatch)."""
    if resta >= 0:
        return 'espera'
    if comprando or not universo25:
        return 'reavalia'
    if despacho_pronto:
        return 'aborta_sem_compra' if passou_limite else 'reavalia'
    return 'cancela'


async def _owner_stop(conn, boundary_holder, refusals):
    """Fail-closed owner stop: True only when the persisted kill confirmed.

    None when there is nothing to stop yet (no trade reserved); False when the
    stop was attempted but failed - a fake ack is never reported.
    """
    holder = boundary_holder
    if holder.get('boundary') is None or holder.get('ctx') is None:
        return None
    try:
        stop_cmd = create_demo_stop_command(
            enabled=True, boundary=holder['boundary'], conn=conn,
            control_session_id=holder['ctx'].control_session_id, utc_ms=_utc_ms)
        ack = await stop_cmd()
        if ack.get('stopped') is True:
            refusals.record(reason='owner_stop')
            return True
    except Exception:
        pass
    refusals.record(reason='owner_stop_failed')
    return False


async def _feed_tick_watch(feeds, work_root, stop_flag, *, monotonic, utc,
                           sleep, interval_s=1.0, diag=None):
    """Emissor FEED_TICK (opt-in --feed-tick-log; ensaio 3 roteiro v14,
    decisão registrada + registro:37; run_id v14 decisão registrada): UMA
    linha JSON por tick NOVO observado por simbolo, em
    work_root/feed-ticks.jsonl — o evento publico e explicito de feed
    pronto. O cycle-log.jsonl tambem recebe linhas de startup_drain/gates
    sem tick, entao a 1a linha dele NAO prova feed vivo; o gatilho do
    controlador le SOMENTE linhas type=='FEED_TICK' deste arquivo
    (symbol, tick_epoch, tick_age_s, pid do processo emissor, boot_epoch,
    run_id). run_id vem da env ODT_RUN_ID (o supervisor define um valor
    por tentativa); fora do supervisor a env ausente emite run_id='' —
    campo sempre presente, opt-in so no VALOR. O arquivo e aberto
    (open() padrao ja compartilha leitura/escrita no Windows) e FECHADO
    a cada tick, com flush por linha (v15, Driver + dono
    04:17:21: mantido aberto em append ele derruba o leitor pwsh no
    Windows por compartilhamento; abrir por tick elimina o handle retido
    — o leitor segue com FileShare.ReadWrite|Delete e descarta cauda
    sem terminador). Somente leitura do snapshot do
    proprio feed: zero toque em ordem/risco/pump/cycle-log. Falha de
    abertura/escrita = stop limpo (fail-closed: o ensaio depende deste
    sinal; melhor parar do que seguir sem evidencia)."""
    path = work_root / 'feed-ticks.jsonl'
    last = {}
    boot_epoch = utc()
    pid = os.getpid()
    run_id = os.environ.get('ODT_RUN_ID', '')
    # v22m2 (Driver 19:22, item 1 do controlador de queda): tick sozinho
    # NAO prova reconnect. Quando o pump supervisor registra
    # reconnect_attempt>=2 no diag compartilhado e um tick NOVO volta a
    # fluir, emite ANTES do tick um evento explicito FEED_RECONNECT
    # CONNECTED com o numero da tentativa + monotonic (uma vez por
    # tentativa). O controlador exige os DOIS: evento com attempt>=2 e
    # tick posterior ao corte.
    # f9z (Driver 12:40): a chave de dedup e (episodio, tentativa) -
    # com o reset PROATIVO de episodio (f9x) o numero da tentativa
    # volta a 1 no episodio novo e o numero sozinho SUBCONTA o evento
    # (FEED_RESUBSCRIBE conn_seq 2 sem FEED_RECONNECT, 12:35:26).
    reconnects_emitidos = set()
    # v22m2f4 (decisão registrada item 2): evento FEED_RESUBSCRIBE quando o
    # feed marca um resubscribe (conn_seq novo vindo de reconexao
    # nossa). Uma linha por (symbol, conn_seq), antes do tick.
    resub_vistos = {}
    try:
        while not stop_flag['stop']:
            for symbol in sorted(feeds):
                resub = getattr(feeds[symbol], 'last_resubscribe', None)
                if (type(resub) is dict
                        and resub.get('event') == 'resubscribe'
                        and resub_vistos.get(symbol)
                        != resub.get('conn_seq')):
                    resub_vistos[symbol] = resub.get('conn_seq')
                    with open(path, 'a', encoding='utf-8') as out:
                        out.write(json.dumps(dict(
                            type='FEED_RESUBSCRIBE', symbol=symbol,
                            conn_seq=resub.get('conn_seq'), pid=pid,
                            run_id=run_id, monotonic_s=monotonic(),
                            emitted_epoch=utc()),
                            allow_nan=False, sort_keys=True) + '\n')
                        out.flush()
                try:
                    view = feeds[symbol].snapshot(utc(), monotonic())
                except Exception:
                    continue  # feed ainda sem snapshot: normal pre-tick
                tick = view.get('last_tick')
                if (type(tick) in (tuple, list) and len(tick) == 2
                        and type(tick[0]) is int
                        and last.get(symbol) != tick[0]):
                    last[symbol] = tick[0]
                    with open(path, 'a', encoding='utf-8') as out:
                        tentativa = 0
                        episodio = 0
                        if diag is not None:
                            try:
                                tentativa = int(
                                    diag.get('reconnect_attempt') or 0)
                            except (TypeError, ValueError):
                                tentativa = 0
                            try:
                                episodio = int(
                                    diag.get('reconnect_episodio') or 0)
                            except (TypeError, ValueError):
                                episodio = 0
                        chave = (episodio, tentativa)
                        if (tentativa >= 2
                                and chave not in reconnects_emitidos):
                            reconnects_emitidos.add(chave)
                            out.write(json.dumps(dict(
                                type='FEED_RECONNECT', status='CONNECTED',
                                source='feed_pump', attempt=tentativa,
                                episodio=episodio,
                                pid=pid, run_id=run_id,
                                monotonic_s=monotonic(),
                                emitted_epoch=utc()),
                                allow_nan=False, sort_keys=True) + '\n')
                        out.write(json.dumps(dict(
                            type='FEED_TICK', symbol=symbol,
                            tick_epoch=tick[0],
                            tick_age_s=view.get('tick_age_s'), pid=pid,
                            boot_epoch=boot_epoch, emitted_epoch=utc(),
                            run_id=run_id),
                            allow_nan=False, sort_keys=True) + '\n')
                        out.flush()  # flush por linha (decisão registrada)
            await sleep(interval_s)
    except Exception as exc:
        if diag is not None:
            diag['feed_tick_watch'] = type(exc).__name__
        stop_flag['stop'] = True


def _grava_token_probe(work_root, linha):
    # UMA linha JSON por sonda em work_root/token-probe.jsonl. Arquivo
    # aberto/gravado/flush/FECHADO por linha (mesmo motivo do
    # feed-ticks.jsonl, decisão registrada: leitor pwsh no Windows).
    with open(work_root / 'token-probe.jsonl', 'a',
              encoding='utf-8') as out:
        out.write(json.dumps(linha, allow_nan=False,
                             sort_keys=True) + '\n')
        out.flush()  # flush por linha (decisão registrada)


def _linha_probe(result, erro=None, *, utc, detalhe=None):
    # f9p (Driver 07:49): detalhe ADITIVO com a causa mascarada
    # (codigo/classe/ws_close/requisito + snapshot do socket) - NUNCA
    # texto livre do provedor. Linhas 'ok'/'reconectado' INTACTAS.
    linha = {'type': 'TOKEN_PROBE', 'run_id': os.environ.get('ODT_RUN_ID'),
             'pid': os.getpid(),
             'probe_epoch': utc(), 'result': result}
    if erro is not None:
        linha['error'] = erro
    if detalhe:
        linha.update(detalhe)
    return linha


async def _sonda_uma_vez(session, work_root, *, utc, diag=None):
    """Sonda de token via balance (v22m2f8, decisão registrada): a balance
    e autenticada e PROVA que o token ainda autoriza; time seria No
    auth e nao provaria. Leitura apenas. Retorna
    ('ok'|'transitorio'|'codigo_explicito', detalhe) - f9p
    (decisão registrada): fatal so com codigo EXPLICITO da Deriv.
    f9p (decisão registrada): se o socket autenticado for encontrado
    fechado, reabre e reautentica ANTES de reportar erro."""
    snap = None
    try:
        obter = getattr(session, '_diagnostico_socket', None)
        if callable(obter):
            try:
                snap = obter()
            except Exception:
                snap = None
        if snap is not None and snap.get('estado') not in (None, 'OPEN'):
            reconectar = getattr(session, 'connect_and_verify', None)
            if callable(reconectar):
                await reconectar()
                _grava_token_probe(work_root,
                                   _linha_probe('reconectado', utc=utc))
        await session.balance()
        _grava_token_probe(work_root, _linha_probe('ok', utc=utc))
        return 'ok', None
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        # Causa mascarada (Driver 07:46): tipo + campos estruturados.
        detalhe = dict(error=type(exc).__name__)
        for campo in ('codigo', 'classe', 'ws_close', 'requisito'):
            valor = getattr(exc, campo, None)
            if valor is not None:
                detalhe[campo] = valor
        if snap is not None:
            for campo in ('ultimo_trafego_epoch', 'ws_close_codigo'):
                if snap.get(campo) is not None:
                    detalhe[campo] = snap[campo]
        _grava_token_probe(work_root, _linha_probe(
            'erro', detalhe['error'], utc=utc, detalhe=detalhe))
        if diag is not None:
            diag['token_probe'] = detalhe['error']
        if detalhe.get('codigo') in ('InvalidToken', 'AuthorizationRequired'):
            return 'codigo_explicito', detalhe
        return 'transitorio', detalhe


def _limpa_estado_probe(diag):
    # f9q (Driver 08:19): sonda ok move o estado de erro para o
    # HISTORICO e limpa o estado atual - o finally roda a sonda FINAL
    # (guarda 'token_probe' not in pump_diag intacta) e o diagnostico
    # distingue historico, estado atual e fatal confirmado.
    if diag is None or 'token_probe' not in diag:
        return
    historico = diag.setdefault('token_probe_historico', [])
    if type(historico) is list:
        historico.append(diag['token_probe'])
    del diag['token_probe']


async def _readonly_keepalive(session, work_root, stop_flag, *,
                              monotonic=time.monotonic, utc=time.time,
                              sleep=asyncio.sleep, interval_s=75.0):
    """v22x36zs (decisão registrada): keepalive de NIVEL DE API no
    readonly do v4 - uma chamada leve (time) a cada interval_s
    (~60-90s, bem abaixo do limite de chamadas da Deriv) para o socket
    autenticado NAO morrer por ociosidade entre episodios (o reconnect
    :44:04 do 98908c5 e a sonda de payout DESCOBRINDO o socket morto;
    no v4 a sonda passa a encontrar o socket vivo). OBSERVADOR: erro
    NAO reconecta nem derruba - so registra uma linha 'erro' (sem
    detalhe, sanitizado); a reconexao segue no caminho reativo
    existente (sonda/checagem pre-sonda)."""
    while not stop_flag['stop']:
        await sleep(interval_s)
        if stop_flag['stop']:
            break
        try:
            await session._time_message()
            resultado = 'ok'
        except Exception:
            resultado = 'erro'
        try:
            with open(work_root / 'readonly-keepalive.jsonl', 'a',
                      encoding='utf-8') as out:
                out.write(json.dumps(
                    dict(type='READONLY_KEEPALIVE', ts_epoch=utc(),
                         resultado=resultado),
                    allow_nan=False, sort_keys=True) + '\n')
                out.flush()
        except OSError:
            pass


def _pilha_main_sem_texto(frame, limite=15):
    """funcao:arquivo:linha (so basename), sem linha de codigo nem
    variaveis: nada de dado de provedor/segredo."""
    out = []
    while frame is not None and len(out) < limite:
        co = frame.f_code
        out.append('%s:%s:%d' % (co.co_name,
                                 os.path.basename(co.co_filename),
                                 frame.f_lineno))
        frame = frame.f_back
    return out


def _pilha_main_externa(frame, limite=10):
    """v22x37j: os frames MAIS EXTERNOS (chamadores) da thread principal,
    do mais externo para dentro; funcao:arquivo:linha sem texto. A pilha
    interna sozinha (15 frames) ficava toda em importlib e escondia quem
    importou."""
    todos = []
    while frame is not None and len(todos) < 400:
        co = frame.f_code
        todos.append('%s:%s:%d' % (co.co_name,
                                   os.path.basename(co.co_filename),
                                   frame.f_lineno))
        frame = frame.f_back
    return list(reversed(todos))[:limite]


_PREAQUECE_FUSOS = ('UTC', 'America/New_York', 'America/Sao_Paulo',
                    'Europe/Berlin', 'Europe/London', 'Asia/Tokyo',
                    'Australia/Sydney')


def _preaquece_imports_sync():
    """v22x37j: carga de pandas/pandas_ta/dateutil/fusos FORA do loop
    (thread, no boot). Antes o 1o compute_indicators importava tudo
    dentro do loop (lag de 7 a 11 s no 1o ciclo). Fail-closed: erro de
    um import nao derruba o boot nem esconde nada (so nao aquece).
    Retorna a lista dos itens carregados (nomes fixos, sem str(exc))."""
    ok = []
    for nome in ('pandas', 'pandas_ta', 'dateutil.tz'):
        try:
            __import__(nome)
            ok.append(nome)
        except Exception:
            pass
    try:
        from zoneinfo import ZoneInfo
        for fuso in _PREAQUECE_FUSOS:
            try:
                ZoneInfo(fuso)
                ok.append('tz:' + fuso)
            except Exception:
                pass
    except Exception:
        pass
    if 'pandas_ta' in ok:
        try:
            _preaquece_jit_indicadores()
            ok.append('jit_indicadores')
        except Exception:
            pass
    return ok


def _preaquece_jit_indicadores():
    """v22x37k: compila o JIT numba dos indicadores (pandas_ta) no boot,
    em thread, com candles sinteticos DETERMINISTICOS descartados. Sem
    isto a 1a compilacao (~2,4 s no dry adabd0a2) rodava no loop no 1o
    ciclo. Mesmas funcoes e parametros do runner (indicators.py,
    base_study, chart_study); o resultado numerico nao muda: so o custo
    da 1a chamada sai do loop. O cache em disco ja vem do proprio
    pandas_ta (njit cache=True)."""
    import math
    import pandas as pd
    from engine.models import Candle
    from engine.signals.indicators import compute_indicators
    candles = []
    preco = 1.1
    for i in range(120):
        preco += 0.0004 * math.sin(i / 3.0)
        candles.append(Candle('frxEURUSD', 60, 1000 + 60 * i, preco,
                              preco + 0.0003, preco - 0.0003,
                              preco + 0.0001))
    compute_indicators(candles)
    frame = pd.DataFrame(
        {'open': [c.open for c in candles], 'high': [c.high for c in candles],
         'low': [c.low for c in candles], 'close': [c.close for c in candles]},
        index=[c.epoch for c in candles])
    frame.ta.rsi(length=14, append=True)
    frame.ta.adx(length=14, append=True)
    frame.ta.bbands(length=20, std=2, append=True)
    frame.ta.atr(length=14, append=True)
    frame.ta.stoch(length=14, append=True)


def _fixa_numba_cache_dir(env=None, *, plataforma=None):
    """v22x37n: cache em disco do numba num diretorio ESTAVEL e gravavel
    (fora do trial), para o 2o processo reaproveitar a compilacao. Prova no
    Windows: 6,36 s (frio) -> 0,46 s / 0,37 s (processos novos). Respeita
    NUMBA_CACHE_DIR ja definido. Chamado ANTES do 1o import do numba (que
    so acontece no prewarm). Falha = sem mudanca (numba usa o padrao)."""
    env = os.environ if env is None else env
    atual = env.get('NUMBA_CACHE_DIR')
    if atual:
        return atual
    try:
        plat = plataforma or sys.platform
        if plat.startswith('win'):
            base = env.get('LOCALAPPDATA') or os.path.expanduser('~')
        else:
            base = env.get('XDG_CACHE_HOME') or os.path.join(
                os.path.expanduser('~'), '.cache')
        alvo = os.path.join(base, 'OmniDayTrade', 'numba_cache')
        os.makedirs(alvo, exist_ok=True)
        probe = os.path.join(alvo, '.probe_write')
        with open(probe, 'w') as fh:
            fh.write('x')
        os.unlink(probe)
        env['NUMBA_CACHE_DIR'] = alvo
        return alvo
    except Exception:
        return None


async def _preaquece_imports(work_root, *, utc=time.time):
    """Roda _preaquece_imports_sync em thread e grava uma linha
    PREAQUECE_IMPORTS (duracao e itens) em telemetria.jsonl."""
    t0 = time.monotonic()
    cache_dir = _fixa_numba_cache_dir()
    try:
        ok = await asyncio.to_thread(_preaquece_imports_sync)
    except Exception:
        ok = []
    try:
        with open(work_root / 'telemetria.jsonl', 'a',
                  encoding='utf-8') as out:
            out.write(json.dumps(
                dict(type='PREAQUECE_IMPORTS', ts_epoch=utc(),
                     pid=os.getpid(),
                     dur_s=round(time.monotonic() - t0, 3),
                     itens=ok, numba_cache_dir=cache_dir),
                allow_nan=False, sort_keys=True) + '\n')
    except Exception:
        pass
    return ok


def _inicia_vigia_lag(work_root, loop, *, limiar_s=2.0, passo_s=0.5,
                      utc=time.time):
    """v22x37i (decisão registrada): quando o event loop fica parado mais
    de limiar_s, grava a pilha da thread principal (funcao:arquivo:
    linha) em telemetria.jsonl (type LAG_PILHA), UMA vez por episodio.
    Vigia em thread daemon + heartbeat no loop. So leitura."""
    import threading
    estado = dict(hb=time.monotonic(), parar=False)
    main_id = threading.main_thread().ident

    async def _bate():
        while not estado['parar']:
            estado['hb'] = time.monotonic()
            await asyncio.sleep(passo_s)

    def _vigia():
        gravado = False
        while not estado['parar']:
            time.sleep(passo_s)
            atraso = time.monotonic() - estado['hb']
            if atraso > limiar_s and not gravado:
                gravado = True
                try:
                    fr = sys._current_frames().get(main_id)
                    with open(work_root / 'telemetria.jsonl', 'a',
                              encoding='utf-8') as out:
                        out.write(json.dumps(
                            dict(type='LAG_PILHA', ts_epoch=utc(),
                                 pid=os.getpid(),
                                 lag_s=round(atraso, 3),
                                 pilha=_pilha_main_sem_texto(fr),
                                 pilha_externa=_pilha_main_externa(fr)),
                            allow_nan=False, sort_keys=True) + '\n')
                except Exception:
                    pass
            elif atraso <= limiar_s:
                gravado = False

    tarefa = loop.create_task(_bate())
    th = threading.Thread(target=_vigia, name='vigia-lag', daemon=True)
    th.start()

    def _para():
        estado['parar'] = True
        tarefa.cancel()
    return _para


async def _telemetria_loop_cpu(work_root, stop_flag, *,
                               monotonic=time.monotonic, utc=time.time,
                               sleep=asyncio.sleep, interval_s=10.0):
    """v22x36zu (decisão registrada): telemetria leve da dry 3 - uma
    linha por amostra em work_root/telemetria.jsonl com: (a) lag do
    event loop = atraso do proprio despertar (stall do loop, ex.: CPU
    tomada por LLM/orquestracao, aparece aqui ANTES de derrubar o
    pong do keepalive); (b) CPU do processo (os.times user+sys) no
    intervalo. Se o feed cair na dry 3, a telemetria mostra se havia
    stall/CPU no momento (hipotese concorrencia). So leitura."""
    pid = os.getpid()
    # v22x37i: vigia de pilha SO com relogio/sleep reais (testes com
    # relogio injetado nao criam thread).
    _para_vigia = None
    if sleep is asyncio.sleep and monotonic is time.monotonic:
        try:
            _para_vigia = _inicia_vigia_lag(
                work_root, asyncio.get_running_loop())
        except Exception:
            _para_vigia = None
    try:
        await _telemetria_corpo(work_root, stop_flag, monotonic, utc,
                                sleep, interval_s, pid)
    finally:
        if _para_vigia is not None:
            _para_vigia()


async def _telemetria_corpo(work_root, stop_flag, monotonic, utc, sleep,
                            interval_s, pid):
    t0 = monotonic()
    c0 = sum(os.times()[:2])
    esperado = t0 + interval_s
    while not stop_flag['stop']:
        await sleep(interval_s)
        if stop_flag['stop']:
            break
        agora = monotonic()
        lag = max(0.0, agora - esperado)
        # v22x37e (decisão registrada): realinha a regua a CADA amostra - o
        # lag e o atraso deste despertar, nao o drift acumulado.
        esperado = agora + interval_s
        c1 = sum(os.times()[:2])
        cpu_pct = (c1 - c0) / max(1e-9, agora - t0) * 100.0
        t0, c0 = agora, c1
        try:
            with open(work_root / 'telemetria.jsonl', 'a',
                      encoding='utf-8') as out:
                out.write(json.dumps(
                    dict(type='TELEMETRIA', ts_epoch=utc(), pid=pid,
                         loop_lag_s=round(lag, 3),
                         cpu_pct=round(cpu_pct, 1)),
                    allow_nan=False, sort_keys=True) + '\n')
                out.flush()
        except OSError:
            pass


async def _token_probe(session, work_root, stop_flag, *, monotonic, utc,
                       sleep, interval_s, diag=None, backoff_s=(5.0, 15.0)):
    """Token probe loop (v22m2f8): verifica periodicamente se o token
    DEMO ainda autoriza. Nunca toca em ordem/risco; somente leitura.
    f9p (decisão registrada): a sonda OBSERVA e NUNCA derruba o app por
    erro transitorio - retry com backoff e reconexao (o keepalive de
    30s do f9p ja cobre o socket ocioso; a reconexao sara a queda);
    cada tentativa vai ao token-probe.jsonl. Stop limpo SOMENTE com
    codigo explicito (InvalidToken/AuthorizationRequired) confirmado
    em 2 sondas consecutivas."""
    explicitas = 0

    async def _ciclo():
        nonlocal explicitas
        status, det = await _sonda_uma_vez(session, work_root, utc=utc,
                                           diag=diag)
        if status == 'ok':
            explicitas = 0
            _limpa_estado_probe(diag)
            return 'seguir'
        if status == 'codigo_explicito':
            explicitas += 1
            if explicitas >= 2:
                _grava_token_probe(work_root, _linha_probe(
                    'fatal', utc=utc, detalhe=det))
                if diag is not None:
                    diag['token_probe'] = ('fatal:'
                                           + (det or {}).get('codigo', '?'))
                from engine.ops.erros_log import registra_erro
                registra_erro(work_root, 'deriv_token', 'TOKEN_DERIV_INVALIDO',
                              str((det or {}).get('codigo', '?')),
                              'token recusado pela Deriv (2 sondas)')
                stop_flag['stop'] = True
                return 'fatal'
            return 'seguir'
        for espera in backoff_s:
            await sleep(espera)
            if stop_flag.get('stop'):
                # fix4 (decisão registrada): parada externa no meio do
                # backoff NAO pode vazar o valor intermediario por-sonda
                # (classe pura) como estado final - o ultimo estado
                # conhecido continua sendo erro transitorio, entao o
                # diag mantem o prefixo 'transitorio:'.
                if diag is not None:
                    diag['token_probe'] = ('transitorio:'
                                           + (det or {}).get('error', '?'))
                return 'parar'
            reconectar = getattr(session, 'connect_and_verify', None)
            if callable(reconectar):
                try:
                    await reconectar()
                except asyncio.CancelledError:
                    raise
                except Exception as exc2:
                    _grava_token_probe(work_root, _linha_probe(
                        'reconnect_erro', type(exc2).__name__, utc=utc,
                        detalhe=dict(error=type(exc2).__name__)))
            status, det = await _sonda_uma_vez(session, work_root,
                                               utc=utc, diag=diag)
            if status == 'ok':
                explicitas = 0
                _limpa_estado_probe(diag)
                return 'seguir'
            if status == 'codigo_explicito':
                explicitas += 1
                if explicitas >= 2:
                    _grava_token_probe(work_root, _linha_probe(
                        'fatal', utc=utc, detalhe=det))
                    if diag is not None:
                        diag['token_probe'] = (
                            'fatal:' + (det or {}).get('codigo', '?'))
                    stop_flag['stop'] = True
                    return 'fatal'
                return 'seguir'
        if diag is not None:
            diag['token_probe'] = ('transitorio:'
                                   + (det or {}).get('error', '?'))
        return 'seguir'

    try:
        if await _ciclo() == 'fatal':
            return
        while not stop_flag.get('stop'):
            await sleep(interval_s)
            if stop_flag.get('stop'):
                break
            if await _ciclo() == 'fatal':
                return
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        # f9p (decisão registrada): erro interno da sonda NUNCA derruba o
        # app - registra no diag e a sonda encerra; o ensaio segue.
        if diag is not None:
            diag['token_probe'] = 'sonda_interna:' + type(exc).__name__


def _start_pump(feed_pump, feeds, stop_flag, diag):
    # Pumps de teste antigos tem assinatura (feeds, stop_flag) sem diag;
    # chamar uma coroutine-function com kwarg desconhecido falha na CRIACAO
    # da corotina (TypeError de assinatura), nunca dentro do corpo.
    try:
        return feed_pump(feeds, stop_flag, diag=diag)
    except TypeError:
        return feed_pump(feeds, stop_flag)


async def _market_hours_probe(*, utc, connect=None, timeout_s=15,
                              symbols=None, extra_symbols=None):
    """Sonda read-only de horario de mercado (Driver v15): trading_times
    (hoje + 3 dias UTC) cruzado com active_symbols, ANTES de LLM/conta/ordem.
    Retorna 'closed' (todos os pares comprovadamente fechados), 'open' (todos
    abertos) ou 'unknown' (qualquer falha, ausencia ou divergencia — o fluxo
    normal segue e os gates de frescor falham fechado)."""
    from websockets.asyncio.client import connect as _connect
    connect = connect or _connect
    try:
        async with connect(PUBLIC_OPTIONS_WS, open_timeout=25, close_timeout=5,
                           max_size=262144, ping_interval=None, ping_timeout=None,
                           compression=None, proxy=None) as ws:
            base_day = datetime.fromtimestamp(utc(), timezone.utc).date()
            expected = {}
            for i, rid in enumerate(range(9, 13)):
                day = (base_day - timedelta(days=i)).isoformat()
                expected[rid] = day
                await ws.send(json.dumps(dict(trading_times=day, req_id=rid),
                                         allow_nan=False))
            await ws.send(json.dumps(dict(active_symbols='brief', req_id=13),
                                     allow_nan=False))
            pending = set(expected) | {13}
            tt_days = {}
            active = {}
            deadline = utc() + timeout_s
            while pending and utc() < deadline:
                try:
                    raw = await asyncio.wait_for(ws.recv(),
                                                 max(0.1, deadline - utc()))
                except asyncio.TimeoutError:
                    break
                try:
                    data = json.loads(raw)
                except ValueError:
                    continue
                if type(data) is not dict:
                    continue
                rid = data.get('req_id')
                if rid in expected:
                    for sym, dv in parse_trading_times_day(
                            data, expected=expected).items():
                        tt_days.setdefault(sym, []).append(dv)
                    pending.discard(rid)
                elif rid == 13:
                    active = parse_active_symbols(data, req_id=13)
                    pending.discard(13)
            now = utc()
            probes = {s: ForexPublicFeed(s, duration_s=900, history_count=3,
                                         extra_symbols=extra_symbols)
                      for s in (symbols or sorted(PAIRS))}
            for s, feed in probes.items():
                try:
                    feed.apply_market_schedule(days=tt_days.get(s, ()),
                                               active_open=active.get(s),
                                               now_epoch=now)
                except Exception:
                    pass
            states = {feed.market_status(now) for feed in probes.values()}
            if states == {'closed'}:
                return 'closed'
            if states == {'open'}:
                return 'open'
            return 'unknown'
    except Exception:
        return 'unknown'


async def _feed_smoke(seconds, *, monotonic, utc, sleep, feed_pump,
                        feeds_factory, symbols=None, extra_symbols=None,
                        tick_log=False, work_root=None, ws_url=None,
                        ping_dry2=False):
    """Smoke publico isolado do pump: conecta so no feed publico, sem conta,
    sem chave, sem banco, sem ordens. Saida JSON sanitizada por simbolo.
    v22x36zq (decisão registrada): smoke C - --feed-smoke-ping-dry2 liga no
    pump do smoke a CONFIG EXATA de ping da dry2 (protocolo 30/20 +
    heartbeat de API 30/30, as constantes FEED_PING_*_INF_S e
    FEED_API_PING_S do caminho infinito), para reproduzir no endpoint
    publico o keepalive que a dry2 tinha quando o feed morreu (~774s).
    Opt-in; sem a flag o keepalive segue o legado (None) byte-identico.
    O JSON final registra so o ROTULO ('dry2'/'legacy').
    v22x36zm (decisão registrada): com tick_log ligado (--feed-tick-log)
    o pump roda SUPERVISIONADO (reconnect sem teto, backoff canonico
    curto; cancelamento da parada NUNCA vira retentativa) e o
    tick-watcher grava feed-ticks.jsonl no work_root (FEED_TICK /
    FEED_RECONNECT / FEED_RESUBSCRIBE) - a espiral de queda/reconnect
    fica visivel em resolucao de segundos, nao so no resumo final.
    Opt-in; com a flag desligada o comportamento e o de sempre.
    v22x36zn (decisão registrada): ENCERRAR_RUNNER no work_root = parada
    limpa do smoke (stop proprio, saida <10s, SEM force kill); a saida
    JSON final sai com stopped_by='ENCERRAR_RUNNER'."""
    feeds = (feeds_factory() if feeds_factory is not None else
             {s: ForexPublicFeed(s, duration_s=2100, history_count=100,
                                 extra_symbols=extra_symbols)
              for s in (symbols or sorted(PAIRS))})
    stop_flag = {'stop': False}
    diag = {}
    # v22x36zo (decisão registrada): endpoint alternativo (smoke
    # discriminador); None = endpoint publico de sempre (byte-identico).
    # O JSON final registra so o ROTULO do endpoint (politica de
    # sanitizacao: URL NUNCA vai para a saida - teste antigo do smoke).
    if ws_url is None:
        endpoint = 'public'
    elif ws_url == FEED_SMOKE_APP1089_WS:
        endpoint = 'app1089'
    else:
        endpoint = 'custom'
    ping_rotulo = 'dry2' if ping_dry2 else 'legacy'
    pump_fn = feed_pump
    if ws_url is not None or ping_dry2:
        def pump_fn(feeds_, stop_, diag=None):
            kwargs = {}
            if ws_url is not None:
                kwargs['ws_url'] = ws_url
            if ping_dry2:
                # v22x36zq (decisão registrada): config exata de ping da
                # dry2 - protocolo 30/20 + heartbeat de API 30/30.
                kwargs.update(ping_interval=FEED_PING_INTERVAL_INF_S,
                              ping_timeout=FEED_PING_TIMEOUT_INF_S,
                              api_ping_s=FEED_API_PING_S,
                              api_pong_timeout_s=FEED_API_PING_S)
            return feed_pump(feeds_, stop_, diag=diag, **kwargs)
    if tick_log:
        # Supervisao infinita no smoke (max_attempts=0, max_total_s=None):
        # a 1a queda NAO encerra o teste - o reconnect tenta ate o fim da
        # janela e cada tentativa vira evento no tick-watcher via diag.
        _pump_com_url = pump_fn
        def pump_fn(feeds_, stop_, diag=None):
            return _feed_pump_supervised(
                feeds_, stop_, pump=_pump_com_url, diag=diag,
                max_attempts=0, max_total_s=None)
    pump = asyncio.ensure_future(_start_pump(pump_fn, feeds, stop_flag, diag))
    watcher = None
    if tick_log:
        root = (work_root if work_root is not None
                else Path('.'))
        root.mkdir(parents=True, exist_ok=True)
        watcher = asyncio.ensure_future(_feed_tick_watch(
            feeds, root, stop_flag, monotonic=monotonic, utc=utc,
            sleep=sleep, diag=diag))
    deadline = monotonic() + seconds
    sentinela = (work_root / 'ENCERRAR_RUNNER') if work_root is not None else None
    while monotonic() < deadline and not stop_flag['stop'] and not pump.done():
        # v22x36zn (decisão registrada): parada pelo stop proprio, nunca
        # force kill - a sentinela cancela o pump e sai com o JSON final.
        if sentinela is not None and sentinela.exists():
            stop_flag['stop'] = True
            break
        await sleep(0.25)
    stop_flag['stop'] = True
    pump.cancel()
    try:
        await pump
    except (asyncio.CancelledError, Exception):
        pass
    if watcher is not None:
        watcher.cancel()
        try:
            await watcher
        except (asyncio.CancelledError, Exception):
            pass
    symbols = {}
    for s in sorted(feeds):
        feed = feeds[s]
        try:
            view = feed.snapshot(utc(), monotonic())
            batch = getattr(feed, 'batch', None)
            ms = view.get('market_status')
            available = _snapshot_available(view)
            symbols[s] = dict(status=('available' if available else
                                      'market_closed' if ms == 'closed'
                                      else 'unavailable'),
                              snapshot_status_legacy=view['snapshot_status'],
                              tick_age_s=view['tick_age_s'],
                              candle_age_s=view['candle_age_s'],
                              candle_channel_age_s=view.get('candle_channel_age_s'),
                              market_status=ms,
                              rejected_candle_rows=view.get('rejected_candle_rows'),
                              last_candle_rejection=view.get('last_candle_rejection'),
                              candle_revisoes_ok=view.get('candle_revisoes_ok'),
                              last_candle_revisao_ok=view.get('last_candle_revisao_ok'),
                              candles_suspeitos=list(view.get('candles_suspeitos') or ()),
                              ticks=len(getattr(feed, 'ticks', ()) or ()),
                              candles=(len(batch.closed)
                                       if batch else 0))
        except Exception:
            reason = getattr(feed, 'stopped_reason', None)
            symbols[s] = dict(status='stopped',
                              stopped_reason=(reason if type(reason) is str
                                              else 'unknown'))
    # v22x36zm: as chaves de livro-caixa da supervisao (contadores de
    # reconnect) NAO sao falha - so entram com tick_log ligado. Falha de
    # verdade (exception/phase da ultima tentativa, api_error) segue
    # derrubando o smoke: exit 0 = janela limpa; exit 6 com feed_diag =
    # houve queda(s), ver feed-ticks.jsonl.
    _BOOK_SUPERVISAO = frozenset({
        'reconnect_attempt', 'reconnect_attempts', 'reconnect_episodio',
        'reconnect_wait_s', 'episode_resets', 'feeds_stop',
        'feed_dead_escalacao_s'})
    # v22x36zr (decisão registrada): telemetria SAUDAVEL do keepalive de
    # API (pongs) e do estado do socket NAO e falha - mesmo criterio do
    # livro de supervisao (so filtrada com tick_log ligado). Sem isso o
    # smoke C (25/11 04:51) saiu exit 6 com a janela 100% limpa: 27686
    # ticks, zero reconnect, 39/39 pong, 25/25 available.
    _BOOK_KEEPALIVE = frozenset({
        'feed_socket_state', 'api_ping_enviados', 'api_pong_ok',
        'api_ultimo_pong_epoch'})
    _BOOK_NAO_FALHA = _BOOK_SUPERVISAO | _BOOK_KEEPALIVE
    diag_falha = ({k: v for k, v in diag.items()
                   if k not in _BOOK_NAO_FALHA} if tick_log else diag)
    ok = not diag_falha and all(v.get('status') == 'available'
                                for v in symbols.values())
    if not ok and not diag_falha and symbols and all(
            v.get('status') == 'market_closed' for v in symbols.values()):
        # Mercado fechado comprovado (agenda verificada): bloqueio limpo,
        # exit 7 documentado — nao e falha de feed nem de parse (Driver v15).
        out = dict(status='feed_smoke_market_closed', seconds=seconds,
                   symbols=symbols, endpoint=endpoint, ping=ping_rotulo)
        print(json.dumps(out, allow_nan=False, sort_keys=True))
        return 7
    out = dict(status='feed_smoke_ok' if ok else 'feed_smoke_unavailable',
               seconds=seconds, symbols=symbols, endpoint=endpoint,
               ping=ping_rotulo)
    if sentinela is not None and sentinela.exists():
        out['stopped_by'] = 'ENCERRAR_RUNNER'
    if diag:
        out['feed_diag'] = dict(diag)
    print(json.dumps(out, allow_nan=False, sort_keys=True))
    return 0 if ok else 6


def _tokei_event_evidence(events, symbol, now_epoch, *, limit=5):
    """Evidencia sanitizada dos eventos High na janela -15/+30: somente
    titulo, moeda, impacto e epoch (dados publicos do calendario FF).
    Retorna None quando o calendario nao e valido/atual (fail-closed)."""
    if (not isinstance(events, list) or any(
            not isinstance(e, dict) or e.get('source') == 'stale_cache'
            for e in events)):
        return None
    window = high_impact_window(events, symbol, now_epoch,
                                before_min=15, after_min=30)
    if not isinstance(window, dict):
        return None
    matching = window.get('matching_events') or []
    out = []
    for e in matching[:limit]:
        out.append(dict(title=str(e.get('title'))[:80],
                        currency=str(e.get('currency')),
                        impact=str(e.get('impact')),
                        epoch=int(e.get('epoch'))))
    return out


def _tokei_fixture_wrap(calendar, fixture_path):
    """v22n teste 2 (decisão registrada, opt-in --tokei-fixture-json, default
    OFF): substitui refresh/get da INSTANCIA FFCalendarRuntime viva pelos
    eventos do arquivo de fixture (o gate Tokei e o MESMO de producao;
    so a FONTE do calendario muda — injecao de teste, nunca em producao).
    O fixture e validado no MESMO shape do parser FF (chaves str
    obrigatorias + epoch numerico); fixture invalido = ValueError na
    largada (fail-closed), nunca calendario pela metade. O runner nunca
    escreve no arquivo."""
    try:
        # utf-8-sig: o controlador grava com PS 5.1 Set-Content -Encoding
        # UTF8, que escreve BOM (Driver, defeito 6 do t2)
        raw = json.loads(Path(fixture_path).read_text(encoding='utf-8-sig'))
    except Exception as exc:
        raise ValueError('tokei_fixture_invalido:'
                         + type(exc).__name__) from None
    eventos = (raw.get('events') if type(raw) is dict else None)
    if type(eventos) is not list or not eventos:
        raise ValueError('tokei_fixture_invalido:events')
    for e in eventos:
        if type(e) is not dict:
            raise ValueError('tokei_fixture_invalido:evento')
        for k in ('title', 'currency', 'impact', 'forecast',
                  'previous', 'sourceURL', 'source'):
            if type(e.get(k)) is not str:
                raise ValueError('tokei_fixture_invalido:' + k)
        if not isinstance(e.get('epoch'), (int, float)) \
                or isinstance(e.get('epoch'), bool):
            raise ValueError('tokei_fixture_invalido:epoch')

    async def _refresh_sem_rede():
        return True

    def _get_fixture():
        # copia rasa por chamada: o consumidor nunca altera o fixture
        return [dict(e) for e in eventos]

    calendar.refresh = _refresh_sem_rede
    calendar.get = _get_fixture
    return calendar


async def _tokei_scan(*, calendar_factory, utc):
    """Aceite 2: leitura read-only do calendario REAL (ForexFactory) e da
    decisao Tokei por par. SEM conta, SEM chave, SEM feed, SEM ordens.
    Saida JSON: exit 0 com status tokei_scan_ok; exit 6 quando o calendario
    esta indisponivel/velho (o Driver deve aguardar/atualizar)."""
    calendar = calendar_factory()
    try:
        await calendar.refresh()
    except Exception:
        pass
    events = calendar.get()
    now = utc()
    out = dict(now_epoch=int(now), window_before_min=15,
               window_after_min=30, source='forex_factory', symbols={})
    if not isinstance(events, list) or not events:
        out['status'] = 'calendar_unknown'
        print(json.dumps(out, allow_nan=False, sort_keys=True))
        return 6
    if any(isinstance(e, dict) and e.get('source') == 'stale_cache'
           for e in events):
        out['status'] = 'calendar_stale'
        print(json.dumps(out, allow_nan=False, sort_keys=True))
        return 6
    for s in sorted(PAIRS):
        window = high_impact_window(events, s, now,
                                    before_min=15, after_min=30)
        if window is None:
            out['symbols'][s] = dict(status='calendar_unknown')
            continue
        matching = window.get('matching_events') or []
        out['symbols'][s] = dict(
            status='blocked_high_impact' if matching else 'clear',
            matching_events=[
                dict(title=str(e.get('title'))[:80],
                     currency=str(e.get('currency')),
                     impact=str(e.get('impact')),
                     epoch=int(e.get('epoch')),
                     minutes_from_now=round((int(e.get('epoch')) - now) / 60.0, 1))
                for e in matching[:5]])
    out['status'] = 'tokei_scan_ok'
    print(json.dumps(out, allow_nan=False, sort_keys=True))
    return 0


def _motivo_fim_terminal(outcome, deadline_atingido, em_excecao):
    _motivo_fim = outcome or 'no_signal_documented'
    if em_excecao:
        _motivo_fim = 'error'
    _fortes = ('shutdown_endpoint', 'stopped_by_owner', 'halt_sistema',
               'manual_review_unknown', 'manual_review_reconnect_diverged',
               'stop_failed_manual_review', 'session_failed',
               'feed_pump_failed', 'error')
    if deadline_atingido and _motivo_fim not in _fortes:
        _motivo_fim = 'deadline'
    if _motivo_fim not in (
            'deadline', 'shutdown_endpoint', 'stopped_by_owner',
            'halt_sistema', 'settled', 'market_closed',
            'feed_unavailable_persistent', 'feed_pump_failed',
            'manual_review_unknown', 'manual_review_reconnect_diverged',
            'dry_dispatch_validated', 'session_failed', 'error',
            'stop_failed_manual_review', 'no_signal_documented',
            'desconhecido'):
        _motivo_fim = 'desconhecido'
    return _motivo_fim


class _RelogioParado:
    """v22k (decisão registrada): detector de relogio PARADO.

    Conta passos CONSECUTIVOS sem a leitura mudar; zera a cada avanco.
    Nao e contagem absoluta: o runner de producao roda dias, e um teto
    absoluto o mataria sozinho apos N ciclos. Com o relogio andando,
    10 mil iteracoes nao param; parado, falha rapido.
    """
    __slots__ = ('_limite', '_ultima', '_seguidos')

    def __init__(self, limite=200):
        self._limite = limite
        self._ultima = None
        self._seguidos = 0

    def passo(self, leitura):
        """Registra um passo; True quando o relogio esta parado."""
        if self._ultima is None or leitura != self._ultima:
            self._ultima = leitura
            self._seguidos = 0
            return False
        self._seguidos += 1
        return self._seguidos > self._limite


def _valida_config_inicial(args):
    """Gates de largada do runner, PUROS (sem IO/rede): (status, campos).

    status 'ok' = passou; senao o status do _emit de sempre e campos =
    NOMES dos campos invalidos (nunca valores). v22m2f2 (o dono
    22:26:59/22:27:36): compartilhada entre a largada normal e o
    --validate-config-only (preflight do Driver). A ordem segue a da
    largada real (market_probe nao e gate de config; fica de fora).
    """
    if (not args.aceite1_live_demo and not args.aceite1_feed_smoke
            and not args.aceite2_tokei_scan and not args.aceite2_tokei_live):
        return 'disabled', []
    modes = sum(1 for m in (args.aceite1_live_demo, args.aceite1_feed_smoke,
                            args.aceite2_tokei_scan, args.aceite2_tokei_live) if m)
    if modes > 1:
        return 'config_invalid', ['mode']
    if args.synthetic_r100 and not (args.aceite1_live_demo
                                    or args.aceite1_feed_smoke):
        # Ensaio sintetico so nos modos demo: nunca mistura com scan/live
        # Tokei (forex) e nunca com modos futuros.
        return 'config_invalid', ['synthetic_r100']
    if args.aceite2_tokei_scan:
        # Scan read-only: SEM contas/chaves; gates de credencial nao se
        # aplicam (a largada real tambem sai antes deles).
        return 'ok', []
    if args.aceite1_feed_smoke:
        if (type(args.smoke_seconds) is not int
                or not 30 <= args.smoke_seconds <= 2100):
            return 'config_invalid', ['smoke_seconds']
        return 'ok', []
    if type(args.max_minutes) is not int or not 1 <= args.max_minutes <= 60:
        return 'config_invalid', ['max_minutes']
    # v22n teste 2 (decisão registrada, opt-in, default OFF): fixture do
    # calendario Tokei. So no ciclo do aceite_1 e NUNCA com sintetico
    # (R_100 e isento de noticias de proposito — Driver 00:43).
    _tf = getattr(args, 'tokei_fixture_json', None)
    if _tf is not None:
        if type(_tf) is not str or not _tf:
            return 'config_invalid', ['tokei_fixture_json']
        if args.synthetic_r100:
            return 'config_invalid', ['tokei_fixture_json']
    # v22n f8 (registro:03): perfil do ensaio de recursos de 2h
    # (opt-in, default OFF). Exige o perfil DEMO sem ordens do ciclo
    # real (--persist-panel-db), memoria ligada, reconnect ligado e a
    # sonda de token; so entao permite --max-minutes-ensaio ate 180
    # (--max-minutes legado segue 1..60, literal pinado intacto).
    if getattr(args, 'ensaio_recursos', False):
        if not (getattr(args, 'persist_panel_db', False)
                and getattr(args, 'e4_memory_enabled', False)
                and getattr(args, 'feed_reconnect', 'off') == 'on'
                and getattr(args, 'token_probe_s', None) is not None):
            return 'config_invalid', ['ensaio_recursos']
        _me = getattr(args, 'max_minutes_ensaio', None)
        if type(_me) is not int or not 61 <= _me <= 180:
            return 'config_invalid', ['max_minutes_ensaio']
    # Ressalva do Driver (v15): --code-hash invalido falha na LARGADA
    # (config_invalid, exit 2) em vez de so falhar no save_operation do fim.
    if (args.code_hash is not None
            and (type(args.code_hash) is not str
                 or re.fullmatch(r'[0-9a-f]{40}', args.code_hash) is None)):
        return 'config_invalid', ['code_hash']
    # v22m2f2 (decisão registrada item 2): tempo total de reconnect aceita
    # int/float > 0 finito; ausente cai no default do argparse (120.0).
    _fr = args.feed_reconnect_max_total_s
    if (type(_fr) not in (int, float) or isinstance(_fr, bool)
            or not math.isfinite(_fr) or _fr <= 0):
        return 'config_invalid', ['feed_reconnect_max_total_s']
    # v22w (decisão registrada): --feed-reconnect-infinito exige o
    # --feed-reconnect=on (a flag sozinha seria no-op enganosa).
    if (getattr(args, 'feed_reconnect_infinito', False)
            and getattr(args, 'feed_reconnect', 'off') != 'on'):
        return 'config_invalid', ['feed_reconnect_infinito']
    _de = getattr(args, 'feed_reconnect_dead_escalacao_s', 600.0)
    if type(_de) not in (int, float) or isinstance(_de, bool) \
            or not 60 <= _de <= 7200:
        return 'config_invalid', ['feed_reconnect_dead_escalacao_s']
    # v22w (decisão registrada): --feed-fallback-par e forex DEMO
    # puro: exige o universo COMPLETO de candidatos (sem --symbols que
    # estreita e sem --synthetic-r100); par alternativo sem prova de
    # saude/payout fica de fora por desenho.
    if (getattr(args, 'feed_fallback_par', False)
            and (getattr(args, 'synthetic_r100', False)
                 or getattr(args, 'symbols', None))):
        return 'config_invalid', ['feed_fallback_par']
    # v22x2 (Driver 00:30): --par-validado-dry precisa ser um par
    # conhecido DENTRO do universo da rodada (com --symbols, membro
    # dele); fora = config_invalid, nunca despacho em par nao validado.
    _pv = getattr(args, 'par_validado_dry', None)
    if _pv is not None:
        if (type(_pv) is not str
                or (_pv not in PAIRS and _pv not in SYNTHETIC_SYMBOLS)):
            return 'config_invalid', ['par_validado_dry']
        _syms = getattr(args, 'symbols', None)
        if (_syms and _pv not in {s.strip() for s in _syms.split(',')
                                  if s.strip()}):
            return 'config_invalid', ['par_validado_dry']
    # v22m2f3 (decisão registrada): watchdog de tick, quando presente, segue
    # a mesma regra (int/float > 0 finito); ausente = desligado.
    _wd = getattr(args, 'feed_tick_watchdog_s', None)
    if (_wd is not None
            and (type(_wd) not in (int, float) or isinstance(_wd, bool)
                 or not math.isfinite(_wd) or _wd <= 0)):
        return 'config_invalid', ['feed_tick_watchdog_s']
    _ps = getattr(args, 'feed_par_stale_s', None)
    if (_ps is not None
            and (type(_ps) not in (int, float) or isinstance(_ps, bool)
                 or not math.isfinite(_ps) or _ps <= 0)):
        return 'config_invalid', ['feed_par_stale_s']
    # v22m2f8 (decisão registrada): sonda de token, quando presente, segue
    # a mesma regra (int/float > 0 finito); ausente = desligada.
    _tp = getattr(args, 'token_probe_s', None)
    if (_tp is not None
            and (type(_tp) not in (int, float) or isinstance(_tp, bool)
                 or not math.isfinite(_tp) or _tp <= 0)):
        return 'config_invalid', ['token_probe_s']
    # v22x36zs: keepalive do readonly segue a mesma regra do token_probe.
    _rks = getattr(args, 'readonly_keepalive_s', None)
    if (_rks is not None
            and (type(_rks) not in (int, float) or isinstance(_rks, bool)
                 or not math.isfinite(_rks) or _rks <= 0)):
        return 'config_invalid', ['readonly_keepalive_s']
    # v22x36zu: telemetria segue a mesma regra.
    _tls = getattr(args, 'telemetria_s', None)
    if (_tls is not None
            and (type(_tls) not in (int, float) or isinstance(_tls, bool)
                 or not math.isfinite(_tls) or _tls <= 0)):
        return 'config_invalid', ['telemetria_s']
    return 'ok', []


def _valida_credenciais(args):
    """Gates de credencial (session/llm): na largada real ficam DEPOIS
    do market_probe (ordem pinada no teste v15); no validate-only o
    probe nao roda, entao sao conferidos em sequencia aqui.
    Devolve (status, campos) com NOMES, nunca valores."""
    faltando = [n for n in ('service', 'username', 'pin')
                if not getattr(args, n)]
    if faltando:
        return 'session_config_missing', faltando
    faltando = [n for n in ('llm_service', 'llm_username')
                if not getattr(args, n)]
    if faltando:
        return 'llm_config_missing', faltando
    return 'ok', []


def contagem_por_provedor(rotas):
    """Contagem por provedor das rotas LLM de um ciclo: chamadas, ok,
    429 e o MENOR remaining de requests/tokens visto (headers
    x-ratelimit-remaining-*, ja whitelisted em _extrai_ratelimit).
    So nomes de provedor e numeros; nunca chave, prompt ou texto."""
    out = {}
    for e in rotas:
        if e.get('outcome') == 'skip' and e.get('error') == 'OpenRouterContextUnavailable':
            continue
        d = out.setdefault(str(e.get('provider')), dict(
            chamadas=0, ok=0, n429=0, rem_req_min=None, rem_tok_min=None,
            papeis={}))
        d['chamadas'] += 1
        d['ok'] += 1 if e.get('outcome') == 'ok' else 0
        d['n429'] += 1 if e.get('status') == 429 else 0
        # Tokens de entrada por papel: usage real da resposta quando vier
        # (fonte 'real'); senao chars/4 (fonte 'estimado'). So numeros.
        pt = e.get('prompt_tokens')
        if type(pt) is int and not isinstance(pt, bool):
            tok, fonte = pt, 'real'
        elif type(e.get('prompt_chars')) is int:
            tok, fonte = e['prompt_chars'] // 4, 'estimado'
        else:
            tok = None
        if tok is not None:
            pp = d['papeis'].setdefault(
                str(e.get('agent') or 'desconhecido'),
                dict(n=0, soma=0, tok_in_max=0, n_real=0, n_estimado=0))
            pp['n'] += 1
            pp['soma'] += tok
            pp['tok_in_max'] = max(pp['tok_in_max'], tok)
            pp['n_real' if fonte == 'real' else 'n_estimado'] += 1
        rl = e.get('ratelimit') or {}
        for chave, campo in (('x-ratelimit-remaining-requests', 'rem_req_min'),
                             ('x-ratelimit-remaining-tokens', 'rem_tok_min')):
            v = rl.get(chave)
            if isinstance(v, str) and v.isdigit():
                v = int(v)
                if d[campo] is None or v < d[campo]:
                    d[campo] = v
    for d in out.values():
        for pp in d['papeis'].values():
            pp['tok_in_med'] = pp['soma'] // pp['n']
            del pp['soma']
    return out


def _conta_contratos_abertos(conn):
    """v22x36zj (decisão registrada): contratos DEMO em aberto no banco
    (bought_unrecorded com contract_id) - a fonte da trava de
    exposicao de 2 contratos do perfil 96/dia. Cobre restart (o
    tracker em memoria e subconjunto assim que o recibo grava).
    Estados unknown/uncertain NUNCA entram aqui: seguem bloqueando
    pelo gate estrutural proprio. Falha de leitura = fail-closed
    (conta como teto atingido, NUNCA libera compra no escuro)."""
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM order_intents"
            " WHERE state='bought_unrecorded'"
            " AND contract_id IS NOT NULL").fetchone()[0]
    except Exception:
        return 2


def _ativos_abertos(conn):
    """Operacoes abertas [{symbol, direction}] (bought_unrecorded).

    Direcao vem da decisao ligada a intent; sem decisao legivel a
    direcao fica None e a politica trata como desconhecida (nao
    bloqueia empilhar, fail-closed fica nos demais gates)."""
    try:
        rows = conn.execute(
            "SELECT i.scope, d.direction FROM order_intents i"
            " LEFT JOIN decisions d ON d.id = i.decision_id"
            " WHERE i.state='bought_unrecorded'").fetchall()
    except Exception:
        rows = [(r[0], None) for r in conn.execute(
            "SELECT scope FROM order_intents"
            " WHERE state='bought_unrecorded'").fetchall()]
    ativos = []
    for scope, direction in rows:
        ativos.append({'symbol': str(scope).rsplit(':', 1)[-1],
                       'direction': direction})
    return ativos


def _direcao_oposta_aberta(conn, symbol, direction):
    """True se ha operacao aberta no par em direcao oposta."""
    return any(a['symbol'] == symbol
               and a['direction'] in ('CALL', 'PUT')
               and a['direction'] != direction
               for a in _ativos_abertos(conn))


def _disponibilidade_borda_demo96(conn, symbols):
    # Sem teto global nem por par (requisito da versao final):
    # agentes abrem quantas operacoes simultaneas quiserem, inclusive
    # no mesmo par na mesma direcao; direcao oposta no mesmo par
    # bloqueia na politica/gate pos-voto. Analise dos 25 pares e
    # continua: par ocupado NAO sai da fila. Protecoes intactas.
    abertos = _conta_contratos_abertos(conn)
    ocupados = {a['symbol'] for a in _ativos_abertos(conn)}
    return abertos, ocupados, None


async def _reavalia_vaga_demo96(consultar, *, utc, sleep, limite, parou):
    # A borda precisa de folga para a reserva pre-E. Sem vaga ate o
    # limite do fallback, pula a borda sem criar uma intent tardia.
    abertos, ocupados, motivo = consultar()
    while motivo is not None and not parou():
        restante = limite - utc()
        if restante <= 0:
            break
        await sleep(min(0.25, restante))
        if parou() or utc() >= limite:
            break
        abertos, ocupados, motivo = consultar()
    return abertos, ocupados, motivo



async def _settle_contrato_paralelo(*, monotonic, utc, now_ms, sleep,
                                    args, session, kernel, conn, risk,
                                    work_root, ref, refusals, log_cycle,
                                    binding, ctx, extra_syms,
                                    forex_symbols, persist_evidence,
                                    session_guard,
                                    winner_conf, cycle_id, symbol,
                                    direction, row, stop_flag, stopped,
                                    pump_state, drain_report, e4_mem_on,
                                    e4_mem_ver, log_aviso_payout_demo):
    """v22x36zj (decisão registrada, aprovado 00:16): settlement de um
    contrato DEMO do perfil 96/dia em task PARALELA - o ciclo segue
    para a borda seguinte sem esperar a liquidacao (bug 98908c5: a
    espera inline comia a borda E+900). MESMA logica do caminho
    inline (POC -> profit_table, backoff, dual-fail ~10 min,
    persistencia op:<cid> + memorias dos agentes), so que fora do
    ciclo. Retorna o desfecho (settled / manual_review_unknown /
    stopped_by_owner) em vez de mexer no outcome do ciclo. REAL e
    o caminho sem a flag NUNCA passam aqui."""
    settle_deadline = monotonic() + DURATION_S + SETTLE_MARGIN_S
    outcome = 'manual_review_unknown'
    # v22x30 (decisão registrada): o settlement NAO depende mais
    # so do profit_table. Episodio 4 de 23/11: a leitura do
    # profit_table falhou ~20 min seguidos (sessao
    # envenenada pelo abort da 1a falha) e o run caiu em
    # RC 3 com o contrato LIQUIDADO na Deriv. Nova ordem:
    # fonte PRINCIPAL = proposal_open_contract (is_sold /
    # status), fallback = profit_table. Falha nas DUAS =
    # reconecta a sessao read-only e retenta com backoff;
    # manual_review SOMENTE com as duas fontes falhando
    # por mais de SETTLE_DUAL_FAIL_S (~10 min) ou com o
    # prazo esgotado. NUNCA inventa resultado.
    _settle_falha_desde = None
    _settle_falhas = 0
    # v22x34 (incidente registrado): a
    # morte do pump (stop_flag via _pump_done) NAO
    # interrompe o poll de settlement de contrato ABERTO
    # - a sessao read-only e INDEPENDENTE do feed, e o
    # contrato segue existindo na Deriv. Parar aqui
    # deixava o contrato bought_unrecorded + HALT
    # intents_manual_review com a Deriv ja liquidada.
    # So a sentinela do DONO (STOP/STOP_DONO/HALT_SISTEMA
    # ou o arquivo STOP) interrompe o poll.
    while monotonic() < settle_deadline:
        if stopped.get('sentinela') is not None or \
                _parada_solicitada(work_root) is not None:
            break
        if stop_flag['stop'] and not pump_state['failed']:
            break
        res = None
        _fonte = None
        _cid = kernel.contract_id
        if _cid is not None:
            try:
                raw2, rid2 = await session._proposal_open_contract_message(_cid)
            except Exception as _poc_exc:
                refusals.record(reason='settle_poc_poll_failed')
                log_cycle(symbol=symbol, direction=direction,
                          approved=True,
                          gate_reason='settle_poc_poll_failed',
                          **_diag_exc(_poc_exc))
                # O abort da sessao na falha da POC a
                # envenena: o fallback profit_table NUNCA
                # roda na sessao morta - reconecta ANTES
                # (achado do teste de fallback: sem isto o
                # profit_table falha NOT_VERIFIED em toda
                # iteracao e o run cai em manual_review com
                # a fonte de fallback SAUDAVEL).
                try:
                    await _session_reconnect(session, sleep=sleep)
                except Exception as _rec_exc:
                    refusals.record(reason='settle_reconnect_failed')
                    log_cycle(symbol=symbol, direction=direction,
                              approved=True,
                              gate_reason='settle_reconnect_failed',
                              **_diag_exc(_rec_exc))
                else:
                    # Sessao NOVA verificada (mesma conta
                    # pinada): o guard que amarra a
                    # aplicacao do settlement a sessao
                    # verificada passa a ser o DESTA sessao
                    # (o antigo morreu com a sessao velha).
                    ws, guard = session._verified_transport()
                    session_guard = lambda account, sock=None: account == ref and guard(account, sock)
            else:
                # v22x36zj: se a POC anuncia sell_time ALEM do prazo
                # do poll (contrato mais longo que 15min), estende o
                # deadline ate o vencimento anunciado - sem isto a
                # task desistia antes da liquidacao real e o contrato
                # ficava bought_unrecorded para sempre. E com a venda
                # anunciada no FUTURO (alem da tolerancia do parse)
                # o reconcile quebraria em profit_timing: re-poll em
                # vez de aplicar.
                try:
                    _st = json.loads(raw2).get(
                        'proposal_open_contract', {}).get('sell_time')
                except Exception:
                    _st = None
                if type(_st) in (int, float) and not isinstance(_st, bool):
                    settle_deadline = max(settle_deadline,
                                          _st + SETTLE_MARGIN_S)
                    if _st * 1000 > now_ms() + 10000:
                        await _sleep_fatiado(SETTLE_POLL_S,
                                             stop_flag, sleep)
                        continue
                try:
                    res = kernel.reconcile_poc(raw2, request_id=rid2,
                                               observed_ms=now_ms())
                    _fonte = 'poc'
                except ValueError as exc:
                    if str(exc) == 'settlement_not_due':
                        await _sleep_fatiado(SETTLE_POLL_S, stop_flag, sleep)
                        continue
                    refusals.record(reason='settle_recheck_failed')
                    break
        if res is None and _fonte != 'poc':
            try:
                raw2, rid2 = await session._profit_table_message(
                    date_from=binding.created_ms // 1000 - 60)
            except Exception as _settle_exc:
                # v22x20 (decisão registrada): falha de
                # leitura/reconexao com contrato ABERTO nunca
                # vira manual_review na hora - registra a
                # recusa COM diag e segue pollado ate o
                # vencimento (a consulta no vencimento e a
                # prova do resultado). So o prazo esgotado
                # sem settlement mantem manual_review_unknown.
                refusals.record(reason='settle_poll_failed')
                log_cycle(symbol=symbol, direction=direction,
                          approved=True,
                          gate_reason='settle_poll_failed',
                          **_diag_exc(_settle_exc))
            else:
                try:
                    res = kernel.reconcile_profit_table(raw2, request_id=rid2,
                                                        observed_ms=now_ms())
                    _fonte = 'profit_table'
                except ValueError as exc:
                    if str(exc) == 'settlement_not_due':
                        await _sleep_fatiado(SETTLE_POLL_S, stop_flag, sleep)
                        continue
                    refusals.record(reason='settle_recheck_failed')
                    break
        if res is None:
            _settle_falha_desde = (monotonic()
                                   if _settle_falha_desde is None
                                   else _settle_falha_desde)
            _settle_falhas += 1
            if monotonic() - _settle_falha_desde > SETTLE_DUAL_FAIL_S:
                refusals.record(reason='settle_dual_source_failed')
                log_cycle(symbol=symbol, direction=direction,
                          approved=True,
                          gate_reason='settle_dual_source_failed')
                break
            await _sleep_fatiado(min(SETTLE_POLL_S
                                        * (2 ** min(_settle_falhas - 1, 2)), 60),
                             stop_flag, sleep)
            continue
        _settle_falha_desde = None
        _settle_falhas = 0
        if isinstance(res, DemoSettlementEvidence):
            # v22x36zj: o parse da POC admite a
            # evidencia ate 10s ANTES do sell_time, mas
            # a aplicacao exige observed >= settled
            # (settlement_window_mismatch). Um poll na
            # janela [sell-10s, sell) espera o restante
            # em vez de derrubar a liquidacao.
            _falta_ms = res.sell_time * 1000 - now_ms()
            if _falta_ms > 0:
                # re-poll: NAO aplica antes do sell_time;
                # o proximo poll ja passou do vencimento.
                await _sleep_fatiado(SETTLE_POLL_S,
                                     stop_flag, sleep)
                continue
            persist_evidence(
                **{('poc' if _fonte == 'poc' else 'profit_table'):
                   json.loads(raw2)},
                result=_settlement_result(res.status),
                profit=str(res.profit),
                contract_id=res.contract_id)
            _saldo_json('aplica_settle', work_root,
                        getattr(res, 'sell_price', None))
            _terminal_observed_ms = now_ms()
            apply_demo_profit_table(
                enabled=True, conn=conn, binding=binding, context=ctx,
                risk=risk, raw=raw2, request_id=rid2,
                observed_ms=_terminal_observed_ms, session_guard=session_guard,
                extra_symbols=extra_syms, forex_symbols=forex_symbols,
                parser=(parse_demo_poc_settlement
                        if _fonte == 'poc'
                        else parse_demo_profit_table))
            if _fonte == 'poc' and _side_receipt_enabled(args) and symbol.startswith('frx'):
                observe_demo_side(True, session_guard, ref, project_forex_demo_side_copy,
                    conn=conn, report_event=side_divergence_cycle_reporter(log_cycle),
                    intent_key=binding.key, settlement_raw=raw2, settlement_request_id=rid2,
                    observed_ms=_terminal_observed_ms)

            # Item 11 (aprovacao do dono): payout cotado vs
            # contrato comprado, 1x por contrato, journal aditivo;
            # NUNCA bloqueia o settlement.
            if _fonte == 'poc':
                _registra_payout_comprado(
                    conn, utc, raw2, res.contract_id,
                    conta=_conta_args(args),
                    dados_aviso=dict(symbol=symbol, direction=direction),
                    log_event=log_aviso_payout_demo)

            # Espelho com identidade DETERMINISTICA por
            # contrato (revisao Driver, v15): o mesmo op:<cid>
            # no ciclo e no drain — restart nunca duplica.
            await _ops_save_async(work_root, dict(
                schema_version=1,
                operation_id='op:' + str(res.contract_id), conta=_conta_args(args),
                symbol=symbol, direction=direction, decided_at=row[3],
                result=_settlement_result(res.status), profit=float(res.profit),
                confidence=winner_conf, provenance=_prov_conta(_conta_args(args)),
                code_hash=args.code_hash or '0' * 40),
                extra_symbols=_syms_persistencia(extra_syms, forex_symbols))
            _ack_espelhos(conn, work_root, conta=_conta_args(args),
                          code_hash=args.code_hash or '0' * 40,
                          extra_symbols=_syms_persistencia(extra_syms, forex_symbols))
            # v22x22 (decisão registrada): memorias dos 11
            # agentes do MESMO ciclo (export real).
            _persist_agent_settlement_memories(
                work_root, cycle_id=cycle_id, symbol=symbol,
                direction=direction, decided_at=row[3],
                cid=res.contract_id,
                result=_settlement_result(res.status),
                profit=float(res.profit),
                settled_at=res.sell_time,
                code_hash=args.code_hash or '0' * 40,
                log_cycle=log_cycle,
                extra_symbols=_syms_persistencia(extra_syms, forex_symbols),
                conta=_conta_args(args))
            log_cycle(symbol=symbol, direction=direction, approved=True,
                      result=_settlement_result(res.status))
            outcome = 'settled'
            if getattr(args, 'e4_await_after_settle', False):
                # v17 (registro:45, achado 3): gate
                # ANTES do cleanup final — app VIVO
                # (sessao/feeds/DB ainda abertos), memoria
                # flushada E validada, sem novo ciclo/ordem
                # durante a espera (o dono: fechar o app
                # com a memoria salva).
                refusals.flush()
                ops_path = _ops_path(work_root, _conta_args(args), 'op:' + str(res.contract_id))
                ops_h = hashlib.sha256()
                with ops_path.open('rb') as fh:
                    for chunk in iter(lambda: fh.read(65536), b''):
                        ops_h.update(chunk)
                await _e4_await_kill_gate(
                    work_root, stop_flag, sleep, utc=utc,
                    monotonic=monotonic,
                    drain_report=drain_report,
                    memory_enabled=e4_mem_on,
                    memory_version=e4_mem_ver,
                    settled=dict(
                        settled_contract_id=str(res.contract_id),
                        settled_symbol=symbol,
                        settled_stake_usd=float(row[8]),
                        conta=_conta_args(args),
                        ops_sha256=ops_h.hexdigest()),
                    flush_memory=(
                        lambda: _e4_flush_validated_memory(
                            work_root, refusals._inner)))
            break
        await _sleep_fatiado(SETTLE_POLL_S, stop_flag, sleep)
    if stop_flag['stop'] and outcome != 'settled':
        outcome = 'stopped_by_owner'
    return outcome


def _forex_syms_reserva(args, symbols):
    """v22x37b (decisão registrada): escopo frx ADITIVO da reserva/bind
    no universo de 25. O _decision do forex_decision_quote aceita so os
    3 majors sem ele (persisted_decision_not_demo_quote_scope - dry
    5b1e8077 AUDCHF) e extra_symbols NAO pode carregar frx (contrato
    v15, disjunto do namespace frx). Sem a flag: None = legado."""
    if not getattr(args, 'universo_forex_25', False):
        return None
    return frozenset(symbols or ()) - PAIRS


def _syms_persistencia(extra_syms, forex_syms):
    """v22x36i (decisão registrada): allowlist de PERSISTENCIA (espelho da
    operacao, memorias dos agentes). Esses armazenamentos usam
    extra_symbols como allowlist unica (sem namespace), entao o universo
    frx25 entra aqui junto com os sinteticos. NAO usar nos caminhos de
    risco/reserva, que mantem extra_symbols e forex_symbols separados.
    Sem nenhum dos dois: None (legado)."""
    _u = frozenset(extra_syms or ()) | frozenset(forex_syms or ())
    return _u or None


def _fallback_gatilho_log(pipe_cancelado, antecipado=False):
    """Rotulo do fallback (decisão registrada): o gatilho (fila
    esgotada / timer E-8s) vai em TODA linha FALLBACK, pre e aprovada;
    a marca de quorum forcado e campo separado (quorum_forcado), nao
    embutida no gate_reason. Issue #268: com o cancelamento antecipado
    E-20 o rotulo e 'timer_e20' (gatilho real, auditavel no log)."""
    if antecipado and pipe_cancelado:
        return 'timer_e20'
    return 'timer_e8' if pipe_cancelado else 'fila_esgotada'


def _fallback_antecipado_veredito(agora_borda, borda, *, comprando,
                                  despacho_pronto, traded, tem_candidato,
                                  habilitado=None, env=None,
                                  teto_s=TETO_FALLBACK_ANTECIPADO_S):
    """Issue #268 (decisão registrada 09/12): decisao pura do cancelamento
    ANTECIPADO da pipeline para o FALLBACK_FORCADO. 'cancela' quando:
    perfil DEMO com tolerancia ativa + env ODT_FALLBACK_ANTECIPADO_E20=1
    + ja existe candidato com voto da borda (_aprovados_borda nao
    vazio) + relogio da borda em/alem de E-20 + SEM compra em voo,
    SEM despacho pronto e SEM trade na borda. Compra em voo e despacho
    pronto NUNCA cancelam (mesma regra do timer E-8). Sem candidato ou
    antes do E-20: o teto normal (E-12/E-8) segue como rede, byte-a-byte
    o comportamento legado. 'desligado' sem a env ou sem a tolerancia."""
    if habilitado is None:
        habilitado = TOLERA_1_CANDLE_DEMO
    if env is None:
        env = os.environ
    if not habilitado or env.get('ODT_FALLBACK_ANTECIPADO_E20') != '1':
        return 'desligado'
    if comprando or despacho_pronto or traded:
        return 'nao'
    if not tem_candidato:
        return 'nao'
    return ('cancela'
            if float(agora_borda) >= float(borda) - float(teto_s)
            else 'espera')


def _registra_candidato_forcado(aprovados_borda, symbol, *, direction,
                                collected, selection, quorum_forcado,
                                desempate, anchor_mono, anchor_utc):
    """v22x37a + issue #268 (frente b): registra o candidato do
    FALLBACK_FORCADO com os votos/selecao reais da borda, mesma
    estrutura do caminho normal (que mantem o dict inline, pinado
    pelo teste v22x37i). Usado pelo ramo do painel no_quorum
    (ultimo voto valido do candle)."""
    aprovados_borda[symbol] = dict(
        direction=direction, collected=collected, selection=selection,
        quorum_forcado=quorum_forcado, desempate=desempate,
        anchor_mono=anchor_mono, anchor_utc=anchor_utc)


def _escolhe_candidato_fallback(ordem_borda, aprovados_borda):
    """v22x37a FALLBACK_FORCADO (decisão registrada): melhor par com
    voto da borda, na ordem do ranking. None = sem par aprovado."""
    for _s in (ordem_borda or ()):
        _ap = (aprovados_borda or {}).get(_s)
        if _ap is not None:
            return (_s, _ap['direction'], _ap['collected'],
                    _ap['selection'], 'voto_borda')
    return None


def _par_eurusd(symbols):
    """v22x37a FALLBACK_FORCADO: 1o simbolo EURUSD (case-insens)."""
    for _s in (symbols or ()):
        if str(_s).upper().endswith('EURUSD'):
            return _s
    return None


def _lado_ultimo_candle_fechado(snapshot):
    """v22x37a FALLBACK_FORCADO: direcao do ultimo candle fechado
    (close >= open => CALL). Sem candle fechado = None."""
    try:
        _cb = (snapshot.get('candle_batch')
               if type(snapshot) is dict else None)
        _cl = getattr(_cb, 'closed', None)
        if not _cl:
            return None
        _u = _cl[-1]
        return 'CALL' if float(_u.close) >= float(_u.open) else 'PUT'
    except Exception:
        return None


def _alvo_demo96_sem_voto(ordem_borda, ranking_borda, *, pares_ocupados=()):
    ordem_livre = tuple(par for par in ordem_borda if par not in pares_ocupados)
    if ranking_borda:
        return next((par for par in ranking_borda if par in ordem_livre), None)
    alvo = _par_eurusd(ordem_livre)
    if alvo not in ordem_livre or str(alvo).upper() not in ('EURUSD', 'FRXEURUSD'):
        return None
    return alvo


def _lado_demo96_sem_voto(args, auth, toggles, records, *, symbol,
                           ordem_borda, ranking_borda, snapshot, pares_ocupados=()):
    """Usa o ultimo candle apenas no par elegivel do DEMO verificado."""
    if (auth.get('environment') != 'demo' or auth.get('verified') is not True
            or auth.get('account_type') != 'demo'
            or not _perfil_demo96_ativo(args, 'DEMO')
            or toggles['demo96_sem_entradas_forcadas']
            or _votos_disponiveis_demo96(records) != 0):
        return None
    alvo = _alvo_demo96_sem_voto(
        ordem_borda, ranking_borda, pares_ocupados=pares_ocupados)
    if alvo is None or symbol != alvo:
        return None
    return _lado_ultimo_candle_fechado(snapshot)


def _db_da_conta(db_path, env):
    """v22x37zh: caminho do sqlite por conta. demo (ou :memory:) devolve o
    caminho inalterado; real devolve <stem>-real<sufixo> no mesmo dir."""
    if env != 'real' or str(db_path) == ':memory:':
        return db_path
    pth = Path(str(db_path))
    return str(pth.with_name(pth.stem + '-real' + pth.suffix))


def _abre_conn_runner(path):
    conn = sqlite3.connect(path, isolation_level=None)
    # v22x36zv (decisão registrada): WAL + busy_timeout curto; FULL do
    # ledger/risco/gates segue intacto (durabilidade).
    _aplica_pragmas_conn_runner(conn)
    conn.execute('PRAGMA synchronous=FULL')
    conn.executescript(SCHEMA_SQL.read_text(encoding='utf-8'))
    # v22n (decisão registrada): banco antigo recebe a coluna conta
    # (backfill DEMO) de forma aditiva e idempotente.
    from engine.storage.db import migra_conta_v22n
    migra_conta_v22n(conn)
    # Migracoes aditivas por user_version (issue #96): sem isto o banco
    # do runner nunca ganhava as colunas abstain de votes (v3) e a
    # abstencao dos 11 papeis se perdia. Backup pre-migracao incluso.
    from engine.storage.migracoes import aplica_migracoes
    aplica_migracoes(conn, None if str(path) == ':memory:' else str(path),
                     backup=str(path) != ':memory:')
    _aplica_pragmas_conn_runner(conn)
    conn.execute('PRAGMA synchronous=FULL')
    install_intent_schema(conn)
    install_demo_terminal_outbox(conn)
    return conn


async def run(*, session_factory, llm_factory, calendar_factory, sleep, argv,
              monotonic=time.monotonic, utc=time.time, feed_pump=_feed_pump,
              now_ms=_utc_ms, feeds_factory=None, market_probe=None,
              official_calendar_factory=None, sleep_e8=None):
    _cura_manager = None
    _cura_runner = None
    parser = argparse.ArgumentParser(prog='aceite_1_live_demo')
    parser.add_argument('--aceite1-live-demo', action='store_true')
    parser.add_argument('--aceite1-feed-smoke', action='store_true')
    parser.add_argument('--feed-smoke-app1089', action='store_true')
    # v22x36zq (decisão registrada): smoke C - keepalive da dry2 no smoke.
    parser.add_argument('--feed-smoke-ping-dry2', action='store_true')
    parser.add_argument('--aceite2-tokei-scan', action='store_true')
    parser.add_argument('--aceite2-tokei-live', action='store_true')
    parser.add_argument('--smoke-seconds', type=int, default=120)
    parser.add_argument('--service')
    parser.add_argument('--username')
    parser.add_argument('--pin')
    parser.add_argument('--llm-service')
    parser.add_argument('--llm-username')
    parser.add_argument('--db-path', default='C:/omnidayt/aceite1.sqlite')
    parser.add_argument('--work-root', default=DEFAULT_WORK_ROOT)
    parser.add_argument('--max-minutes', type=int, default=30)
    parser.add_argument('--code-hash')
    parser.add_argument('--synthetic-r100', action='store_true')
    # v22 (registro:25, opt-in, default OFF): universo explicito de
    # simbolos (csv). Exclusivo com --synthetic-r100; desconhecido = erro.
    parser.add_argument('--symbols', default=None)
    parser.add_argument('--universo-forex-25', action='store_true')
    # issue 70 fatia 2b (criterio do dono): pares bloqueados por
    # manual_review ficam FORA do universo (o launcher os exclui);
    # desbloqueio so por reconciliacao provada, nunca por tempo.
    parser.add_argument('--excluir-symbols', default=None)
    parser.add_argument('--feed-tick-log', action='store_true')
    # v22m (decisão registrada, fila do ensaio): reconexao EM PROCESSO do
    # feed publico (supervisor + ReconnectPolicy canonica, tentativas
    # 1/2/4s, alvo <10s) + keepalive ping 3/timeout 5. Default OFF
    # (disciplina do repo); pump injetado por teste nunca e embrulhado.
    parser.add_argument('--feed-reconnect', default='off',
                        choices=('on', 'off'))
    # v22w (decisão registrada): reconexao INFINITA - sem teto de tempo nem
    # de contagem, backoff exponencial limitado a 60s; cada queda vira
    # entrada no cycle-log. Requer --feed-reconnect=on (sozinho =
    # config_invalid). O robo nao morre mais por esgotamento do feed.
    parser.add_argument('--feed-reconnect-infinito', action='store_true')
    # v22w (decisão registrada): se o feed de um par morrer, a borda tenta
    # os demais pares candidatos (snapshot fresco + payout>=1.75,
    # fail-closed). Forex DEMO puro; exige universo completo (sem
    # --symbols/--synthetic-r100). O seletor-ativo assume depois.
    parser.add_argument('--feed-fallback-par', action='store_true')
    parser.add_argument('--perfil-demo-96', action='store_true')
    # v22x4 (decisão registrada): escalonamento dos arranques dos
    # especialistas LLM em segundos (0 = desliga, comportamento
    # anterior). Default 1.2: o DRY 02:33 viu 429 de TPM com os 5
    # disparados juntos.
    parser.add_argument('--agentes-stagger-s', type=float, default=1.2)
    parser.add_argument('--feed-reconnect-dead-escalacao-s', type=float, default=600.0)
    parser.add_argument('--feed-reconnect-rate-limit-piso-s', type=float, default=30.0)
    # v22x2 (Driver 00:30): amarra o BUY ao par validado no DRY
    # (fail-closed; nunca despacha par nao validado).
    parser.add_argument('--par-validado-dry', default=None)
    # v22x20 (decisão registrada): reconciliacao versionada SEM
    # retomada - roda APENAS o startup-drain (profit_table read-only
    # da Deriv; aplica settlement em ledger/risk/outbox/memoria pelo
    # caminho provado) e encerra com relatorio JSON. Sentinela/HALT
    # intactos, nenhum ciclo/ordem. rc 0 so com exposicao zerada.
    parser.add_argument('--reconcile-only', action='store_true')
    # v22m2f (decisão registrada): tempo TOTAL de reconexao do feed (s).
    # Default 120s; esgotado -> rc6 e o supervisor relanca.
    parser.add_argument('--feed-reconnect-max-total-s', type=float,
                        default=120.0)
    # v22m2f3 (decisão registrada): watchdog de silencio de tick (s).
    # Default OFF (disciplina); o controlador do ensaio liga com 10
    # (R_100 tica a cada ~2s 24/7). Dispara TAMBEM no corte induzido;
    # suspenso nas pausas propositais (stop_flag).
    parser.add_argument('--feed-tick-watchdog-s', type=float, default=None)
    # v22x37f: detector por par (default OFF); ex.: 20 = par mudo >20 s
    parser.add_argument('--feed-par-stale-s', type=float, default=None)
    # v22m2f8 (decisão registrada): sonda de VALIDADE do token Deriv a cada
    # N segundos (chamada autenticada allowlisted; so ok/erro no log,
    # NUNCA o valor). Default None = DESLIGADO (disciplina do repo).
    parser.add_argument('--token-probe-s', type=float, default=None)
    # v22x36zs (decisão registrada): keepalive de API no readonly (~75s).
    parser.add_argument('--readonly-keepalive-s', type=float, default=None)
    # v22x36zu (decisão registrada): telemetria loop/CPU da dry 3 (10s).
    parser.add_argument('--telemetria-s', type=float, default=None)
    # v22m2f2 (decisão registrada): valida a config e SAI antes de
    # criar work/DB, consultar vault, abrir conta/feed/LLM ou aguardar
    # borda. rc 0 config_valid; rc 2 config_invalid com fields = NOMES
    # dos campos invalidos (nunca valores, argv ou PIN).
    parser.add_argument('--validate-config-only', action='store_true')
    # Emenda e4 (opt-in, default OFF; build aprovado 381fa7a inalterado sem a
    # flag): apos settled + flush, o runner emite UMA linha E4_GATE e AGUARDA
    # o kill/STOP sem novo ciclo nem ordem (registro: kill de app VIVO
    # pos-settlement; o runner e one-shot e sairia sozinho).
    parser.add_argument('--e4-await-after-settle', action='store_true')
    # v20 (decisão registrada, opt-in, default OFF): smoke de 1 ciclo REAL de
    # votos — coleta os 11 agentes com candle ao vivo, registra votos/gate
    # Tokei/Atlas no banco e SAI antes de qualquer ordem (executor travado
    # em dry-run estrutural). Relatorio por agente no stdout, sanitizado.
    parser.add_argument('--v20-smoke', action='store_true')
    # v22m2c (decisão registrada): o smoke do harness de queda precisa durar
    # >=2 bordas p/ provar o ciclo SEGUINTE pos-reconexao. Opt-in:
    # default 1 = comportamento pinado de 1 ciclo. N>1: os retornos do
    # smoke ficam gated em _v20_smoke_pronto() ate cruzar N bordas da
    # grade DURATION_S desde o inicio do run; o pacing normal do laco
    # segue entre os ciclos (sem ordem em qualquer cenario).
    parser.add_argument('--smoke-boundaries', type=int, default=1)
    # v22n wiring (decisão registrada): sync de relogio ON so no perfil do
    # ensaio de domingo (o controlador do ensaio 3 passa a flag); OFF no
    # legado/producao ate a validacao do Driver. ON: bordas do ciclo e
    # janelas E-55/E-5s usam o relogio CORRIGIDO pelo servidor Deriv.
    parser.add_argument('--clock-sync', action='store_true')
    parser.add_argument('--feed-ready-wait-s', type=float, default=15.0)
    parser.add_argument('--export-votes-jsonl', action='store_true')
    parser.add_argument('--prompt-variant', default='anti_bias',
                        choices=('atual', 'anti_bias'))
    # v17 (ensaio 4, decisão registrada + registro:45): memoria do agente
    # LIGADA so na sessao do ensaio via flag (default do build inalterado:
    # sem a flag, memory_enabled=False/memory_version='off').
    parser.add_argument('--e4-memory-enabled', action='store_true')
    # v17 (registro:53, achado 1): a REABERTURA emite E4_REOPEN_READY
    # depois de autenticar DEMO, carregar memoria/ops/contexto e concluir o
    # drain, ANTES de analisar/despachar qualquer ordem.
    parser.add_argument('--e4-reopen-ready', action='store_true')
    # v22m2f7c (decisão registrada, teste 4): persiste o painel REAL do ciclo
    # (signal+votos+decision stake 0) no run.sqlite e NUNCA despacha
    # ordem/quote/reserva — ciclo real de DEMO sem ordens. Com a flag,
    # o caminho de ordem e os relatorios smoke sao saltados (usar SEM
    # --v20-smoke); default OFF = comportamento legado identico.
    parser.add_argument('--persist-panel-db', action='store_true')
    # v22n f9g (decisão registrada): persistencia JSON ADITIVA dos
    # ciclos do painel (arquivo leve AO LADO do SQLite; default OFF).
    parser.add_argument('--persist-panel-json', default='')
    # t1c (decisão registrada, opt-in, default OFF; NUNCA em producao):
    # ensaio dry-dispatch — o fluxo REAL roda ate o dispatch_validated
    # (reserva, binding, kernel, gates de janela/candle/votos) e NENHUM
    # frame de compra sai (kernel.dispatch_once nao roda neste modo); a
    # reserva e resolvida sem ordem e o run termina com status
    # dry_dispatch_validated, orders_sent=0. Sem a flag, comportamento
    # byte-identico.
    parser.add_argument('--dry-dispatch', action='store_true')
    # v22n f8 (registro:03, opt-in, default OFF): perfil do ensaio
    # de recursos de 2h. --max-minutes-ensaio (61..180) so vale com o
    # perfil completo; o --max-minutes legado segue 1..60.
    parser.add_argument('--ensaio-recursos', action='store_true')
    parser.add_argument('--max-minutes-ensaio', type=int, default=None)
    # v22n teste 2 (decisão registrada, opt-in, default OFF): calendario
    # Tokei de fixture (mesmo gate de producao, fonte injetada).
    parser.add_argument('--tokei-fixture-json', default=None)
    parser.add_argument('--llm-model', default='nvidia/nemotron-3-ultra-550b-a55b')
    args = parser.parse_args(argv)
    if args.aceite1_live_demo and not websocket_version_supported():
        return _emit('config_invalid', fields=['websockets'], orders_sent=0,
                     error_diag=f'Versao do websockets incompativel; exigida {WEBSOCKETS_REQUIRED_VERSION}. Reinstale requirements-dev.txt com Python 3.13.')
    if type(args.feed_ready_wait_s) is not float or args.feed_ready_wait_s < 0:
        raise ValueError('feed_ready_wait_s')
    if getattr(args, 'validate_config_only', False):
        _status, _campos = _valida_config_inicial(args)
        if _status == 'ok':
            _status, _campos = _valida_credenciais(args)
        if _status == 'ok':
            return _emit('config_valid')
        return _emit(_status, fields=_campos) if _campos else _emit(_status)
    # v22j (Driver 12:47): eventos de ciclo de vida do feed COM EPOCH
    # (diagnostico aditivo; vai para o relatorio do smoke).
    feed_eventos = {}
    # v22x36f: rate-limit do alerta Erros do motor de news (1h/fonte).
    _alerta_news_estado = {}
    # v22x36g (decisão registrada): janelas diarias GMT de contrato
    # indisponivel ja provadas neste processo (symbol -> (de, ate,
    # campo) 'HH:MM:SS' + details.field); par coberto e pulado sem
    # nova sonda a Deriv. Mapa conhecido (calendario de mercado do
    # robo; NAO publicado em trading_times/contracts_for - prova por
    # sonda proposal, Driver 18:51/20:01): date_start 21:50:00-23:00:00
    # GMT (sem contrato 15m) e duration 21:00:00-23:59:59 UTC (forex
    # < 5h). O mapa e REFERENCIA documental; o comportamento segue
    # orientado pela mensagem ao vivo da Deriv (fail-open sem ela).
    JANELAS_CONTRATO_DIARIAS = (
        ('date_start', '21:50:00', '23:00:00'),
        ('duration', '21:00:00', '23:59:59'))
    _janelas_contrato = {}
    # v22m2f2: gates de largada na funcao compartilhada (mesma ordem;
    # config_invalid agora nomeia o campo no JSON de saida).
    _status, _campos = _valida_config_inicial(args)
    if _status != 'ok':
        return _emit(_status, fields=_campos) if _campos else _emit(_status)
    symbols = _runner_symbols(args)
    # Opt-in sintetico do ciclo (Driver v15): nome proprio para nao
    # colidir com o dict local `extra` do ramo tokei_blocked.
    # v22x36h: forex fora da PAIRS pinada (universo 25) entra pela
    # allowlist ADITIVA extra_symbols (fail-closed segue: PAIRS pura
    # continua extra=None, byte-identico).
    # v22x36k (Driver / assistente): para FOREX o extra_symbols e None
    # (o _symbol_ok aceita frx; extra_symbols e so para synthetic_index opt-in).
    # Antes: os 22 pares frx fora de PAIRS viravam extra_symbols e o
    # directional_contract derrubava com invalid_scope. NAO relaxa o gate
    # (_extra_ok segue rejeitando frx em extra_symbols; so nao passamos frx).
    extra_syms = (SYNTHETIC_SYMBOLS if args.synthetic_r100 else None)
    # v22x36l (Driver 21:50): a allowlist do FEED e SEPARADA do escopo do
    # DirectionalContract. O contrato forex segue SEM extra_symbols (None,
    # v22x36k); o FEED precisa cobrir symbols\PAIRS (os 22 do universo 25;
    # vazio para PAIRS pura = mesmo efeito do None legado; sinteticos no
    # opt-in). Sem isso o ForexPublicConfig recusa os 22 com ValueError.
    # Pos-#71: a PAIRS do FEED cobre os 25; forex conhecido nao vira
    # extra (helper _extra_syms_feed; default PAIRS pura = frozenset(),
    # efeito do None legado).
    extra_syms_feed = _extra_syms_feed(symbols)
    _forex_reserva = _forex_syms_reserva(args, symbols)
    if args.aceite2_tokei_scan:
        # Scan read-only do calendario real: SEM contas, SEM chaves, SEM ordens.
        return await _tokei_scan(calendar_factory=calendar_factory, utc=utc)
    if args.aceite1_feed_smoke:
        # Smoke publico isolado do pump: SEM contas, SEM chaves, SEM ordens.
        # v22x36zm (decisão registrada): --feed-tick-log liga o
        # tick-watcher no smoke (opt-in; default inalterado).
        return await _feed_smoke(args.smoke_seconds, monotonic=monotonic,
                                 utc=utc, sleep=sleep, feed_pump=feed_pump,
                                 feeds_factory=feeds_factory, symbols=symbols,
                                 extra_symbols=extra_syms_feed,
                                 tick_log=bool(getattr(args, 'feed_tick_log',
                                                       False)),
                                 work_root=Path(args.work_root),
                                 ws_url=(FEED_SMOKE_APP1089_WS
                                         if getattr(args,
                                                    'feed_smoke_app1089',
                                                    False)
                                         else None),
                                 ping_dry2=bool(getattr(
                                     args, 'feed_smoke_ping_dry2', False)))
    _probe_result = None
    if market_probe is not None:
        # Mercado fechado comprovado sai ANTES de LLM/conta/ordem (Driver v15).
        # 'open'/'unknown' seguem o fluxo normal (gates de frescor falham
        # fechado mais adiante quando preciso).
        _probe_result = await market_probe(utc=utc, symbols=symbols,
                                           extra_symbols=extra_syms)
        print(json.dumps({'market_probe': {'resultado': _probe_result,
                                           'utc_epoch': int(utc())}},
                         allow_nan=False, sort_keys=True), file=sys.stderr)
        if _probe_result == 'closed':
            return _emit('market_closed', orders_sent=0)
    _status, _campos = _valida_credenciais(args)
    if _status != 'ok':
        return _emit(_status, fields=_campos)

    work_root = Path(args.work_root)
    work_root.mkdir(parents=True, exist_ok=True)
    _ops_registra_loja(work_root, args)
    # v22x36f (Driver 11:47, anomalia RC 4294967295): faulthandler do
    # processo despejando a pilha Python em crash DURO (falha C-level,
    # ex.: sqlite3/extensao) num arquivo do work_root - nesse tipo de
    # morte nao existe traceback e o cycle-log fica mudo. NUNCA fatal:
    # qualquer erro aqui e ignorado e o run segue.
    try:
        import faulthandler as _faulthandler
        _fh_arq = open(work_root / 'crash-faulthandler.log', 'a',
                       encoding='utf-8')
        _fh_arq.write('\n--- run %s pid %d ---\n' % (
            datetime.now(timezone.utc).isoformat(), os.getpid()))
        _fh_arq.flush()
        _faulthandler.enable(file=_fh_arq)
    except Exception:
        pass
    # v17 (ensaio 4): memoria da SESSAO por flag (default do build OFF
    # inalterado). memory_version amarra scope/selecao/gate da tentativa.
    e4_mem_on = bool(getattr(args, 'e4_memory_enabled', False))
    e4_mem_ver = 'demo_json_v1' if e4_mem_on else 'off'
    # Existencia + sha256 do snapshot ANTES da carga (prova de reabertura
    # com a MESMA memoria gravada antes do kill; decisão registrada prova 2:
    # hash do pacote carregado == hash gravado). v18 (registro:55): o
    # snapshot carregado tambem alimenta o provedor de memoria ligado ao
    # Orchestrator.
    e4_mem_pre = None
    e4_mem_sha = None
    if e4_mem_on or getattr(args, 'e4_reopen_ready', False):
        from engine.storage.forex_demo_memory_json import load_memory_snapshot
        e4_mem_pre = load_memory_snapshot(
            work_root / 'refusals', conta='DEMO', kind='refusals')
        if e4_mem_pre is not None:
            e4_mem_sha = _sha256_file(
                work_root / 'refusals' / 'DEMO' / 'refusals.memory.json')
    # v22x4 (decisão registrada): rotacao diaria do log de recusas LIGADA
    # no caminho de producao (runner roda dias sem parar): arquivos
    # DEMO/dias/YYYY-MM-DD.json com guarda de 30 dias, dia em UTC.
    refusals = _RefusalAggregator(
        create_demo_refusal_log(enabled=True, persist_directory=work_root / 'refusals',
                                dia_func=lambda: datetime.fromtimestamp(
                                    utc(), timezone.utc).strftime('%Y-%m-%d')),
        monotonic=monotonic)
    cycle_log = open(work_root / 'cycle-log.jsonl', 'a', encoding='utf-8')

    # Vigia de ciclo preso (opt-in ODT_CICLO_PRESO=1; so registra erro e
    # pilha, nunca cancela nada). Sem a flag = legado.
    _vigia = None
    if _ciclo_preso.ativo():
        def _em_janela_vigia():
            try:
                _t = utc_borda()
            except NameError:
                _t = utc()
            _resta = DURATION_S - (_t % DURATION_S)
            return _resta <= 95 or (DURATION_S - _resta) <= 60
        _vigia = _ciclo_preso.VigiaCicloPreso(
            work_root, em_janela=_em_janela_vigia,
            limite_ciclo=_ciclo_preso.limite_ciclo_s())
        _loop_vigia = asyncio.get_running_loop()

        def _tick_vigia():
            _vigia.beat_loop()
            _loop_vigia.call_later(5.0, _tick_vigia)
        _tick_vigia()
        _vigia.iniciar()

    _marca_ciclo = {}
    # Item 1 (#500): marca do ciclo POR PAR na votacao paralela;
    # None = dict compartilhado legado (consumo sequencial/tail).
    _marca_ctx = contextvars.ContextVar('odt_marca_ciclo',
                                        default=None)
    _rank_borda = {}   # simbolo -> posicao 1-based na ordem da borda

    def log_cycle(**fields):
        safe = {k: v for k, v in fields.items() if k in (
            'symbol', 'direction', 'approved', 'gate_reason', 'result', 'confidence',
            'signal', 'votes', 'tokei', 'atlas', 'margin', 'scores', 'quorum',
            'quorum_dir', 'quorum_limiar_dir', 'quorum_regra',
            'drain_exc_class', 'drain_exc_site',
            'payout', 'tokei_events', 'candle_rx_age_s', 'candle_close_age_s',
            # Raiden aprende (decisão registrada): motivo do bloqueio tighten-
            # only por volatilidade alta visivel no diario.
            'guard_reason', 'memory_summaries',
            'error', 'received_mono',
            # v22f (Driver 10:47): prova de fase do ciclo — ancora e
            # epochs de candle antes/depois da coleta + alvo do skip.
            'cycle_id', 'candle_close_antes', 'candle_close_depois',
            'candle_close_alvo', 'candle_anchor_offset_ms',
            'tolerancia_1_candle', 'candle_idade_s', 'candle_ancora_utc',
            'candle_rx_utc',
            # t1d (decisão registrada, item 1): atraso_s do despacho passa a
            # ser GRAVADO (antes a allowlist o descartava; o checker do
            # ensaio reprovava a linha real por falta do campo).
            'atraso_s',
            # opcao A (ordem 09/12): custo do re-check da margem de
            # envio pre-buy (ms), aditivo na linha dispatch_validated
            # e nos seus aborts.
            'recheck_buy_ms',
            # v22t (Driver 23:02): timing por etapa + span da coleta
            # TAMBEM no DRY puro (diagnostico por borda).
            'timing_etapas_s', 'coleta_span_s',
            # v22x3 (decisão registrada): marca da entrada abaixo do piso
            # no perfil DEMO ('sim'; ausente = piso respeitado).
            'payout_abaixo_piso',
            # v22x4 (decisão registrada): entrada forcada sem quorum no
            # perfil DEMO 96 ('sim'; ausente = quorum real exigido).
            'quorum_forcado',
            # v22x37zz25 (decisão registrada): tempos do caminho de ordem e hora da
            # decisao (separada da aprovacao), aditivos.
            'quote_s', 'reserva_s', 'decisao_ts', 'decisao_antes_borda_s',
            # v22x37zz28 log A: ranking e razao de exclusao por par.
            'ranking', 'top2', 'candidatos_n', 'feed_ok_n', 'payout_ok_n',
            'elegiveis_n', 'excluidos', 'fila_n', 'ocupados',
            'pre_coletados', 'onda_n', 'onda_pares',
            'payout_dir_top',
            'pares_forcados', 'memoria_motivo', 'memoria_falhas_seguidas',
            'memoria_falhas_total',
            'sondas_ok', 'sondas_erro', 'lat_media_s',
            'sonda_lat_s', 'sonda_t_borda_s', 'pausa_s', 'erro_seq',
            'motivo_fecho', 'sessao_idade_s', 'pipeline_comprando',
            'candle_revisoes_ok', 'last_candle_revisao_ok', 'candles_suspeitos',
            'backoff_s',
            # v22x4 (decisão registrada): regra do desempate da entrada
            # forcada (maioria/confianca/timemachine).
            'desempate',
            # v22x4 hotfix 9b (decisão registrada): diagnostico do
            # override de piso (conta que chegou, motivo, universo).
            'conta_override', 'override_motivo', 'candidatos_payouts',
            # v22x4 hotfix 9b (decisão registrada): troca de par no veto
            # de payout do DEMO 96 (de/para na linha par_trocado).
            'par_trocado_de', 'par_trocado_para',
            'par_trocado_votos_proprios', 'par_troca_recusada',
            'par_troca_recusa_motivo', 'executadas',
            'motivo_fim', 'aguardava_settle', 'segundos_desde_borda',
            'segundos_aguardando_settle',
            'par_hora_sombra_marcados',
        'bloqueadas', 'sombras', 'recusados', 'gate_chamadas',
            # Candle fix 1.1.0 (decisão registrada, DEMO): fallback de
            # fechamento da vela pelos ticks — origem, lag, ultimo tick
            # e contagem de bordas; motivo do fallback no skip legado;
            # divergencia ticks x Deriv (close/lacuna) quando a vela
            # oficial chega.
            'origem_candle', 'candle_lag_s', 'ultimo_tick_epoch',
            'bordas_em_fallback', 'candle_fallback', 'abertura',
            'close_ticks', 'close_deriv', 'gap_close_ticks_s',
            'comparacao',
            # v22x4 hotfix 9b (decisão registrada): classe + codigo engine
            # + frames basename:linha de excecao em gate de
            # reserva/ordem (nunca str(exc) generica).
            'gate_erro', 'gate_erro_codigo', 'gate_erro_tb',
            'gate_erro_classe', 'gate_erro_requisito',
            'gate_erro_ws_close', 'gate_erro_campo',
            'gate_erro_janela_de', 'gate_erro_janela_ate',
            'gate_erro_mensagem', 'gate_erro_ws_estado',
            # Boot-reconcile 1.1.0 (ordem do dono 14:24:37 + 15:07:50):
            # resumo da reconciliacao de intents pendentes no boot —
            # contagens settled/abandonada/manual_review visiveis no
            # log/painel (campo unico, dict compacto).
            'boot_reconcile',
            # v22x18 (decisão registrada): traceback bruto completo
            # redigido em todo HALT/refused.
            'gate_erro_tb_full',
            # v22x37h (decisão registrada, opcao B): telemetria por papel do
            # anel (papel -> provedor -> chamadas/ok/429/latencia).
            'llm_anel',
            # v22x3 (decisão registrada): diagnostico sanitizado da queda
            # do feed (close code/motivo de protocolo, ping/pong).
            'close_code', 'close_reason', 'http_status',
            'last_pong_rtt_s', 'tick_gap_s', 'pings_enviados',
            'pongs_recebidos',
            # v22x37e (decisão registrada): instrumentacao so de log da queda
            # do feed (classe/fase da excecao, tentativa, resubscribe,
            # gaps) e do feed_unavailable (idades por canal).
            'error_class', 'phase', 'attempt', 'episodio', 'wait_s',
            'feed_resubscribe', 'feed_gaps', 'feed_dups_blocked',
            'feed_stopped', 'feed_snap', 's_desde_queda_feed',
            'api_ping_enviados', 'api_pong_ok', 'api_ultimo_pong_epoch',
            'feed_socket_state', 'feed_idade_pares', 'feed_conn_frames',
            'feed_conn_bytes', 'api_error_total', 'api_error_ultimo',
            'api_error_msg_ultimo', 'snapshot_retry_total', 'feeds_stop',
            # v22x4 (decisão registrada): rotas LLM tentadas desde a ultima
            # linha (provedor/modelo/motivo 429/timeout/auth por borda;
            # NUNCA chave nem prompt).
            'llm_routes', 'llm_contagem_provedor', 'top_n_real',
            # v22x36g (decisão registrada/18:52): motivo logado em todo
            # ramo de saida - janela diaria de contrato (faixa GMT
            # sanitizada + marca de cache), diagnostico da sonda
            # readonly e par validado fora do universo.
            'janela_de', 'janela_ate', 'janela_cacheada',
            'janela_campo', 'janela_mapeada',
            'probe_codigo', 'probe_classe',
            # v22x36u (decisão registrada + ): prova da causa do
            # Stop/erro da sonda - requisito common.require e payload
            # bruto sanitizado. probe_ws_close ja era passado no ramo
            # 7186 mas FALTAVA na allowlist (engolido em silencio, como
            # o traceback do v22x36f).
            'probe_ws_close', 'probe_requisito', 'probe_mensagem',
            'probe_req_id', 'probe_ts',
            # v22x36zf (Driver 23:32): snapshot pre-abort do socket.
            'probe_ws_estado',
            'par_validado_dry', 'universo',
            # v22x36zi (decisão registrada): nome+classe dos agentes
            # que falharam (alerta de maioria falha).
            'agentes_erro',
            # v22x36zj (decisão registrada): quantidade de contratos abertos
            # no gate de disponibilidade do perfil DEMO 96.
            'contratos_abertos', 'motivo_vaga', 'reavaliando',
            # v22x37a (decisão registrada): origem do FALLBACK_FORCADO
            # (voto_borda / sem_par_aprovado_ultimo_candle).
            'fallback_origem',
            # v22x37b (decisão registrada): gatilho do FALLBACK_FORCADO
            # (timer_e8 = teto E-8 cancelou o pipeline; fila_esgotada
            # = pipeline concluiu sem trade).
            'fallback_gatilho',
            # v22x36f (DRY 1149, Driver 12:00): o gate
            # risk_session_edge_error montava traceback=... (v22w) e a
            # allowlist o ENGOLIA em silencio - a excecao real nunca
            # chegava ao cycle-log. Campo aditivo, so no log local.
            'traceback',
            # assistente 30/11: campos da borda encerrada por teto e do candle
            # por ticks em sombra (antes o allowlist os descartava).
            'entry_s', 'restam_s', 'desde_janela_s', 'reentradas',
            'bordas_encerradas_teto', 'fases', 'abertura', 'fecha_alvo',
            'api_confirmou', 'local', 'comparacao',
            'local_pronto_lag_s', 'api_lag_s', 'timing_only',
            # assistente 30/11: diagnosticos antes descartados em silencio.
            'decisao_epoch', 'borda_epoch', 'tolerancia_s', 'warning',
            'missing_pairs', 'sondas_borda', 'feed_diag', 'erro',
            # Resumo final de fim de ciclo (ODT_RESUMO_FINAL).
            'pares', 'traded', 'desfecho', 'pipe_cancelado',
            'fallback_tentado', 'recuperado_no_boot',
            'cob_borda_epoch', 'cob_elegiveis', 'cob_despachadas',
            'cob_pipe_cancelado',
            # Item 18 (ordem registrada 03/12): medicao pura da forca do
            # dolar (USD do provider + dolar amplo do Fed, serie FRED
            # DTWEXBGS diaria - NAO e o DXY; rotulo dolar_amplo_fed).
            # So registro/exibicao, zero voto.
            'dolar_contexto',
            # Item 15 (ordem registrada 03/12): redutor de stake por
            # streak de perdas - journal de->para da reducao.
            'stake_de', 'stake_para', 'streak_perdas', 'stake_piso_minimo',
            # issue 70 fatia 2b (criterio do dono): resultado da
            # reconciliacao do recibo perdido e o ask da proposta gravado
            # a parte para auditoria (o recibo leva o buy_price REAL).
            'achado', 'proposal_ask', 'confianca_exigida',
            'idade_proposal_s', 'idade_intent_s', 'ordem_borda', 'n_borda',
            'motivo_guarda',
            # Item 17 patch 2 (ordem registrada 09/12): regime do ciclo
            # no cycle-log - SO observabilidade (mesmo valor da linha de
            # votos, v22x36f-2), zero influencia na decisao. Ausente =
            # campo omitido da linha (nunca 'regime': null).
            'regime',
            'fila_suprimidas')}
        # itens 6+11 (aprovado pelo dono): campos novos so passam nos
        # eventos novos (por nome); nenhum evento legado muda.
        if fields.get('gate_reason') in (
                'payout_conf_insuficiente', 'payout_conf_ausente',
                'payout_comprado_divergente', 'item6_flag_invalida',
                'item6_exigida_erro'):
            for _k6 in ('confianca_exigida', 'payout_cotado',
                        'payout_comprado', 'divergente', 'contract_id', 'payout_aviso_id'):
                if _k6 in fields:
                    safe[_k6] = fields[_k6]
        if (os.environ.get('ODT_RESUMO_FINAL') == '1'
                and safe.get('symbol') and safe.get('gate_reason') != 'resumo_ciclo'):
            _RESUMO_ESTADO[str(safe['symbol'])] = {
                k: safe[k] for k in ('gate_reason', 'approved', 'direction',
                                     'quorum', 'quorum_dir', 'quorum_regra')
                if k in safe}
        if 'feed_diag' in safe:
            safe['feed_diag'] = _diag_sano(safe['feed_diag'])
        if os.environ.get('ODT_FASES_LOG') == '1':
            # Log-only: tempo desde o inicio do ciclo e quanto falta para a
            # borda em TODA linha do cycle-log (mostra onde o tempo vai).
            try:
                safe['t_ciclo_s'] = round(monotonic() - ciclo_t0, 3)
                safe['restam_borda_s'] = round(entry_s - utc_borda(), 3)
            except (NameError, TypeError):
                _FASES_LOG_FALHAS['n'] += 1
        try:
            _marca_atual = _marca_ctx.get()
        except NameError:
            _marca_atual = None
        safe.update(_marca_atual or _marca_ciclo)
        safe.update(_cycle_line_identity())
        # v22x36d (decisão registrada): epoch UTC do ciclo p/ o Diario ao vivo
        # do painel (hora real por decisao; o ts textual nao trafega).
        safe['ts_epoch'] = int(utc())
        _marca_gate_sombra(safe)
        marca_top_n_sombra(safe, _rank_borda, os.environ)
        _anexar_llm_rotas(safe)
        cycle_log.write(json.dumps(safe, allow_nan=False, sort_keys=True) + '\n')
        cycle_log.flush()
        if _vigia is not None:
            _vigia.beat_ciclo()

    def _log_aviso_payout_demo(payload):
        # Uma queda pode deixar uma linha parcial; nao colar o aviso novo nela.
        with (work_root / 'cycle-log.jsonl').open('rb') as _log_leitura:
            if _log_leitura.seek(0, os.SEEK_END) > 0:
                _log_leitura.seek(-1, os.SEEK_END)
                if _log_leitura.read(1) != b'\n':
                    cycle_log.write('\n')
        if payload.get('regime') is None:
            payload = {k: v for k, v in payload.items() if k != 'regime'}
        log_cycle(gate_reason='payout_comprado_divergente', approved=True, **payload)
        os.fsync(cycle_log.fileno())

    llm_rotas_state = {'n': 0, 'nb': 0}

    def _marca_gate_sombra(safe):
        """Gate numerico em SOMBRA (decisão registrada): so MARCA no log se o gate
        (technical e timemachine disponiveis e no mesmo lado) teria cortado
        o candidato. Opt-in ODT_GATE_SOMBRA=1; default sem a chave. Nao
        muda fluxo nem ordem das fases; o LLM roda igual."""
        try:
            if os.environ.get('ODT_GATE_SOMBRA') != '1':
                return
            if type(safe.get('votes')) is not dict:
                return
            from scripts.conta_gate_numerico import classe
            safe['gate_teria_cortado'] = (
                classe(safe['votes']) != 'concordam')
        except Exception:
            return

    def _anexar_llm_rotas(safe):
        client = llm_holder.get('llm')
        if client is None:
            return
        log = getattr(client, 'calls_log', None)
        if not log:
            return
        provs = getattr(client, 'route_providers', None) or []
        # v22x36h (decisão registrada): rota<->agente + tamanho do prompt
        # (calls_meta segue a MESMA ordem das tentativas do calls_log).
        meta = getattr(client, 'calls_meta', None) or []
        novas = []
        for idx, item in enumerate(log[llm_rotas_state['n']:]):
            ki, m, lat, outc, et, st = item
            prov = provs[ki] if 0 <= ki < len(provs) else None
            entrada = dict(provider=prov, model=m, latency_s=lat,
                           outcome=outc, error=et, status=st,
                           key_idx=ki)
            if prov == 'openrouter' and outc != 'skip':
                entrada['contexto_redigido'] = True
            mi = llm_rotas_state['n'] + idx
            if mi < len(meta):
                _agent, _pchars, _ki_m, _m_m, _o_m = meta[mi]
                if _ki_m == ki and _m_m == m:
                    entrada['agent'] = _agent
                    entrada['prompt_chars'] = _pchars
            _cc = (getattr(client, 'cached_por_idx', None) or {}).get(mi)
            if _cc is not None:
                entrada['cached_tokens'] = _cc
            _rl = (getattr(client, 'ratelimit_por_idx', None) or {}).get(mi)
            if _rl is not None:
                entrada['ratelimit'] = dict(_rl)
            _sc = (getattr(client, 'secoes_por_idx', None) or {}).get(mi)
            if _sc is not None:
                entrada['user_chars_secoes'] = dict(_sc)
            _up = (getattr(client, 'uso_por_idx', None) or {}).get(mi)
            if _up is not None:
                entrada['prompt_tokens'], entrada['completion_tokens'] = _up
            _ct = getattr(client, 'calls_t', None) or []
            if mi < len(_ct):
                entrada['t_ini_mono'] = round(_ct[mi][0], 3)
                entrada['t_fim_mono'] = round(_ct[mi][1], 3)
            novas.append(entrada)
        llm_rotas_state['n'] = len(log)
        # v22x4 hotfix 9b: corpos REDIGIDOS de 400 entram no llm_routes
        # (casados por rota+ordem; campo some do payload final).
        bodies = getattr(client, 'bodies_log', None) or []
        for ki_b, m_b, body in bodies[llm_rotas_state['nb']:]:
            alvo = next((e for e in novas
                         if e['key_idx'] == ki_b and e['model'] == m_b
                         and 'body_redigido' not in e), None)
            if alvo is not None:
                alvo['body_redigido'] = body
        llm_rotas_state['nb'] = len(bodies)
        # v22x37h: telemetria por papel (so com o anel ligado). Sem
        # chave, prompt ou texto livre: so nomes e contadores.
        if getattr(client, '_anel_papeis', False):
            tel = {}
            for e in novas:
                d = tel.setdefault(str(e.get('agent') or 'desconhecido'),
                                   {}).setdefault(
                    str(e.get('provider')),
                    dict(chamadas=0, ok=0, n429=0, lat_s=0.0))
                if ((e.get('outcome') == 'skip'
                     and e.get('error') == 'OpenRouterContextUnavailable')
                        or (os.environ.get('ODT_MEDIDOR_SKIP_SEM_HTTP') == '1'
                            and str(e.get('error')).startswith('MedidorCota:'))):
                    d['sem_http'] = d.get('sem_http', 0) + 1
                    continue
                d['chamadas'] += 1
                d['ok'] += 1 if e.get('outcome') == 'ok' else 0
                d['n429'] += 1 if e.get('status') == 429 else 0
                d['lat_s'] = round(d['lat_s'] + float(
                    e.get('latency_s') or 0.0), 3)
            if tel:
                safe['llm_anel'] = tel
        # Opt-in ODT_SAUDE_POR_AGENTE=1 (default OFF): agente_<nome> no
        # /saude (so registro; nunca decide).
        if novas and os.environ.get('ODT_SAUDE_POR_AGENTE') == '1':
            try:
                from engine.data.saude_fontes import registra_agentes_llm
                registra_agentes_llm(work_root, novas)
            except Exception:
                pass
        # Opt-in ODT_LOG_CONTAGEM_PROVEDOR=1 (default OFF): contagem por
        # ciclo e por provedor. So observabilidade, nao muda decisao.
        if novas and os.environ.get('ODT_LOG_CONTAGEM_PROVEDOR') == '1':
            try:
                safe['llm_contagem_provedor'] = contagem_por_provedor(novas)
            except Exception:
                pass
        for e in novas:
            e.pop('key_idx', None)
        if novas:
            safe['llm_routes'] = novas

    llm_holder = {}

    conn = None
    session = None
    drain_report = []
    try:
        session = session_factory(args)
        try:
            auth = await session.connect_and_verify()
            _expected_env = getattr(args, 'expected_env', 'demo')
            if auth.get('environment') != _expected_env or auth.get('verified') is not True:
                log_cycle(gate_reason='session_failed_auth')
                return _emit('session_failed', orders_sent=0)
            _bal0 = await session.balance()
            _saldo_json('grava_boot', work_root, _bal0,
                        environment=_expected_env)
        except Exception as _exc_sf:
            log_cycle(gate_reason=_causa_session_failed(_exc_sf))
            return _emit('session_failed', orders_sent=0)
        # v22x36zj (decisão registrada, aprovado 00:16): modo de cadencia
        # paralela da DEMO - SO com o perfil 96/dia confirmado em
        # conta DEMO (a mesma guarda fail-closed do quorum forcado).
        # Fora dele o settlement segue INLINE, byte-identico.
        _conta_par = ('DEMO'
                      if (auth.get('environment') == 'demo'
                          and auth.get('verified') is True
                          and auth.get('account_type') == 'demo')
                      else None)
        _demo96_paralelo = _perfil_demo96_ativo(args, _conta_par)


        # Achado 1 do Driver na v13: chave ESTAVEL por conta (derivada do
        # PIN, nunca aleatoria por boot) — sem isso toda subida tinha ref
        # novo e o drain de restart mudava o account binding (fail-closed
        # isolated_account_binding_changed), impossivel reconciliar.
        local_key = _derive_local_key(args.pin)
        ref = 'dot-' + hmac.new(local_key, ('deriv:' + getattr(args, 'expected_env', 'demo') + ':' + args.pin).encode(),
                                hashlib.sha256).hexdigest()[:32]

        # v22x37zh (decisão registrada, opcao 1): um sqlite por conta. DEMO usa
        # args.db_path (byte-identico); REAL usa <stem>-real.sqlite. O gate
        # de binding unico por banco fica intacto.
        conn = _abre_conn_runner(_db_da_conta(
            args.db_path, getattr(args, 'expected_env', 'demo')))
        if _conta_args(args) == 'DEMO':
            _recupera_avisos_payout_demo(conn, _log_aviso_payout_demo)
        conn_real_leitura = None
        risk = RiskManager(RiskLimits(), journal_conn=conn, intent_conn=conn, scope=ref,
                           forex_cfg=_forex_cfg_boot())
        risk.forex_cfg = _forex_cfg_com_ativos(risk.forex_cfg, work_root)

        stop_flag = {'stop': False}
        holder = {'boundary': None, 'ctx': None}
        stopped = {'ack': False}

        async def ram_self_watch():
            # v22u (assistente item 3): 1 amostra in-process a cada 60s
            # (sem spawn) — falha = loga e segue, NUNCA derruba o runtime.
            while not stop_flag['stop']:
                try:
                    _ram_self_amostra(work_root, utc=utc)
                except Exception as exc:
                    print(json.dumps(dict(ram_self_watch_error=
                                          type(exc).__name__),
                                     allow_nan=False, sort_keys=True))
                # asyncio.sleep REAL (nunca o sleep injetavel: em testes
                # ele acelera o relogio falso e derrubaria o feed)
                await asyncio.sleep(60)

        async def sentinel_watch():
            while not stop_flag['stop']:
                arquivo = _parada_solicitada(work_root)
                if arquivo:
                    stop_flag['stop'] = True
                    stopped['sentinela'] = arquivo
                    stopped['ack'] = await _owner_stop(conn, holder, refusals)
                    return
                # v22x36y (decisão registrada): ENCERRAR_RUNNER (gravado
                # pelo endpoint /forex/demo/shutdown do stop-server)
                # encerra o runner de forma GRACIOSA: para o ciclo e
                # sai rc 0 'shutdown_endpoint', SEM tocar as sentinelas
                # sagradas e SEM armar o kill persistente do dono.
                if (work_root / 'ENCERRAR_RUNNER').exists():
                    stop_flag['stop'] = True
                    stopped['sentinela'] = 'ENCERRAR_RUNNER'
                    return
                await sleep(1)

        # v22x20: --reconcile-only NUNCA arma watch de sentinela nem
        # loop de ciclo - so o drain abaixo e o relatorio.
        async def stake_watch():
            # v22x36f (registroitem 1): valor da entrada pelo
            # painel. O comando assinado grava stake_usd_pendente; aqui a
            # DERIV valida de verdade (proposal de leitura com o novo
            # valor, min/max do servidor) e so entao o valor vira ativo.
            # Rejeitado = reverte p/ o anterior + alerta; NUNCA compra.
            while not stop_flag['stop']:
                try:
                    _, pendente = _stake_config_ler(work_root)
                    if (pendente is not None and session is not None
                            and callable(getattr(session, 'set_stake', None))
                            and callable(getattr(session, 'proposal', None))):
                        try:
                            # so valida com sessao VERIFICADA; senao
                            # tenta de novo na proxima volta (NAO
                            # rejeita um valor bom por sessao ainda
                            # nao verificada).
                            session._verified_transport()
                        except Exception:
                            await asyncio.sleep(20)
                            continue
                        anterior = session.stake
                        if str(anterior) == pendente:
                            _stake_config_gravar(work_root,
                                                 promover=pendente)
                            continue
                        try:
                            session.set_stake(pendente)
                            await session.proposal(symbol='frxEURUSD',
                                                   direction='CALL')
                        except Exception:
                            try:
                                session.set_stake(str(anterior))
                            except Exception:
                                pass
                            _stake_config_gravar(work_root, rejeitar=True)
                            _alerta_stake(work_root,
                                          'valor da entrada recusado na '
                                          'validacao da Deriv: '
                                          + pendente)
                        else:
                            # sucesso: o stake NOVO segue ativo na sessao
                            # e vira o ativo gravado.
                            _stake_config_gravar(work_root,
                                                 promover=pendente)
                            _alerta_stake(work_root,
                                          'valor da entrada atualizado: '
                                          + pendente)
                except Exception as exc:
                    print(json.dumps(dict(stake_watch_error=
                                          type(exc).__name__),
                                     allow_nan=False, sort_keys=True))
                await asyncio.sleep(20)

        async def limit_watch():
            # item 9: limites de perda pelo painel. Tarefa separada (fora do
            # caminho de decisao do ciclo): le o odt-config.json a cada 20 s e
            # valida/promove pendentes. Conta REAL ou duvida = fail-closed.
            while not stop_flag['stop']:
                try:
                    try:
                        real_conta = (
                            getattr(args, 'expected_env', 'demo') == 'real'
                            or real_config.ativo_e_valido(
                                real_config.carregar(work_root)))
                    except Exception:
                        real_conta = True
                    _aplica_limites_pendentes(
                        work_root, risk, real_conta=real_conta,
                        alerta=lambda wr, c: _alerta_stake(
                            wr, c, role='limit_watch'))
                except Exception as exc:
                    print(json.dumps(dict(limit_watch_error=
                                          type(exc).__name__),
                                     allow_nan=False, sort_keys=True))
                await asyncio.sleep(20)

        sentinel_task = (None if getattr(args, 'reconcile_only', False)
                         else asyncio.ensure_future(sentinel_watch()))
        ram_task = asyncio.ensure_future(ram_self_watch())
        stake_task = (None if getattr(args, 'reconcile_only', False)
                      else asyncio.ensure_future(stake_watch()))
        limit_task = (None if getattr(args, 'reconcile_only', False)
                      else asyncio.ensure_future(limit_watch()))
        calendar = calendar_factory()
        # Calendario oficial ECB/FOMC/BEA (gate de entrada): so com factory
        # explicita (producao); sem ela = legado, sem rede.
        official_cal = (official_calendar_factory()
                        if official_calendar_factory is not None else None)
        if getattr(args, 'tokei_fixture_json', None) is not None:
            # v22n teste 2 (decisão registrada): calendario de FIXTURE
            # (gate Tokei de producao, fonte injetada; default OFF).
            calendar = _tokei_fixture_wrap(calendar,
                                           args.tokei_fixture_json)
        # decisão registrada (item A): aquece o calendario FF ANTES da
        # primeira borda (o 1o fetch era lazy e os 1os pares da borda
        # liam None). Teto de tempo; falha so registra calendar_unknown
        # no log e segue, nunca trava a fila (fail-closed do Tokei fica).
        await _aquece_calendario(calendar, log_cycle=log_cycle)
        # Candle fix 1.1.0 (DEMO): registro das velas fechadas por
        # ticks no run (overlay do snapshot; ver _FeedCandlesFallback).
        _candle_fallback_velas = {}
        if feeds_factory is not None:
            feeds = feeds_factory()
        else:
            feeds = {s: ForexPublicFeed(s, duration_s=2100, history_count=100,
                                         extra_symbols=extra_syms_feed)
                     for s in symbols}
        # v22p: aquecimento M1 (opt-in env ODT_FEED_WARMUP; fail-closed,
        # nunca levanta) ANTES do pump — 1o ciclo ja com insumos.
        _warm = await _aquece_feeds(feeds, utc=utc)
        if _warm:
            print(json.dumps(dict(feed_warmup=_warm),
                             allow_nan=False, sort_keys=True))
        # Candle fix 1.1.0 (DEMO): o ciclo le snapshots SEMPRE pelo
        # proxy do overlay; o feed real segue intacto.
        feeds = {s: _FeedCandlesFallback(f, s, _candle_fallback_velas,
                                         log_cycle)
                 for s, f in feeds.items()}
        # Pacote 6 (diagnostico de boot das noticias): so sob
        # ODT_NEWS_BOOT_DIAG=1; OFF = nenhum import nem leitura de disco.
        if os.environ.get('ODT_NEWS_BOOT_DIAG') == '1':
            from engine.ops.news_boot_diag import diagnostico as _nbd
            print(json.dumps(_nbd(), allow_nan=False, sort_keys=True))
        _mercado_fechado_reset()
        pump_diag = {}
        # v22m (decisão registrada; Driver v22m test_11): com
        # --feed-reconnect=on, QUALQUER pump (real ou injetado) roda sob
        # o supervisor de reconexao em processo + keepalive 3/5 —
        # esgotamento sobe e vira rc6 fail-closed, nunca smoke_done/rc0.
        _queda_feed_mono = {'t': None}

        def _log_queda_feed(info):
            # v22w (decisão registrada): cada queda do feed registrada no
            # cycle-log local (o relay Vercel envia quando existir);
            # campos fixos, NUNCA str(exc).
            try:
                _queda_feed_mono['t'] = monotonic()
                log_cycle(approved=False, gate_reason='feed_reconnect',
                          **{k: v for k, v in (info or {}).items()
                             if k in ('attempt', 'episodio', 'error_class',
                                      'phase', 'wait_s', 'close_code',
                                      'close_reason', 'http_status',
                                      'last_pong_rtt_s', 'tick_gap_s',
                                      'pings_enviados',
                                      'pongs_recebidos',
                                      'feed_resubscribe', 'feed_gaps',
                                      'feed_dups_blocked',
                                      'feed_stopped', 'api_ping_enviados',
                                      'api_pong_ok',
                                      'api_ultimo_pong_epoch',
                                      'feed_socket_state',
                                      'feed_idade_pares',
                                      'feed_conn_frames',
                                      'feed_conn_bytes',
                                      'api_error_total',
                                      'api_error_ultimo',
                                      'api_error_msg_ultimo', 'snapshot_retry_total',
                                      'feeds_stop')})
            except Exception:
                pass

        pump_impl = feed_pump
        if getattr(args, 'feed_reconnect', 'off') == 'on':
            def pump_impl(feeds_, stop_, diag=None):
                # v22m2f (decisão registrada): limite de TEMPO TOTAL (default
                # 120s, configuravel) em vez de 3 tentativas — queda real
                # de internet nao cabia em ~7s de backoff. Esgotado o
                # tempo: rc6 e o supervisor relanca como antes (item 2 do
                # drop vale, disparado por tempo).
                # v22w (decisão registrada): --feed-reconnect-infinito =
                # sem teto de tempo/contagem + backoff limitado a 60s +
                # log por queda; sem a flag o comportamento v22m2f
                # (teto 120s) fica byte-identico.
                _infinito = getattr(args, 'feed_reconnect_infinito', False)
                # v22x36f: marca da ultima borda com troca proativa,
                # compartilhada por TODAS as tentativas deste supervisor.
                _borda_estado = {}
                # v22x 9e (Driver 05:02): piso de backoff 5s (acima dos
                # 2,4s que martelaram o reconnect do DRY 05:00), escada
                # 5/10/20/40/60 sem jitter (piso REAL; jitter full
                # sorteava [0,delay] e furava o piso). Cobre os DOIS
                # modos: infinito e o limitado por max_total_s.
                from engine.deriv.reconexao import ReconnectPolicy
                _policy_inf = ReconnectPolicy(
                    base_delay=5.0, max_delay=60.0, max_attempts=0,
                    max_total_s=(None if _infinito else
                                 getattr(args,
                                         'feed_reconnect_max_total_s',
                                         120.0)),
                    jitter='none')
                return _feed_pump_supervised(
                    feeds_, stop_, pump=feed_pump, diag=diag,
                    max_attempts=0,
                    max_total_s=(None if _infinito else
                                 getattr(args,
                                         'feed_reconnect_max_total_s',
                                         120.0)),
                    policy=_policy_inf,
                    on_reconnect=(_log_queda_feed if _infinito else None),
                    # v22x36f (decisão registrada): backoff consciente da
                    # borda M15 no caminho infinito (a reconexao acontece
                    # ANTES da janela de entrada). Legado (nao-infinito)
                    # byte-identico: borda_fn None.
                    borda_fn=(_proxima_borda_epoca if _infinito else None),
                    espera_critica_s=(3.0 if _infinito else None),
                    borda_margem_s=(FEED_BORDA_MARGEM_S
                                    if _infinito else None),
                    dead_escalacao_s=(
                        getattr(args, 'feed_reconnect_dead_escalacao_s',
                                600.0) if _infinito else None),
                    # v22m2f3 (decisão registrada): watchdog de tick por
                    # flag (default OFF; o controlador liga com 10).
                    watchdog_s=getattr(args, 'feed_tick_watchdog_s',
                                       None),
                    par_stale_s=getattr(args, 'feed_par_stale_s', None),
                    # v22x4 (decisão registrada): SEM socket extra de
                    # warmup na reconexao - a fase subscribe do proprio
                    # pump repede candles+ticks na conexao UNICA (menos
                    # pressao de rate limit). O warmup de BOOT
                    # (ODT_FEED_WARMUP, opt-in, em run()) fica.
                    pre_reconnect=None,
                    # v22x4 (decisão registrada): piso do backoff quando a
                    # Deriv limita (fase connect/HTTP 429). Flag
                    # --feed-reconnect-rate-limit-piso-s, default 30s;
                    # 0 desliga (None interno = legado).
                    rate_limit_piso_s=(
                        (lambda _v: _v if _v > 0 else None)(
                            getattr(args,
                                    'feed_reconnect_rate_limit_piso_s',
                                    30.0))),
                    pump_kwargs=dict(ping_interval=(
                                         FEED_PING_INTERVAL_INF_S
                                         if _infinito else
                                         FEED_PING_INTERVAL_S),
                                     ping_timeout=(
                                         FEED_PING_TIMEOUT_INF_S
                                         if _infinito else
                                         FEED_PING_TIMEOUT_S),
                                     # v22x36f (decisão registrada):
                                     # heartbeat de API + troca proativa
                                     # pre-borda no caminho infinito.
                                     api_ping_s=(FEED_API_PING_S
                                                 if _infinito else None),
                                     api_pong_timeout_s=(
                                         FEED_API_PING_S
                                         if _infinito else None),
                                     borda_fn=(_proxima_borda_epoca
                                               if _infinito else None),
                                     reconecta_antes_borda_s=(
                                         FEED_RECONEXAO_PRE_BORDA_S
                                         if _infinito else None),
                                     # Marca persistente da troca
                                     # proativa (UMA por borda mesmo
                                     # entre tentativas do supervisor).
                                     borda_estado=(_borda_estado
                                                   if _infinito else None),
                                     # v22x36zp (decisão registrada):
                                     # pacing da rajada de subscribe em
                                     # LOTES com jitter, so no caminho
                                     # infinito (a cascata da dry2: 50
                                     # envios em 0.01-0.02s e as
                                     # conexoes morriam em 15-70s).
                                     # Legado byte-identico (None).
                                     subscribe_lote=(FEED_SUBSCRIBE_LOTE
                                                     if _infinito else None),
                                     subscribe_lote_s=(FEED_SUBSCRIBE_LOTE_S
                                                       if _infinito else None),
                                     subscribe_jitter_s=(
                                         FEED_SUBSCRIBE_JITTER_S
                                         if _infinito else None),
                                     # f9t: contadores ping/pong no diag
                                     # v22x36b (decisão registrada): no
                                     # caminho INFINITO a conexao e a
                                     # tolerante a pong ausente (tick
                                     # fresco NAO derruba); o caminho
                                     # 3/5 segue com a contadora (pino).
                                     connect=_connect_ipv4_primeiro(
                                         _connect_tolerante(feeds)
                                         if _infinito else
                                         _connect_contando())))
        pump = asyncio.ensure_future(_start_pump(pump_impl, feeds, stop_flag,
                                                 pump_diag))
        # v22x4 (decisão registrada): relay do painel Vercel via Supabase
        # (PC outbound only). DEFAULT OFF: sem ODT_RELAY_ENABLED=1 +
        # envs, relay_loop devolve 'disabled' na hora e a task morre.
        from engine.application.forex_demo_relay import relay_loop as _relay
        relay_task = asyncio.ensure_future(_relay(
            work_root, stop_flag,
            db_path=str(_db_da_conta(
                args.db_path, getattr(args, 'expected_env', 'demo')))))
        # v22x36b (decisão registrada): candles REAIS do feed persistidos
        # no run.sqlite (M1 + agregado M15) para o state.json do
        # launcher alimentar painel/relay sem 'sem dado'. Aditivo;
        # falha NUNCA derruba o run (mesma regra do relay).
        # v22x36zv (decisão registrada): persistencia EM THREAD (db_path)
        # - sqlite fora do event loop; conn principal intocada aqui.
        candles_task = asyncio.ensure_future(
            _candles_persiste_loop(feeds, conn, stop_flag,
                                   db_path=str(_db_da_conta(args.db_path, getattr(args, 'expected_env', 'demo')))))
        pump_state = {'failed': False, 'diag': None}

        def _pump_done(task):
            if task.cancelled():
                return
            exc = task.exception()
            if exc is not None:
                pump_state['failed'] = True
                pump_state['diag'] = (dict(pump_diag) if pump_diag else
                                      dict(exception=type(exc).__name__,
                                           phase='unknown'))
                stop_flag['stop'] = True

        pump.add_done_callback(_pump_done)

        # v22m (Driver v22m aceite 18:52, hash 68b43901; decisão registrada):
        # com --feed-reconnect on, queda da SESSAO no meio do ciclo =
        # reauth (_session_reconnect) + gate de reconciliacao
        # (_post_reconnect_gate) ANTES do ciclo seguinte, SEM retentar a
        # ordem/ciclo que caiu. Divergencia = pausa + alerta
        # (manual_review), NUNCA ordem nova. Flag OFF = legado
        # byte-identico (nada disto existe no caminho).
        _reconnect_on = (getattr(args, 'feed_reconnect', 'off') == 'on')

        def _pump_falhou():
            # Driver v22m (test_11): NAO depende do timing da
            # done_callback — checa a task do pump diretamente.
            if pump_state['failed']:
                return True
            try:
                return (pump.done() and not pump.cancelled()
                        and pump.exception() is not None)
            except asyncio.CancelledError:
                return False

        def _emit_feed_pump_failed():
            refusals.record(reason='feed_pump_failed')
            try:
                log_cycle(approved=False, gate_reason='feed_pump_failed',
                          feed_diag=pump_state['diag'])
            except Exception:
                pass
            return _emit('feed_pump_failed', orders_sent=orders_sent,
                         refusals={'total': refusals.total()},
                         feed_diag=pump_state['diag'],
                         startup_drain=drain_report)

        def _v20_smoke_done():
            # Driver v22m (test_11; decisão registrada): esgotadas as 3
            # tentativas do pump = fail-closed rc6, NUNCA smoke_done/rc0.
            if _reconnect_on and _pump_falhou():
                return _emit_feed_pump_failed()
            return _emit('v20_smoke_done', orders_sent=0)

        async def _reconecta_e_concilia():
            # Driver v22m (test_10): 'ok' = ciclo seguinte liberado SEM
            # retentar o que caiu; 'diverged'/'failed' = pausa + alerta
            # (quem chama desvia p/ manual_review). Esgotamento do
            # reconnect sobe a excecao original (fail-closed de hoje).
            await _session_reconnect(session, sleep=sleep)
            diag = {}
            res = await _post_reconnect_gate(conn, session, diag=diag,
                                               simbolos_ativos=symbols)
            if res != 'ok':
                refusals.record(reason='reconnect_diverged')
                log_cycle(approved=False,
                          gate_reason='reconnect_diverged',
                          feed_diag=diag)
            return res

        # FEED_TICK (opt-in --feed-tick-log): observador somente-leitura do
        # snapshot; NAO muda pump, ordens nem risco (emenda roteiro v14).
        tick_watch = (asyncio.ensure_future(_feed_tick_watch(
            feeds, work_root, stop_flag, monotonic=monotonic, utc=utc,
            sleep=sleep, diag=pump_diag)) if args.feed_tick_log else None)
        # v22x37h (decisão registrada): retrato periodico do feed (log-only), so
        # no caminho infinito (real); testes com sleep falso nao o criam.
        diag_periodico = (asyncio.ensure_future(_feed_diag_periodico(
            feeds, stop_flag, monotonic=monotonic, sleep=sleep,
            log_cycle=log_cycle, diag=pump_diag))
            if getattr(args, 'feed_reconnect_infinito', False) else None)
        # TOKEN_PROBE (opt-in --token-probe-s; v22m2f8, decisão registrada):
        # sonda de validade do token; so leitura, zero toque no fluxo.
        _tps = getattr(args, 'token_probe_s', None)
        token_probe = (asyncio.ensure_future(_token_probe(
            session, work_root, stop_flag, monotonic=monotonic, utc=utc,
            sleep=sleep, interval_s=_tps, diag=pump_diag))
            if _tps is not None else None)
        # READONLY_KEEPALIVE (opt-in --readonly-keepalive-s; v22x36zs,
        # decisão registrada): keepalive de API leve no readonly; so
        # leitura, zero toque no fluxo. Sem a flag = desligado
        # (byte-identico).
        _rks = getattr(args, 'readonly_keepalive_s', None)
        readonly_keepalive = (asyncio.ensure_future(_readonly_keepalive(
            session, work_root, stop_flag, monotonic=monotonic, utc=utc,
            sleep=sleep, interval_s=_rks))
            if _rks is not None else None)
        # TELEMETRIA (opt-in --telemetria-s; v22x36zu, o dono
        # 04:54): lag do event loop + CPU do processo a cada N s em
        # telemetria.jsonl; so leitura. Sem a flag = desligado.
        _tls = getattr(args, 'telemetria_s', None)
        telemetria = (asyncio.ensure_future(_telemetria_loop_cpu(
            work_root, stop_flag, monotonic=monotonic, utc=utc,
            sleep=sleep, interval_s=_tls))
            if _tls is not None else None)

        def _feed_pub(**fields):
            # v22m2c (decisão registrada): eventos CYCLE aditivos no MESMO
            # feed-ticks.jsonl (uma linha por evento, abre/grava/flush/
            # fecha como o FEED_TICK). O controlador de queda usa para
            # cortar FORA ou DENTRO da coleta e provar o ciclo seguinte.
            # Opt-in junto com --feed-tick-log; zero toque no fluxo.
            if not args.feed_tick_log:
                return
            with open(work_root / 'feed-ticks.jsonl', 'a',
                      encoding='utf-8') as out:
                out.write(json.dumps(dict(
                    type='CYCLE', run_id=os.environ.get('ODT_RUN_ID', ''),
                    pid=os.getpid(), emitted_epoch=utc(), **fields),
                    allow_nan=False, sort_keys=True) + '\n')
                out.flush()

        # v22n wiring (decisão registrada): atras de --clock-sync (OFF no
        # legado; ON no perfil do ensaio). Zero efeito com a flag OFF.
        relogio = None
        if args.clock_sync:
            async def _medidor_tempo():
                raw, _rid = await session._time_message()
                return json.loads(raw).get('time')
            _off0 = None
            for _s in symbols:
                _f = feeds.get(_s) if feeds else None
                if _f is None:
                    continue
                try:
                    _v = _f.snapshot(utc(), monotonic())
                except Exception:
                    continue
                _o = _v.get('server_offset_s')
                if type(_o) in (int, float):
                    _off0 = float(_o)
                    break
            relogio = _RelogioDeriv(_medidor_tempo, utc=utc,
                                    monotonic=monotonic,
                                    offset_inicial=_off0)
        # Bordas do ciclo e janelas E-55/E-5s no relogio corrigido;
        # deadlines seguem monotonic/utc locais (como sempre).
        utc_borda = relogio.utc_corrigido if relogio is not None else utc

        # Opt-in ODT_RECONCILIA_UNKNOWN (decisão registrada): 1 passada, so se
        # houver unknown; desligado = nao faz nada (byte-identico).
        _tarefas_unknown = []
        # So na conta DEMO: em leitura REAL (real_somente_leitura) o banco e a
        # sessao sao trocados logo depois, entao nao reconcilia nem agenda.
        if not getattr(args, 'real_somente_leitura', False):
            await _reconcilia_unknowns_startup(
                conn=conn, session=session, ref=ref, now_ms=now_ms,
                symbols=symbols, log_cycle=log_cycle, sleep=sleep,
                tarefas=_tarefas_unknown)
            # Boot-reconcile (ordem do dono 14:24:37): intents pendentes
            # (contract_id NULL) reconciliadas pela Deriv read-only —
            # sem isso a linha legada ATIVA bloqueava o par para sempre.
            await _reconcilia_boot_intents_pendentes(
                conn=conn, session=session, now_ms=now_ms,
                log_cycle=log_cycle)
        # issue 70 fatia 2b launcher (condicao do dono 20:32): exclusoes
        # ativas visiveis no log de ciclo do boot (par + motivo + hora do
        # proprio registro). So leitura do argv; o universo ja veio
        # reduzido de _runner_symbols.
        _excl_boot = sorted(
            s.strip()
            for s in (getattr(args, 'excluir_symbols', None) or '')
            .split(',') if s.strip())
        if _excl_boot:
            log_cycle(gate_reason='par_bloqueado_manual_review',
                      result='universo_reduzido',
                      excluidos=sorted(_excl_boot))
        _cura_runner = None
        if not getattr(args, 'real_somente_leitura', False):
            _cura_logados = set()
            _cura_falhas = {}
            _fab = _cura_session_factory_demo(args)
            if _fab is not None:
                def _cura_log(**kw):
                    try:
                        log_cycle(gate_reason='invalid_settlement_cura_sessao', **kw)
                    except Exception:
                        pass
                _cura_manager = CureSessionManager(
                    _fab, monotonic=monotonic,
                    uso_compra_60s=(lambda: session.envios_recentes(60.0)
                                    if hasattr(session, 'envios_recentes') else 0),
                    log=_cura_log)
            async def _cura_uma_vez(conn=conn, ref=ref):
                if _cura_manager is None:
                    return
                await run_cure(
                    conn, _cura_manager, account_ref_fn=lambda: ref,
                    stake_kw_fn=lambda cid: stake_kw(conn, cid),
                    log_cycle=log_cycle, ja_logados=_cura_logados,
                    falhas=_cura_falhas, timeout_s=2.0,
                    now_s=now_ms() / 1000)
            if _cura_manager is not None:
                _cura_runner = CureRunner(_cura_uma_vez)
        drain_report = await _drain_unsettled_contracts(
            conn=conn, session=session, ref=ref, risk=risk, work_root=work_root,
            utc=utc, now_ms=now_ms, sleep=sleep, stop_flag=stop_flag,
            refusals=refusals, log_cycle=log_cycle,
            code_hash=args.code_hash or '0' * 40, symbols=symbols,
            conta=_conta_args(args))
        if _cura_runner is not None:
            try:
                await run_cure(
                    conn, _cura_manager, account_ref_fn=lambda: ref,
                    stake_kw_fn=lambda cid: stake_kw(conn, cid),
                    log_cycle=log_cycle, ja_logados=_cura_logados,
                    falhas=_cura_falhas, timeout_s=2.0,
                    now_s=now_ms() / 1000, total_timeout_s=3.0)
            except Exception as _cura_exc:
                import logging
                logging.getLogger(__name__).debug(
                    'invalid_settlement_cura_boot_erro erro_tipo=%s',
                    type(_cura_exc).__name__)
        # ACK do espelho: linhas da outbox sem ACK (restart no meio) sao
        # reconciliadas antes do primeiro ciclo.
        _ack_espelhos(conn, work_root, conta=_conta_args(args),
                      code_hash=args.code_hash or '0' * 40,
                      extra_symbols=(frozenset(
                          x for x in (symbols or ()) if x not in PAIRS) or None))
        if getattr(args, 'reconcile_only', False):
            # v22x20 (decisão registrada): reconcilia e encerra SEM ciclo;
            # rc 0 so com exposicao zerada (tudo settled ou nada
            # pendente); qualquer nao-settled = rc 3 (revisao manual).
            print(json.dumps(dict(
                status='reconcile_only',
                exposicao_zerada=all(e['result'] == 'settled'
                                     for e in drain_report),
                drain=drain_report), allow_nan=False, sort_keys=True))
            await _cancela_tarefas(_tarefas_unknown)
            return (0 if all(e['result'] == 'settled' for e in drain_report)
                    else 3)
        if _drain_boot_bloqueado(drain_report):
            # Achado 3 do Driver na v13: manual_review_unknown e falhas
            # BLOQUEIAM novas analises/ordens (exit 3 / recusa do ciclo),
            # como diz o roteiro. Nada de LLM, proposta ou ordem ate um
            # humano reconciliar o contrato anterior.
            for entry in drain_report:
                if entry['result'] != 'settled':
                    log_cycle(approved=False, gate_reason='startup_drain_blocked',
                              result=entry['result'])
            await _cancela_tarefas(_tarefas_unknown)
            if any(e['result'] == 'failed' for e in drain_report):
                return _emit('startup_drain_failed', orders_sent=0,
                             refusals={'total': refusals.total()},
                             startup_drain=drain_report)
            return _emit('manual_review_unknown', orders_sent=0,
                         orders_unknown=0, startup_drain=drain_report)

        # v22x37zh (decisão registrada): terminado o drain em leitura REAL, a
        # sessao volta SOZINHA para DEMO (reconecta na conta demo, sem
        # restart). Nada REAL fica aberto; compra REAL segue exigindo clique.
        if getattr(args, 'real_somente_leitura', False):
            _pin_d = getattr(args, 'pin_demo', None)
            if not isinstance(_pin_d, str) or not _pin_d:
                log_cycle(gate_reason='session_failed_config')
                return _emit('session_failed', orders_sent=0)
            try:
                try:
                    await session.close()
                except Exception:
                    pass
                args.real_somente_leitura = False
                args.pin = _pin_d
                args.expected_env = 'demo'
                try:
                    (work_root / 'real-leitura.json').unlink(missing_ok=True)
                except OSError:
                    pass
                _novo = _real_session_factory(args)
                if args.expected_env != 'demo':
                    log_cycle(gate_reason='session_failed_config')
                    return _emit('session_failed', orders_sent=0)
                # troca in-place (mesmo objeto, mesmo tipo: tasks que seguram
                # a sessao e checagens de tipo seguem validas)
                session.__dict__.clear()
                session.__dict__.update(_novo.__dict__)
                auth = await session.connect_and_verify()
                if auth.get('environment') != 'demo' or auth.get('verified') is not True:
                    log_cycle(gate_reason='session_failed_auth')
                    return _emit('session_failed', orders_sent=0)
                _bal1 = await session.balance()
                _saldo_json('grava_boot', work_root, _bal1,
                            environment='demo')
            except Exception as _exc_sf:
                log_cycle(gate_reason=_causa_session_failed(_exc_sf))
                return _emit('session_failed', orders_sent=0)
            # banco DEMO (o REAL fica aberto: o loop de candles o segura)
            conn_real_leitura = conn
            conn = _abre_conn_runner(args.db_path)
            _recupera_avisos_payout_demo(conn, _log_aviso_payout_demo)
            # candles: o loop foi iniciado com o db REAL; reinicia no db DEMO
            # (a conta que segue rodando). Falha nunca derruba o run.
            try:
                candles_task.cancel()
                candles_task = asyncio.ensure_future(
                    _candles_persiste_loop(
                        feeds, conn, stop_flag,
                        db_path=str(_db_da_conta(args.db_path, 'demo'))))
            except Exception:
                pass
            local_key = _derive_local_key(args.pin)
            ref = 'dot-' + hmac.new(local_key, ('deriv:demo:' + args.pin).encode(),
                                    hashlib.sha256).hexdigest()[:32]
            risk = RiskManager(RiskLimits(), journal_conn=conn,
                               intent_conn=conn, scope=ref,
                               forex_cfg=_forex_cfg_boot())
            risk.forex_cfg = _forex_cfg_com_ativos(risk.forex_cfg, work_root)
            _conta_par = ('DEMO'
                          if (auth.get('account_type') == 'demo')
                          else None)
            _demo96_paralelo = _perfil_demo96_ativo(args, _conta_par)
            log_cycle(gate_reason='real_leitura_fim_volta_demo', result='ok')

        # v17 (registro:53, achado 1): gate de REABERTURA — emitido PELO
        # runner reaberto DEPOIS de autenticar DEMO, carregar memoria/ops/
        # contexto e concluir o drain, ANTES de analisar/despachar qualquer
        # ordem. O controlador so compara/para depois desta linha (STOP no
        # primeiro poll com DB antigo no disco NAO prova carga).
        if getattr(args, 'e4_reopen_ready', False):
            ops_count = _ops_count(work_root, 'DEMO')
            risk_rows = conn.execute(
                'SELECT account_binding,control_session_id,session_start_ms'
                ' FROM forex_risk_sessions ORDER BY account_binding').fetchall()
            ready = dict(
                type='E4_REOPEN_READY',
                run_id=os.environ.get('ODT_RUN_ID'), pid=os.getpid(),
                ts_epoch=utc(), account='DEMO',
                memory_enabled=e4_mem_on, memory_version=e4_mem_ver,
                memory_preexisting=bool(e4_mem_pre),
                memory_sha256=e4_mem_sha,
                ops_mirror_count=ops_count,
                risk_sessions=[
                    dict(account_binding=str(r[0]),
                         control_session_id=str(r[1]), session_start_ms=r[2])
                    for r in risk_rows],
                startup_drain_settled=all(
                    type(e) is dict and e.get('result') == 'settled'
                    for e in drain_report),
                startup_drain_count=len(drain_report))
            print(json.dumps(ready, allow_nan=False, sort_keys=True))

        # Ressalva do Driver (v15): LLM so e tocado DEPOIS do startup-drain
        # resolvido — reconciliar contrato anterior nao gasta chave nem ping.
        llm = llm_factory(args)
        llm_holder['llm'] = llm
        try:
            # v22x4 hotfix 9b (Driver 02:45): a Groq em JSON mode
            # exige a palavra json no prompt - a sonda menciona.
            await llm.complete(system='ping', user='ping json', model=args.llm_model)
        except Exception as _ping_exc:
            # v22x4 (decisão registrada): LLM fora NUNCA derruba o runner -
            # o ping vira sonda: falhou, registra o motivo (CLASSE do
            # erro apenas; str(exc) pode carregar URL com segredo) e
            # segue. Cada voto abstem com model_unavailable na borda
            # (base.py) e o robo continua.
            _prov = getattr(_ping_exc, 'provider', None)
            _mod = getattr(_ping_exc, 'model', None)
            print(json.dumps(dict(
                type='LLM_UNAVAILABLE_STARTUP',
                run_id=os.environ.get('ODT_RUN_ID'), pid=os.getpid(),
                ts_epoch=utc(), account='DEMO',
                error_class=type(_ping_exc).__name__,
                provider=_prov if type(_prov) is str else None,
                model=_mod if type(_mod) is str else None),
                allow_nan=False, sort_keys=True))

        # v22x36zv (decisão registrada): aquece o cache em disco do stooq_fng
        # (24h) EM THREAD no boot - a leitura sincrona do ciclo
        # (_decision_details/_atlas_ajuste_consolidado, que roda no
        # loop) passa a bater no cache quente. A funcao e fail-closed
        # (erro = None), nunca derruba o boot.
        # v22x36zz (decisão registrada): stooq_fng FORA do caminho da borda -
        # refresh em BACKGROUND a cada 15min (1a rodada imediata); o
        # boot NAO espera e a borda le SOMENTE cache (somente_cache).
        # A leitura no loop (:risk_on_score no atlas) usa fetch_nulo.
        _stooq_task = None
        _warmup_boot_task = None
        # v22x37j (decisão registrada): pre-carga de pandas/pandas_ta/fusos em
        # THREAD no boot, so no perfil universo 25 (evita o lag de 7-11 s
        # no 1o ciclo). Task guardada p/ o shutdown.
        _preaquece_task = None
        _rodizio_task = None
        _saude_task = asyncio.ensure_future(_saude_runner_loop(
            work_root, feeds, stop_flag, monotonic=monotonic))
        _semente_task = asyncio.ensure_future(
            _dxy_semente_fundo(work_root, stop_flag))
        _cot_task = asyncio.ensure_future(
            _cot_refresco_loop(work_root, stop_flag))
        if (getattr(args, 'universo_forex_25', False)
                and _demo96_paralelo
                and os.environ.get('ODT_SONDA_PAYOUT_ROD') == '1'):
            _sonda_fab = None
            if os.environ.get('ODT_SONDA_SESSAO_PROPRIA') == '1':
                try:
                    _sonda_fab = _sonda_session_factory_demo(args)
                except Exception:
                    _sonda_fab = None
            _rodizio_task = asyncio.ensure_future(_rodizio_payout_loop(
                session, feeds, symbols, stop_flag, utc=utc,
                monotonic=monotonic, sleep=sleep,
                comprando=lambda: _comprando, work_root=work_root,
                log_cycle=log_cycle, sonda_factory=_sonda_fab,
                contrato_aberto=(
                    (lambda: _conta_contratos_abertos(conn) > 0)
                    if os.environ.get('ODT_SONDA_PAUSA_CONTRATO') == '1'
                    else None)))
        if getattr(args, 'universo_forex_25', False):
            _preaquece_task = asyncio.ensure_future(
                _preaquece_imports(work_root, utc=utc))
        if (os.environ.get('ODT_STOOQ_FNG') or '') == '1':
            _rodada_stooq = {}
            _stooq_task = asyncio.ensure_future(
                _stooq_fng_refresco_loop(work_root, stop_flag,
                                         rodada=_rodada_stooq))
            # v22x37c (decisão registrada): o boot ESPERA a 1a rodada do
            # refresh escrever o cache (teto 45s) - sem isso a 1a
            # borda apos o boot lia o cache vazio e o atlas caia
            # neutro (usd_flat). A leitura da espera usa fetch_nulo
            # (somente cache, nunca rede); teto estourado = segue
            # neutro (fail-closed, mesmo destino de antes).
            try:
                from engine.data.stooq_fng import (
                    risk_on_score as _risk_on_score_boot)
                _t0_stooq = monotonic()
                while monotonic() - _t0_stooq < 45:
                    if (type(stop_flag) is dict
                            and stop_flag.get('stop')):
                        break
                    _sc_boot = await asyncio.to_thread(
                        _risk_on_score_boot, work_root,
                        fetch_fn=_fetch_nulo)
                    if type(_sc_boot) in (int, float):
                        break
                    if _rodada_stooq.get('ok'):
                        # 1a rodada terminou sem score: fonte morta ou sem
                        # dado; segue neutro, sem esperar o teto de 45s.
                        break
                    await sleep(0.5)
            except Exception:
                pass

        # v22x36zx (decisão registrada): pre-aquecimento OBRIGATORIO dos
        # caches diarios de aprendizado (base-study + azathoth-hist)
        # no boot - o cache e chaveado por data GMT e a 1a borda com
        # cache frio recalcula por par dentro da janela. Flags OFF =
        # no-op (cada funcao retorna). Sequencial, fetch async +
        # compute em thread (zw): o loop segue livre. Fail-closed.
        _warmup_dia = None
        if ((os.environ.get('ODT_GRAFICO') or '') == '1'
                or (os.environ.get('ODT_APRENDIZADO_NUMERICO') or '')
                == '1'):
            # v22x37a (decisão registrada): warm-up PARALELO (teto 4) em
            # BACKGROUND - o boot NAO espera o aquecimento pra liberar
            # a borda (dry 9883762b: 7min37s de boot sequencial; um
            # atraso >~9min perdia a borda). Par sem cache segue com
            # priors neutros (o teto de preparo por par na borda ja
            # cobre cache frio). A virada GMT re-aquece awaited no
            # topo do loop, entre bordas.
            _warmup_boot_task = asyncio.ensure_future(
                _caches_aprendizado_warmup(
                    work_root, symbols, monotonic=monotonic,
                    stop_flag=stop_flag, max_paralelo=4))
            _warmup_dia = time.strftime('%Y-%m-%d', time.gmtime())

        def broker_status(symbol):
            try:
                return _snapshot_available(feeds[symbol].snapshot(utc(), monotonic()))
            except Exception:
                return None

        def market_states():
            # 'closed'/'open'/'divergent'/None por agenda verificada (v15).
            states = set()
            for s in symbols:
                try:
                    states.add(feeds[s].market_status(utc()))
                except Exception:
                    states.add(None)
            return states

        # v22p: slot preenchido pelo prefetch async do ciclo; o provider
        # segue sync (contrato do orchestrator) e devolve None ate a
        # 1a coleta valida (fail-closed = comportamento do stub).
        _atlas_slot = {'ctx': None, 'mono': None}
        # v22x36f grafico H1 (decisão registrada): slot de velas H1 read-only.
        _h1_slot = {'candles': None, 'mono': None, 'symbol': None}
        # v22x36f estudo de base (decisão registrada): slot do cache
        # diario do estudo M15 longo (recalculo 1x/dia por par).
        _estudo_slot = {'mono': None, 'symbol': None}
        # v22x36f Azathoth longo (decisão registrada, fila 13:48): slot do
        # cache diario do historico M1 ~2 semanas para o MC.
        _azathoth_slot = {'mono': None, 'symbol': None}

        def usd_context_provider():
            ctx = _atlas_slot.get('ctx')
            return ctx if type(ctx) is dict else None

        def _decision_details(collected, selection=None, memory_used=None):
            # Votos dos 11: o envelope cobre todos os AGENT_IDS (ausente =
            # 'unavailable'); records so tem quem respondeu.
            votes = {}
            envelope = collected.get('envelope')
            entries = getattr(envelope, 'agents', None) if envelope is not None else None
            if entries:
                for e in entries:
                    conf = e.confidence
                    votes[e.id] = dict(status=e.status, action=e.action,
                                       confidence=None if conf is None else float(conf),
                                       reason_code=e.reason_code)
            else:
                for aid, rec in sorted(collected['records'].items()):
                    conf = rec.get('confidence')
                    votes[aid] = dict(status=rec.get('status'), action=rec.get('action'),
                                      confidence=None if conf is None else float(conf),
                                      reason_code=rec.get('reason_code'))
            # v20 (registro:10 + decisão registrada): a razao PRIMARIA do
            # record bruto NUNCA e sobrescrita por 'stale' do envelope no
            # registro — com envelope, o motivo vem do record (quando ha) e
            # o received_mono bruto vai junto (auditoria pre-envelope).
            raw_records = collected.get('records') or {}
            if entries and raw_records:
                for eid, v in votes.items():
                    rec = raw_records.get(eid)
                    if type(rec) is dict and rec.get('reason_code'):
                        v['reason_code'] = rec['reason_code']
            received = collected.get('received_mono')
            if type(received) is dict:
                details_mono = {k: (round(v, 3) if type(v) in (int, float) else None)
                                for k, v in received.items()}
            votes = _e4_mark_memory_usage(votes, memory_used)
            details = {'votes': votes}
            if type(collected.get('memory_summaries')) is dict:
                details['memory_summaries'] = collected['memory_summaries']
            if type(collected.get('received_mono')) is dict:
                details['received_mono'] = details_mono
            readings = collected.get('role_readings')
            if type(readings) is dict:
                details['tokei'] = readings.get('entry_timer')
                # v22w (assistente item 5): Atlas LIGADO — ajuste real
                # pos-direcao consolidada registrado no ciclo.
                details['atlas'] = _atlas_aplicado(
                    readings,
                    ajuste=_atlas_ajuste_consolidado(
                        collected.get('records'),
                        getattr(selection, 'result', None),
                        (role_inputs or {}).get('usd_context')
                        if type(role_inputs) is dict else None,
                        symbol,
                        # v22x36f item 7 (decisão registrada): forca por moeda
                        # para pares sem USD (slot aditivo, flag
                        # ODT_ATLAS_MOEDAS; ausente = legado).
                        currency_context=_atlas_slot.get('moedas'),
                        work_root=work_root,
                        max_age_s=(role_inputs or {}).get('max_age_s', 120)
                        if type(role_inputs) is dict else 120,
                        utc=utc))
            if selection is not None:
                details['margin'] = str(selection.margin)
                details['scores'] = {a: str(s) for a, s in selection.scores}
                details['quorum'] = selection.quorum_count
                # v22x37zz28o: quorum direcional real (votos CALL/PUT dos
                # 8 votantes) e o limiar da regra ativa; 'quorum' acima
                # segue a contagem legada de presencas.
                details['quorum_dir'] = _quorum_dir_telemetria(
                    collected.get('records'))
                _q5 = os.environ.get('ODT_QUORUM_5DE8') == '1'
                details['quorum_limiar_dir'] = 5 if _q5 else 7
                details['quorum_regra'] = '5de8' if _q5 else 'legado'
            # Pacote 6: so log, atras de ODT_WARMING_UP_ESTADO=1 (OFF = nada).
            if os.environ.get('ODT_WARMING_UP_ESTADO') == '1':
                from engine.ops.warming_up import estado as _wu
                _wu_e = _wu(feeds.get(symbol), symbol, time.time(),
                            time.monotonic())
                if _wu_e:
                    details['warming_up'] = _wu_e
            return details

        # v22n f8: no perfil do ensaio de recursos o teto e o
        # --max-minutes-ensaio (61..180); legado usa --max-minutes.
        _teto_min = (args.max_minutes_ensaio
                     if getattr(args, 'ensaio_recursos', False)
                     and getattr(args, 'max_minutes_ensaio', None) is not None
                     else args.max_minutes)
        deadline = monotonic() + _teto_min * 60
        # v22x36h (decisão registrada): ancora T-90s com a flag do
        # universo 25 - a janela da borda abre em T-90s e o candle de
        # referencia do voto passa a ser o de T-120 (o gate de preco
        # E-5s segue intacto). Sem a flag: janela E-60 legada,
        # byte-identica.
        _janela_entrada = (90 if getattr(args, 'universo_forex_25', False)
                           else ENTRY_WINDOW_S)
        _candle_alvo_s = (120 if getattr(args, 'universo_forex_25', False)
                          else 60)
        if getattr(args, 'v20_smoke', False):
            # v22c (decisão registrada, substitui 08:26:59; registro:52):
            # o smoke e iniciado ~70s ANTES da janela de coleta (60s
            # antes da proxima borda de 15min); se faltar mais que isso,
            # timeout = tempo ate a janela + 90s, TETO de 17min. Sem
            # ordem em qualquer cenario; 1 ciclo completo.
            _ate_janela = max(0.0, (math.floor(utc_borda() / DURATION_S)
                              + 1) * DURATION_S - _janela_entrada
                              - utc_borda())
            _smoke_timeout = min(_ate_janela + 90.0, 17.0 * 60.0)
            # v22m2c (decisão registrada): com --smoke-boundaries N>1 o teto
            # estica N-1 grades (15min cada) — o run precisa viver as N
            # bordas. N=1: a formula pinada ACIMA fica intacta.
            if args.smoke_boundaries > 1:
                _smoke_timeout = min(
                    _ate_janela + 90.0
                    + (args.smoke_boundaries - 1) * DURATION_S,
                    17.0 * 60.0
                    + (args.smoke_boundaries - 1) * 15.0 * 60.0)
            _borda_ref = math.floor(utc_borda() / DURATION_S)

            def _v20_smoke_pronto():
                # v22m2c: True imediato no modo pinado (N<=1); com N>1 so
                # depois de cruzar N bordas da grade desde o inicio.
                if args.smoke_boundaries <= 1:
                    return True
                return (math.floor(utc_borda() / DURATION_S) - _borda_ref
                        >= args.smoke_boundaries)
            # v22d (registro:41): teto de 17min DE VERDADE — um
            # --max-minutes maior NAO vence o teto no modo smoke.
            deadline = monotonic() + _smoke_timeout
        feed_fail_windows = 0
        # v22g (Driver 11:24): UM skip por ciclo — bordas ja puladas
        # (candle_close_unconfirmed / collection_deadline_missed) NAO
        # sao retentadas no modo live/ensaio.
        # v22x36zj: tasks de settlement paralelas (um contrato cada) e
        # seus desfechos. Vazias fora do modo paralelo.
        _settle_tasks = []
        _settle_desfechos = []
        _entries_puladas = set()
        _despacho = {'pronto': False}
        _borda_stats = {'encerradas_teto': 0, 'reentradas': {}}
        # Candle fix 1.1.0 (DEMO): bordas que fecharam vela por ticks
        # (fallback do close atrasado) — contagem vai em cada log de
        # fallback para leitura por borda no painel.
        _candle_fallback_bordas = set()
        orders_sent = 0
        _run_contract_ids = set()
        # v22x36zj: total de compras do run (perfil paralelo compra
        # em toda borda; no serial equivale a orders_sent final).
        _compras_borda = 0
        orders_unknown = 0
        winner_conf = None
        outcome = 'no_signal_documented'
        _ultima_borda_mono = monotonic()
        _motivo_fim_emitido = False
        _deadline_atingido = False
        _aguardou_settle = False
        _seg_borda_no_prazo = None
        _t_espera_ini = None
        _seg_aguardando = None
        # v22m (Driver v22m test_10): divergencia do gate pos-reconnect
        # ENCERRA o run (manual_review) — o break do seam sai do for de
        # simbolos; esta guarda encerra o while na mesma iteracao.
        _divergencia_reconnect = False
        # v22k (decisão registrada): detector de relogio PARADO, nao teto
        # absoluto (o runner de producao roda dias). Com o relogio
        # andando o loop segue; parado, sai como se o deadline
        # tivesse expirado. Uma chamada de monotonic por iteracao.
        _guarda = _RelogioParado()
        try:
            # v22x37b: binds p/ as closures do run (ex.:
            # _decision_details); o pipeline escreve via nonlocal
            role_inputs = None
            symbol = None
            # 3B item 1 (Quadro 16:15): flag do multi-par - leitura
            # estrita (engine/ops/flags_update1.ligada): ausente =
            # default do build (LIGADO), '0' = rollback serial
            # byte-identico (o golden prova), valor estranho = OFF
            # (fail-closed).
            from engine.ops.flags_update1 import ligada as _ligada_u1
            _multi_par_ativo = _ligada_u1('ODT_MULTI_PAR')
            # cap de COLETAS da borda: 2 serial (rollback legado) /
            # universo inteiro no multi. Sem teto numerico de compras
            # por janela (requisito da versao final): a politica
            # (multi_par_politica.seleciona) usa o universo como
            # default e o cap de coletas acompanha, senao ele viraria
            # o teto de compras. Timing gates (E-8/E-5), empilhar mesma direcao,
            # perna repetida e protecoes configuradas seguem.
            _cap_coletas_borda = MAX_PARES_BORDA if _multi_par_ativo else 2
            async def _pipeline_pares():
                """v22x37b (decisão registrada): pipeline da borda inteiro
                (ranking de pares) como UMA task. O driver espera com
                asyncio.wait ate E-8s; pendente, cancela (compra em voo
                NUNCA) e o FALLBACK_FORCADO despacha pos-loop. Corpo do
                while VERBATIM (contrato congelado pina indentacao e os
                7 returns literais do smoke). Definida antes do while
                externo: a closure le as variaveis do ciclo em tempo de
                chamada. Retorna None no fim normal da fila."""
                nonlocal traded, outcome, feed_down, orders_sent
                nonlocal orders_unknown, winner_conf, decisao_fim
                nonlocal decisao_t0, coleta_t0, coleta_fim, anchor_mono
                nonlocal _coletas_borda, _compras_borda, _sondas_borda
                nonlocal _divergencia_reconnect, _ja, _jc, _jd, _t, _
                nonlocal _idx_borda, _fallback_este, _fallback_pendente
                nonlocal _comprando, _conta_nq
                nonlocal role_inputs, symbol
                def _pk_atual_3b():
                    # 3B etapa 3a: captura por nome (try/except) - so o que esta
                    # vinculado nesta iteracao entra no pacote; o tail le via
                    # _pk.get() (mesma semantica de leitura do inline).
                    _d = {}
                    try:
                        _d['_c'] = _c
                    except NameError:
                        pass
                    try:
                        _d['_conta_nq'] = _conta_nq
                    except NameError:
                        pass
                    try:
                        _d['_decisao_ts'] = _decisao_ts
                    except NameError:
                        pass
                    try:
                        _d['_demo96_sem_veto'] = _demo96_sem_veto
                    except NameError:
                        pass
                    try:
                        _d['_desempate_motivo'] = _desempate_motivo
                    except NameError:
                        pass
                    try:
                        _d['_fallback_este'] = _fallback_este
                    except NameError:
                        pass
                    try:
                        _d['_og'] = _og
                    except NameError:
                        pass
                    try:
                        _d['_override_log'] = _override_log
                    except NameError:
                        pass
                    try:
                        _d['_override_piso'] = _override_piso
                    except NameError:
                        pass
                    try:
                        _d['_quorum_forcado_lado'] = _quorum_forcado_lado
                    except NameError:
                        pass
                    try:
                        _d['_quote_s'] = _quote_s
                    except NameError:
                        pass
                    try:
                        _d['anchor_candle'] = anchor_candle
                    except NameError:
                        pass
                    try:
                        _d['anchor_mono'] = anchor_mono
                    except NameError:
                        pass
                    try:
                        _d['anchor_utc'] = anchor_utc
                    except NameError:
                        pass
                    try:
                        _d['collected'] = collected
                    except NameError:
                        pass
                    try:
                        _d['contexts'] = contexts
                    except NameError:
                        pass
                    try:
                        _d['cycle_id'] = cycle_id
                    except NameError:
                        pass
                    try:
                        _d['direction'] = direction
                    except NameError:
                        pass
                    try:
                        _d['mem_used'] = mem_used
                    except NameError:
                        pass
                    try:
                        _d['ratio'] = ratio
                    except NameError:
                        pass
                    try:
                        _d['role_inputs'] = role_inputs
                    except NameError:
                        pass
                    try:
                        _d['selection'] = selection
                    except NameError:
                        pass
                    try:
                        _d['symbol'] = symbol
                    except NameError:
                        pass
                    return _d

                _spin = (SpinStakeDemo(caminho=work_root / 'stake_diverge_consecutivas.json',
                                       aviso=lambda _t: print(_t, file=sys.stderr))
                         if getattr(args, 'expected_env', 'demo') != 'real' else None)

                async def _tail_compra_borda(_pk=None, *, conf_3b=None, fase=None):
                    nonlocal _, _comprando, _compras_borda, _t, orders_sent, orders_unknown, outcome, traded, winner_conf
                    if _pk is None:
                        _pk = _pk_atual_3b()
                    _c = _pk.get('_c')
                    _conta_nq = _pk.get('_conta_nq')
                    _decisao_ts = _pk.get('_decisao_ts')
                    _demo96_sem_veto = _pk.get('_demo96_sem_veto')
                    _desempate_motivo = _pk.get('_desempate_motivo')
                    _fallback_este = _pk.get('_fallback_este')
                    _og = _pk.get('_og')
                    _override_log = _pk.get('_override_log')
                    _override_piso = _pk.get('_override_piso')
                    _quorum_forcado_lado = _pk.get('_quorum_forcado_lado')
                    _quote_s = _pk.get('_quote_s')
                    anchor_candle = _pk.get('anchor_candle')
                    anchor_mono = _pk.get('anchor_mono')
                    anchor_utc = _pk.get('anchor_utc')
                    collected = _pk.get('collected')
                    contexts = _pk.get('contexts')
                    cycle_id = _pk.get('cycle_id')
                    direction = _pk.get('direction')
                    mem_used = _pk.get('mem_used')
                    ratio = _pk.get('ratio')
                    role_inputs = _pk.get('role_inputs')
                    selection = _pk.get('selection')
                    _multi_3b = bool((_pk or {}).get('multi_3b'))
                    symbol = _pk.get('symbol')
                    if stop_flag['stop']:
                        return 'stop_borda'
                    # Sessao de compra morta reconecta ANTES da espera
                    # do tail: na reserva (E-3,7) o reconnect comia a
                    # janela da evidencia (final_timing_invalid em
                    # campo). Gate divergente = sem reserva nesta
                    # borda, fail-closed.
                    if _reconnect_on:
                        _sa_pre = getattr(session, 'socket_aberto', None)
                        if (callable(_sa_pre) and not _sa_pre()
                                and entry_s - utc() > 10):
                            _gate_pre, _parou_pre = await _await_com_stop(
                                _reconecta_serializado(), stop_flag)
                            if _parou_pre:
                                return 'stop_borda'
                            if _gate_pre != 'ok':
                                return 'retry_borda'
                            log_cycle(
                                symbol=symbol, direction=direction,
                                **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                approved=False,
                                gate_reason='pre_reserva_reconnect_ok',
                                cycle_id=cycle_id)
                    # Selecao valida e nao vazia numa borda ainda nao
                    # processada nem cancelada: o dispatch terminou e o
                    # timer E-8 nao cancela mais (liga sem await no meio).
                    if (selection and symbol and direction
                            and entry_s not in _entries_puladas
                            and not _e8['cancelou']):
                        _despacho['pronto'] = True
                    # Intent freshness at dispatch is <2s, so the reservation
                    # must happen inside the final 1.5s before entry.
                    # v22k (decisão registrada): idem, relogio parado.
                    _guarda_espera = _RelogioParado()
                    while not stop_flag['stop']:
                        _agora = utc()
                        if (_agora >= entry_s - (1.5 if fase is None else 3.7)
                                or _guarda_espera.passo(_agora)):
                            break
                        await sleep(0.25)
                    if stop_flag['stop']:
                        outcome = 'stopped_by_owner'
                        return 'stop_borda'
                    # v22x36c (decisão registrada): trava de janela - a
                    # decisao SO vale registrada ate poucos segundos
                    # da borda (+-5s); fora disso, entrada tardia =
                    # bug: descarta ANTES do persist/BUY e loga.
                    # v22x36c fix (Driver 18:33): medida no relogio
                    # CORRIGIDO (utc_borda) - a regra e contra a borda
                    # do SERVIDOR Deriv; entry_s ja e nessa escala
                    # (5161). Com utc() cru a janela ficava deslocada
                    # pelo offset PC<->Deriv.
                    _agora_decisao = utc_borda()
                    if (not _fallback_este
                            and not _decisao_dentro_da_janela(_agora_decisao, entry_s)):
                        refusals.record(reason='fora_janela_borda')
                        log_cycle(
                            symbol=symbol, direction=direction,
                            **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                            approved=False,
                            gate_reason='fora_janela_borda',
                            decisao_epoch=int(_agora_decisao),
                            borda_epoch=int(entry_s),
                            atraso_s=round(_agora_decisao - entry_s, 3),
                            tolerancia_s=JANELA_BORDA_TOLERANCIA_S,
                            **_override_log)
                        # Decisao da borda consumida/descartada: sem
                        # recoleta do mesmo par/cycle_id (v22x3).
                        _entries_puladas.add(entry_s)
                        return 'retry_borda'
                    # Item 6 (aprovacao do dono): payout ligado na
                    # confianca exigida, ponta a ponta, SO na DEMO (REAL
                    # intocado). Tighten-only: so recusa, nunca libera.
                    # conf ausente = sem gate (padrao raiden: sem dados
                    # NUNCA bloqueia). Toda recusa loga conf + exigida
                    # (medicao de impacto pedida pelo dono).
                    _lig6, _err6 = le_flag_item6()
                    if _err6 is not None:
                        log_cycle(symbol=symbol, direction=direction,
                                  **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                  approved=True,
                                  gate_reason='item6_flag_invalida',
                                  erro=_err6)
                    _conf6 = (None if conf_3b is None
                              else conf_3b.get('confianca_bruta'))
                    if (_lig6
                            and getattr(args, 'expected_env', 'demo') != 'real'
                            and type(_conf6) in (int, float)
                            and not isinstance(_conf6, bool)):
                        _ratio6 = (None if ratio is None
                                   or isinstance(ratio, bool)
                                   or type(ratio) not in (int, float, Decimal)
                                   else float(ratio))
                        try:
                            _exig6 = confianca_exigida(
                                _ratio6, piso=float(MIN_PAYOUT_TOTAL))
                        except Exception as _exc6:
                            log_cycle(symbol=symbol, direction=direction,
                                      **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                      approved=True,
                                      gate_reason='item6_exigida_erro',
                                      erro=type(_exc6).__name__)
                        else:
                            if float(_conf6) < _exig6:
                                refusals.record(
                                    reason='payout_conf_insuficiente')
                                log_cycle(symbol=symbol, direction=direction,
                                          **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                          approved=False,
                                          gate_reason='payout_conf_insuficiente',
                                          payout=_ratio6,
                                          confidence=float(_conf6),
                                          confianca_exigida=_exig6,
                                          **(_override_log or {}))
                                _entries_puladas.add(entry_s)
                                return 'retry_borda'
                    elif (_lig6
                            and getattr(args, 'expected_env', 'demo') != 'real'):
                        # ajuste do dono: conf ausente segue SEM
                        # gate (padrao raiden), mas NUNCA em silencio -
                        # evento payout_conf_ausente pra medir a cobertura
                        # da confianca 3B.
                        log_cycle(symbol=symbol, direction=direction,
                                  **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                  approved=True,
                                  gate_reason='payout_conf_ausente',
                                  payout=(None if ratio is None
                                          or isinstance(ratio, bool)
                                          or type(ratio) not in (int, float, Decimal)
                                          else float(ratio)),
                                  **(_override_log or {}))

                    stake_decisao = risk.forex_cfg.stake_usd

                    now = now_ms()
                    sid, did = _persist_decision(
                        conn, symbol=symbol, direction=direction,
                        payout=float(ratio), epoch=now // 1000, now_ms=now,
                        quorum=('nao' if _quorum_forcado_lado else 'sim'),
                        desempate=_desempate_motivo,
                        stake_usd=stake_decisao, collected=collected)
                    scope = _scope(symbol, now, did, sid)
                    if (conf_3b is not None
                            and conf_3b.get('confianca_bruta') is not None):
                        # Item B lote 1: livro da confianca bruta da
                        # selecao 3B (fora da tx da compra; falha NUNCA
                        # afeta o ciclo - padrao medidor de acerto).
                        _grava_confianca_borda_3b(
                            conn, proposal_id=conf_3b['proposal_id'],
                            decision_id=did, symbol=conf_3b['symbol'],
                            direction=conf_3b['direction'],
                            confianca_bruta=conf_3b['confianca_bruta'],
                            decided_epoch=conf_3b['decided_epoch'])
                    stamps = _stamps(collected['records'], now,
                                     received_mono=collected.get('received_mono'),
                                     mono_anchor=monotonic(),
                                     # v22d (registro:19 achado 4):
                                     # validade do handoff do ciclo ate
                                     # E+5s (borda planejada + tolerancia
                                     # do dispatch); as_of nunca reescrito.
                                     candle_expires_ms=entry_s * 1000 + 5000)
                    bound_records = {a: dict(r, scope=dict(scope))
                                     for a, r in collected['records'].items()}
                    def evidence_args(now_ms_fixo=None):
                        # v22x18 (decisão registrada): o guard do kernel
                        # captura now_ms UMA vez e passa aqui - nunca
                        # duas leituras do relogio (corrida de 1ms).
                        _nms = now_ms_fixo if now_ms_fixo is not None else now_ms()
                        return dict(decision_id=did, scope=dict(scope),
                                    # v22x4 hotfix 9b (Driver 03:18):
                                    # entrada forcada demo96 atravessa
                                    # o binder SO com prova DEMO da API
                                    # + lado declarado (o binder confere
                                    # reasons da linha persistida).
                                    forced_quorum_demo96=(
                                        dict(conta=_conta_nq,
                                             lado=_quorum_forcado_lado)
                                        if _quorum_forcado_lado else None),
                                    records=dict(bound_records),
                                    received_mono=dict(collected['received_mono']),
                                    now_mono=monotonic(), source_stamps=stamps,
                                    role_inputs=dict(events=role_inputs['events'],
                                                     broker_market_open=role_inputs['broker_market_open'],
                                                     usd_context=role_inputs['usd_context'],
                                                     max_age_s=120),
                                    official_gate=_og(),
                                    vol_gate=_raiden_vol_gate_leitura(
                                        contexts, work_root, extra_syms,
                                        feeds=feeds),
                                    tokei_factor=_tokei_fator_leitura(work_root, extra_syms),
                                    now_ms=_nms, entry_ms=entry_s * 1000,
                                    candle_asof_ms=_candle_asof_ms(feeds, symbol, now_ms),
                                    # v22c (registro:28): revalidacao
                                    # pre-reserva/dispatch usa a MESMA
                                    # ancora do ciclo.
                                    cycle_anchor_mono=anchor_mono,
                                    # v22d (contrato ): contexto de
                                    # ciclo VINCULADO a evidencia.
                                    cycle_context=dict(
                                        cycle_id=cycle_id,
                                        current_cycle_id=cycle_id,
                                        anchor_candle_close_epoch=anchor_candle,
                                        planned_entry_ms=entry_s * 1000,
                                        anchor_mono=anchor_mono,
                                        boundary_mono=anchor_mono
                                        + (entry_s - anchor_utc),
                                        vote_cycle_ids={
                                            r: cycle_id
                                            for r, v in collected['records'].items()
                                            if type(v) is dict and v.get('status')
                                            == 'available'}))
                    # Revalidacao da reserva (ressalva do Driver na opcao B):
                    # canal<=60s, tick<=60s, fechamento real<=120s, sem
                    # replay/futuro; selecao/indicadores acima usam o MESMO
                    # estado do feed validado aqui (contextos leem o batch
                    # deste mesmo snapshot no mesmo instante do ciclo).
                    view = feeds[symbol].snapshot(utc(), monotonic())
                    if not _snapshot_available(view):
                        refusals.record(reason='broker_snapshot_stale')
                        log_cycle(symbol=symbol, direction=direction,
                                  **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                  approved=True,
                                  gate_reason='broker_snapshot_stale',
                                  **_broker_stamps(view))
                        _entries_puladas.add(entry_s)
                        return 'retry_borda'
                    _cur_rs = _candle_close_epoch(view)
                    _rolou_rs = _cycle_candle_rolled(anchor_candle, _cur_rs)
                    _tol_rs = (_candle_roll_tolerado_reserva(
                        anchor_candle, _cur_rs, utc_borda(), entry_s,
                        decisao_ts=_decisao_ts)
                        if _rolou_rs else None)
                    if _tol_rs is not None:
                        _marca_ciclo['tolerancia_1_candle'] = 'sim'
                        _marca_ciclo['candle_idade_s'] = _tol_rs
                    if _tol_rs is None and _rolou_rs:
                        # v22c (decisão registrada): gate de candle atual na
                        # RESERVA — virada descarta o ciclo, sem reserva.
                        refusals.record(reason='cycle_candle_rolled')
                        log_cycle(symbol=symbol, direction=direction,
                                  **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                  approved=True,
                                  gate_reason='cycle_candle_rolled',
                                  **_broker_stamps(view))
                        _entries_puladas.add(entry_s)
                        return 'retry_borda'
                    # Ordem do dono: validar exposição antes de reservar; falha fecha.
                    if fase is None and _exp_moeda.le_flag_exposicao_moeda():
                        try:
                            _permitido_exp, _motivo_exp = _exp_moeda.verifica_exposicao_moeda(
                                _db_da_conta(args.db_path,
                                             getattr(args, 'expected_env', 'demo')),
                                _conta_args(args), symbol, direction)
                        except Exception as _exp_exc:
                            refusals.record(reason='exposicao_moeda_erro')
                            log_cycle(symbol=symbol, direction=direction,
                                      **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                      approved=True,
                                      gate_reason='exposicao_moeda_erro',
                                      **_diag_exc(_exp_exc))
                            _marca_decisao_abortada(conn, did,
                                                    'exposicao_moeda_erro')
                            _comprando = False
                            _entries_puladas.add(entry_s)
                            return 'retry_borda'
                        if not _permitido_exp:
                            refusals.record(reason='exposicao_moeda')
                            log_cycle(symbol=symbol, direction=direction,
                                      **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                      approved=True,
                                      gate_reason='exposicao_moeda')
                            _marca_decisao_abortada(conn, did,
                                                    'exposicao_moeda')
                            _comprando = False
                            _entries_puladas.add(entry_s)
                            return 'retry_borda'
                    # Ordem 09:42 09/12: margem de envio contra o FIM
                    # do episodio — faltando < _MARGEM_ENVIO_EPISODIO_S
                    # NAO cria intent (o dispatch sai NA borda; com a
                    # borda encostada no fim do episodio o runner sai
                    # sem despachar e a intent vira orfa sem buy →
                    # audit terminal_sem_prova). Decisao abortada com
                    # motivo na propria linha; ciclo segue.
                    if _episodio_sem_margem_envio(deadline, monotonic()):
                        refusals.record(reason='episodio_sem_margem_envio')
                        log_cycle(symbol=symbol, direction=direction,
                                  **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                  approved=True,
                                  gate_reason='episodio_sem_margem_envio')
                        _marca_decisao_abortada(conn, did,
                                                'episodio_sem_margem_envio')
                        _entries_puladas.add(entry_s)
                        return 'retry_borda'
                    _res_t0 = monotonic()
                    # v22x37d (decisão registrada): a partir da reserva a task
                    # fica protegida do teto E-8 (mesma regra da compra
                    # em voo); a reserva que passar de E-2 desiste pelo
                    # gate de frescor que ja existe.
                    _comprando = True
                    async def _tentar_reserva():
                        if fase is None:
                            _res = await prepare_demo_reservation(
                                enabled=True, conn=conn, quote_port=session, risk=risk,
                                evidence_provider=evidence_args, local_key=local_key,
                                persistent_risk=True,
                                min_payout_total=(Decimal('1')
                                                  if (_override_piso
                                                      or _demo96_sem_veto)
                                                  else MIN_PAYOUT_TOTAL),
                                extra_symbols=extra_syms,
                                forex_symbols=_forex_reserva)
                            return (_res, None, None)
                        def _exposicao_fases():
                            if not _exp_moeda.le_flag_exposicao_moeda():
                                return (True, None)
                            return _exp_moeda.verifica_exposicao_moeda(
                                _db_da_conta(args.db_path,
                                             getattr(args, 'expected_env', 'demo')),
                                _conta_args(args), symbol, direction, True)
                        _rm_local = await reservar_em_fases(
                            fase['fases'], fase['idx'],
                            quote=lambda: prepare_quote_multi(
                                conn=conn, quote_port=session, risk=risk,
                                evidence_provider=evidence_args,
                                extra_symbols=extra_syms,
                                forex_symbols=_forex_reserva),
                            gate=fase['gate'],
                            exposicao=_exposicao_fases,
                            reserva=lambda _cot: reserve_from_quote_multi(
                                conn=conn, quote_port=session, risk=risk,
                                evidence_provider=evidence_args,
                                local_key=local_key, cotacao=_cot,
                                min_payout_total=(Decimal('1')
                                                  if (_override_piso
                                                      or _demo96_sem_veto)
                                                  else MIN_PAYOUT_TOTAL),
                                extra_symbols=extra_syms,
                                forex_symbols=_forex_reserva))
                        if _rm_local[0] != 'ok':
                            _rz = ('exposicao_moeda' if _rm_local[0] == 'exposicao'
                                   else re.sub(r'[^a-z_]', '_',
                                               str(_rm_local[1]).lower())[:60])
                            return (None, _rm_local, _rz)
                        return (_rm_local[2], _rm_local, None)
                    async def _reconectar_reserva():
                        _gate, _parou = await _await_com_stop(
                            _reconecta_serializado(), stop_flag)
                        return 'stop' if _parou else _gate
                    try:
                        if _reconnect_on:
                            result, _rm, _bloqueio_rz = await _reserva_com_reconnect(
                                _tentar_reserva,
                                reconectar=_reconectar_reserva,
                                socket_aberto=None,
                                log=lambda _motivo: log_cycle(
                                    symbol=symbol, direction=direction,
                                    **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                    approved=False, gate_reason=_motivo,
                                    cycle_id=cycle_id))
                        else:
                            result, _rm, _bloqueio_rz = await _tentar_reserva()
                        if _bloqueio_rz is not None:
                            refusals.record(reason=_bloqueio_rz)
                            log_cycle(symbol=symbol, direction=direction,
                                      **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                      approved=False, gate_reason=_bloqueio_rz,
                                      cycle_id=cycle_id)
                            _marca_decisao_abortada(conn, did, _bloqueio_rz)
                            fase['fases'].registra(fase['idx'], bloqueio=_bloqueio_rz)
                            _comprando = False
                            return 'retry_borda'
                    except Exception as _res_exc:
                        refusals.record(reason='reservation_refused')
                        # v22x4 hotfix 9b (Driver 03:17, decisão registrada):
                        # a excecao NAO e mais engolida - classe + codigo
                        # + frames na linha do gate.
                        log_cycle(symbol=symbol, direction=direction, **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}), approved=True,
                                  gate_reason='reservation_refused',
                                  **_diag_exc(_res_exc))
                        # v22x4 hotfix 9b (Driver 03:17): decisao
                        # aprovada SEM ordem vira ABORTADA com motivo
                        # (a reserva nem chegou a tentar despacho).
                        _marca_decisao_abortada(conn, did,
                                                'reservation_refused')
                        _comprando = False
                        _entries_puladas.add(entry_s)
                        return 'retry_borda'
                    # v22x37a: reserva medida no breakdown por etapa
                    # (aditivo dentro de timing_etapas_s).
                    _fases['reserva_s'] = round(monotonic() - _res_t0, 3)
                    if result.get('status') != 'local_intent_reserved_no_dispatch':
                        refusals.record(reason='reservation_refused')
                        _marca_decisao_abortada(conn, did,
                                                'reservation_refused')
                        _comprando = False
                        _entries_puladas.add(entry_s)
                        return 'retry_borda'
                    if fase is not None:
                        fase['fases'].registra(
                            fase['idx'], did=did, ctx=result.get('risk_context'),
                            recebido_mono=_rm[3]['recebido_mono'])
                    traded = True
                    if _fallback_este:
                        log_cycle(symbol=symbol, direction=direction,
                                  **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                  approved=True,
                                  gate_reason='FALLBACK_FORCADO',
                                  fallback_origem=_fb_origem,
                                  fallback_gatilho=_fallback_gatilho_log(
                                      _pipe_cancelado,
                                      antecipado=_fb_antecipado[
                                          'disparou']),
                                  **({'quorum_forcado': 'sim',
                                      'desempate': (_aprovados_borda
                                                    .get(symbol) or {})
                                      .get('desempate')}
                                     if ((_aprovados_borda.get(symbol)
                                          or {}).get('quorum_forcado'))
                                     else {}),
                                  cycle_id=cycle_id,
                                  quote_s=_quote_s,
                                  reserva_s=_fases.get('reserva_s'),
                                  decisao_ts=round(_decisao_ts, 3),
                                  decisao_antes_borda_s=round(
                                      entry_s - _decisao_ts, 3))
                    confs = [float(r['confidence']) for r in collected['records'].values()
                             if r.get('status') == 'available' and r.get('action') == direction
                             and r.get('confidence') is not None]
                    winner_conf = sum(confs) / len(confs) if confs else None
                    log_cycle(symbol=symbol, direction=direction, approved=True,
                              confidence=winner_conf,
                              signal={'id': sid, 'epoch': now // 1000},
                              **dict(_decision_details(collected, selection, memory_used=mem_used),
                                     **({'quorum_forcado': 'sim',
                                         'desempate': _desempate_motivo}
                                        if _quorum_forcado_lado else {})))
                    # v22w (decisão registrada): par candidato ausente que NAO
                    # e o operado = aviso no log e segue com os disponiveis;
                    # o operado ausente continua bloqueando (esta sempre
                    # no universo carregado).
                    _faltam_pares = sorted(set(PAIRS) - set(symbols or ()))
                    if _faltam_pares:
                        log_cycle(approved=False, gate_reason='warning',
                                  warning='risk_scope_partial_pairs',
                                  missing_pairs=_faltam_pares)
                    # v22w (decisão registrada): erro na camada de risco/sessao
                    # NUNCA mata o processo: traceback completo no log
                    # local (envio a Vercel quando o relay existir), a
                    # borda e pulada e o runner segue na proxima. A reserva
                    # desta borda expira sem ordem (frescor <2s), NUNCA
                    # rearmada; gates da camada de seguranca (kill/PARAR
                    # TUDO) nao passam por este except.
                    try:
                        # v22x36f (DRY 1149): reutiliza o risk context DA
                        # RESERVA desta borda (prepare ja o carrega com
                        # persistent_risk=True). O recarregamento por
                        # borda rodava DDL + PRAGMA synchronous=FULL +
                        # leituras DENTRO da janela de frescor de 2s da
                        # intent (fresh_exact_intent_required na virada
                        # 11:59:59-12:00 -> decisao aprovada + intent
                        # pendente -> banco_sujo no audit). A funcao e
                        # 'explicit startup only' por contrato; o
                        # fallback cobre reservas sem contexto (legado).
                        ctx = result.get('risk_context')
                        if ctx is None:
                            ctx = load_or_create_risk_context(
                                conn, pair_scopes={s: ref + ':' + _scope_ns(s) + ':' + s
                                                   for s in symbols},
                                now_ms=now_ms(), extra_symbols=extra_syms,
                                forex_symbols=_forex_reserva)
                        intent = conn.execute(
                            'SELECT scope,proposal_id,decision_id FROM order_intents'
                            ' WHERE decision_id=?', (did,)).fetchone()
                        row = conn.execute(
                            'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
                            'd.duration_s,d.approved,d.stake FROM decisions d'
                            ' JOIN signals s ON s.id=d.signal_id WHERE d.id=?', (did,)).fetchone()
                        binding = snapshot_reserved_demo_intent(
                            conn, context=ctx, symbol=symbol, decision_row=row,
                            proposal_id=intent[1], now_ms=now_ms(),
                            stake_usd=stake_decisao,
                            extra_symbols=extra_syms,
                            forex_symbols=_forex_reserva)
                        ws, guard = session._verified_transport()
                        session_guard = lambda account, sock=None: account == ref and guard(account, sock)
                        boundary = StopWriteBoundary()
                        holder['boundary'] = boundary
                        holder['ctx'] = ctx
                        # v22x36f (registroitem 1): teto do
                        # buy = stake ativo do odt-config (default '1').
                        # Benigno por desenho: o buy preenche ao ask da
                        # proposta (ja validada), price e so o teto.
                        if getattr(args, 'expected_env', 'demo') != 'real':
                            _stake_atual = str(stake_decisao)
                        else:
                            _stake_atual, _ = _stake_config_ler(work_root)
                        # Item 15 (ordem registrada 03/12): streak de 3
                        # perdas consecutivas = metade do stake ate a
                        # ULTIMA das janelas (1h, 5 edges); NUNCA
                        # aumenta; piso US$0,35 com stake_piso_minimo no
                        # journal. Flag ODT_FLAG_STREAK_STAKE default
                        # DESLIGADA (excecao explicita no framework);
                        # invalida = recusa o episodio. DEMO only: no
                        # REAL quem valida o stake e o guard.
                        if getattr(args, 'expected_env', 'demo') != 'real':
                            try:
                                _lig15 = streak_stake.le_flag_streak_stake()
                            except ValueError as _e15:
                                refusals.record(reason=str(_e15))
                                log_cycle(symbol=symbol, direction=direction,
                                          **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                          approved=True,
                                          gate_reason=str(_e15))
                                _marca_decisao_abortada(conn, did, str(_e15))
                                return 'retry_borda'
                            if _lig15:
                                _stake_atual = streak_stake.aplica(
                                    conn, _stake_atual, agora=utc(),
                                    log=log_cycle, symbol=symbol)
                                # Bloco DEMO (expected_env != real): streak que muda o
                                # stake depois do persist recusa o ciclo (fail-closed).
                                # Intencional ate o desenho do REAL: no REAL este bloco
                                # nao roda; quem valida o stake la e o guard.
                                if not _stake_igual_decisao(_stake_atual, stake_decisao):
                                    refusals.record(reason='streak_stake_diverge')
                                    log_cycle(symbol=symbol, direction=direction,
                                              **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                              approved=True,
                                              gate_reason='streak_stake_diverge')
                                    try:
                                        persist_demo_corte_no_buy(
                                            conn, binding=binding, context=ctx, now_ms=now_ms(),
                                            extra_symbols=extra_syms, forex_symbols=_forex_reserva)
                                    except Exception as exc:
                                        print(f'streak_stake_diverge: intent nao fechada ({type(exc).__name__})', file=sys.stderr)
                                    _marca_decisao_abortada(conn, did, 'streak_stake_diverge')
                                    if _spin.recusa():
                                        log_cycle(symbol=symbol, direction=direction, **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}), approved=True,
                                                  gate_reason=MOTIVO_PARADA_STAKE)
                                        if not grava_halt_stake(work_root, contagem=_spin.contagem) and not (work_root / 'HALT_SISTEMA').exists():
                                            print('stake_spin: HALT_SISTEMA nao gravado', file=sys.stderr)
                                        stopped['sentinela'] = 'HALT_SISTEMA'
                                        stopped['ack'] = None
                                        stop_flag['stop'] = True
                                    return 'retry_borda'
                                _spin.ciclo_bom()
                        # v22x36g (assistente): REAL ligado => o guard
                        # valida ANTES de cada buy (limite atingido ou
                        # qualquer erro PARA o REAL: sem buy) e o price
                        # do kernel e o stake validado da config REAL.
                        _real_params = None
                        if getattr(args, 'expected_env', 'demo') == 'real':
                            # v22x37zc: sem clique na sessao atual = sem buy
                            if not RealExecutor(root=work_root).clique_na_sessao():
                                refusals.record(reason='real_sem_clique_na_sessao')
                                log_cycle(symbol=symbol, direction=direction,
                                          **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                          approved=True,
                                          gate_reason='real_sem_clique_na_sessao')
                                _marca_decisao_abortada(conn, did,
                                                        'real_sem_clique_na_sessao')
                                return 'retry_borda'
                            # item 4 (registro): REAL seletivo por
                            # confianca (real_conf_min); ausente = sem filtro.
                            _ok_conf, _mot_conf = real_config.confianca_permite_real(
                                winner_conf, root=work_root)
                            if not _ok_conf:
                                refusals.record(reason=_mot_conf)
                                log_cycle(symbol=symbol, direction=direction,
                                          **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                          approved=True, gate_reason=_mot_conf,
                                          confidence=winner_conf,
                                          cycle_id=cycle_id)
                                _marca_decisao_abortada(conn, did, _mot_conf)
                                return 'retry_borda'
                            try:
                                _real_params = RealExecutor(root=work_root).guard_compra(
                                    perda_hoje=_perda_real_hoje(conn, ref),
                                    # v22x37zf: _stake_atual e str; o guard exige
                                    # numero (antes: sempre 'stake_operacao_diverge')
                                    stake_operacao=float(_stake_atual),
                                    conta_real_existe=True)
                            except Exception:
                                refusals.record(reason='real_guard_blocked')
                                log_cycle(symbol=symbol, direction=direction,
                                          **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                          approved=True,
                                          gate_reason='real_guard_blocked',
                                          traceback=traceback.format_exc())
                                _marca_decisao_abortada(conn, did,
                                                        'real_guard_blocked')
                                return 'retry_borda'
                        _buy_request_id = secrets.randbelow(2 ** 52) + 1
                        kernel = create_demo_dispatch_kernel(
                            enabled=True, conn=conn, binding=binding, context=ctx, risk=risk,
                            boundary=boundary, ws=ws, evidence_provider=evidence_args,
                            session_guard=session_guard, utc_ms=now_ms,
                            request_id=_buy_request_id,
                            extra_symbols=extra_syms,
                            forex_symbols=_forex_reserva,
                            price=(float(_real_params['stake'])
                                   if _real_params is not None
                                   else float(stake_decisao)),
                            # v22d (contrato ): cycle_id CONFIAVEL fixado
                            # no kernel para ESTE intent exato.
                            cycle_id=cycle_id,
                            corte_ms=_corte_dispatch_ms(
                                _corte_dispatch_epoch()))
                    except Exception:
                        refusals.record(reason='risk_session_edge_error')
                        try:
                            log_cycle(symbol=symbol, direction=direction,
                                      **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                      approved=True,
                                      gate_reason='risk_session_edge_error',
                                      traceback=traceback.format_exc())
                        except Exception:
                            pass
                        # fix (c) (decisão registrada): a reserva desta
                        # decisao NAO fica orfa - a excecao deste try e
                        # sempre anterior a qualquer frame BUY (o buy so
                        # sai com o kernel criado abaixo), entao a
                        # intent desta decisao vira resolved_no_buy pela
                        # MESMA transicao exata do corte da variante. Se
                        # o fechamento falhar, segue o fail-closed de
                        # sempre: intent pendente -> audit sujo -> HALT.
                        # Nunca retry de buy, nunca ordem nova.
                        _rc_orfa = _resolve_intent_orfa_sem_compra(
                            conn, decision_id=did, now_ms=now_ms(),
                            pair_scopes={s: ref + ':' + _scope_ns(s) + ':' + s
                                         for s in symbols},
                            extra_symbols=extra_syms,
                            forex_symbols=_forex_reserva,
                            risk_context=holder.get('ctx'))
                        if _rc_orfa == 'falha':
                            print('risk_session_edge_error: intent nao'
                                  ' fechada', file=sys.stderr)
                        # v22x36f: mesma marca da reserva recusada -
                        # decisao aprovada SEM despacho fica ABORTADA
                        # com motivo (diagnoso).
                        _marca_decisao_abortada(conn, did,
                                                'risk_session_edge_error')
                        return 'retry_borda'
                    # v22k (decisão registrada): idem, relogio parado.
                    _guarda_espera = _RelogioParado()
                    while not stop_flag['stop']:
                        _agora = utc()
                        if (_agora >= entry_s
                                or _guarda_espera.passo(_agora)):
                            break
                        await sleep(0.25)
                    if stop_flag['stop']:
                        outcome = 'stopped_by_owner'
                        return 'stop_borda'
                    if fase is not None:
                        await fase['fases'].b_inicio(fase['idx'])
                    # Achado 4 do Driver na v13 -> OPCAO B (caminho escolhido
                    # nas instrucoes do Driver em 2026-11-20): o binder mede o
                    # RECEBIMENTO do canal de candles
                    # (idade ~3s aqui gracas ao refresh pre-entry E-3); a
                    # revalidacao explicita do dispatch exige canal<=60s,
                    # tick<=60s e fechamento real<=120s (ressalva do Driver),
                    # com rejeicao de replay/futuro no _snapshot_available e
                    # carimbos separados no log. Design A provado impossivel:
                    # reserva<E, dispatch>=E, intent<2s e fechamento<=60s nao
                    # se fecham juntos para nenhum instante real.
                    view = feeds[symbol].snapshot(utc(), monotonic())
                    if not _snapshot_available(view):
                        refusals.record(reason='broker_snapshot_stale')
                        log_cycle(symbol=symbol, direction=direction,
                                  **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                  approved=True,
                                  gate_reason='broker_snapshot_stale',
                                  **_broker_stamps(view))
                        outcome = 'manual_review_unknown'
                        return 'stop_borda'
                    # v22c (decisão registrada, opcao B; Driver
                    # 08:27:10): gate de candle por ancora NAO se aplica no
                    # dispatch (a borda E de 900s coincide com virada de
                    # candle por desenho). O handoff reserva->dispatch e
                    # amarrado ao cycle_id: (a) o dispatch e deste ciclo
                    # (binding/intent ja amarrados ao did deste ciclo);
                    # (b) dentro da tolerancia da borda planejada (+5s);
                    # (c) votos deste ciclo, validados pela vote_is_fresh
                    # com a BORDA como referencia (nao o relogio atrasado).
                    from engine.agents.directional_contract import (
                        vote_is_fresh)
                    boundary_mono = anchor_mono + (entry_s - anchor_utc)
                    votos_do_ciclo = all(
                        vote_is_fresh(rv, boundary_mono, anchor_mono)
                        for rv in collected['received_mono'].values()
                        if type(rv) in (int, float)
                        and not isinstance(rv, bool))
                    atraso_s = utc() - entry_s
                    if not (0 <= atraso_s <= 5) or not votos_do_ciclo:
                        refusals.record(reason='dispatch_window_missed')
                        log_cycle(symbol=symbol, direction=direction,
                                  **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                  approved=True,
                                  gate_reason='dispatch_window_missed',
                                  cycle_id=cycle_id, atraso_s=atraso_s,
                                  **_broker_stamps(view))
                        outcome = 'manual_review_unknown'
                        return 'stop_borda'
                    # hotfix 3 (decisão registrada): pausa NORMAL e sentinelas
                    # do DONO no caminho de compra do episodio EM CURSO.
                    # Antes: PAUSA_NORMAL so era lida no launcher
                    # PRE-spawn e as sentinelas so no watch de 1 s -
                    # episodio spawnado antes da pausa COMPRAVA na borda
                    # (EURNZD 14:45 BRT 30/11, pausa assinada 14:33).
                    # Gate unico e incondicional antes do
                    # dispatch_validated: cobre quorum, fallback e
                    # forcado (todos convergem aqui). Sem os arquivos o
                    # fluxo segue byte-identico. Settlement de contrato
                    # aberto NAO e tocado (o stop completo segue com o
                    # sentinel_watch, dono do _owner_stop).
                    _motivo = _motivo_pausa_gate(work_root)
                    if _motivo is not None:
                        refusals.record(reason=_motivo)
                        # hotfix 4 (causa PROVADA 15:15 BRT): now_ms e
                        # FUNCAO neste escopo - sem () o _time rejeita,
                        # a resolucao falhava e a reserva ficava orfa
                        # (pausa_normal_sem_resolucao + HALT).
                        if not _resolve_corte_sem_compra(
                                conn, binding=binding, ctx=ctx,
                                now_ms=now_ms(), extra_syms=extra_syms,
                                forex_syms=_forex_reserva):
                            log_cycle(symbol=symbol, direction=direction,
                                      approved=False,
                                      gate_reason=_motivo + '_sem_resolucao',
                                      cycle_id=cycle_id,
                                      **_broker_stamps(view))
                            outcome = 'manual_review_unknown'
                            return 'stop_borda'
                        log_cycle(symbol=symbol, direction=direction,
                                  approved=False, gate_reason=_motivo,
                                  cycle_id=cycle_id,
                                  **_broker_stamps(view))
                        _marca_decisao_abortada(conn, did, _motivo)
                        _entries_puladas.add(entry_s)
                        _sent = _parada_solicitada(work_root)
                        if _sent is not None:
                            outcome = 'stopped_by_owner'
                            return 'stop_borda'
                        return 'retry_borda'
                    # Opcao A (ordem 09/12, corrida terminal_sem_prova):
                    # RE-CHECK da margem de envio DEPOIS do corte e
                    # ANTES do buy — entre a reserva e o dispatch o
                    # episodio pode ter encostado no fim (<
                    # _MARGEM_ENVIO_EPISODIO_S). Comprar aqui deixaria
                    # a prova fora do episodio; NAO comprar e NAO
                    # resolver deixaria a intent orfa. Saida unica:
                    # descartar a intent SEM ordem pelo caminho do
                    # corte e abortar a decisao com motivo na linha;
                    # o ciclo segue.
                    _recheck_t0 = monotonic()
                    _sem_margem_buy = _episodio_sem_margem_envio(
                        deadline, _recheck_t0)
                    _recheck_buy_ms = round(
                        (monotonic() - _recheck_t0) * 1000)
                    if _sem_margem_buy:
                        refusals.record(
                            reason='episodio_sem_margem_envio_recheck')
                        if not _descarta_sem_margem_envio(
                                conn, binding=binding, ctx=ctx,
                                now_ms=now_ms, extra_syms=extra_syms,
                                forex_syms=_forex_reserva):
                            log_cycle(symbol=symbol, direction=direction,
                                      **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                      approved=False,
                                      gate_reason='episodio_sem_margem_envio_recheck_sem_resolucao',
                                      cycle_id=cycle_id,
                                      recheck_buy_ms=_recheck_buy_ms,
                                      **_broker_stamps(view))
                            outcome = 'manual_review_unknown'
                            return 'stop_borda'
                        log_cycle(symbol=symbol, direction=direction,
                                  **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                  approved=False,
                                  gate_reason='episodio_sem_margem_envio_recheck',
                                  cycle_id=cycle_id,
                                  recheck_buy_ms=_recheck_buy_ms,
                                  **_broker_stamps(view))
                        _marca_decisao_abortada(
                            conn, did, 'episodio_sem_margem_envio_recheck')
                        _entries_puladas.add(entry_s)
                        return 'retry_borda'
                    log_cycle(symbol=symbol, direction=direction, approved=True,
                              gate_reason='dispatch_validated',
                              cycle_id=cycle_id, atraso_s=atraso_s,
                              recheck_buy_ms=_recheck_buy_ms,
                              **_broker_stamps(view))
                    if getattr(args, 'dry_dispatch', False):
                        # t1c (decisão registrada): ensaio dry — PARA aqui,
                        # ANTES de qualquer frame de compra: a reserva e
                        # resolvida sem ordem e o run termina documentado.
                        persist_demo_dry_no_buy(
                            conn, binding=binding, context=ctx,
                            now_ms=now_ms(), extra_symbols=extra_syms,
                            forex_symbols=_forex_reserva)
                        outcome = 'dry_dispatch_validated'
                        return 'stop_borda'
                    evidence_dir = work_root / 'evidence'
                    evidence_dir.mkdir(exist_ok=True)
                    evidence_path = evidence_dir / ('evidence-' + str(did) + '.json')


                    def persist_evidence(**fields):
                        safe = {k: v for k, v in fields.items() if k in (
                            'receipt', 'profit_table', 'poc', 'result',
                            'profit', 'contract_id')}
                        payload = dict(schema_version=1,
                                       conta=getattr(args, 'expected_env', 'demo').upper(),
                                       symbol=symbol,
                                       direction=direction, decision_numeric_id=did,
                                       environment=getattr(args, 'expected_env', 'demo'))
                        if getattr(args, 'expected_env', 'demo') == 'real':
                            # v22x36g: operacao marcada REAL (o scope ja
                            # separa; a marca deixa explicito no banco).
                            payload['operation_flag'] = RealExecutor.marca_operacao()
                        if evidence_path.exists():
                            try:
                                payload.update(json.loads(evidence_path.read_text()))
                            except Exception:
                                pass
                        payload.update(safe)
                        tmp = evidence_path.with_suffix('.tmp')
                        tmp.write_text(json.dumps(payload, allow_nan=False,
                                                  sort_keys=True, default=str),
                                       encoding='utf-8')
                        tmp.replace(evidence_path)
                    if fase is not None:
                        _idade_p = fase['fases'].idade_proposal_s(
                            fase['fases'].info(fase['idx'])['recebido_mono'],
                            monotonic())
                        _cr_i = conn.execute(
                            'SELECT created_ms FROM order_intents'
                            ' WHERE decision_id=?', (did,)).fetchone()
                        _idade_i = (None if _cr_i is None
                                    else round((now_ms() - int(_cr_i[0])) / 1000, 3))
                        _motivo_v = (
                            fase['fases'].abortada
                            if fase['fases'].abortada is not None
                            else 'proposal_velho' if _idade_p > fase['fases'].idade_max_proposal_s
                            else ('intent_velha' if (_idade_i is not None
                                                     and _idade_i > 1.8)
                                  else None))
                        log_cycle(symbol=symbol, direction=direction,
                                  **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                  approved=True, gate_reason='dispatch_timing',
                                  cycle_id=cycle_id, idade_proposal_s=_idade_p,
                                  idade_intent_s=_idade_i,
                                  ordem_borda=fase['idx'],
                                  n_borda=fase['fases'].n,
                                  motivo_guarda=(_motivo_v or 'ok'))
                        if _motivo_v is not None:
                            refusals.record(reason=_motivo_v)
                            _rc_v = _resolve_intent_orfa_sem_compra(
                                conn, decision_id=did, now_ms=now_ms(),
                                pair_scopes={s: ref + ':' + _scope_ns(s) + ':' + s
                                             for s in symbols},
                                extra_symbols=extra_syms,
                                forex_symbols=_forex_reserva,
                                risk_context=ctx)
                            _ok_v = (_rc_v == 'resolved_no_buy')
                            log_cycle(symbol=symbol, direction=direction,
                                      **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                      approved=False,
                                      gate_reason=(_motivo_v if _ok_v
                                                   else _motivo_v + '_sem_resolucao'),
                                      cycle_id=cycle_id)
                            _comprando = False
                            if not _ok_v:
                                outcome = 'manual_review_unknown'
                                return 'stop_borda'
                            _marca_decisao_abortada(conn, did, _motivo_v)
                            return 'retry_borda'

                    # Corte da variante (opt-in por env): checa logo antes
                    # de enviar a compra; passou do corte = nao compra.
                    if _corte_dispatch_passou(
                            utc(), _corte_primeiro_guard_s(
                                _corte_dispatch_epoch())):
                        refusals.record(reason='corte_dispatch')
                        if not _resolve_corte_sem_compra(
                                conn, binding=binding, ctx=ctx,
                                now_ms=now_ms(), extra_syms=extra_syms,
                                forex_syms=_forex_reserva):
                            log_cycle(symbol=symbol, direction=direction,
                                      **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                      approved=False,
                                      gate_reason='corte_dispatch_sem_resolucao',
                                      cycle_id=cycle_id)
                            outcome = 'manual_review_unknown'
                            return 'stop_borda'
                        log_cycle(symbol=symbol, direction=direction,
                                  **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                  approved=False,
                                  gate_reason='corte_dispatch',
                                  cycle_id=cycle_id)
                        _marca_decisao_abortada(conn, did,
                                                'corte_dispatch')
                        _entries_puladas.add(entry_s)
                        return 'retry_borda'
                    # v22x37b (decisão registrada): frame de
                    # compra sai aqui; o cancelamento do E-8
                    # NUNCA pega este trecho
                    if fase is not None:
                        fase['fases'].marca_despachada(fase['idx'])
                    _comprando = True
                    try:
                        _disp_t0 = monotonic()
                        # Item 8: o envio do buy e a leitura do recibo ficam
                        # na mesma transacao da sessao; o POC da settle de
                        # outro contrato nao entra no meio e nao consome o
                        # recibo.
                        async with _tx_compra(session):
                            await kernel.dispatch_once()
                            _fases['dispatch_s'] = round(
                                monotonic() - _disp_t0, 3)
                            orders_sent = 1
                            raw = await session._await_incoming_message(timeout_s=RECEIPT_TIMEOUT_S)
                        receipt = kernel.record_buy_receipt(raw)
                        if _demo96_paralelo and kernel.contract_id is not None:
                            _run_contract_ids.add(kernel.contract_id)
                        if _side_receipt_enabled(args) and symbol.startswith('frx'):
                            observe_demo_side(True, session_guard, ref,
                                capture_forex_demo_buy_copy, conn=conn,
                                environment='demo', intent_key=binding.key,
                                request_id=_buy_request_id, buy_raw=raw)
                        _compras_borda += 1
                        persist_evidence(receipt=json.loads(raw))
                        _saldo_json('grava_recibo', work_root, raw)
                    except Exception as _disp_exc:
                        # Corte pego no ULTIMO guard da boundary ANTES do
                        # one-shot (refused_pre_send): nada saiu, intent
                        # ainda reserved - resolve sem compra e segue.
                        if (str(_disp_exc) == 'dispatch_corte_atingido'
                                and kernel.dispatch_state
                                == 'refused_pre_send'):
                            refusals.record(reason='corte_dispatch')
                            _ok_corte = _resolve_corte_sem_compra(
                                conn, binding=binding, ctx=ctx,
                                now_ms=now_ms(), extra_syms=extra_syms,
                                forex_syms=_forex_reserva)
                            log_cycle(symbol=symbol, direction=direction,
                                      **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                      approved=False,
                                      gate_reason=('corte_dispatch' if _ok_corte
                                                   else 'corte_dispatch_sem_resolucao'),
                                      cycle_id=cycle_id)
                            _comprando = False
                            if not _ok_corte:
                                outcome = 'manual_review_unknown'
                                return 'stop_borda'
                            _marca_decisao_abortada(conn, did,
                                                    'corte_dispatch')
                            _entries_puladas.add(entry_s)
                            return 'retry_borda'
                        _disp_diag = _diag_exc(_disp_exc)
                        # v22x38 hotfix 5 (decisão registrada via assistente): recusa
                        # EXPLICITA da Deriv no BUY - resposta de erro com
                        # codigo no slot do recibo (kernel 'written'), SEM
                        # contract_id - PROVA a nao-compra (Deriv: buy
                        # retorna buy{contract_id} ou error; o lock da
                        # sessao amarra o erro ao BUY). Resolve o intent
                        # como resolved_no_buy e o ciclo SEGUE, sem HALT.
                        # Ambiguidade (timeout, resposta sem codigo,
                        # malformada) segue o caminho manual_review de
                        # sempre: fail-closed intacto. market_closed tem
                        # ramo proprio acima e nao entra aqui.
                        if (not _is_market_closed(_disp_exc)
                                and kernel.dispatch_state == 'written'
                                and getattr(_disp_exc, 'classe', None)
                                == 'ErroApi'
                                and type(getattr(_disp_exc, 'codigo', None))
                                is str):
                            refusals.record(reason='buy_recusado_api')
                            _recusa = {
                                'codigo': getattr(_disp_exc, 'codigo',
                                                  None),
                                'classe': getattr(_disp_exc, 'classe',
                                                  None),
                                # O recibo NUNCA foi gravado neste ramo
                                # (a excecao veio do slot do recibo):
                                # sem contract_id = prova de nao-compra.
                                'contract_id': None}
                            _ok_recusa = _resolve_corte_sem_compra(
                                conn, binding=binding, ctx=ctx,
                                now_ms=now_ms(), extra_syms=extra_syms,
                                forex_syms=_forex_reserva,
                                resolve=lambda _c, **kw: (
                                    persist_demo_recusa_api_no_buy(
                                        _c, binding=kw['binding'],
                                        context=kw['context'],
                                        now_ms=kw['now_ms'],
                                        recusa=_recusa)))
                            log_cycle(symbol=symbol, direction=direction,
                                      **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                      approved=False,
                                      gate_reason=(
                                          'buy_recusado_api' if _ok_recusa
                                          else
                                          'buy_recusado_api_sem_resolucao'),
                                      cycle_id=cycle_id, **_disp_diag)
                            _comprando = False
                            if not _ok_recusa:
                                outcome = 'manual_review_unknown'
                                return 'stop_borda'
                            if fase is not None:
                                fase['fases'].aborta(
                                    'abortado_por_sessao_invalidada'
                                    if _recusa['codigo'] == 'InvalidContractProposal'
                                    else 'abortado_por_recusa_api')
                            _marca_decisao_abortada(conn, did,
                                                    'buy_recusado_api')
                            _entries_puladas.add(entry_s)
                            return 'retry_borda'
                        # v22x36 (assistente): recusa de mercado fechado =
                        # market_closed limpo (sem intent unknown, sem HALT).
                        # A compra NAO foi enviada (orders_sent=0).
                        if _is_market_closed(_disp_exc):
                            refusals.record(reason='market_closed')
                            log_cycle(symbol=symbol, direction=direction,
                                      **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                      approved=True,
                                      gate_reason='market_closed',
                                      **_disp_diag)
                            if fase is not None:
                                fase['fases'].aborta('abortado_por_recusa_api')
                            _marca_decisao_abortada(conn, did, 'market_closed')
                            _entries_puladas.add(entry_s)
                            _comprando = False  # v22x37b: fim do
                            # tail de compra
                            return 'retry_borda'
                        refusals.record(reason='dispatch_refused')
                        # v22x4 hotfix 9b (decisão registrada): diag da
                        # excecao no gate (linha propria mais abaixo
                        # carrega o estado do dispatch).
                        # Distinguish proven-written from attempted/unknown: on a
                        # post-send drain failure the bytes may have left, so the
                        # report must never claim no-buy (UNKNOWN stays persisted).
                        # v22x18 (Driver 07:31): 'refused_pre_send' =
                        # recusa do guard ANTES do one-shot da boundary
                        # (como o ValueError das 07:30): PROVADO sem
                        # UNKNOWN e sem frame - NUNCA conta como
                        # orders_unknown (reconciliacao Deriv 07:32:
                        # 0 contratos, 0 transacoes).
                        dispatch_state = kernel.dispatch_state
                        if dispatch_state == 'written':
                            orders_sent = 1
                        elif dispatch_state == 'attempted_unknown':
                            orders_unknown = 1
                        log_cycle(symbol=symbol, direction=direction, **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}), approved=True,
                                  gate_reason='dispatch_refused', **_disp_diag)
                        # v22x4 hotfix 9b (Driver 03:17): ABORTADA so
                        # quando PROVADO que nada saiu (not_attempted;
                        # v22x18: tambem refused_pre_send, recusa antes
                        # do one-shot); written/attempted_unknown =
                        # ordem possivel, NUNCA marca (UNKNOWN segue
                        # persistido).
                        if dispatch_state in ('not_attempted',
                                              'refused_pre_send'):
                            _marca_decisao_abortada(conn, did,
                                                    'dispatch_refused')
                        # issue 70 fatia 2b (criterio do dono na issue):
                        # recibo perdido com buy ESCRITO (state 'written') -
                        # reconciliacao read-only LIMITADA antes de declarar
                        # manual_review: sessao NOVA (a atual fica envenenada
                        # pelo abort, mesmo padrao do settle v22x30) +
                        # portfolio allowlisted; EXATAMENTE 1 contrato do
                        # MESMO simbolo na janela da intencao => adota pelo
                        # MESMO caminho do recibo e segue o settle normal.
                        # 0 achados, ambiguidade ou qualquer falha: caminho
                        # atual INTACTO (unknown persiste, so o par bloqueia,
                        # NUNCA reenvio de buy, nunca rotulo no-buy).
                        _adotado = False
                        if dispatch_state == 'written' and not stop_flag['stop']:
                            try:
                                await _session_reconnect(session, sleep=sleep)
                                ws, guard = session._verified_transport()
                                session_guard = (
                                    lambda account, sock=None, g=guard:
                                    account == ref and g(account, sock))
                                _p_raw, _p_rid =                                     await session._portfolio_message()
                                _conhecidos = [r[0] for r in conn.execute(
                                    'SELECT contract_id FROM order_intents'
                                    ' WHERE contract_id IS NOT NULL')]
                                _ach = achado_unico_na_janela(
                                    _p_raw, portfolio_request_id=_p_rid,
                                    reserved_ms=binding.created_ms,
                                    observed_ms=now_ms(), symbol=symbol,
                                    # Criterio do dono: simbolo + tipo de
                                    # contrato + stake + janela - NUNCA
                                    # adotar contrato aberto a mao ou de
                                    # outro ciclo.
                                    contract_type=direction,
                                    expected_price=(
                                        Decimal(1) if kernel._price == 1
                                        else Decimal(repr(kernel._price))),
                                    known_contract_ids=_conhecidos)
                                if _ach.get('status') == 'achado':
                                    _adop = kernel.adopt_reconciled(
                                        contract_id=_ach['contract_id'],
                                        buy_price=_ach['buy_price'])
                                    if _demo96_paralelo and kernel.contract_id is not None:
                                        _run_contract_ids.add(kernel.contract_id)
                                    log_cycle(
                                        symbol=symbol, direction=direction,
                                        **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                        approved=True,
                                        gate_reason='recibo_perdido_adotado',
                                        contract_id=_ach['contract_id'],
                                        # Auditoria: o recibo grava o
                                        # buy_price REAL do portfolio; o
                                        # ask da proposta fica a parte.
                                        proposal_ask=str(
                                            _adop['proposal_ask']),
                                        **_disp_diag)
                                    _adotado = True
                                else:
                                    log_cycle(
                                        symbol=symbol, direction=direction,
                                        **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                        approved=True,
                                        gate_reason=(
                                            'recibo_perdido_sem_achado'),
                                        achado=_ach.get('status'),
                                        **_disp_diag)
                            except Exception as _adop_exc:
                                log_cycle(symbol=symbol, direction=direction,
                                          **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                          approved=True,
                                          gate_reason=(
                                              'recibo_perdido_adocao_falhou'),
                                          **_diag_exc(_adop_exc))
                        if _adotado:
                            _comprando = False
                            # Sem return: cai no fluxo NORMAL pos-recibo
                            # (settle inline/task abaixo), como se o recibo
                            # tivesse chegado.
                            pass
                        else:
                            outcome = 'stopped_by_owner' if stop_flag['stop'] else 'manual_review_unknown'
                            _comprando = False  # v22x37b: fim do
                            # tail de compra
                            return 'stop_borda'
                    if _cura_runner is not None:
                        _cura_runner.launch()
                    if _demo96_paralelo or _multi_3b: # 3B: settle em task separada por contrato (o dono/assistente)
                        # v22x36zj: a liquidacao vira task paralela e o ciclo
                        # SEGUE para a borda seguinte (96 buys/dia). O desfecho
                        # entra em _settle_desfechos via callback; excecao na
                        # task vira manual_review_unknown com diag sanitizado,
                        # NUNCA derruba o ciclo.
                        _t = asyncio.create_task(_settle_contrato_paralelo(
                            monotonic=monotonic, utc=utc, now_ms=now_ms,
                            sleep=sleep, args=args, session=session, kernel=kernel,
                            conn=conn, risk=risk, work_root=work_root, ref=ref,
                            refusals=refusals, log_cycle=log_cycle, binding=binding,
                            ctx=ctx, extra_syms=extra_syms,
                            forex_symbols=_forex_reserva,
                            persist_evidence=persist_evidence,
                            session_guard=session_guard, winner_conf=winner_conf,
                            cycle_id=cycle_id, symbol=symbol, direction=direction,
                            row=row, stop_flag=stop_flag, stopped=stopped,
                            pump_state=pump_state, drain_report=drain_report,
                            e4_mem_on=e4_mem_on, e4_mem_ver=e4_mem_ver,
                            log_aviso_payout_demo=_log_aviso_payout_demo))
                        def _fim_settle(t):
                            if t.cancelled():
                                _settle_desfechos.append('stopped_by_owner')
                                return
                            _exc = t.exception()
                            if _exc is not None:
                                refusals.record(reason='settle_task_failed')
                                log_cycle(approved=True,
                                          gate_reason='settle_task_failed',
                                          **_diag_exc(_exc))
                                _settle_desfechos.append('manual_review_unknown')
                                return
                            _settle_desfechos.append(t.result())
                        _t.add_done_callback(_fim_settle)
                        _settle_tasks.append(_t)
                        _comprando = False  # v22x37b: fim do
                        # tail de compra
                        return 'stop_borda'
                    if not (_demo96_paralelo or _multi_3b):
                        settle_deadline = monotonic() + DURATION_S + SETTLE_MARGIN_S
                        outcome = 'manual_review_unknown'
                        # v22x30 (decisão registrada): o settlement NAO depende mais
                        # so do profit_table. Episodio 4 de 23/11: a leitura do
                        # profit_table falhou ~20 min seguidos (sessao
                        # envenenada pelo abort da 1a falha) e o run caiu em
                        # RC 3 com o contrato LIQUIDADO na Deriv. Nova ordem:
                        # fonte PRINCIPAL = proposal_open_contract (is_sold /
                        # status), fallback = profit_table. Falha nas DUAS =
                        # reconecta a sessao read-only e retenta com backoff;
                        # manual_review SOMENTE com as duas fontes falhando
                        # por mais de SETTLE_DUAL_FAIL_S (~10 min) ou com o
                        # prazo esgotado. NUNCA inventa resultado.
                        _settle_falha_desde = None
                        _settle_falhas = 0
                        # v22x34 (incidente registrado): a
                        # morte do pump (stop_flag via _pump_done) NAO
                        # interrompe o poll de settlement de contrato ABERTO
                        # - a sessao read-only e INDEPENDENTE do feed, e o
                        # contrato segue existindo na Deriv. Parar aqui
                        # deixava o contrato bought_unrecorded + HALT
                        # intents_manual_review com a Deriv ja liquidada.
                        # So a sentinela do DONO (STOP/STOP_DONO/HALT_SISTEMA
                        # ou o arquivo STOP) interrompe o poll.
                        while monotonic() < settle_deadline:
                            if stopped.get('sentinela') is not None or \
                                    _parada_solicitada(work_root) is not None:
                                break
                            if stop_flag['stop'] and not pump_state['failed']:
                                break
                            res = None
                            _fonte = None
                            _cid = kernel.contract_id
                            if _cid is not None:
                                try:
                                    raw2, rid2 = await session._proposal_open_contract_message(_cid)
                                except Exception as _poc_exc:
                                    refusals.record(reason='settle_poc_poll_failed')
                                    log_cycle(symbol=symbol, direction=direction,
                                              **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                              approved=True,
                                              gate_reason='settle_poc_poll_failed',
                                              **_diag_exc(_poc_exc))
                                    # O abort da sessao na falha da POC a
                                    # envenena: o fallback profit_table NUNCA
                                    # roda na sessao morta - reconecta ANTES
                                    # (achado do teste de fallback: sem isto o
                                    # profit_table falha NOT_VERIFIED em toda
                                    # iteracao e o run cai em manual_review com
                                    # a fonte de fallback SAUDAVEL).
                                    try:
                                        await _session_reconnect(session, sleep=sleep)
                                    except Exception as _rec_exc:
                                        refusals.record(reason='settle_reconnect_failed')
                                        log_cycle(symbol=symbol, direction=direction,
                                                  **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                                  approved=True,
                                                  gate_reason='settle_reconnect_failed',
                                                  **_diag_exc(_rec_exc))
                                    else:
                                        # Sessao NOVA verificada (mesma conta
                                        # pinada): o guard que amarra a
                                        # aplicacao do settlement a sessao
                                        # verificada passa a ser o DESTA sessao
                                        # (o antigo morreu com a sessao velha).
                                        ws, guard = session._verified_transport()
                                        session_guard = lambda account, sock=None: account == ref and guard(account, sock)
                                else:
                                    try:
                                        res = kernel.reconcile_poc(raw2, request_id=rid2,
                                                                   observed_ms=now_ms())
                                        _fonte = 'poc'
                                    except ValueError as exc:
                                        if str(exc) == 'settlement_not_due':
                                            await sleep(SETTLE_POLL_S)
                                            continue
                                        refusals.record(reason='settle_recheck_failed')
                                        break
                            if res is None and _fonte != 'poc':
                                try:
                                    raw2, rid2 = await session._profit_table_message(
                                        date_from=binding.created_ms // 1000 - 60)
                                except Exception as _settle_exc:
                                    # v22x20 (decisão registrada): falha de
                                    # leitura/reconexao com contrato ABERTO nunca
                                    # vira manual_review na hora - registra a
                                    # recusa COM diag e segue pollado ate o
                                    # vencimento (a consulta no vencimento e a
                                    # prova do resultado). So o prazo esgotado
                                    # sem settlement mantem manual_review_unknown.
                                    refusals.record(reason='settle_poll_failed')
                                    log_cycle(symbol=symbol, direction=direction,
                                              **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                              approved=True,
                                              gate_reason='settle_poll_failed',
                                              **_diag_exc(_settle_exc))
                                else:
                                    try:
                                        res = kernel.reconcile_profit_table(raw2, request_id=rid2,
                                                                            observed_ms=now_ms())
                                        _fonte = 'profit_table'
                                    except ValueError as exc:
                                        if str(exc) == 'settlement_not_due':
                                            await sleep(SETTLE_POLL_S)
                                            continue
                                        refusals.record(reason='settle_recheck_failed')
                                        break
                            if res is None:
                                _settle_falha_desde = (monotonic()
                                                       if _settle_falha_desde is None
                                                       else _settle_falha_desde)
                                _settle_falhas += 1
                                if monotonic() - _settle_falha_desde > SETTLE_DUAL_FAIL_S:
                                    refusals.record(reason='settle_dual_source_failed')
                                    log_cycle(symbol=symbol, direction=direction,
                                              **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                              approved=True,
                                              gate_reason='settle_dual_source_failed')
                                    break
                                await sleep(min(SETTLE_POLL_S
                                                * (2 ** min(_settle_falhas - 1, 2)), 60))
                                continue
                            _settle_falha_desde = None
                            _settle_falhas = 0
                            if isinstance(res, DemoSettlementEvidence):
                                # v22x36zj: o parse da POC admite a
                                # evidencia ate 10s ANTES do sell_time, mas
                                # a aplicacao exige observed >= settled
                                # (settlement_window_mismatch). Um poll na
                                # janela [sell-10s, sell) espera o restante
                                # em vez de derrubar a liquidacao.
                                _falta_ms = res.sell_time * 1000 - now_ms()
                                if _falta_ms > 0:
                                    # re-poll: NAO aplica antes do sell_time;
                                    # o proximo poll ja passou do vencimento.
                                    await _sleep_fatiado(SETTLE_POLL_S,
                                                         stop_flag, sleep)
                                    continue
                                persist_evidence(
                                    **{('poc' if _fonte == 'poc' else 'profit_table'):
                                       json.loads(raw2)},
                                    result=_settlement_result(res.status),
                                    profit=str(res.profit),
                                    contract_id=res.contract_id)
                                _saldo_json('aplica_settle', work_root,
                                            getattr(res, 'sell_price', None))
                                _terminal_observed_ms = now_ms()
                                apply_demo_profit_table(
                                    enabled=True, conn=conn, binding=binding, context=ctx,
                                    risk=risk, raw=raw2, request_id=rid2,
                                    observed_ms=_terminal_observed_ms, session_guard=session_guard,
                                    extra_symbols=extra_syms,
                                    forex_symbols=_forex_reserva,
                                    parser=(parse_demo_poc_settlement
                                            if _fonte == 'poc'
                                            else parse_demo_profit_table))
                                if _fonte == 'poc' and _side_receipt_enabled(args) and symbol.startswith('frx'):
                                    observe_demo_side(True, session_guard, ref, project_forex_demo_side_copy,
                                        conn=conn, report_event=side_divergence_cycle_reporter(log_cycle),
                                        intent_key=binding.key, settlement_raw=raw2, settlement_request_id=rid2,
                                        observed_ms=_terminal_observed_ms)

                                # Item 11 (aprovacao do dono):
                                # payout cotado vs contrato comprado,
                                # 1x por contrato, journal aditivo;
                                # NUNCA bloqueia o settlement.
                                if _fonte == 'poc':
                                    _registra_payout_comprado(
                                        conn, utc, raw2, res.contract_id,
                                        conta=_conta_args(args),
                                        dados_aviso=dict(symbol=symbol, direction=direction,
                                            regime=_regime_do_ciclo(contexts)),
                                        log_event=_log_aviso_payout_demo if _conta_args(args) == 'DEMO' else lambda _m: log_cycle(
                                            symbol=symbol, direction=direction,
                                            **({'regime': _regime_do_ciclo(contexts)} if _regime_do_ciclo(contexts) else {}),
                                            approved=True,
                                            gate_reason='payout_comprado_divergente',
                                            contract_id=res.contract_id, **_m))

                                # Espelho com identidade DETERMINISTICA por
                                # contrato (revisao Driver, v15): o mesmo op:<cid>
                                # no ciclo e no drain — restart nunca duplica.
                                await _ops_save_async(work_root, dict(
                                    schema_version=1,
                                    operation_id='op:' + str(res.contract_id), conta=_conta_args(args),
                                    symbol=symbol, direction=direction, decided_at=row[3],
                                    result=_settlement_result(res.status), profit=float(res.profit),
                                    confidence=winner_conf, provenance=_prov_conta(_conta_args(args)),
                                    code_hash=args.code_hash or '0' * 40),
                                    extra_symbols=_syms_persistencia(
                                        extra_syms, _forex_reserva))
                                _ack_espelhos(conn, work_root, conta=_conta_args(args),
                                              code_hash=args.code_hash or '0' * 40,
                                              extra_symbols=_syms_persistencia(extra_syms, _forex_reserva))
                                # v22x22 (decisão registrada): memorias dos 11
                                # agentes do MESMO ciclo (export real).
                                _persist_agent_settlement_memories(
                                    work_root, cycle_id=cycle_id, symbol=symbol,
                                    direction=direction, decided_at=row[3],
                                    cid=res.contract_id,
                                    result=_settlement_result(res.status),
                                    profit=float(res.profit),
                                    settled_at=res.sell_time,
                                    code_hash=args.code_hash or '0' * 40,
                                    log_cycle=log_cycle,
                                    extra_symbols=_syms_persistencia(
                                        extra_syms, _forex_reserva),
                                    conta=_conta_args(args))
                                log_cycle(symbol=symbol, direction=direction, approved=True,
                                          result=_settlement_result(res.status))
                                outcome = 'settled'
                                if getattr(args, 'e4_await_after_settle', False):
                                    # v17 (registro:45, achado 3): gate
                                    # ANTES do cleanup final — app VIVO
                                    # (sessao/feeds/DB ainda abertos), memoria
                                    # flushada E validada, sem novo ciclo/ordem
                                    # durante a espera (o dono: fechar o app
                                    # com a memoria salva).
                                    refusals.flush()
                                    ops_path = _ops_path(work_root, _conta_args(args), 'op:' + str(res.contract_id))
                                    ops_h = hashlib.sha256()
                                    with ops_path.open('rb') as fh:
                                        for chunk in iter(lambda: fh.read(65536), b''):
                                            ops_h.update(chunk)
                                    await _e4_await_kill_gate(
                                        work_root, stop_flag, sleep, utc=utc,
                                        monotonic=monotonic,
                                        drain_report=drain_report,
                                        memory_enabled=e4_mem_on,
                                        memory_version=e4_mem_ver,
                                        settled=dict(
                                            settled_contract_id=str(res.contract_id),
                                            settled_symbol=symbol,
                                            settled_stake_usd=float(row[8]),
                                            conta=_conta_args(args),
                                            ops_sha256=ops_h.hexdigest()),
                                        flush_memory=(
                                            lambda: _e4_flush_validated_memory(
                                                work_root, refusals._inner)))
                                break
                            await sleep(SETTLE_POLL_S)
                        if stop_flag['stop'] and outcome != 'settled':
                            outcome = 'stopped_by_owner'
                        _comprando = False  # v22x37b: fim do
                        # tail de compra
                        return 'stop_borda'


                _aplicador_3b['fn'] = _tail_compra_borda

                # Item 1 fiacao da votacao paralela (#500): o corpo do
                # loop da borda vira duas fases com estado PROPRIO por
                # par. _prep_voto_par = gates baratos + prep + votacao
                # LLM (sem comprar); _consome_par = selecao/quorum/
                # gates/staging/tail, SEMPRE sequencial na ordem do
                # ranking (protecoes intactas). Sem lote, as fases
                # rodam em sequencia por par (legado). Com lote
                # (multi-par + universo 25 + pares pre-coletados na
                # #498), votar_top_n vota a onda em paralelo: teto de
                # CONCORRENCIA, nao de posicoes; sem teto numerico de
                # coletas/politica no multi e 1 posicao por par.
                # Estado compartilhado isolado/serializado: fases e
                # marcas por par, deadline do cliente LLM por
                # refcount (maximo da onda), reconnect/sonda/refresh
                # oficial serializados por lock. Erro de um par do
                # lote nao derruba os demais (isolamento do
                # votar_top_n); cancelamento externo propaga (compra
                # em voo nunca esta nesta fase).
                _c = _decisao_ts = _demo96_sem_veto = None
                _desempate_motivo = _override_log = None
                _override_piso = _quorum_forcado_lado = None
                _quote_s = direction = mem_used = ratio = None
                selection = anchor_candle = anchor_utc = None
                collected = contexts = cycle_id = _og = None
                scope = now = candidate = None
                _lock_reconnect_borda = asyncio.Lock()
                _lock_sonda_borda = asyncio.Lock()
                _lock_oficial_borda = asyncio.Lock()
                _deadline_llm_lote = {'n': 0, 'valor': None}
                _sleep_pacing = sleep

                async def _sleep_zero(_s):
                    return None

                async def _reconecta_serializado():
                    async with _lock_reconnect_borda:
                        return await _reconecta_e_concilia()

                async def _sonda_payout(_sym):
                    async with _lock_sonda_borda:
                        return await session.proposal(
                            symbol=_sym, direction='CALL')

                async def _refresca_oficial_serializado():
                    async with _lock_oficial_borda:
                        return await _refresca_calendario_oficial(
                            official_cal, work_root)

                def _llm_deadline_adquire(_valor):
                    _deadline_llm_lote['n'] += 1
                    _atual = _deadline_llm_lote['valor']
                    _novo = (_valor if _atual is None
                             else max(_atual, _valor))
                    _deadline_llm_lote['valor'] = _novo
                    if hasattr(llm, 'set_deadline'):
                        llm.set_deadline(_novo)

                def _llm_deadline_libera():
                    if _deadline_llm_lote['n'] > 1:
                        _deadline_llm_lote['n'] -= 1
                        return
                    _deadline_llm_lote['n'] = 0
                    _deadline_llm_lote['valor'] = None
                    if hasattr(llm, 'set_deadline'):
                        llm.set_deadline(None)

                def _llm_deadline_reset_lote():
                    _deadline_llm_lote['n'] = 0
                    _deadline_llm_lote['valor'] = None
                    if hasattr(llm, 'set_deadline'):
                        llm.set_deadline(None)

                def _lote_votacao_borda():
                    # Onda paralela a partir do par atual: pares
                    # consecutivos do ranking ja pre-coletados (#498,
                    # slots proprios), ate o cap de coletas restante.
                    # Fora disso (fallback/smoke/tokei/sem pre-coleta/
                    # cap de 1/prazo estourado) = [] e o par segue o
                    # caminho sequencial legado, gates e logs iguais.
                    if (not _multi_par_ativo or _fallback_este
                            or _fallback_pendente is not None
                            or not getattr(args, 'universo_forex_25',
                                           False)
                            or getattr(args, 'v20_smoke', False)
                            or getattr(args, 'aceite2_tokei_live',
                                       False)
                            or stop_flag['stop'] or traded
                            or len(set(_fila_borda)) != len(_fila_borda)
                            or (_coletas_borda >= 1
                                and utc_borda() > entry_s - 5)):
                        return []
                    _restam = _cap_coletas_borda - _coletas_borda
                    if _restam < 2:
                        return []
                    # Onda do tamanho da concorrencia: uma rodada so.
                    # Onda maior enfileira atras do semaforo e o
                    # gather nao devolve nada dentro da janela da
                    # borda (campo: onda de 25 sem desfecho, fallback
                    # sem orcamento). Consumida a onda, a fila chama
                    # a proxima se ainda houver prazo.
                    _teto_onda = min(_restam, CONCORRENCIA_VOTACAO_BORDA)
                    _onda = []
                    for _s in _fila_borda[_idx_borda - 1:]:
                        if len(_onda) >= _teto_onda:
                            break
                        if _s not in _role_inputs_borda:
                            # Par sem pre-coleta (feed/janela) nao
                            # trava a onda: ele segue o caminho
                            # sequencial quando a fila chegar nele, e
                            # os pre-coletados seguintes votam juntos.
                            continue
                        _onda.append(_s)
                    return _onda if len(_onda) >= 2 else []

                async def _prep_voto_com_progresso(_s, _timing_prev):
                    # Votacao do par concluida (ou erro isolado do
                    # par): marco real de progresso pro vigia, sem
                    # batimento periodico que mascare travamento.
                    # Cancelamento externo nao conta como progresso.
                    try:
                        _res_voto = await _prep_voto_par(
                            _s, False, _lote=True,
                            _timing_prev=_timing_prev)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        if _vigia is not None:
                            _vigia.beat_progresso()
                        raise
                    if _vigia is not None:
                        _vigia.beat_progresso()
                    return _res_voto

                async def _prep_voto_par(symbol, _fallback_este,
                                         _lote=False,
                                         _timing_prev=(None, None, None)):
                    nonlocal _coletas_borda, _sondas_borda
                    nonlocal _divergencia_reconnect, _idx_borda
                    nonlocal outcome, feed_down
                    # Snapshot do legado: fases/marca do par anterior
                    # valem ate o clear na ancora (logs de gate).
                    _fases_par = dict(_fases)
                    _marca_par = dict(_marca_ciclo)
                    _marca_ctx.set(_marca_par)
                    # Timing do par anterior (so relatorio smoke le
                    # antes da ancora deste par; legado verbatim).
                    anchor_mono, coleta_t0, coleta_fim = _timing_prev
                    if stop_flag['stop'] or traded:
                        return ('break', None)
                    # v22x38 hotfix 5 (Driver 16:31, provado no incidente
                    # das 18:00 BRT): a Deriv bloqueia forex <5h das
                    # 21:00:00 as 23:59:59 UTC todo dia - o BUY cairia em
                    # InvalidtoBuy. Skip ANTES da coleta (zero custo de
                    # LLM/feed), por contrato; vale para o fallback
                    # tambem (ele re-entra neste pipeline). Episodio sai
                    # limpo (no_signal), como a sonda ja fazia as 18:30.
                    if _janela_oferta_bloqueada(entry_s):
                        # A janela so depende do entry_s: 1 linha por
                        # borda (nao uma por par) e a fila encerra.
                        refusals.record(
                            reason='fora_de_oferta_janela_diaria')
                        log_cycle(symbol=None, approved=False,
                                  gate_reason=(
                                      'fora_de_oferta_janela_diaria'),
                                  cycle_id=None,
                                  borda_epoch=int(entry_s))
                        _entries_puladas.add(entry_s)
                        _idx_borda = len(_fila_borda)
                        return ('continue', None)
                    # Analise continua dos 25 pares: par com operacao
                    # aberta segue na fila; empilhar na mesma direcao
                    # e permitido, direcao oposta bloqueia pos-voto.
                    # v22x36h (decisão registrada item 4): com o
                    # universo de 25 os LLMs rodam no maximo nos 2
                    # primeiros do ranking da borda - o ranking
                    # numerico escolhe antes; os demais pares NAO
                    # chegam a coleta nesta borda.
                    # 3B item 1: modo multi coleta ate o universo
                    # inteiro (sem teto numerico); OFF = cap 2 legado.
                    if (not _lote and not _fallback_este
                            and getattr(args, 'universo_forex_25', False)
                            and _coletas_borda >= _cap_coletas_borda):
                        _idx_borda = len(_fila_borda)
                        return ('continue', None)
                    # v22x36h (decisão registrada): guard de prazo
                    # ANTES de cada par - sem tempo restante (marco
                    # E-5s) o proximo par NAO comeca e a borda segue
                    # com o que JA foi coletado (no DRY b2dcabd o loop
                    # tentou o proximo par ja atrasado). So dispara
                    # depois de ao menos 1 coleta: o 1o par passa pelos
                    # gates normais (diagnostico de recusa preservado).
                    if (not _lote and _coletas_borda >= 1
                            and utc_borda() > entry_s - 5):
                        refusals.record(
                            reason='collection_deadline_missed')
                        log_cycle(symbol=symbol, approved=False,
                                  gate_reason='collection_deadline_missed',
                                  cycle_id=None)
                        _entries_puladas.add(entry_s)
                        _idx_borda = len(_fila_borda)
                        return ('continue', None)
                    # v22x38b (o dono/assistente): o gate olha a hora de
                    # INICIO do contrato (entry_s da borda), NAO a hora da
                    # sonda/coleta - sonda dentro da janela NAO veta borda
                    # cujo inicio esta fora (caso real: borda 21:00 BRT
                    # pulada por sonda das ~20:58 BRT); se a Deriv recusar
                    # mesmo assim, hotfix 5(a) = resolved_no_buy sem HALT.
                    if (getattr(args, 'universo_forex_25', False)
                            and _janela_deriv_forex_fechada(
                                symbol, DURATION_S, entry_s)):
                        refusals.record(reason='janela_deriv_fechada')
                        log_cycle(symbol=symbol, approved=False,
                                  gate_reason='janela_deriv_fechada',
                                  cycle_id=None, janela_de='21:00:00',
                                  janela_ate='23:59:59',
                                  janela_campo='duration')
                        return ('continue', None)
                    # v22x38b (19:08): idem - janela cacheada avaliada no
                    # entry_s do contrato, nao no instante da sonda.
                    if _janela_contrato_ativa(
                            _janelas_contrato.get(symbol), entry_s):
                        # v22x36g (decisão registrada): janela de contrato ja
                        # provada hoje = par pulado SEM nova sonda a
                        # Deriv (o motivo fica logado por borda).
                        _jd, _ja, _jc = _janelas_contrato[symbol]
                        refusals.record(
                            reason='contrato_indisponivel_janela')
                        log_cycle(symbol=symbol, approved=False,
                                  gate_reason='contrato_indisponivel_janela',
                                  cycle_id=None, janela_de=_jd,
                                  janela_ate=_ja, janela_cacheada=True,
                                  janela_campo=_jc)
                        return ('continue', None)
                    if not broker_status(symbol):
                        refusals.record(reason='feed_unavailable')
                        # v22x37e (decisão registrada): so log - idades por
                        # canal/estado do mercado do snapshot recusado
                        # e segundos desde a ultima queda do feed.
                        _snap_diag = {}
                        try:
                            _v_snap = feeds[symbol].snapshot(
                                utc(), monotonic())
                            for _k_snap in ('market_status',
                                            'snapshot_status'):
                                _x = _v_snap.get(_k_snap)
                                if type(_x) is str:
                                    _snap_diag[_k_snap] = _x[:24]
                            for _k_snap in ('tick_age_s',
                                            'candle_channel_age_s',
                                            'candle_age_s'):
                                _x = _v_snap.get(_k_snap)
                                if (type(_x) in (int, float)
                                        and not isinstance(_x, bool)
                                        and math.isfinite(_x)):
                                    _snap_diag[_k_snap] = round(_x, 3)
                        except Exception:
                            _snap_diag = {}
                        _s_queda = (
                            round(monotonic() - _queda_feed_mono['t'], 1)
                            if _queda_feed_mono['t'] is not None
                            else None)
                        log_cycle(gate_reason='feed_unavailable',
                                  symbol=symbol, feed_snap=_snap_diag,
                                  s_desde_queda_feed=_s_queda)
                        feed_down += 1
                        return ('continue', None)
                    now = now_ms()
                    role_inputs = None
                    # v22x37a (decisão registrada item 1): par ja coletado na
                    # pre-fase paralela consome o resultado; os demais
                    # seguem a coleta sequencial legada (byte-identica
                    # sem a flag universo_forex_25).
                    if (_fallback_este
                            and symbol not in _role_inputs_borda):
                        # v22x37b (decisão registrada - DECISAO): o fallback
                        # REUSA a leitura de calendario da borda (os
                        # eventos brutos de qualquer par pre-coletado
                        # com coleta ok); o Tokei filtra pelas moedas
                        # DESTE par no prepare_role_readings - High em
                        # qualquer uma das duas moedas do par bloqueia,
                        # High em moeda alheia nao. Sem NENHUMA
                        # leitura ok na borda: events=[] ->
                        # calendar_unknown bloqueia (fail-closed).
                        _ev_borda = None
                        for _st_fb, _ri_fb in (
                                _role_inputs_borda or {}).values():
                            if (_st_fb == 'ok'
                                    and type(_ri_fb) is dict):
                                _ev_borda = list(
                                    _ri_fb.get('events') or [])
                                break
                        role_inputs = dict(
                            events=_ev_borda if _ev_borda else [],
                            broker_market_open=True,
                            usd_context=None)
                    _pre_coletado = symbol in _role_inputs_borda
                    if _pre_coletado:
                        _st_coleta, _ri_coleta = _role_inputs_borda[
                            symbol]
                        if _st_coleta == 'erro':
                            refusals.record(
                                reason='context_inputs_failed')
                            log_cycle(
                                symbol=symbol, approved=False,
                                gate_reason='context_inputs_failed',
                                cycle_id=None, **_diag_exc(_ri_coleta))
                            return ('continue', None)
                        if _st_coleta == 'ok':
                            role_inputs = _ri_coleta
                        # 'timeout': role_inputs segue None = contexto
                        # neutro (mesmo tratamento do teto sequencial).

                    async def _coleta_composta():
                        nonlocal role_inputs
                        # v22p: USD proxy real p/ o Atlas (opt-in por
                        # env; nunca levanta; slot inalterado em erro).
                        await _atlas_usd_atualiza(_atlas_slot,
                                                  monotonic=monotonic)
                        # v22x36f grafico H1: velas H1 read-only (opt-in
                        # ODT_GRAFICO; falha = slot inalterado).
                        await _h1_atualiza(_h1_slot, symbol,
                                           monotonic=monotonic)
                        # v22x36f estudo de base: recalculo diario do
                        # cache M15 longo (opt-in ODT_GRAFICO ou
                        # ODT_APRENDIZADO_NUMERICO; falha = inalterado).
                        # v22x36zy (decisão registrada): preparo com TETO
                        # (wait_for; marco E-5s) - estourou = ABANDONA
                        # e o par segue com priors neutros; a borda
                        # NUNCA espera o compute (dry 3a7c1ddb: coleta
                        # muda >4min com cache frio).
                        await _prep_cache_com_preco_teto(
                            _estudo_base_atualiza(
                                _estudo_slot, symbol, work_root,
                                monotonic=monotonic,
                                utc_fn=lambda: time.strftime(
                                    '%Y-%m-%d', time.gmtime())),
                            teto_s=_PREP_CACHE_TETO_S,
                            restante_s=entry_s - 5 - utc_borda(),
                            etapa='estudo_base', symbol=symbol,
                            refusals=refusals)
                        # v22x36f Azathoth longo: cache diario M1
                        # ~2 semanas (opt-in ODT_APRENDIZADO_NUMERICO;
                        # falha = slot inalterado).
                        await _prep_cache_com_preco_teto(
                            _azathoth_hist_atualiza(
                                _azathoth_slot, symbol, work_root,
                                monotonic=monotonic,
                                utc_fn=lambda: time.strftime(
                                    '%Y-%m-%d', time.gmtime())),
                            teto_s=_PREP_CACHE_TETO_S,
                            restante_s=entry_s - 5 - utc_borda(),
                            etapa='azathoth_hist', symbol=symbol,
                            refusals=refusals)
                        # Forex: NENHUM kwarg novo (fakes pinados sem
                        # extra_symbols); sintetico: opt-in explicito.
                        role_inputs = await collect_context_role_inputs(
                            symbol, calendar_runtime=calendar,
                            broker_status=broker_status,
                            usd_context_provider=usd_context_provider,
                            max_age_s=120,
                            **({'extra_symbols': extra_syms}
                               if extra_syms else {}))

                    # v22x36zz (decisão registrada): TETO COMPOSTO da coleta
                    # inteira ate o marco E-5s - a rede de seguranca que
                    # faltava (dry 2045df8b: fetches stooq em sequencia,
                    # 15s cada, mudos >4min). Estourou = ABANDONA o
                    # restante e o par segue com contexto NEUTRO
                    # (fail-closed); NUNCA trava a borda. Observavel no
                    # stdout (sem URL/segredo).
                    _teto_coleta = max(0.25, entry_s - 5 - utc_borda())
                    if not _pre_coletado and not _fallback_este:
                        try:
                            await asyncio.wait_for(
                                _coleta_composta(), timeout=_teto_coleta)
                        except asyncio.CancelledError:
                            raise
                        except asyncio.TimeoutError:
                            refusals.record(reason='coleta_deadline')
                            print(json.dumps(dict(
                                type='COLETA_DEADLINE', symbol=symbol,
                                teto_s=round(_teto_coleta, 3)),
                                allow_nan=False, sort_keys=True))
                        except Exception as _ctx_exc:
                            refusals.record(reason='context_inputs_failed')
                            # v22x36g (decisão registrada): silencio = bug - toda
                            # saida do loop de simbolos registra o motivo.
                            log_cycle(symbol=symbol, approved=False,
                                      gate_reason='context_inputs_failed',
                                      cycle_id=None, **_diag_exc(_ctx_exc))
                            return ('continue', None)
                    if role_inputs is None:
                        # v22x36zz: coleta abandonada no teto composto =
                        # contexto NEUTRO e o par SEGUE (decisão registrada).
                        # O modo Tokei consome role_inputs direto: sem
                        # coleta completa o par e pulado como antes.
                        if args.aceite2_tokei_live:
                            log_cycle(symbol=symbol, approved=False,
                                      gate_reason='context_inputs_failed',
                                      cycle_id=None)
                            return ('continue', None)
                        role_inputs = {}
                    if args.aceite2_tokei_live:
                        # Modo exclusivo Tokei: pares livres sao pulados ANTES
                        # de qualquer voto/ordem; so o bloqueado segue (e para
                        # no gate). Zero ordens estrutural no ensaio.
                        guard = tokei_context(
                            enabled=True, events=role_inputs['events'],
                            symbol=symbol, as_of_epoch=utc(),
                            broker_market_open=role_inputs['broker_market_open'],
                            before_min=15, after_min=30)
                        if not guard.get('block_new_entries'):
                            log_cycle(symbol=symbol, approved=False,
                                      gate_reason='tokei_live_skipped_clear')
                            return ('continue', None)
                    _pw, _wv = _policy_weights_selecao(
                        work_root, extra_symbols=extra_syms, symbol=symbol)
                    scope = _scope(symbol, now, 0, 0, memory_version=e4_mem_ver,
                                   weight_version=_wv)
                    candidate = type('Candidate', (), dict(
                        signal=type('Signal', (), dict(symbol=symbol))(),
                        duration_s=DURATION_S))()
                    # Time reconstruido por candidato com orcamento fresco
                    # (politica: ver LLM_BUDGET_PER_DECISION).
                    budgeted = BudgetedLlmClient(llm, LLM_BUDGET_PER_DECISION)
                    agents = build_team(
                        budgeted, args.llm_model, profile='forex_v1',
                        directional_enabled=True, numeric_directional_enabled=True,
                        azathoth_directional_enabled=True,
                        memory_enabled=e4_mem_on,
                        # v22j (decisão registrada): parser tolerante (mesmo
                        # schema) + 1 retry 'so o JSON' + fallback de
                        # modelo. Opt-in do runner; engine legado OFF.
                        tolerant_parse=True, retry_invalid_response=True,
                        # pacote5 (decisão registrada): limite estrito da
                        # rationale 1000; o prompt segue pedindo 450.
                        rationale_max=1000,
                        retry_policy='seletivo',
                        # v22k (decisão registrada; decisão registrada):
                        # anti-vies DEFAULT ON via flag
                        # --prompt-variant (default 'anti_bias');
                        # 'atual' = fallback.
                        prompt_variant=args.prompt_variant,
                        # v22x36f item 13a/b (decisão registrada): playbook M15
                        # consolidado + checklist do papel nos 6 LLMs.
                        # Default OFF; instalador ON (ODT_PRE_TREINO=1).
                        pre_treino_enabled=(
                            os.environ.get('ODT_PRE_TREINO') or '') == '1',
                        # v22x36f grafico 3/4 (decisão registrada): LLMs de
                        # direcao recebem velas OHLC + sinais do estudo.
                        grafico_enabled=(
                            os.environ.get('ODT_GRAFICO') or '') == '1')
                    # v22j (Driver 12:47): corpo BRUTO de invalid_response
                    # persistido sanitizado+truncado (500c) por papel/
                    # modelo — o smoke 12:44 perdeu o corpo do contra.
                    _sink_invalid = _sink_invalid_response(work_root, llm)
                    for _ag in agents:
                        if getattr(_ag, 'client', None) is not None:
                            _ag.on_invalid_response = _sink_invalid
                    agents = _wrap_agent_analyze(agents)
                    agents = _wrap_numeric_learning(
                        agents, work_root, extra_symbols=extra_syms,
                        symbol=symbol)
                    # v22x36zw (decisão registrada): resumo da memoria de
                    # resultados (leitura JSON sync) PRE-COMPUTADO fora
                    # do loop - o lambda legado rodava sync DENTRO da
                    # coleta. Flag OFF = None e lambda ausente (legado
                    # byte-identico).
                    _resumo_aprendizado = await (
                        _resumo_aprendizado_off_thread(
                            work_root, symbol, extra_symbols=extra_syms))
                    orch = Orchestrator(conn=None, agents=agents)
                    # v18 (registro:55): provedor de memoria REAL no
                    # mesmo atributo do builder SQL do caminho normal —
                    # sem ele a flag BLOQUEIA todos os votos
                    # (orchestrator.py:268-274).
                    mem_ctx = _e4_memory_context_provider(
                        enabled=e4_mem_on, pre_snapshot=e4_mem_pre,
                        snapshot_sha256=e4_mem_sha,
                        live_summary=refusals.summary,
                        results_summary=(
                            (lambda: _resumo_aprendizado)
                            if os.environ.get('ODT_APRENDIZADO_LLM') == '1'
                            else None))
                    if mem_ctx is not None:
                        orch.memory_context = mem_ctx
                    # v20 (decisão registrada): sonda READ-ONLY de proposal SO
                    # para ler o payout (insumo do timemachine); NUNCA
                    # despacha ordem. Falha => None => timemachine abstem
                    # (fail-closed). Atributo aditivo no feed: fakes
                    # pinados sem ele seguem com abstencao.
                    # v22x36h fix pre-ranking (decisão registrada): sonda de
                    # payout SO pros top ~5 da borda (nao pros 25 em
                    # serie). Alem do limite, o par segue com payout
                    # None (neutro) SEM sondar - evita o giro de
                    # proposals que estourava o tempo da borda.
                    # v22x36zt (decisão registrada): socket do readonly
                    # FECHADO = reconecta ANTES da sonda (a sonda nao
                    # bate mais no morto; o gate pos-reconnect segue
                    # intacto). Sessoes/fakes sem socket_aberto seguem o
                    # caminho legado (descoberta na sonda).
                    _socket_aberto_fn = getattr(session, 'socket_aberto',
                                                None)
                    if (_reconnect_on
                            and callable(_socket_aberto_fn)
                            and not _socket_aberto_fn()):
                        _gate, _parou = await _await_com_stop(
                            _reconecta_serializado(), stop_flag)
                        if _parou:
                            return ('break', None)
                        if _gate == 'ok':
                            log_cycle(
                                symbol=symbol, approved=False,
                                gate_reason='pre_sonda_reconnect_ok',
                                cycle_id=None)
                        else:
                            outcome = 'manual_review_reconnect_diverged'
                            _divergencia_reconnect = True
                            return ('break', None)
                    _sondar = _sondas_borda < (
                        MAX_PARES_BORDA if _multi_par_ativo else 5)
                    _sonda_task = None
                    _sonda_t0 = None
                    _sonda_dur_s = None
                    if (getattr(args, 'universo_forex_25', False)
                            and _sondar
                            and not _fallback_este):
                        # v22x37a (decisão registrada): sonda de payout como
                        # TASK em background - roda em paralelo com a
                        # cadeia de preparo de contexto e e awaited
                        # so antes de montar os contextos (o payout e
                        # insumo do timemachine; por isso NAO da para
                        # esperar ate depois dos votos). O gate de
                        # reconnect acima NAO se move. Read-only:
                        # nao toca token/auth. O tratamento de erro
                        # (janela/reconnect/limite) e o MESMO do
                        # caminho serial, executado no await.
                        _sondas_borda += 1
                        _sonda_t0 = monotonic()
                        _sonda_task = asyncio.ensure_future(
                            _sonda_payout(symbol))
                    if (_sonda_task is None
                            and not _fallback_este):
                        try:
                            if not _sondar:
                                raise _SondaLimiteBorda()
                            _sondas_borda += 1
                            probe = await asyncio.wait_for(
                                _sonda_payout(symbol),
                                QUOTE_TIMEOUT_S)
                            feeds[symbol]._odt_gross_payout = float(
                                Decimal(str(probe['payout'])) /
                                Decimal(str(probe['ask_price'])))
                            _payout_log_append(
                                work_root, symbol,
                                feeds[symbol]._odt_gross_payout, utc=utc)
                            _carimba_payout_ts(feeds[symbol], utc)
                        except Exception as probe_exc:
                            if isinstance(probe_exc, _SondaLimiteBorda):
                                # limite local de sondas: payout None, SEM
                                # reconnect (a causa fica no log da borda).
                                feeds[symbol]._odt_gross_payout = None
                                log_cycle(
                                    symbol=symbol, approved=False,
                                    gate_reason='sonda_limite_borda',
                                    cycle_id=None, sondas_borda=_sondas_borda)
                            # v22m (Driver v22m test_10): com --feed-reconnect
                            # on, queda da SESSAO na sonda NAO vira payout
                            # None: reauth + gate; 'ok' = ciclo seguinte SEM
                            # retentar este; divergencia = manual_review.
                            # v22x36g (decisão registrada/18:52 + Driver 18:50):
                            # ContractBuyValidationError (janela diaria sem
                            # contrato de 15m, ex.: 21:50-23:00 GMT) = motivo
                            # LOGADO com a faixa, SEM reconnect (rejeicao
                            # deterministica - o giro mudo de ~2s do incidente
                            # das 18:15) e o proximo par do ciclo e testado;
                            # a janela fica cacheada no processo e as proximas
                            # bordas pulam o par SEM nova sonda.
                            if (isinstance(probe_exc, DemoReadOnlyError)
                                    and getattr(probe_exc, 'codigo', None)
                                    == 'ContractBuyValidationError'):
                                _jd = getattr(probe_exc, 'janela_de', None)
                                _ja = getattr(probe_exc, 'janela_ate', None)
                                _jc = getattr(probe_exc, 'campo', None)
                                if _jd is not None and _ja is not None:
                                    _janelas_contrato[symbol] = (_jd, _ja, _jc)
                                refusals.record(
                                    reason='contrato_indisponivel_janela')
                                log_cycle(
                                    symbol=symbol, approved=False,
                                    gate_reason='contrato_indisponivel_janela',
                                    cycle_id=None, janela_de=_jd, janela_ate=_ja,
                                    janela_cacheada=False, janela_campo=_jc,
                                    janela_mapeada=(
                                        'sim' if (_jc, _jd, _ja)
                                        in JANELAS_CONTRATO_DIARIAS
                                        else 'nao'))
                                # SEM continue aqui: a sonda abortada
                                # envenena a sessao (v22x30) e o proximo par
                                # so e testavel apos reconnect - cai no ramo
                                # abaixo quando _reconnect_on (sempre ligado
                                # nos ensaios/continuo).
                            if (_reconnect_on
                                    and isinstance(probe_exc,
                                                   DemoReadOnlyError)):
                                # v22x36zk (decisão registrada): reconnect
                                # c/ backoff sob cooperacao do stop_flag -
                                # ENCERRAR durante a cadeia cancela e sai.
                                _gate, _parou = await _await_com_stop(
                                    _reconecta_serializado(), stop_flag)
                                if _parou:
                                    return ('break', None)
                                if _gate == 'ok':
                                    # v22x36g: o continue pos-reconcilia 'ok'
                                    # era MUDO (giro de ~2s sem rastro).
                                    log_cycle(
                                        symbol=symbol, approved=False,
                                        gate_reason='probe_readonly_reconnect_ok',
                                        cycle_id=None,
                                        probe_codigo=getattr(
                                            probe_exc, 'codigo', None),
                                        probe_classe=getattr(
                                            probe_exc, 'classe', None),
                                        probe_ws_close=getattr(
                                            probe_exc, 'ws_close', None),
                                        probe_requisito=getattr(
                                            probe_exc, 'requisito', None),
                                        probe_mensagem=getattr(
                                            probe_exc, 'mensagem', None),
                                        probe_req_id=getattr(
                                            probe_exc, 'req_id', None),
                                        probe_ts=getattr(
                                            probe_exc, 'ts', None),
                                        # v22x36zf (Driver 23:32): estado
                                        # do ws ANTES do abort/Stop.
                                        probe_ws_estado=getattr(
                                            probe_exc, 'ws_estado', None))
                                    return ('continue', None)
                                outcome = 'manual_review_reconnect_diverged'
                                _divergencia_reconnect = True
                                return ('break', None)
                            try:
                                feeds[symbol]._odt_gross_payout = None
                            except Exception:
                                pass
                    # v22x36f: kwargs aditivos SOMENTE com a flag
                    # correspondente ON (default OFF = chamada legada
                    # byte-identica, compativel com fakes antigas que
                    # stubam _feed_contexts com assinatura curta).
                    # v22x37a (decisão registrada): saindo do prep
                    # por excecao com a sonda pendente, cancela a
                    # task - proposal orfao NAO fica vivo no loop.
                    try:
                        _fc_kw = {}
                        if (os.environ.get('ODT_GRAFICO') or '') == '1':
                            # v22x37a: par coletado na pre-fase paralela le
                            # o PROPRIO slot de frescor (o compartilhado
                            # pode ter sido sobrescrito por outro par).
                            _slot_h1 = (_slots_borda[symbol]['h1']
                                        if symbol in _slots_borda
                                        else _h1_slot)
                            _fc_kw['h1_candles'] = (
                                _slot_h1.get('candles')
                                if _slot_h1.get('symbol') == symbol
                                else None)
                        # v22x36zw (decisão registrada): leitura JSON dos caches
                        # base-study/azathoth fora do loop (to_thread).
                        # Flags OFF = {} (kwargs legados byte-identicos).
                        # v22x36zz (decisão registrada): TODA etapa de contexto
                        # com teto individual ate o marco E-5s; abandono =
                        # contexto neutro e o par segue.
                        _fc_kw.update(
                            await _prep_cache_com_preco_teto(
                                _mapas_contexto_off_thread(
                                    work_root, symbol,
                                    grafico_on=(
                                        os.environ.get('ODT_GRAFICO') or '')
                                    == '1',
                                    numerico_on=(
                                        os.environ.get(
                                            'ODT_APRENDIZADO_NUMERICO')
                                        or '') == '1'),
                                teto_s=_PREP_CACHE_TETO_S,
                                restante_s=entry_s - 5 - utc_borda(),
                                etapa='mapas_contexto', symbol=symbol,
                                refusals=refusals) or {})
                        if (os.environ.get('ODT_STOOQ_FNG') or '') == '1':
                            # v22x36zv (decisão registrada): stooq_fng fora do
                            # loop (to_thread).
                            # v22x36zz (decisão registrada): SOMENTE CACHE - o
                            # fetch saiu da borda (refresh em background a
                            # cada 15min); cache ausente = texto neutro.
                            _fc_kw['risk_text'] = (
                                await _prep_cache_com_preco_teto(
                                    asyncio.to_thread(
                                        _risk_context_texto, work_root,
                                        somente_cache=True),
                                    teto_s=_PREP_CACHE_TETO_S,
                                    restante_s=entry_s - 5 - utc_borda(),
                                    etapa='risk_context', symbol=symbol,
                                    refusals=refusals))
                            _fc_kw['risk_text'] = _junta_dxy(
                                _fc_kw['risk_text'], feeds, utc())
                        if (os.environ.get('ODT_COT') or '') == '1':
                            _fc_kw['risk_text'] = await asyncio.to_thread(
                                _junta_cot, _fc_kw.get('risk_text'),
                                work_root)
                    except BaseException:
                        if _sonda_task is not None:
                            _sonda_task.cancel()
                        raise
                    if _sonda_task is not None:
                        # v22x37a (decisão registrada): resolve a sonda
                        # disparada em background. Orcamento total
                        # preservado: QUOTE_TIMEOUT_S desde a criacao.
                        _rest_sonda = max(
                            0.25, QUOTE_TIMEOUT_S
                            - (monotonic() - _sonda_t0))
                        try:
                            probe = await asyncio.wait_for(
                                _sonda_task, timeout=_rest_sonda)
                            feeds[symbol]._odt_gross_payout = float(
                                Decimal(str(probe['payout'])) /
                                Decimal(str(probe['ask_price'])))
                            _payout_log_append(
                                work_root, symbol,
                                feeds[symbol]._odt_gross_payout, utc=utc)
                            _carimba_payout_ts(feeds[symbol], utc)
                            _sonda_dur_s = round(
                                monotonic() - _sonda_t0, 3)
                        except Exception as probe_exc:
                            if isinstance(probe_exc, _SondaLimiteBorda):
                                # limite local de sondas: payout None, SEM
                                # reconnect (a causa fica no log da borda).
                                feeds[symbol]._odt_gross_payout = None
                                log_cycle(
                                    symbol=symbol, approved=False,
                                    gate_reason='sonda_limite_borda',
                                    cycle_id=None, sondas_borda=_sondas_borda)
                            # v22m (Driver v22m test_10): com --feed-reconnect
                            # on, queda da SESSAO na sonda NAO vira payout
                            # None: reauth + gate; 'ok' = ciclo seguinte SEM
                            # retentar este; divergencia = manual_review.
                            # v22x36g (decisão registrada/18:52 + Driver 18:50):
                            # ContractBuyValidationError (janela diaria sem
                            # contrato de 15m, ex.: 21:50-23:00 GMT) = motivo
                            # LOGADO com a faixa, SEM reconnect (rejeicao
                            # deterministica - o giro mudo de ~2s do incidente
                            # das 18:15) e o proximo par do ciclo e testado;
                            # a janela fica cacheada no processo e as proximas
                            # bordas pulam o par SEM nova sonda.
                            if (isinstance(probe_exc, DemoReadOnlyError)
                                    and getattr(probe_exc, 'codigo', None)
                                    == 'ContractBuyValidationError'):
                                _jd = getattr(probe_exc, 'janela_de', None)
                                _ja = getattr(probe_exc, 'janela_ate', None)
                                _jc = getattr(probe_exc, 'campo', None)
                                if _jd is not None and _ja is not None:
                                    _janelas_contrato[symbol] = (_jd, _ja, _jc)
                                refusals.record(
                                    reason='contrato_indisponivel_janela')
                                log_cycle(
                                    symbol=symbol, approved=False,
                                    gate_reason='contrato_indisponivel_janela',
                                    cycle_id=None, janela_de=_jd, janela_ate=_ja,
                                    janela_cacheada=False, janela_campo=_jc,
                                    janela_mapeada=(
                                        'sim' if (_jc, _jd, _ja)
                                        in JANELAS_CONTRATO_DIARIAS
                                        else 'nao'))
                                # SEM continue aqui: a sonda abortada
                                # envenena a sessao (v22x30) e o proximo par
                                # so e testavel apos reconnect - cai no ramo
                                # abaixo quando _reconnect_on (sempre ligado
                                # nos ensaios/continuo).
                            if (_reconnect_on
                                    and isinstance(probe_exc,
                                                   DemoReadOnlyError)):
                                # v22x36zk (decisão registrada): reconnect
                                # c/ backoff sob cooperacao do stop_flag -
                                # ENCERRAR durante a cadeia cancela e sai.
                                _gate, _parou = await _await_com_stop(
                                    _reconecta_serializado(), stop_flag)
                                if _parou:
                                    return ('break', None)
                                if _gate == 'ok':
                                    # v22x36g: o continue pos-reconcilia 'ok'
                                    # era MUDO (giro de ~2s sem rastro).
                                    log_cycle(
                                        symbol=symbol, approved=False,
                                        gate_reason='probe_readonly_reconnect_ok',
                                        cycle_id=None,
                                        probe_codigo=getattr(
                                            probe_exc, 'codigo', None),
                                        probe_classe=getattr(
                                            probe_exc, 'classe', None),
                                        probe_ws_close=getattr(
                                            probe_exc, 'ws_close', None),
                                        probe_requisito=getattr(
                                            probe_exc, 'requisito', None),
                                        probe_mensagem=getattr(
                                            probe_exc, 'mensagem', None),
                                        probe_req_id=getattr(
                                            probe_exc, 'req_id', None),
                                        probe_ts=getattr(
                                            probe_exc, 'ts', None),
                                        # v22x36zf (Driver 23:32): estado
                                        # do ws ANTES do abort/Stop.
                                        probe_ws_estado=getattr(
                                            probe_exc, 'ws_estado', None))
                                    return ('continue', None)
                                outcome = 'manual_review_reconnect_diverged'
                                _divergencia_reconnect = True
                                return ('break', None)
                            try:
                                feeds[symbol]._odt_gross_payout = None
                            except Exception:
                                pass
                    _pm_t0 = monotonic()
                    _prep_marks = {}
                    contexts = _feed_contexts(
                        agents, {symbol: feeds[symbol]}, **_fc_kw)
                    _prep_marks['prep_contextos_s'] = round(
                        monotonic() - _pm_t0, 3)
                    _pm_t = monotonic()
                    # v22p: noticias reais p/ o Fumi (opt-in, so leitura)
                    _injeta_noticias_forex(
                        contexts, symbol, utc(),
                        # v22x36f item 9: eventos FF do runtime (cache
                        # >=1h) como contexto do Fumi.
                        events=(role_inputs or {}).get('events'))
                    _prep_marks['prep_noticias_s'] = round(
                        monotonic() - _pm_t, 3)
                    _pm_t = monotonic()
                    _og = _gate_oficial_do_ciclo(official_cal, symbol, utc)
                    if official_cal is not None:
                        await _prep_cache_com_preco_teto(
                            _refresca_oficial_serializado(),
                            teto_s=_PREP_CACHE_TETO_S,
                            restante_s=entry_s - 5 - utc_borda(),
                            etapa='calendario_oficial', symbol=symbol,
                            refusals=refusals)
                    _prep_marks['prep_cal_oficial_s'] = round(
                        monotonic() - _pm_t, 3)
                    _pm_t = monotonic()
                    # v22x36f Stooq/F&G: contexto informativo no pacote
                    # do Fumi (opt-in ODT_STOOQ_FNG, fail-closed).
                    # v22x36zv (decisão registrada): idem - sync fora do loop.
                    # v22x36zz (decisão registrada): SOMENTE CACHE (refresh em
                    # background) + teto individual ate o E-5s.
                    await _prep_cache_com_preco_teto(
                        asyncio.to_thread(
                            _injeta_stooq_fng, contexts, symbol,
                            work_root, somente_cache=True),
                        teto_s=_PREP_CACHE_TETO_S,
                        restante_s=entry_s - 5 - utc_borda(),
                        etapa='stooq_fng', symbol=symbol,
                        refusals=refusals)
                    _prep_marks['prep_stooq_fng_s'] = round(
                        monotonic() - _pm_t, 3)
                    _pm_t = monotonic()
                    # v22x36f: memoria do aprendizado nas 6 LLMs
                    # (opt-in ODT_APRENDIZADO_LLM=1, default OFF).
                    # v22x36zw (decisão registrada): leituras JSON/DB dos 6
                    # papeis fora do loop (to_thread); OFF = no-op.
                    # v22x36zz (decisão registrada): teto individual ate E-5s.
                    await _prep_cache_com_preco_teto(
                        _injeta_memoria_off_thread(
                            contexts, work_root, symbol,
                            extra_symbols=extra_syms),
                        teto_s=_PREP_CACHE_TETO_S,
                        restante_s=entry_s - 5 - utc_borda(),
                        etapa='memoria_aprendizado', symbol=symbol,
                        refusals=refusals)
                    _prep_marks['prep_memoria_s'] = round(
                        monotonic() - _pm_t, 3)
                    _pm_t = monotonic()
                    # v22x36f etapa 7 (decisão registrada): fator redutor do
                    # peso do Kairo pelos indicadores ativos (flag
                    # ODT_APRENDIZADO_NUMERICO, default OFF = igual).
                    _pw, _wv = _aplica_fator_numerico(
                        _pw, _wv, work_root, contexts,
                        extra_symbols=extra_syms, symbol=symbol)
                    # item 5 (fiacao): peso por par do scorecard, depois do
                    # fator numerico (flag ODT_APRENDIZADO_LLM, default OFF).
                    _pw, _wv = _aplica_peso_scorecard_ciclo(
                        _pw, _wv, conn, work_root, symbol=symbol,
                        conta=_conta_args(args), extra_symbols=extra_syms)
                    # item 17 (fiacao): peso por regime, depois do peso do
                    # scorecard (flag ODT_APRENDIZADO_LLM, default OFF).
                    _pw, _wv = _aplica_peso_regime_ciclo(
                        _pw, _wv, conn, work_root, contexts=contexts,
                        conta=_conta_args(args), extra_symbols=extra_syms)
                    # Ciclo noturno (issue 342): piso 0,90 no peso final
                    # de todas as rotas, antes do select.
                    _pw, _wv = _aplica_piso_cerebro_ciclo(_pw, _wv)
                    _prep_marks['prep_numerico_s'] = round(
                        monotonic() - _pm_t, 3)
                    _loop_close_t0 = monotonic()
                    # v21/v22b (registro:35/07:42:45; decisão registrada):
                    # ancora do ciclo = epoch do ultimo candle fechado NO
                    # INICIO da coleta (+ monotonic real do instante);
                    # recebimentos REAIS (sem compressao); gate pos-coleta
                    # contra o candle ATUAL expira o ciclo na virada.
                    smoke_timing = None
                    # v22f (Driver 10:47; decisão registrada): entrar em
                    # utc>=E-60 NAO garante o candle fechado de E-60 no
                    # snapshot (refresh do feed atrasa ~2s) — esperar o
                    # FEED provar close>=E-60 ANTES de ancorar. Timeout
                    # curto (E-55s): sem o candle, pula o ciclo com
                    # motivo explicito; NUNCA ancora no anterior.
                    fecha_alvo = entry_s - _candle_alvo_s
                    _close_visto = None
                    # v22x4 hotfix 9b (decisão registrada): no perfil DEMO
                    # 96 a espera pelo close sobe de 5s para ate 20s -
                    # refresh do feed atrasado NAO perde a entrada dos
                    # 15 min. Demais perfis: 5s fail-closed intacto.
                    _conta_close = ('DEMO'
                                    if (auth.get('environment') == 'demo'
                                        and auth.get('verified') is True
                                        and auth.get('account_type') == 'demo')
                                    else None)
                    # v22x37a (decisão registrada item 2): no perfil DEMO 96
                    # com universo de 25 o teto da espera do candle
                    # ENCURTA de E-40s para E-45s - estourou, o loop
                    # vai para o proximo par pronto (ja coletado na
                    # pre-fase) em vez de esticar a espera. Demais
                    # perfis/flags: limites legados intactos.
                    _limite_close = (entry_s - 45
                                     if (_perfil_demo96_ativo(
                                             args, _conta_close)
                                         and getattr(
                                             args, 'universo_forex_25',
                                             False))
                                     else (entry_s - 40
                                           if _perfil_demo96_ativo(
                                               args, _conta_close)
                                           else entry_s - 55))
                    _fb_motivo = None
                    _fb_ultimo_tick = None
                    while True:
                        anchor_candle = _candle_close_epoch(
                            feeds[symbol].snapshot(utc(), monotonic()))
                        _close_visto = anchor_candle
                        if (anchor_candle is not None
                                and anchor_candle >= fecha_alvo):
                            break
                        if utc_borda() >= _limite_close:
                            anchor_candle = None
                            break
                        # v22x36zk (decisão registrada): a espera do
                        # close (poll de 0.5s) tambem cede ao stop_flag
                        # - com o feed morto este laco girava ate o
                        # limite sem nunca consultar o ENCERRAR.
                        if stop_flag['stop']:
                            anchor_candle = None
                            break
                        await sleep(0.5)
                    if anchor_candle is None and stop_flag['stop']:
                        return ('break', None)
                    if anchor_candle is None:
                        # Candle fix 1.1.0 (DEMO): a confirmacao do close
                        # atrasou alem do _limite_close — fecha a vela do
                        # minuto PELOS TICKS do proprio feed, com origem
                        # registrada (deriv/ticks). Vela PARCIAL (virada
                        # nao provada) ou par SEM tick: NAO inventa vela
                        # — o motivo segue no skip legado logo abaixo.
                        _fb = _candle_fechado_por_ticks(feeds[symbol],
                                                        fecha_alvo)
                        if _fb['status'] == 'ticks':
                            anchor_candle = fecha_alvo
                            _candle_fallback_velas[(symbol,
                                                    fecha_alvo - 60)] = (
                                                        _fb['candle'])
                            _candle_fallback_bordas.add(entry_s)
                            log_cycle(
                                symbol=symbol, approved=True,
                                gate_reason='candle_fechado_por_ticks',
                                cycle_id=None, origem_candle='ticks',
                                candle_close_alvo=fecha_alvo,
                                candle_lag_s=round(
                                    utc_borda() - fecha_alvo, 3),
                                ultimo_tick_epoch=_fb['ultimo_tick_epoch'],
                                bordas_em_fallback=len(
                                    _candle_fallback_bordas))
                        else:
                            _fb_motivo = _fb['status']
                            _fb_ultimo_tick = _fb['ultimo_tick_epoch']
                    if os.environ.get('ODT_CANDLE_TICKS') == '1':
                        # SOMBRA: grava candle local (ticks) vs API; nao
                        # decide nada. Falha vira contador, nunca derruba.
                        try:
                            _candle_ticks_sombra_log(
                                feeds[symbol], symbol, fecha_alvo,
                                anchor_candle, entry_s, utc(), log_cycle)
                        except Exception:
                            _CT_SOMBRA_FALHAS['n'] += 1
                    if anchor_candle is None:
                        refusals.record(reason='candle_close_unconfirmed')
                        log_cycle(symbol=symbol, approved=False,
                                  gate_reason='candle_close_unconfirmed',
                                  cycle_id=None,
                                  candle_close_alvo=fecha_alvo,
                                  candle_close_depois=_close_visto,
                                  candle_fallback=_fb_motivo,
                                  ultimo_tick_epoch=_fb_ultimo_tick)
                        _entries_puladas.add(entry_s)
                        if getattr(args, 'v20_smoke', False):
                            # v22g (Driver 11:24): no smoke o skip
                            # FINALIZA o ciclo com relatorio (motivo,
                            # epochs, 0 ordens, rc definido) — nunca
                            # recoleta o mesmo ciclo.
                            _rep = dict(
                                provider=getattr(llm, 'provider', '?'),
                                orders=False, demo_only=True,
                                gate_reason='candle_close_unconfirmed',
                                agents=[],
                                routes=_smoke_routes(
                                    getattr(llm, 'calls_log', [])),
                                window_start_ts=entry_s - _janela_entrada,
                                window_end_ts=entry_s,
                                candle_close_alvo=fecha_alvo,
                                candle_close_visto=_close_visto)
                            _rep['journaled'] = _smoke_journal(
                                conn, symbol, 'candle_close_unconfirmed',
                                dict(candle_close_alvo=fecha_alvo,
                                     candle_close_visto=_close_visto))
                            _rep['feed_eventos'] = feed_eventos
                            _rep['timing_etapas_s'] = _timing_etapas(
                                ciclo_t0, anchor_mono, coleta_t0, coleta_fim,
                                decisao_t0, decisao_fim, _fases_par)
                            print(json.dumps(_rep, ensure_ascii=False,
                                             indent=1, sort_keys=True))
                            _feed_pub(phase='cycle_done', entry_s=entry_s,
                                          outcome='candle_close_unconfirmed')
                            # v22m2c (decisão registrada): com --smoke-boundaries N>1
                            # o smoke so sai depois de N bordas; antes disso o
                            # ciclo fecha SEM ordem e o laco segue (pacing/continue
                            # normais) para o ciclo seguinte pos-reconexao.
                            if _v20_smoke_pronto():
                                return ('return', _v20_smoke_done())
                        # Pacing: sem a fatia de sono o laco externo
                        # giraria quente (wait_s ja negativo) ate a
                        # proxima janela, inundando o log de recusas.
                        await (_sleep_pacing if not _lote else _sleep_zero)(min(max(
                            0.001,
                            entry_s + DURATION_S - _janela_entrada
                            - utc()), 10.0))
                        return ('continue', None)
                    # v22x37i (decisão registrada): no ciclo FALLBACK_FORCADO
                    # a coleta e REUSADA (votos da borda, recebidos ~60 s
                    # antes). A ancora NAO pode ser reiniciada: com ancora
                    # nova esses votos ficam stale no binder (recebimento
                    # < ancora e idade > 30 s) e a reserva cai em
                    # persisted_direction_selection_mismatch (dry ee545414
                    # AUDCAD). Usa a ancora GUARDADA da coleta do mesmo
                    # cycle_id; binder, TTL e vote_is_fresh intactos.
                    _ap_anc = ((_aprovados_borda.get(symbol) or {})
                               if _fallback_este else {})
                    if (type(_ap_anc.get('anchor_mono')) in (int, float)
                            and type(_ap_anc.get('anchor_utc'))
                            in (int, float)):
                        anchor_mono = _ap_anc['anchor_mono']
                        anchor_utc = _ap_anc['anchor_utc']
                    else:
                        anchor_mono = monotonic()
                        anchor_utc = utc()
                    # v22f (decisão registrada; Driver 11:00), corrigido na
                    # #250: offset de AGENDA do ciclo — ms entre o alvo do
                    # close (fecha_alvo) e o instante em que o ciclo ancora.
                    # NÃO é latência do feed: o loop de espera do close nunca
                    # espera de fato (espera_close_loop_s ~0), então o valor
                    # mede quando o ciclo ancora (~E-70 / ~E-5 no retry).
                    candle_anchor_offset_ms = int((utc() - fecha_alvo) * 1000)
                    # v22c (decisão registrada, opcao B): o ciclo
                    # carrega um cycle_id com ancora + borda planejada; o
                    # dispatch so aceita ESTE ciclo na borda (+5s).
                    cycle_id = ('%s:%s:%s' % (symbol, anchor_candle, entry_s))
                    # v22j (decisão registrada, item 2): tempo do ciclo
                    # QUEBRADO POR ETAPA — espera do candle, coleta,
                    # sintese, favor/contra (orchestrator), decisao e
                    # dispatch (abaixo). ADITIVO no relatorio do smoke.
                    _coletas_borda += 1
                    _fases_par.clear()
                    # decisão registrada: recibo UTC de chegada do candle e
                    # tempo de cada etapa de preparo (separa feed de
                    # preparo). So log, nao altera decisao.
                    _marca_par.clear()
                    _marca_par['candle_ancora_utc'] = round(utc(), 3)
                    _rx_feed = getattr(feeds[symbol], 'last_candles_rx', None)
                    if (type(_rx_feed) in (int, float)
                            and not isinstance(_rx_feed, bool)
                            and math.isfinite(_rx_feed)):
                        _marca_par['candle_rx_utc'] = round(_rx_feed, 3)
                    _fases_par.update(_prep_marks)
                    _fases_par['espera_close_loop_s'] = round(
                        monotonic() - _loop_close_t0, 3)
                    if _sonda_dur_s is not None:
                        # v22x37a: sonda medida no breakdown por etapa
                        # (aditivo dentro de timing_etapas_s).
                        _fases_par['sonda_s'] = _sonda_dur_s
                    _ss = getattr(llm, 'seletor_sombra', None)
                    if _ss is not None:
                        _ss.tick(cycle_id, symbol)  # sombra: nunca espera; par atual p/ concordancia
                    coleta_t0 = monotonic()
                    coleta_fim = None
                    # v22x37f P2 (decisão registrada): prazo de LLM = candle que vira
                    # (fechamento do proximo candle + margem), so no
                    # universo 25 (legado byte-identico).
                    if getattr(args, 'universo_forex_25', False) and \
                            hasattr(llm, 'set_deadline') and \
                            type(anchor_candle) in (int, float):
                        _llm_deadline_adquire(monotonic() + _prazo_llm_s(
                            anchor_candle, entry_s, utc()))
                    try:
                        # v22x36zk (decisão registrada): coleta
                        # pos-candle sob cooperacao do stop_flag -
                        # ENCERRAR durante a coleta cancela e sai
                        # (dry f30d9141: 134s vivo apos o ENCERRAR).
                        if _fallback_este:
                            # v22x37a FALLBACK_FORCADO: par aprovado
                            # reusa os votos da borda; o cego de
                            # evidencia (EURUSD) segue sem votos.
                            collected = (_fb_collected
                                         if _fb_collected is not None
                                         else dict(records={},
                                                   received_mono={}))
                            _parou = False
                        else:
                            collected, _parou = await _await_com_stop(
                            orch.collect_forex_votes(
                            candidate, trusted_scope=scope,
                            eligible_symbols=frozenset({symbol}), contexts=contexts,
                            monotonic=monotonic,
                            # v21 (decisão registrada): 6 independentes em
                            # paralelo (opt-in; default do engine segue
                            # sequencial). Ordem/quorum intactos.
                            parallel_specialists=True,
                            # v22f (decisão registrada): sem 429 no smoke
                            # v22d, concorrencia dos independentes 3 -> 6
                            # (meta span<35s). Ordem/quorum/limiar
                            # intactos; default do engine (3) inalterado.
                            parallel_concurrency=6,
                            # v22x4 (decisão registrada): arranques
                            # escalonados p/ nao estourar o TPM da
                            # rota free (429 de tokens no DRY 02:33).
                            stagger_specialists_s=(
                                getattr(args, 'agentes_stagger_s', 1.2)
                                or None),
                            # v22h (decisão registrada): favor+contra em
                            # paralelo apos a sintese (dependem so dela)
                            # — no smoke v22g 11:59 custaram 12,3s cada
                            # em sequencia. Ordem/quorum/limiar
                            # intactos; default do engine inalterado.
                            parallel_favor_contra=True,
                            # v22c (registro:59): ancora propagada para
                            # TODOS os envelopes da coleta (pacotes das
                            # dependentes + envelope do smoke/journal).
                            cycle_anchor_mono=anchor_mono,
                            context_roles_enabled=True,
                            context_role_inputs=dict(
                                events=role_inputs['events'], as_of_epoch=utc(),
                                broker_market_open=role_inputs['broker_market_open'],
                                usd_context=role_inputs['usd_context'], max_age_s=120),
                            official_gate=_og(),
                            # Raiden aprende (decisão registrada): bloqueio
                            # tighten-only por volatilidade alta, soma
                            # ao guard e nunca libera.
                            vol_gate=_raiden_vol_gate_leitura(
                                contexts, work_root, extra_syms,
                                feeds=feeds),
                            tokei_factor=_tokei_fator_leitura(work_root, extra_syms),
                            extra_symbols=extra_syms,
                            phase_timing=_fases_par,
                            # v22u (assistente item 1): timeout POR
                            # AGENTE — estouro vira abstencao
                            # (collect_timeout, conta presenca, motivo
                            # no envelope/log), NUNCA trava a decisao.
                            # 25s/agente: pior caso 3 fases = 75s, e o
                            # prazo global E-5s (abaixo) segue guardando
                            # a borda; 1 agente pendurado e absorvido.
                            # i249 (issue #249 parte 2, ordem 10:45:13):
                            # timeout POR PROVEDOR - env ODT_TIMEOUT_AGENTE
                            # define o prazo por agente LLM; sem a env o
                            # helper devolve o scalar 25.0 legado
                            # (byte-identico).
                            agent_timeout_s=_mapa_timeout_coleta(),
                            # v22x36h (decisão registrada item 2 / 16:12):
                            # orcamento por fase contra o marco E-5s (no
                            # MESMO clock da coleta) - a fase que nao
                            # cabe NAO comeca e a coleta segue com o
                            # que ja tem. fase1 ~25s, sintese ~15s,
                            # favor/contra ~15s (total <70s). ADITIVO:
                            # so com --universo-forex-25 (sem a flag o
                            # legado de 3 pares fica byte-identico).
                            **({'phase_deadline_mono': anchor_mono
                                   + (entry_s - 5 - anchor_utc),
                                'phase_budget_s': {'especialistas': 25,
                                                   'sintese': 15,
                                                   'favor_contra': 15}}
                               if getattr(args, 'universo_forex_25',
                                          False) else {})),
                            stop_flag)
                        _llm_deadline_libera()
                        if _parou:
                            return ('break', None)
                        coleta_fim = monotonic()
                        # v22x36zi (decisão registrada): agente que deu
                        # excecao conta como abstencao (registro no
                        # diagnostico com nome + classe). Se MAIS DA
                        # METADE dos que rodaram falhou: alerta forte
                        # no painel - na DEMO a entrada sai mesmo
                        # assim (decisão registrada).
                        _agentes_erro = (collected.get('agent_errors')
                                         or {})
                        if _agentes_erro:
                            _log_agentes_erro(
                                work_root, _agentes_erro,
                                collected.get('agent_error_fases'),
                                collected.get('agent_error_stacks'))
                        if (len(_agentes_erro) * 2
                                > len(collected['records'])):
                            log_cycle(
                                approved=False, gate_reason='warning',
                                warning='agentes_maioria_falha',
                                agentes_erro=dict(sorted(
                                    _agentes_erro.items())))
                            _alerta_agentes(
                                work_root, _agentes_erro,
                                collected.get('agent_error_fases'))
                        # v22d (registro:41): coleta_span_s omitia a
                        # espera ate o 1o voto — timestamps completos:
                        # inicio/fim da coleta, janela e duracao total.
                        smoke_timing = dict(
                            collection_start_ts=anchor_utc,
                            collection_end_ts=utc(),
                            window_start_ts=entry_s - _janela_entrada,
                            window_end_ts=entry_s)
                        # v22f (Driver 10:47): epochs de candle antes/
                        # depois da coleta no log — prova de fase se
                        # houver novo cycle_candle_rolled.
                        log_cycle(symbol=symbol, approved=False,
                                  gate_reason='collect_window',
                                  cycle_id=cycle_id,
                                  **({'timing_only': True}
                                     if os.environ.get(
                                         'ODT_VOTOS_LOG_REAL') == '1'
                                     else {}),
                                  candle_close_antes=anchor_candle,
                                  candle_close_depois=_candle_close_epoch(
                                      feeds[symbol].snapshot(utc(),
                                                             monotonic())),
                                  candle_anchor_offset_ms=candle_anchor_offset_ms,
                                  timing_etapas_s=_timing_etapas(
                                      ciclo_t0, anchor_mono, coleta_t0,
                                      coleta_fim, None, None, _fases_par),
                                  coleta_span_s=(round(coleta_fim - coleta_t0, 3)
                                                 if type(coleta_t0) in (int, float)
                                                 and type(coleta_fim) in (int, float)
                                                 else None))
                        # v22f (decisão registrada): prazo global — se a
                        # coleta nao fecha ate E-5s, o ciclo e PULADO
                        # com motivo explicito (o smoke v22e das 11:00
                        # caiu no cycle_candle_rolled da reserva com
                        # span 57s, escondendo a causa: coleta longa).
                        if utc_borda() > entry_s - 5:
                            refusals.record(
                                reason='collection_deadline_missed')
                            _depois = _candle_close_epoch(
                                feeds[symbol].snapshot(utc(), monotonic()))
                            log_cycle(
                                symbol=symbol, approved=False,
                                gate_reason='collection_deadline_missed',
                                cycle_id=cycle_id,
                                candle_close_antes=anchor_candle,
                                candle_close_depois=_depois,
                                candle_anchor_offset_ms=candle_anchor_offset_ms)
                            _entries_puladas.add(entry_s)
                            if getattr(args, 'v20_smoke', False):
                                # v22g (Driver 11:24): no smoke o skip
                                # FINALIZA com relatorio completo (votos,
                                # timing, epochs, lag, 0 ordens, rc 0).
                                _rep = _smoke_vote_report(
                                    collected,
                                    getattr(llm, 'calls_log', []),
                                    getattr(llm, 'provider', '?'),
                                    route_models=getattr(llm, 'route_models', None),
                                    gate_reason='collection_deadline_missed',
                                    team=agents, contexts=contexts,
                                    timing=smoke_timing)
                                _rep['candle_close_antes'] = anchor_candle
                                _rep['candle_close_depois'] = _depois
                                _rep['candle_anchor_offset_ms'] = (
                                    candle_anchor_offset_ms)
                                _rep['journaled'] = _smoke_journal(
                                    conn, symbol,
                                    'collection_deadline_missed',
                                    dict(cycle_id=cycle_id,
                                         candle_close_antes=anchor_candle,
                                         candle_close_depois=_depois,
                                         candle_anchor_offset_ms=(
                                             candle_anchor_offset_ms)))
                                _rep['feed_eventos'] = feed_eventos
                                _rep['timing_etapas_s'] = _timing_etapas(
                                    ciclo_t0, anchor_mono, coleta_t0, coleta_fim,
                                    decisao_t0, decisao_fim, _fases_par)
                                print(json.dumps(_rep, ensure_ascii=False,
                                                 indent=1, sort_keys=True))
                                _feed_pub(phase='cycle_done', entry_s=entry_s,
                                              outcome='collection_deadline_missed')
                                # v22m2c (decisão registrada): com --smoke-boundaries N>1
                                # o smoke so sai depois de N bordas; antes disso o
                                # ciclo fecha SEM ordem e o laco segue (pacing/continue
                                # normais) para o ciclo seguinte pos-reconexao.
                                if _v20_smoke_pronto():
                                    return ('return', _v20_smoke_done())
                            await (_sleep_pacing if not _lote else _sleep_zero)(min(max(
                                0.001,
                                entry_s + DURATION_S - _janela_entrada
                                - utc()), 10.0))
                            return ('continue', None)
                    except Exception as exc:
                        refusals.record(reason='vote_collection_failed')
                        # v20 (decisão registrada): nunca cego — tipo, agente e
                        # traceback curto sanitizado no cycle-log.
                        log_cycle(symbol=symbol, approved=False,
                                  gate_reason='vote_collection_failed',
                                  error=_vote_collection_diag(exc))
                        if getattr(args, 'v20_smoke', False):
                            _err = _vote_collection_diag(exc)
                            _jok = _smoke_journal(
                                conn, symbol, 'vote_collection_failed',
                                dict(error=_err))
                            print(json.dumps(dict(
                                provider=getattr(llm, 'provider', '?'),
                                orders=False, demo_only=True,
                                gate_reason='vote_collection_failed',
                                error=_err, journaled=_jok,
                                timing_etapas_s=_timing_etapas(
                                    ciclo_t0, anchor_mono, coleta_t0,
                                    coleta_fim, decisao_t0, decisao_fim,
                                    _fases_par),
                                routes=_smoke_routes(getattr(llm, 'calls_log', []))),
                                ensure_ascii=False, indent=1, sort_keys=True))
                            _feed_pub(phase='cycle_done', entry_s=entry_s,
                                          outcome='vote_collection_failed')
                            # v22m2c (decisão registrada): com --smoke-boundaries N>1
                            # o smoke so sai depois de N bordas; antes disso o
                            # ciclo fecha SEM ordem e o laco segue (pacing/continue
                            # normais) para o ciclo seguinte pos-reconexao.
                            if _v20_smoke_pronto():
                                return ('return', _v20_smoke_done())
                            # v22m2e (Driver 20:44): ciclo concluido SEM sair
                            # (bordas pendentes) NAO recoleta na MESMA borda —
                            # estaciona ate a proxima janela (entry_s distinto)
                            # pelo mecanismo de skip; a espera e OBSERVAVEL
                            # (evento waiting_next_edge) para o controlador
                            # cortar fora da coleta.
                            _entries_puladas.add(entry_s)
                            _feed_pub(phase='waiting_next_edge', entry_s=entry_s,
                                      next_entry_s=entry_s + DURATION_S)
                        return ('continue', None)
                    return ('ok', dict(
                        symbol=symbol, _fallback_este=_fallback_este,
                        _pw=_pw, _wv=_wv, agents=agents,
                        anchor_candle=anchor_candle,
                        anchor_mono=anchor_mono, anchor_utc=anchor_utc,
                        candle_anchor_offset_ms=candle_anchor_offset_ms,
                        coleta_fim=coleta_fim, coleta_t0=coleta_t0,
                        collected=collected, contexts=contexts,
                        cycle_id=cycle_id, mem_ctx=mem_ctx,
                        role_inputs=role_inputs, scope=scope,
                        smoke_timing=smoke_timing, _og=_og, now=now,
                        candidate=candidate, _fases_par=_fases_par,
                        _marca_par=_marca_par))

                async def _consome_par(_estado):
                    nonlocal symbol, role_inputs, _fallback_este
                    nonlocal anchor_candle, anchor_mono, anchor_utc
                    nonlocal collected, contexts, cycle_id, _og, scope
                    nonlocal now, candidate, coleta_t0, coleta_fim
                    nonlocal decisao_t0, decisao_fim, outcome
                    nonlocal _divergencia_reconnect, _c, _conta_nq
                    nonlocal _decisao_ts, _demo96_sem_veto
                    nonlocal _desempate_motivo, _override_log
                    nonlocal _override_piso, _quorum_forcado_lado
                    nonlocal _quote_s, direction, mem_used, ratio
                    nonlocal selection
                    symbol = _estado['symbol']
                    _fallback_este = _estado['_fallback_este']
                    _pw = _estado['_pw']
                    _wv = _estado['_wv']
                    agents = _estado['agents']
                    anchor_candle = _estado['anchor_candle']
                    anchor_mono = _estado['anchor_mono']
                    anchor_utc = _estado['anchor_utc']
                    candle_anchor_offset_ms = _estado[
                        'candle_anchor_offset_ms']
                    coleta_fim = _estado['coleta_fim']
                    coleta_t0 = _estado['coleta_t0']
                    collected = _estado['collected']
                    contexts = _estado['contexts']
                    cycle_id = _estado['cycle_id']
                    mem_ctx = _estado['mem_ctx']
                    role_inputs = _estado['role_inputs']
                    scope = _estado['scope']
                    smoke_timing = _estado['smoke_timing']
                    _og = _estado['_og']
                    now = _estado['now']
                    candidate = _estado['candidate']
                    _fases.clear()
                    _fases.update(_estado['_fases_par'])
                    _marca_ciclo.clear()
                    _marca_ciclo.update(_estado['_marca_par'])
                    # v20 (decisão registrada): R_100 sintetico NAO tem pacote
                    # de noticias — abstencao EXPLICITA do analyst_news
                    # ('no_news_for_synthetic'), nunca confundida com stale.
                    if symbol in SYNTHETIC_SYMBOLS:
                        _rec = (collected.get('records') or {}).get('analyst_news')
                        if type(_rec) is dict and _rec.get('status') != 'available':
                            _rec['reason_code'] = 'no_news_for_synthetic'
                    # v22q2: Fumi forex com pacote stale/ausente = motivo
                    # exato news_stale (decisão registrada; gate Driver 21:59).
                    _marca_news_stale(collected, symbol, utc())
                    # v22x36f: fetch velho >1h/falha = alerta Erros do
                    # motor (relay -> odt_erros), 1x/hora por fontes.
                    _alerta_news_velho(work_root, symbol, utc(),
                                       _alerta_news_estado)
                    # v22j (decisão registrada, item 3): export JSONL por
                    # ciclo (opt-in; mesma fonte do journal).
                    if getattr(args, 'export_votes_jsonl', False):
                        _export_votes_jsonl(work_root, cycle_id,
                                            collected, agents=agents,
                                            contexts=contexts,
                                            utc=utc)
                    # v18: papeis que RECEBERAM o pacote de memoria nesta
                    # decisao (=> pacote projetado no prompt, base.py:71).
                    mem_used = (mem_ctx.delivered_roles
                                if mem_ctx is not None else None)
                    if collected.get('block_new_entries'):
                        refusals.record(reason='tokei_blocked')
                        extra = {}
                        readings = collected.get('role_readings')
                        reading = (readings.get('entry_timer')
                                   if type(readings) is dict else None)
                        if (type(reading) is dict and
                                reading.get('reason_code') == 'high_impact_news'):
                            evidence = _tokei_event_evidence(
                                role_inputs.get('events'), symbol, utc())
                            if evidence is not None:
                                extra['tokei_events'] = evidence
                        # Raiden aprende (decisão registrada): motivo do
                        # bloqueio por volatilidade alta no diario.
                        if (type(reading) is dict and
                                reading.get('reason_code') == 'raiden_vol_alta'):
                            _rat = reading.get('rationale')
                            # rationale vem do raiden_guard_vol (texto
                            # proprio, so numeros); corte defensivo.
                            if type(_rat) is str and _rat:
                                extra['guard_reason'] = _rat[:200]
                        log_cycle(symbol=symbol, approved=False, gate_reason='tokei_blocked',
                                  **extra, **_decision_details(collected, memory_used=mem_used))
                        if getattr(args, 'v20_smoke', False):
                            _rep = _smoke_vote_report(
                                collected, getattr(llm, 'calls_log', []),
                                getattr(llm, 'provider', '?'),
                                route_models=getattr(llm, 'route_models', None),
                                gate_reason='tokei_blocked', team=agents,
                                contexts=contexts, timing=smoke_timing)
                            _rep['journaled'] = _smoke_journal(
                                conn, symbol, 'tokei_blocked',
                                _decision_details(collected,
                                                  memory_used=mem_used))
                            _rep['feed_eventos'] = feed_eventos
                            _rep['timing_etapas_s'] = _timing_etapas(
                                ciclo_t0, anchor_mono, coleta_t0, coleta_fim,
                                decisao_t0, decisao_fim, _fases)
                            print(json.dumps(_rep, ensure_ascii=False, indent=1,
                                             sort_keys=True))
                            _feed_pub(phase='cycle_done', entry_s=entry_s,
                                          outcome='tokei_blocked')
                            # v22m2c (decisão registrada): com --smoke-boundaries N>1
                            # o smoke so sai depois de N bordas; antes disso o
                            # ciclo fecha SEM ordem e o laco segue (pacing/continue
                            # normais) para o ciclo seguinte pos-reconexao.
                            if _v20_smoke_pronto():
                                return ('return', _v20_smoke_done())
                            # v22m2e (Driver 20:44): ciclo concluido SEM sair
                            # (bordas pendentes) NAO recoleta na MESMA borda —
                            # estaciona ate a proxima janela (entry_s distinto)
                            # pelo mecanismo de skip; a espera e OBSERVAVEL
                            # (evento waiting_next_edge) para o controlador
                            # cortar fora da coleta.
                            _entries_puladas.add(entry_s)
                            _feed_pub(phase='waiting_next_edge', entry_s=entry_s,
                                      next_entry_s=entry_s + DURATION_S)
                        return ('continue', None)
                    # v21 (registro:35): GATE pos-coleta — se o
                    # candle do ciclo VIROU durante a coleta, os votos
                    # deste ciclo EXPIRAM: sem selecao nem reserva.
                    _snapshot_pos_coleta = feeds[symbol].snapshot(utc(), monotonic())
                    _cur_pc = _candle_close_epoch(_snapshot_pos_coleta)
                    _rolou_pc = _cycle_candle_rolled(anchor_candle, _cur_pc)
                    _tol_pc = (_candle_roll_tolerado(
                        anchor_candle, _cur_pc, utc_borda(), entry_s)
                        if _rolou_pc else None)
                    _marca_ciclo['tolerancia_1_candle'] = (
                        'sim' if _tol_pc is not None else 'nao')
                    if type(anchor_candle) in (int, float):
                        _marca_ciclo['candle_idade_s'] = (
                            _tol_pc if _tol_pc is not None else round(
                                utc() - anchor_candle, 3))
                    if _tol_pc is None and _rolou_pc:
                        refusals.record(reason='cycle_candle_rolled')
                        log_cycle(symbol=symbol, approved=False,
                                  gate_reason='cycle_candle_rolled',
                                  **_decision_details(collected,
                                                      memory_used=mem_used))
                        if getattr(args, 'v20_smoke', False):
                            _rep = _smoke_vote_report(
                                collected, getattr(llm, 'calls_log', []),
                                getattr(llm, 'provider', '?'),
                                route_models=getattr(llm, 'route_models', None),
                                gate_reason='cycle_candle_rolled',
                                team=agents, contexts=contexts,
                                timing=smoke_timing)
                            _rep['journaled'] = _smoke_journal(
                                conn, symbol, 'cycle_candle_rolled',
                                _decision_details(collected,
                                                  memory_used=mem_used))
                            _rep['feed_eventos'] = feed_eventos
                            _rep['timing_etapas_s'] = _timing_etapas(
                                ciclo_t0, anchor_mono, coleta_t0, coleta_fim,
                                decisao_t0, decisao_fim, _fases)
                            print(json.dumps(_rep, ensure_ascii=False, indent=1,
                                             sort_keys=True))
                            _feed_pub(phase='cycle_done', entry_s=entry_s,
                                          outcome='candle_virou_na_coleta')
                            # v22m2c (decisão registrada): com --smoke-boundaries N>1
                            # o smoke so sai depois de N bordas; antes disso o
                            # ciclo fecha SEM ordem e o laco segue (pacing/continue
                            # normais) para o ciclo seguinte pos-reconexao.
                            if _v20_smoke_pronto():
                                return ('return', _v20_smoke_done())
                            # v22m2e (Driver 20:44): ciclo concluido SEM sair
                            # (bordas pendentes) NAO recoleta na MESMA borda —
                            # estaciona ate a proxima janela (entry_s distinto)
                            # pelo mecanismo de skip; a espera e OBSERVAVEL
                            # (evento waiting_next_edge) para o controlador
                            # cortar fora da coleta.
                            _entries_puladas.add(entry_s)
                            _feed_pub(phase='waiting_next_edge', entry_s=entry_s,
                                      next_entry_s=entry_s + DURATION_S)
                        return ('continue', None)
                    from engine.agents.directional_selection import select
                    decisao_t0 = monotonic()
                    try:
                        selection = (_fb_sel if _fallback_este else select(
                            collected['records'], trusted_scope=scope,
                            eligible_symbols=frozenset({symbol}),
                            received_mono=collected['received_mono'],
                            now_mono=monotonic(),
                            cycle_anchor_mono=anchor_mono,
                            policy_weights=_pw,
                            profile='forex_v1', trusted_stake=1,
                            weight_version=_wv, config_version=VERSION,
                            memory_version=e4_mem_ver, extra_symbols=extra_syms))
                    except Exception as _exc_sel:
                        refusals.record(reason='selection_failed')
                        # v22t (o dono/assistente, item 2): single-flight
                        # por borda — falha de selecao ENCERRA a borda
                        # (uma decisao por borda, idempotente); sem isso
                        # o laco recoletava o MESMO cycle_id ate o
                        # deadline (DRY 2adaa1e 23:00: 4 coletas +
                        # deadline_missed, causa raiz: 'news_stale' fora
                        # do ABSENCE rejeitava o envelope inteiro).
                        _depois = _candle_close_epoch(
                            feeds[symbol].snapshot(utc(), monotonic()))
                        log_cycle(symbol=symbol, approved=False,
                                  gate_reason='selection_failed',
                                  gate_erro=type(_exc_sel).__name__,
                                  gate_erro_codigo=_codigo_selecao(_exc_sel),
                                  cycle_id=cycle_id,
                                  candle_close_antes=anchor_candle,
                                  candle_close_depois=_depois,
                                  candle_anchor_offset_ms=candle_anchor_offset_ms,
                                  timing_etapas_s=_timing_etapas(
                                      ciclo_t0, anchor_mono, coleta_t0,
                                      coleta_fim, decisao_t0, monotonic(),
                                      _fases),
                                  coleta_span_s=(round(coleta_fim - coleta_t0, 3)
                                                 if type(coleta_t0) in (int, float)
                                                 and type(coleta_fim) in (int, float)
                                                 else None))
                        _entries_puladas.add(entry_s)
                        return ('continue', None)
                    _quorum_forcado_lado = None
                    _desempate_motivo = None
                    # Itens 1/21: toggles DEMO 96 do Ajustes (relidos
                    # por decisao; mudanca registrada no journal).
                    _toggles96 = _toggles96_ciclo(conn, work_root, entry_s)
                    # Item 18 (ordem registrada 03/12): medicao pura da
                    # forca do dolar - 1 linha por ciclo, so registro e
                    # exibicao, ZERO influencia no voto (contexto dos
                    # agentes = item futuro separado, default OFF).
                    if _DXY18_ULTIMO['entry_s'] != entry_s:
                        _DXY18_ULTIMO['entry_s'] = entry_s
                        _lig18, _err18 = le_flag_dolar_amplo_medicao()
                        if _err18 is not None:
                            import logging as _log18
                            _log18.getLogger('odt.cadeia').error(
                                '%s', _err18)
                        if _lig18:
                            try:
                                _m18 = mede_dolar_contexto(
                                    work_root,
                                    (role_inputs or {}).get('usd_context'))
                                if _m18 is not None:
                                    log_cycle(
                                        symbol=None, approved=False,
                                        gate_reason='dolar_contexto',
                                        cycle_id=None,
                                        dolar_contexto=_m18)
                            except Exception:
                                refusals.record(
                                    reason='dolar_contexto_falhou')
                    if _fallback_este:
                        _ap = _aprovados_borda.get(symbol) or {}
                        _quorum_forcado_lado = _ap.get('quorum_forcado')
                        _desempate_motivo = _ap.get('desempate')
                    if getattr(selection, 'result', None) not in ('CALL', 'PUT'):
                        _lado_sem_voto = None if _fallback_este else (
                            _lado_demo96_sem_voto(
                                args, auth, _toggles96, collected.get('records'),
                                symbol=symbol, ordem_borda=_ordem_borda,
                                ranking_borda=_pares_rankeados,
                                snapshot=_snapshot_pos_coleta,
                                # Empilhar: par ocupado segue alvo;
                                # direcao oposta bloqueia pos-voto.
                                pares_ocupados=()))
                        refusals.record(reason='no_quorum')
                        log_cycle(symbol=symbol, approved=False, gate_reason='no_quorum',
                                  **_decision_details(collected, selection, memory_used=mem_used))
                        if getattr(args, 'persist_panel_db', False):
                            # v22m2f7c (decisão registrada, opcao escolhida):
                            # ciclo REAL de DEMO com o painel avaliando e
                            # persistindo signals/votes, SEM ordens, o
                            # mesmo caminho do app de verdade. no_quorum
                            # TAMBEM e ciclo avaliado (approved=0).
                            # NENHUM evento CYCLE novo: o contrato do
                            # harness conta os pontos de emissao (7/5);
                            # o controlador do teste 4 observa a
                            # conclusao pelo PROPRIO run.sqlite (as
                            # linhas persistidas) com o runner vivo.
                            if (not _fallback_este) and _ja_decidiu_borda(
                                    conn, symbol=symbol,
                                    epoch_ini=anchor_candle,
                                    epoch_fim=anchor_candle):
                                # v22n f8 (decisão registrada): borda JA
                                # decidida (crash/reabertura): NAO
                                # decide de novo — 0 linhas novas.
                                log_cycle(symbol=symbol, approved=False,
                                          gate_reason='skip_already_decided',
                                          **_decision_details(
                                              collected, selection,
                                              memory_used=mem_used))
                                _entries_puladas.add(entry_s)
                                return ('continue', None)
                            _persist_panel_cycle(
                                conn, symbol=symbol, epoch=anchor_candle,
                                collected=collected, selection=selection)
                            if getattr(args, 'persist_panel_json', ''):
                                # v22n f9g (decisão registrada): espelho
                                # JSON do MESMO ciclo (fechar/reabrir
                                # nunca duplica: a borda ja gravada e
                                # pulada dentro do append).
                                append_panel_cycle_json_debounced(
                                    args.persist_panel_json,
                                    symbol=symbol, epoch=anchor_candle,
                                    collected=collected,
                                    selection=selection, version=VERSION)
                            # Issue #268 (decisão registrada 09/12, frente b):
                            # no_quorum no caminho do painel TAMBEM alimenta
                            # o candidato do FALLBACK_FORCADO com o lado
                            # forcado computado dos votos validos do candle
                            # (entrada SEMPRE, DEMO only, marca quorum=nao),
                            # quando o perfil demo96 tem entradas forcadas
                            # ligadas. Sem isto o ensaio nunca tinha
                            # candidato e o forcado morria em
                            # fallback_sem_orcamento/sem_voto (evidencia:
                            # trial_20261209-080400, 2 bordas seguidas).
                            # Sem voto valido, candidato somente com candle
                            # DEMO elegivel. O painel nao despacha diretamente.
                            _conta_nq_fb = (
                                'DEMO'
                                if (auth.get('environment') == 'demo'
                                    and auth.get('verified') is True
                                    and auth.get('account_type') == 'demo')
                                else None)
                            if (not _fallback_este
                                    and _perfil_demo96_ativo(
                                        args, _conta_nq_fb)
                                    and not _toggles96[
                                        'demo96_sem_entradas_forcadas']
                                    and (_lado_sem_voto is not None
                                         or _votos_disponiveis_demo96(
                                             collected.get('records')) > 0)):
                                if _lado_sem_voto is not None:
                                    _lado_fb = _lado_sem_voto
                                    _desempate_fb = 'sem_voto'
                                else:
                                    (_lado_fb,
                                     _desempate_fb) = _lado_forcado_demo96(
                                        collected.get('records'), agents)
                                if _lado_fb is not None:
                                    _registra_candidato_forcado(
                                        _aprovados_borda, symbol,
                                        direction=_lado_fb,
                                        collected=collected,
                                        selection=selection,
                                        quorum_forcado=_lado_fb,
                                        desempate=_desempate_fb,
                                        anchor_mono=anchor_mono,
                                        anchor_utc=anchor_utc)
                            _entries_puladas.add(entry_s)
                            return ('continue', None)
                        if getattr(args, 'v20_smoke', False):
                            # 0 sinais: o relatorio traz o motivo da
                            # abstencao POR AGENTE (qual limiar falhou).
                            _rep = _smoke_vote_report(
                                collected, getattr(llm, 'calls_log', []),
                                getattr(llm, 'provider', '?'),
                                route_models=getattr(llm, 'route_models', None),
                                gate_reason='no_quorum', team=agents,
                                contexts=contexts, timing=smoke_timing)
                            _rep['journaled'] = _smoke_journal(
                                conn, symbol, 'no_quorum',
                                _decision_details(collected, selection,
                                                  memory_used=mem_used))
                            _rep['feed_eventos'] = feed_eventos
                            _rep['timing_etapas_s'] = _timing_etapas(
                                ciclo_t0, anchor_mono, coleta_t0, coleta_fim,
                                decisao_t0, decisao_fim, _fases)
                            print(json.dumps(_rep, ensure_ascii=False, indent=1,
                                             sort_keys=True))
                            _feed_pub(phase='cycle_done', entry_s=entry_s,
                                          outcome='no_quorum')
                            # v22m2c (decisão registrada): com --smoke-boundaries N>1
                            # o smoke so sai depois de N bordas; antes disso o
                            # ciclo fecha SEM ordem e o laco segue (pacing/continue
                            # normais) para o ciclo seguinte pos-reconexao.
                            if _v20_smoke_pronto():
                                return ('return', _v20_smoke_done())
                            # v22m2e (Driver 20:44): ciclo concluido SEM sair
                            # (bordas pendentes) NAO recoleta na MESMA borda —
                            # estaciona ate a proxima janela (entry_s distinto)
                            # pelo mecanismo de skip; a espera e OBSERVAVEL
                            # (evento waiting_next_edge) para o controlador
                            # cortar fora da coleta.
                            _entries_puladas.add(entry_s)
                            _feed_pub(phase='waiting_next_edge', entry_s=entry_s,
                                      next_entry_s=entry_s + DURATION_S)
                        # v22p (Driver 21:14, DRY 056): no_quorum no caminho
                        # DRY puro (sem smoke/panel) NAO marcava a borda e o
                        # laco externo recoletava a MESMA borda em loop
                        # quente (~3 coletas/s observadas; sem chamada LLM
                        # quando os votos faltam por insumo). Borda avaliada
                        # = concluida: marca e segue para a proxima janela,
                        # como os caminhos smoke/panel ja faziam.
                        # v22x4 (decisão registrada): no perfil DEMO 96 de
                        # PRODUCAO o no_quorum NAO impede a entrada -
                        # entra no lado majoritario (US$1, DEMO only,
                        # fail-closed fora de DEMO), marcada quorum=nao
                        # no banco e quorum_forcado=sim no cycle-log.
                        # Sem a flag (DRY do teste 1) o quorum REAL
                        # segue exigido: nada muda.
                        _conta_nq = ('DEMO'
                                     if (auth.get('environment') == 'demo'
                                         and auth.get('verified') is True
                                         and auth.get('account_type') == 'demo')
                                     else None)
                        if _perfil_demo96_ativo(args, _conta_nq):
                            # Itens 1/21 (ordem registrada 03/12):
                            # interruptor A ligado = a entrada forcada
                            # sem quorum fica DESLIGADA mesmo no DEMO 96
                            # (o no_quorum segue o fluxo normal).
                            if _toggles96['demo96_sem_entradas_forcadas']:
                                log_cycle(symbol=symbol, approved=False,
                                          gate_reason=(
                                              'no_quorum_toggle_ajustes'))
                                _entries_puladas.add(entry_s)
                                return ('continue', None)
                            # decisão registrada: entrada SEMPRE - maioria,
                            # soma de confianca no empate, TimeMachine
                            # no empate total.
                            if _votos_disponiveis_demo96(
                                    collected.get('records')) == 0:
                                log_cycle(symbol=symbol, approved=False,
                                          gate_reason='no_quorum_sem_voto',
                                          **_decision_details(collected, selection,
                                                              memory_used=mem_used))
                                if not _fallback_este:
                                    _quorum_forcado_lado = _lado_sem_voto
                                    _desempate_motivo = 'sem_voto'
                            else:
                                (_quorum_forcado_lado,
                                 _desempate_motivo) = (
                                    _lado_forcado_demo96(
                                        collected.get('records'), agents))
                        if _quorum_forcado_lado is None:
                            if (_desempate_motivo == 'sem_voto'
                                    and not _pares_rankeados
                                    and _alvo_demo96_sem_voto(
                                        _ordem_borda, _pares_rankeados) is None):
                                log_cycle(symbol=symbol, approved=False,
                                          gate_reason='sem_voto_eurusd_inelegivel')
                            # v22x37zz25: saida que era silenciosa agora deixa linha.
                            log_cycle(symbol=symbol, approved=False,
                                      gate_reason='forcado_sem_lado')
                            _entries_puladas.add(entry_s)
                            return ('continue', None)
                        # lado majoritario definido: cai no fluxo de
                        # ordem abaixo com a marca de quorum forcado.
                    # v22x37h (decisão registrada): DEMO = alerta + quorum
                    # forcado/FALLBACK_FORCADO (E-8) com todos os gates;
                    # so no REAL (conta nao DEMO verificada) a maioria
                    # abstida por excecao BLOQUEIA a ordem do ciclo.
                    if _bloqueia_maioria_abstida(collected, auth):
                        log_cycle(symbol=symbol, approved=False,
                                  gate_reason='maioria_abstida')
                        _entries_puladas.add(entry_s)
                        return ('continue', None)
                    decisao_fim = monotonic()
                    _decisao_ts = utc_borda()
                    direction = (selection.result
                                 if getattr(selection, 'result', None)
                                 in ('CALL', 'PUT')
                                 else _quorum_forcado_lado)
                    # Itens 1/21: interruptor B - no DEMO 96, decisao
                    # CALL/PUT em volatilidade extrema (faixa do Raiden,
                    # fonte unica) vira SOMBRA medida em vez de entrada.
                    if (_toggles96['demo96_vol_extrema_sombra']
                            and direction in ('CALL', 'PUT')
                            and _perfil_demo96_ativo(
                                args,
                                'DEMO'
                                if (auth.get('environment') == 'demo'
                                    and auth.get('verified') is True
                                    and auth.get('account_type') == 'demo')
                                else None)
                            and _banda96_vol(contexts)):
                        try:
                            _persist_sombra_decisao_3b(
                                conn, symbol=symbol, direction=direction,
                                epoch=int(entry_s),
                                motivo='vol_extrema_sombra')
                        except Exception:
                            refusals.record(
                                reason='sombra_vol_extrema_persist_falhou')
                        log_cycle(symbol=symbol, direction=direction,
                                  approved=False,
                                  gate_reason='vol_extrema_sombra')
                        _entries_puladas.add(entry_s)
                        return ('continue', None)
                    if (getattr(args, 'export_votes_jsonl', False)
                            and direction in ('CALL', 'PUT')):
                        # update1 (passo 3, Quadro 30/11): export com o
                        # ajuste REAL pos-direcao consolidada (mesmo
                        # calculo de _decision_details); substitui a
                        # linha legada do ciclo escrita na coleta.
                        # Sem ajuste computavel = linha legada fica.
                        _ajuste_exp = _atlas_ajuste_consolidado(
                            collected.get('records'), direction,
                            (role_inputs or {}).get('usd_context')
                            if type(role_inputs) is dict else None,
                            symbol, work_root=work_root)
                        if type(_ajuste_exp) is dict:
                            _export_votes_jsonl(
                                work_root, cycle_id, collected,
                                agents=agents, contexts=contexts,
                                ajuste=_ajuste_exp, utc=utc)
                    if (not _fallback_este
                            and direction in ('CALL', 'PUT')):
                        # v22x37a: candidato do FALLBACK_FORCADO E-8s
                        # (votos/selecao reais da borda preservados).
                        _aprovados_borda[symbol] = dict(
                            direction=direction, collected=collected,
                            selection=selection,
                            quorum_forcado=_quorum_forcado_lado,
                            desempate=_desempate_motivo,
                            anchor_mono=anchor_mono,
                            anchor_utc=anchor_utc)
                    if getattr(args, 'persist_panel_db', False):
                        # v22m2f7c (decisão registrada, opcao escolhida):
                        # ciclo REAL avaliado, painel persistido no
                        # run.sqlite (signal+votos reais+decision
                        # approved=1 stake 0) e NENHUMA ordem/quote/
                        # reserva: o caminho de ordem inteiro abaixo e
                        # saltado. Sem dado ficticio; estaciona ate a
                        # proxima borda. NENHUM evento CYCLE novo
                        # (contrato do harness conta os pontos 7/5): a
                        # conclusao e observada pelo run.sqlite.
                        if (not _fallback_este) and _ja_decidiu_borda(
                                conn, symbol=symbol,
                                epoch_ini=anchor_candle,
                                epoch_fim=anchor_candle):
                            # v22n f8 (decisão registrada): borda JA
                            # decidida (crash/reabertura): NAO decide
                            # de novo — 0 linhas novas, estaciona.
                            log_cycle(symbol=symbol, direction=direction,
                                      approved=False,
                                      gate_reason='skip_already_decided',
                                      **_decision_details(
                                          collected, selection,
                                          memory_used=mem_used))
                            _entries_puladas.add(entry_s)
                            return ('continue', None)
                        _persist_panel_cycle(
                            conn, symbol=symbol, epoch=anchor_candle,
                            collected=collected, selection=selection)
                        if getattr(args, 'persist_panel_json', ''):
                            # v22n f9g (decisão registrada): espelho JSON do
                            # MESMO ciclo aprovado (sem ordem), aditivo.
                            append_panel_cycle_json_debounced(
                                args.persist_panel_json,
                                symbol=symbol, epoch=anchor_candle,
                                collected=collected,
                                selection=selection, version=VERSION)
                        # Recusa REAL de dispatch (o gate do operador
                        # barrou o caminho de ordem): garante o snapshot
                        # de recusas no disco ainda com o runner vivo.
                        refusals.record(reason='panel_db_no_order')
                        log_cycle(symbol=symbol, direction=direction,
                                  approved=False,
                                  gate_reason='panel_db_no_order',
                                  **_decision_details(
                                      collected, selection,
                                      memory_used=mem_used))
                        _entries_puladas.add(entry_s)
                        return ('continue', None)
                    if getattr(args, 'v20_smoke', False):
                        # v20 (decisão registrada): smoke de 1 ciclo REAL — votos
                        # + gate Tokei + Atlas registrados no BANCO pelo
                        # fluxo normal (journal); saida estrutural ANTES de
                        # qualquer quote/ordem (executor travado em dry-run).
                        _det = _decision_details(collected, selection, memory_used=mem_used)
                        journaled = _smoke_journal(
                            conn, symbol, 'v20_smoke_no_order', _det)
                        _rep = _smoke_vote_report(
                            collected, getattr(llm, 'calls_log', []),
                            getattr(llm, 'provider', '?'),
                            route_models=getattr(llm, 'route_models', None),
                            gate_reason='v20_smoke_no_order', team=agents,
                            contexts=contexts, timing=smoke_timing)
                        _rep['journaled'] = journaled
                        _rep['feed_eventos'] = feed_eventos
                        _rep['timing_etapas_s'] = _timing_etapas(
                            ciclo_t0, anchor_mono, coleta_t0, coleta_fim,
                            decisao_t0, decisao_fim, _fases)
                        print(json.dumps(_rep, ensure_ascii=False, indent=1,
                                         sort_keys=True))
                        log_cycle(symbol=symbol, direction=direction,
                                  approved=False, gate_reason='v20_smoke_no_order',
                                  **_det)
                        _feed_pub(phase='cycle_done', entry_s=entry_s,
                                      outcome='v20_smoke_no_order')
                        # v22m2c (decisão registrada): com --smoke-boundaries N>1
                        # o smoke so sai depois de N bordas; antes disso o
                        # ciclo fecha SEM ordem e o laco segue (pacing/continue
                        # normais) para o ciclo seguinte pos-reconexao.
                        if _v20_smoke_pronto():
                            return ('return', _v20_smoke_done())
                        # v22m2e (Driver 20:44): ciclo concluido SEM sair
                        # (bordas pendentes) NAO recoleta na MESMA borda —
                        # estaciona ate a proxima janela (entry_s distinto)
                        # pelo mecanismo de skip; a espera e OBSERVAVEL
                        # (evento waiting_next_edge) para o controlador
                        # cortar fora da coleta.
                        _entries_puladas.add(entry_s)
                        _feed_pub(phase='waiting_next_edge', entry_s=entry_s,
                                  next_entry_s=entry_s + DURATION_S)
                        return ('continue', None)
                    if _e4_reopen_blocks_buy(args):
                        # v19 (registro:50): reabertura = REANALISE
                        # SOMENTE; BUY novo NUNCA e despachado na
                        # tentativa de reopen (0 BUY estrutural).
                        log_cycle(symbol=symbol, direction=direction,
                                  approved=False, gate_reason='e4_reopen_no_buy',
                                  **_decision_details(collected, selection,
                                                      memory_used=mem_used))
                        return ('continue', None)
                    if (not _fallback_este) and _ja_decidiu_borda(
                            conn, symbol=symbol,
                            epoch_ini=entry_s - 3, epoch_fim=entry_s + 1):
                        # v22n f8 (decisão registrada): JA existe decisao
                        # gravada para ESTA borda (a reserva acontece
                        # nos 1.5s finais antes de entry_s; a janela
                        # cobre o epoch persistido). Reabertura apos
                        # crash NAO decide de novo — com stake real
                        # isso poderia virar entrada duplicada.
                        log_cycle(symbol=symbol, direction=direction,
                                  approved=False,
                                  gate_reason='skip_already_decided',
                                  **_decision_details(collected, selection,
                                                      memory_used=mem_used))
                        _entries_puladas.add(entry_s)
                        return ('continue', None)
                    _quote_t0 = monotonic()
                    try:
                        quote = await asyncio.wait_for(
                            session.proposal(symbol=symbol, direction=direction),
                            QUOTE_TIMEOUT_S)
                        _quote_s = round(monotonic() - _quote_t0, 3)
                    except Exception as quote_exc:
                        # v22m (Driver v22m test_10, idem sonda): queda da
                        # sessao no quote do caminho de ordem: reauth +
                        # gate; NUNCA retentar este ciclo/ordem.
                        if (_reconnect_on
                                and isinstance(quote_exc,
                                               DemoReadOnlyError)):
                            _gate = await _reconecta_e_concilia()
                            if _gate == 'ok':
                                return ('continue', None)
                            outcome = 'manual_review_reconnect_diverged'
                            _divergencia_reconnect = True
                            return ('break', None)
                        refusals.record(reason='quote_failed')
                        # v22x4 hotfix 9b (decisão registrada): diag da
                        # excecao do quote na linha do gate.
                        log_cycle(symbol=symbol, direction=direction,
                                  approved=False, gate_reason='quote_failed',
                                  **_diag_exc(quote_exc))
                        _entries_puladas.add(entry_s)
                        return ('continue', None)
                    try:
                        ratio = Decimal(str(quote['payout'])) / Decimal(str(quote['ask_price']))
                    except Exception:
                        refusals.record(reason='quote_invalid')
                        # v22x37zz25: saida que era silenciosa agora deixa linha.
                        log_cycle(symbol=symbol, direction=direction,
                                  approved=False, gate_reason='quote_invalid',
                                  quote_s=_quote_s)
                        _entries_puladas.add(entry_s)
                        return ('continue', None)
                    _abaixo_piso = ratio < MIN_PAYOUT_TOTAL
                    _override_piso = False
                    # v22x4 (Driver gate 01:33): conta confirmada em
                    # runtime pela API (auth da sessao); REAL ou nao
                    # verificado = None = piso duro.
                    # v22x4 (decisão registrada): alem do ambiente
                    # verificado, exige a prova account_type=='demo'
                    # da API autenticada (equivalente is_virtual).
                    _conta_rt = ('DEMO'
                                 if (auth.get('environment') == 'demo'
                                     and auth.get('verified') is True
                                     and auth.get('account_type') == 'demo')
                                 else None)
                    # v22x10 (decisão registrada): no DEMO 96 o veto de
                    # payout NUNCA termina sem entrada - inclusive na
                    # RE-QUOTAGEM da reserva (a 1a quote pode bater o
                    # piso e a da reserva cair abaixo: antes o veto da
                    # reserva abortava a entrada aprovada - falha real
                    # do continuo 06:45, PAYOUT_BELOW_MIN com o feed em
                    # 1,77). Piso da reserva = 1 (neutro) com o perfil
                    # DEMO 96 autenticado; fora dele, piso duro 1.75.
                    # Itens 1/21: interruptor A ligado = sem override
                    # de piso nem troca de par (piso duro volta a valer).
                    _demo96_sem_veto = (
                        _perfil_demo96_ativo(args, _conta_rt)
                        and not _toggles96['demo96_sem_entradas_forcadas'])
                    if _abaixo_piso:
                        # v22x4 hotfix 9b (decisão registrada): diagnostico
                        # do override no log (conta que chegou, motivo
                        # do veto, payouts do universo).
                        (_override_piso, _override_motivo,
                         _override_cands) = _payout_override_diag(
                            args, symbols, feeds, utc=utc,
                            monotonic=monotonic,
                            conta_confirmada=_conta_rt)
                        _override_log = dict(
                            conta_override=(_conta_rt or 'None'),
                            override_motivo=_override_motivo,
                            candidatos_payouts=_override_cands)
                    if (_abaixo_piso and not _override_piso
                            and not _toggles96['demo96_sem_entradas_forcadas']
                            and _perfil_demo96_ativo(args, _conta_rt)):
                        # v22x4 hotfix 9b (decisão registrada): no DEMO 96 o
                        # veto por payout NUNCA termina sem entrada.
                        # Outro par com payout >= piso: troca para o 1o
                        # candidato do ranking e re-quota com a direcao
                        # do ciclo. Quote novo < piso: entra marcado.
                        # Falha de quote na troca ou ranking todo
                        # abaixo: entra marcado no par atual (melhor
                        # ranking abaixo do piso).
                        _novo_par = None
                        try:
                            _cands_sw = _candidatos_universo(
                                list(symbols or ()), feeds,
                                utc=utc, monotonic=monotonic)
                        except Exception:
                            _cands_sw = []
                        # Troca por payout: empilhar na mesma direcao e
                        # permitido; exclui so par com contrato aberto
                        # em direcao OPOSTA a da troca. Opt-in.
                        _troca_excluir = set()
                        if os.environ.get(
                                'ODT_PAR_TROCA_EXCLUI_OCUPADOS') == '1':
                            _troca_excluir = {
                                a['symbol'] for a in _ativos_abertos(conn)
                                if a['direction'] in ('CALL', 'PUT')
                                and a['direction'] != direction}
                            for _sj in list(symbols or ()):
                                try:
                                    if _janela_contrato_ativa(
                                            _janelas_contrato.get(_sj),
                                            entry_s):  # v22x38b (19:08)
                                        _troca_excluir.add(_sj)
                                except Exception:
                                    pass
                        _novo_par_sem_voto = _escolhe_par_troca(
                            _cands_sw, symbol, MIN_PAYOUT_TOTAL,
                            _troca_excluir)
                        # decisão registrada: so troca para par com voto proprio
                        # da borda na mesma direcao; senao entra marcado
                        # no par original (payout_abaixo_piso).
                        _cands_votos = [
                            _c for _c in _cands_sw
                            if _par_troca_tem_voto_proprio(
                                _aprovados_borda, _c.get('symbol'),
                                direction)]
                        _novo_par = _escolhe_par_troca(
                            _cands_votos, symbol, MIN_PAYOUT_TOTAL,
                            _troca_excluir)
                        if _novo_par is None:
                            _override_piso = True
                            _override_motivo = 'ranking_abaixo_piso'
                            _override_log = dict(
                                _override_log,
                                override_motivo=_override_motivo)
                            if _novo_par_sem_voto is not None:
                                _override_log = dict(
                                    _override_log,
                                    par_troca_recusada=_novo_par_sem_voto,
                                    par_troca_recusa_motivo=(
                                        'sem_voto_proprio'))
                        else:
                            try:
                                _q2 = await asyncio.wait_for(
                                    session.proposal(
                                        symbol=_novo_par,
                                        direction=direction),
                                    QUOTE_TIMEOUT_S)
                                _r2 = (Decimal(str(_q2['payout']))
                                       / Decimal(str(_q2['ask_price'])))
                                log_cycle(
                                    symbol=symbol, direction=direction,
                                    approved=True,
                                    gate_reason='par_trocado',
                                    par_trocado_de=symbol,
                                    par_trocado_para=_novo_par,
                                    par_trocado_votos_proprios='sim',
                                    payout=float(_r2),
                                    **_override_log)
                                symbol, quote, ratio = _novo_par, _q2, _r2
                                _abaixo_piso = _r2 < MIN_PAYOUT_TOTAL
                                if _abaixo_piso:
                                    _override_piso = True
                                    _override_motivo = (
                                        'par_trocado_abaixo_piso')
                                    _override_log = dict(
                                        _override_log,
                                        override_motivo=_override_motivo)
                            except Exception as _sw_exc:
                                _override_piso = True
                                _override_motivo = 'quote_troca_falhou'
                                _override_log = dict(
                                    _override_log,
                                    override_motivo=_override_motivo,
                                    **_diag_exc(_sw_exc))
                    if _abaixo_piso and not _override_piso:
                        refusals.record(reason='payout_below_min')
                        # v22x4 hotfix 9b (Driver 03:00): a recusa por
                        # payout TAMBEM mostra se a entrada forcada do
                        # demo 96 selecionou o lado (quorum real nao
                        # alcancado) — antes era invisivel nesta linha.
                        log_cycle(symbol=symbol, direction=direction, approved=False,
                                  gate_reason='payout_below_min', payout=float(ratio),
                                  **_override_log,
                                  **({'quorum_forcado': 'sim',
                                      'desempate': _desempate_motivo}
                                     if _quorum_forcado_lado else {}),
                                  **_decision_details(collected, selection, memory_used=mem_used))
                        # v22x3 (DRY 00:45): recusa e DECISAO da borda
                        # - sem recoleta do mesmo par/cycle_id.
                        _entries_puladas.add(entry_s)
                        return ('continue', None)
                    if _override_piso:
                        # v22x3 (decisão registrada): entrada marcada; a
                        # reserva usa piso 1.0 (sem piso) SO neste
                        # caminho e a memoria do par grava o aprendizado.
                        log_cycle(symbol=symbol, direction=direction,
                                  approved=True, payout=float(ratio),
                                  payout_abaixo_piso='sim',
                                  **_override_log,
                                  **_decision_details(collected, selection,
                                                      memory_used=mem_used))
                        try:
                            from engine.data.pair_memory import (
                                record as _pm_rec)
                            _pm_rec(str(work_root / 'pair-memory'),
                                    symbol, 'decision',
                                    {'payout_abaixo_piso': True,
                                     'payout': str(ratio),
                                     'direction': direction},
                                    ts_epoch=utc())
                        except Exception as _exc:
                            print(json.dumps(dict(
                                pair_memory_write_error=
                                type(_exc).__name__),
                                allow_nan=False, sort_keys=True))
                    if _direcao_oposta_aberta(conn, symbol, direction):
                        # Empilhar so na mesma direcao: oposta no mesmo
                        # par bloqueia (analise seguiu, compra nao).
                        refusals.record(reason='direcao_oposta_par')
                        log_cycle(symbol=symbol, direction=direction,
                                  approved=False,
                                  gate_reason='direcao_oposta_par')
                        return ('continue', None)
                    if _multi_par_ativo and not _fallback_este:
                        # No DEMO 96, o candidato sem votos fica no fallback
                        # da borda: nao disputa vaga por confianca inventada,
                        # nem gera ordem extra se o pipeline votado operar.
                        if _demo96_paralelo and _desempate_motivo == 'sem_voto':
                            return ('continue', None)
                        # 3B etapa 3b-runner (Quadro 18:38): multi NAO compra inline -
                        # grava o pacote do tail por contrato e segue a fila; a
                        # orquestracao pos-pipeline executa as compras aprovadas
                        # (sem teto numerico nem por par) + sombras.
                        # OFF/fallback: verbatim (tail inline abaixo).
                        _ap3 = _aprovados_borda.setdefault(symbol, {})
                        _ap3['pk_3b'] = dict(_pk_atual_3b(), multi_3b=True)
                        if symbol not in _staged_3b:
                            _staged_3b.append(symbol)
                        return ('continue', None)
                    _r_tail_3b = await _tail_compra_borda()
                    if _r_tail_3b == 'retry_borda':
                        return ('continue', None)
                    return ('break', None)

                _votos_lote_borda = {}
                while True:
                    # v22x37b (decisão registrada): o gatilho sequencial do fallback
                    # saiu daqui: o pipeline roda sob asyncio.wait ate E-8;
                    # esgotada a fila, o despacho do fallback e POS-LOOP,
                    # imediato (mais margem de reserva+compra ate o entry).
                    if _idx_borda >= len(_fila_borda):
                        break
                    symbol = _fila_borda[_idx_borda]
                    _idx_borda += 1
                    _fallback_este = (_fallback_pendente is not None
                                      and symbol == _fallback_pendente)
                    _fallback_pendente = None
                    if symbol in _votos_lote_borda:
                        _acao_par, _estado_par = (
                            _votos_lote_borda.pop(symbol))
                    else:
                        _onda_borda = _lote_votacao_borda()
                        if _onda_borda:
                            # Item 1 (#500): votacao LLM da onda em
                            # paralelo; consumo abaixo segue na ordem
                            # do ranking, um par por vez.
                            try:
                                log_cycle(
                                    symbol=None, approved=False,
                                    gate_reason='onda_votacao_paralela',
                                    cycle_id='borda3b:%d' % entry_s,
                                    onda_n=len(_onda_borda),
                                    onda_pares=list(_onda_borda))
                                _res_lote = await votar_top_n(
                                    _onda_borda,
                                    lambda _s: _prep_voto_com_progresso(
                                        _s, (anchor_mono, coleta_t0,
                                             coleta_fim)),
                                    max_concorrencia=(
                                        CONCORRENCIA_VOTACAO_BORDA))
                            finally:
                                _llm_deadline_reset_lote()
                            for _s_lote, (_st_lote, _val_lote) in (
                                    _res_lote.items()):
                                if _st_lote == 'ok':
                                    _votos_lote_borda[_s_lote] = (
                                        _val_lote)
                                else:
                                    # Erro/timeout isolado por par:
                                    # mesmo diagnostico da coleta
                                    # sequencial, demais pares seguem.
                                    refusals.record(
                                        reason='vote_collection_failed')
                                    log_cycle(
                                        symbol=_s_lote, approved=False,
                                        gate_reason=(
                                            'vote_collection_failed'),
                                        error=_vote_collection_diag(
                                            _val_lote
                                            if _st_lote == 'erro'
                                            else TimeoutError()))
                                    _votos_lote_borda[_s_lote] = (
                                        'continue', None)
                            _acao_par, _estado_par = (
                                _votos_lote_borda.pop(symbol))
                        else:
                            _acao_par, _estado_par = (
                                await _prep_voto_par(
                                    symbol, _fallback_este,
                                    _timing_prev=(
                                        anchor_mono, coleta_t0,
                                        coleta_fim)))
                            # Votacao sequencial do par concluida:
                            # marco real de progresso pro vigia.
                            if _vigia is not None:
                                _vigia.beat_progresso()
                    if _acao_par == 'continue':
                        continue
                    if _acao_par == 'break':
                        break
                    if _acao_par == 'return':
                        return _estado_par
                    _marca_ctx.set(None)
                    _acao_par, _ret_par = await _consome_par(
                        _estado_par)
                    if _acao_par == 'continue':
                        continue
                    if _acao_par == 'return':
                        return _ret_par
                    break
            # ---- fim de _pipeline_pares; o ciclo de bordas segue ----
            while not stop_flag['stop'] and not _divergencia_reconnect:
                _mono = monotonic()
                if _mono >= deadline:
                    _deadline_atingido = True
                    if _seg_borda_no_prazo is None:
                        _seg_borda_no_prazo = max(
                            0, int(monotonic() - _ultima_borda_mono))
                    break
                if _guarda.passo(_mono):
                    break
                # v22x36zx (decisão registrada): virada do dia GMT = caches
                # diarios frios - re-aquece UMA vez por dia, aqui no
                # topo do loop (sequencial, fetch async + compute em
                # thread; ~2-4s/par com o loop livre; a borda em curso
                # nao e interrompida - o re-aquecimento espera o fim
                # do ciclo dela). Flags OFF = _warmup_dia segue None.
                # v22x37a (decisão registrada): re-aquecimento paralelo
                # (teto 4), seguido awaited aqui no topo do loop.
                if (_warmup_dia is not None
                        and time.strftime('%Y-%m-%d', time.gmtime())
                        != _warmup_dia):
                    _warmup_dia = time.strftime('%Y-%m-%d',
                                                time.gmtime())
                    await _caches_aprendizado_warmup(
                        work_root, symbols, monotonic=monotonic,
                        stop_flag=stop_flag, max_paralelo=4)
                # v22n: recalculo periodico (300s MONOTONICO); falha
                # mantem o ultimo offset e NUNCA derruba o ciclo.
                if relogio is not None:
                    await relogio.medir_se_vencido(
                        log=lambda s: log_cycle(**json.loads(s)))
                # Item C: revisao semanal de domingo (in-app, 1x por
                # semana via engine_state; falha NUNCA afeta o ciclo).
                _revisao_semanal_talvez(conn, work_root, utc_borda(),
                                        log_cycle=log_cycle)
                entry_s = (math.floor(utc_borda() / DURATION_S)
                           + 1) * DURATION_S
                _ultima_borda_mono = monotonic()
                # v22g (Driver 11:24): sem o guard, apos um skip o while
                # recomputa a MESMA borda enquanto utc nao a cruza e
                # repete o skip a cada ~10s no mesmo ciclo.
                while entry_s in _entries_puladas:
                    entry_s += DURATION_S
                ciclo_t0 = monotonic()
                _marca_ciclo.clear()
                _prep_marks = {}
                _loop_close_t0 = ciclo_t0
                anchor_mono = coleta_t0 = coleta_fim = None
                decisao_t0 = decisao_fim = None
                _fases = {}
                wait_s = entry_s - _janela_entrada - utc_borda()
                if wait_s > 0:
                    if entry_s - utc() > _janela_entrada + 20:
                        # v22x36zg: fatiado (mesma fatia de 10s do
                        # relogio, saida <10s no ENCERRAR_RUNNER).
                        await _sleep_fatiado(min(wait_s, 10),
                                             stop_flag, sleep)
                        continue
                    # v22x36zg (Driver 23:33): espera do candle
                    # fatiada - ENCERRAR_RUNNER cancela de verdade.
                    # Janela de entrada INTACTA (mesmo wait_s total).
                    await _sleep_fatiado(wait_s, stop_flag, sleep)
                if stop_flag['stop'] or monotonic() >= deadline:
                    if monotonic() >= deadline:
                        _deadline_atingido = True
                        if _seg_borda_no_prazo is None:
                            _seg_borda_no_prazo = max(
                                0, int(monotonic() - _ultima_borda_mono))
                    break
                _feed_pub(phase='window_open', entry_s=entry_s)
                if os.environ.get('ODT_RESUMO_FINAL') == '1':
                    _resumo_recupera(work_root, log_cycle)
                    if _RESUMO_CTL['pend'] is None:
                        _RESUMO_ESTADO.clear()
                        _RESUMO_CTL['pend'] = entry_s
                        _resumo_persiste(entry_s)
                    elif _RESUMO_CTL['pend'] != entry_s:
                        # borda anterior saiu cedo sem resumo: fecha agora
                        _resumo_emite(log_cycle, _RESUMO_CTL['pend'],
                                      'saida_antecipada')
                        _RESUMO_ESTADO.clear()
                        _RESUMO_CTL['pend'] = entry_s
                        _resumo_persiste(entry_s)
                traded = False
                feed_down = 0
                if _demo96_paralelo:
                    # v22x36zj (decisão registrada): teto de exposicao = 2
                    # contratos de US$ 1 abertos. Atingido: a borda e
                    # pulada com motivo proprio (SEM compra) e o ciclo
                    # espera a proxima. Fonte: order_intents
                    # bought_unrecorded (cobre restart; o tracker em
                    # memoria e subconjunto assim que o recibo grava).
                    _consulta_vaga = lambda: _disponibilidade_borda_demo96(
                        conn, symbols)
                    _abertos, _pares_ocupados, _motivo_vaga = _consulta_vaga()
                    if _motivo_vaga is not None:
                        log_cycle(approved=False, gate_reason=_motivo_vaga,
                                  contratos_abertos=_abertos,
                                  borda_epoch=int(entry_s), reavaliando=True)
                        _abertos, _pares_ocupados, _motivo_vaga = (
                            await _reavalia_vaga_demo96(
                                _consulta_vaga, utc=utc_borda, sleep=sleep,
                                limite=entry_s - _teto_fallback_s(),
                                parou=lambda: bool(stop_flag['stop'] or
                                                    _parada_solicitada(work_root))))
                        if _motivo_vaga is not None:
                            refusals.record(reason=_motivo_vaga)
                            log_cycle(approved=False, gate_reason='sem_reserva_valida_demo96',
                                      motivo_vaga=_motivo_vaga,
                                      contratos_abertos=_abertos,
                                      borda_epoch=int(entry_s))
                            _entries_puladas.add(entry_s)
                            # Skip pre-pipeline resolve a borda: o
                            # silencio ate a proxima janela nao e
                            # ciclo preso.
                            if _vigia is not None:
                                _vigia.borda_resolvida()
                            continue
                # v22j (decisão registrada): esperar o feed pronto (timeout)
                # ANTES de contar recusa — cobre o boot do pump (~15s).
                if (feeds and args.feed_ready_wait_s
                        and not all(broker_status(s) for s in symbols)):
                    pronto = await _aguarda_feed_pronto(
                        lambda: any(broker_status(s) for s in symbols),
                        args.feed_ready_wait_s, utc=utc, sleep=sleep)
                    if pronto is not None:
                        feed_eventos.setdefault('feed_pronto_epoch', pronto)
                        log_cycle(result='feed_pronto')
                # v22j (Driver 12:47): primeiro tick / primeiro candle
                # com epoch (leitura local, sem polling extra).
                if feeds:
                    if (feed_eventos.get('primeiro_tick_epoch') is None
                            and any(getattr(feeds[s], 'ticks', None)
                                    for s in symbols)):
                        feed_eventos['primeiro_tick_epoch'] = utc()
                        log_cycle(result='primeiro_tick')
                    if (feed_eventos.get('primeiro_candle_epoch') is None
                            and any(getattr(feeds[s], 'batch', None)
                                    and feeds[s].batch.closed
                                    for s in symbols)):
                        feed_eventos['primeiro_candle_epoch'] = utc()
                        log_cycle(result='primeiro_candle')
                _feed_pub(phase='collect_start', entry_s=entry_s)
                # v22w (decisão registrada): com --feed-fallback-par (DEMO),
                # a borda itera operado-primeiro + alternativos com
                # snapshot fresco e payout>=1.75; sem a flag, `symbols`
                # segue byte-identico.
                _pares_rankeados = []
                _ordem_borda = _ordem_borda_ciclo(
                    args, symbols, feeds, utc=utc, monotonic=monotonic,
                    work_root=work_root, log_cycle=log_cycle, conn=conn,
                    ranking_borda=_pares_rankeados)
                _forca = forca_pares_dry(
                    os.environ, bool(getattr(args, 'dry_dispatch', False)),
                    _conta_par, symbols, entry_s)
                if _forca is not None:
                    _ordem_borda = _forca
                    log_cycle(gate_reason='dry_forca_pares',
                              pares_forcados=list(_forca))
                _rank_borda.clear()
                _rank_borda.update(
                    {str(_s): _i + 1 for _i, _s in enumerate(_ordem_borda)})
                if not _ordem_borda:
                    # v22x36g (decisão registrada): silencio = bug. Com
                    # --par-validado-dry, par fora do universo NUNCA
                    # gira mudo: motivo logado, borda pulada e o loop
                    # espera o proximo ciclo (sem sair do runner).
                    refusals.record(reason='par_fora_universo')
                    log_cycle(approved=False,
                              gate_reason='par_fora_universo',
                              par_validado_dry=getattr(
                                  args, 'par_validado_dry', None),
                              universo=list(symbols or ()))
                    _entries_puladas.add(entry_s)
                    # Skip pre-pipeline resolve a borda: o silencio
                    # ate a proxima janela nao e ciclo preso.
                    if _vigia is not None:
                        _vigia.borda_resolvida()
                    await sleep(min(max(
                        0.001,
                        entry_s + DURATION_S - _janela_entrada - utc()),
                        10.0))
                    continue
                # v22x38b (o dono/assistente): a janela vale para o
                # INICIO do contrato (entry_s), nao para a hora da sonda.
                if _ordem_borda and getattr(
                        args, 'universo_forex_25', False) and all(
                        _janela_deriv_forex_fechada(s, DURATION_S, entry_s)
                        for s in _ordem_borda):
                    # v22x37h: janela Deriv forex <5h fechada (21:00:00-
                    # 23:59:59 UTC) = borda pulada com motivo claro,
                    # SEM sonda e SEM compra, nao conta como erro.
                    for _s in _ordem_borda:
                        refusals.record(reason='janela_deriv_fechada')
                        log_cycle(symbol=_s, approved=False,
                                  gate_reason='janela_deriv_fechada',
                                  cycle_id=None, janela_de='21:00:00',
                                  janela_ate='23:59:59',
                                  janela_campo='duration')
                    _entries_puladas.add(entry_s)
                    # Skip pre-pipeline resolve a borda: o silencio
                    # ate a proxima janela nao e ciclo preso.
                    if _vigia is not None:
                        _vigia.borda_resolvida()
                    await sleep(min(max(
                        0.001,
                        entry_s + DURATION_S - _janela_entrada - utc()),
                        10.0))
                    continue
                if all(_janela_contrato_ativa(_janelas_contrato.get(s),
                                              entry_s)  # v22x38b (19:08)
                       for s in _ordem_borda):
                    # v22x36g: TODOS os pares da borda em janela ja
                    # provada hoje = borda pulada com motivo logado uma
                    # vez por par, SEM sonda a Deriv e SEM giro quente;
                    # o loop espera a proxima borda.
                    for _s in _ordem_borda:
                        _jd, _ja, _jc = _janelas_contrato[_s]
                        refusals.record(
                            reason='contrato_indisponivel_janela')
                        log_cycle(symbol=_s, approved=False,
                                  gate_reason='contrato_indisponivel_janela',
                                  cycle_id=None, janela_de=_jd,
                                  janela_ate=_ja, janela_cacheada=True,
                                  janela_campo=_jc)
                    _entries_puladas.add(entry_s)
                    # Skip pre-pipeline resolve a borda: o silencio
                    # ate a proxima janela nao e ciclo preso.
                    if _vigia is not None:
                        _vigia.borda_resolvida()
                    await sleep(min(max(
                        0.001,
                        entry_s + DURATION_S - _janela_entrada - utc()),
                        10.0))
                    continue
                _coletas_borda = 0
                _sondas_borda = 0
                _role_inputs_borda = {}
                _slots_borda = {}
                if getattr(args, 'universo_forex_25', False):
                    # v22x37a (item 1): coleta PARALELA do ranking
                    # (gather) como PREFETCH, ja a partir do
                    # inicio da janela. Prefetch nao e teto de compras:
                    # a fila inteira segue no pipeline (cap de coletas
                    # = universo no multi), com timing gates intactos.
                    # Pre-filtro so
                    # pelos gates baratos (ocupado/janela/feed); os
                    # demais gates rodam no loop como antes. Atlas 1x
                    # (nao e por par). Teto individual ate o marco
                    # E-5s; estouro = contexto neutro; excecao =
                    # context_inputs_failed no loop (mesmo diagnostico
                    # do caminho sequencial). Cada par usa slots de
                    # frescor PROPRIOS (o slot compartilhado e por
                    # par e a concorrencia o corromperia).
                    _pre_syms = []
                    _limite_pre = limite_pre_coleta(
                        _multi_par_ativo, len(_ordem_borda))
                    for _s in _ordem_borda:
                        if len(_pre_syms) >= _limite_pre:
                            break
                        if (_borda_encerra_e8_ativa()
                                and _borda_passou_do_teto(
                                    entry_s, utc_borda(),
                                    _teto_fallback_s())):
                            break   # sem prazo: nao abre coleta de 0,25 s
                        if _janela_contrato_ativa(
                                _janelas_contrato.get(_s),
                                entry_s):  # v22x38b (19:08)
                            continue
                        if not broker_status(_s):
                            continue
                        _pre_syms.append(_s)
                    if _pre_syms:
                        _teto_atlas = max(0.25,
                                          entry_s - 8 - utc_borda())
                        try:
                            await asyncio.wait_for(
                                _atlas_usd_atualiza(
                                    _atlas_slot, monotonic=monotonic),
                                timeout=_teto_atlas)
                        except asyncio.CancelledError:
                            raise
                        except Exception:
                            pass  # slot inalterado (fail-closed)
                        _slots_borda = {
                            s: {'h1': {}, 'estudo': {}, 'az': {}}
                            for s in _pre_syms}

                        async def _coleta_par_u25(_sym):
                            _sl = _slots_borda[_sym]
                            await _h1_atualiza(
                                _sl['h1'], _sym, monotonic=monotonic)
                            await _prep_cache_com_preco_teto(
                                _estudo_base_atualiza(
                                    _sl['estudo'], _sym, work_root,
                                    monotonic=monotonic,
                                    utc_fn=lambda: time.strftime(
                                        '%Y-%m-%d', time.gmtime())),
                                teto_s=_PREP_CACHE_TETO_S,
                                restante_s=entry_s - 8 - utc_borda(),
                                etapa='estudo_base', symbol=_sym,
                                refusals=refusals)
                            await _prep_cache_com_preco_teto(
                                _azathoth_hist_atualiza(
                                    _sl['az'], _sym, work_root,
                                    monotonic=monotonic,
                                    utc_fn=lambda: time.strftime(
                                        '%Y-%m-%d', time.gmtime())),
                                teto_s=_PREP_CACHE_TETO_S,
                                restante_s=entry_s - 8 - utc_borda(),
                                etapa='azathoth_hist', symbol=_sym,
                                refusals=refusals)
                            return await collect_context_role_inputs(
                                _sym, calendar_runtime=calendar,
                                broker_status=broker_status,
                                usd_context_provider=usd_context_provider,
                                max_age_s=120,
                                **({'extra_symbols': extra_syms}
                                   if extra_syms else {}))

                        async def _coleta_com_teto_u25(_sym):
                            _teto = max(0.25,
                                        entry_s - 8 - utc_borda())
                            try:
                                _res_coleta = await asyncio.wait_for(
                                    _coleta_par_u25(_sym),
                                    timeout=_teto)
                            except asyncio.CancelledError:
                                raise
                            except asyncio.TimeoutError:
                                refusals.record(reason='coleta_deadline')
                                print(json.dumps(dict(
                                    type='COLETA_DEADLINE', symbol=_sym,
                                    teto_s=round(_teto, 3)),
                                    allow_nan=False, sort_keys=True))
                                # Par resolvido pelo teto: marco real
                                # de progresso, sem mascarar espera
                                # dos demais pares.
                                if _vigia is not None:
                                    _vigia.beat_progresso()
                                raise
                            # Par pre-coletado: marco real de
                            # progresso (nunca batimento periodico).
                            if _vigia is not None:
                                _vigia.beat_progresso()
                            return _res_coleta

                        # Item 1: coleta paralela top-N (modulo
                        # coleta_paralela_borda): analise continua dos 25
                        # pares, erro isolado, ordem do ranking.
                        _role_inputs_borda = await coletar_top_n(
                            _pre_syms, _coleta_com_teto_u25,
                            ocupados=(),
                            max_concorrencia=CONCORRENCIA_COLETA_BORDA)
                        # Pre-coleta da onda concluida (erro isolado
                        # por par incluso): marco real de progresso.
                        if _vigia is not None:
                            _vigia.beat_progresso()
                        if _multi_par_ativo:
                            log_cycle(symbol=None, approved=False,
                                      gate_reason='pre_coleta_paralela',
                                      cycle_id='borda3b:%d' % entry_s,
                                      pre_coletados=len(
                                          _role_inputs_borda),
                                      fila_n=len(_ordem_borda))
                # v22x37b FALLBACK_FORCADO (decisão registrada + 10:56 -
                # revoga o gatilho sequencial do 37a): a regra da DEMO
                # e entrar em TODA borda. O pipeline de pares roda
                # como UMA task (_pipeline_pares, definida antes do
                # while externo do run) sob asyncio.wait com teto
                # E-8s; pendente, e cancelada (compra em voo NUNCA:
                # _comprando) e o fallback despacha pos-loop; fila
                # esgotada antes disso despacha de imediato tambem.
                # Candidato: melhor par com voto da borda; sem voto,
                # EURUSD no ultimo candle fechado. Forcada NAO e
                # cega: gates de seguranca intactos (conta DEMO,
                # stake US$1, par ocupado, janela de contrato, feed
                # fresco, quote/payout, reserva, kernel e TOKEI - o
                # gate block_new_entries e incondicional no corpo,
                # decisão registrada); so os gates de decisao/qualidade sao
                # pulados. _ja_decidiu_borda e ignorado no fallback:
                # par recusado na reserva persistiu decisao mas
                # NUNCA comprou (compra marcaria traded). Uma
                # tentativa.
                _aprovados_borda = {}
                _staged_3b = []  # 3B: pares com pacote de compra gravado (multi)
                _aplicador_3b = {'fn': None}  # 3B: closure do tail p/ pos-pipeline
                _fallback_tentado = False
                _fb_sem_janela_logado = None
                _fallback_pendente = None
                _fallback_este = False
                _conta_nq = None
                _fb_collected = None
                _fb_sel = None
                _fb_origem = None
                _fila_borda = list(_ordem_borda)
                # v22x37zz28 log A: tamanho da fila da borda (so log).
                try:
                    _ocup_log = sorted(_pares_ocupados)
                except NameError:
                    _ocup_log = []
                _fila_emite, _fila_sup = True, 0
                if os.environ.get('ODT_FILA_BORDA_RESUMIDA') == '1':
                    _fila_emite, _fila_sup = _fila_borda_emitir(
                        _FILA_ESTADO,
                        (entry_s, len(_fila_borda), tuple(_ocup_log)),
                        monotonic())
                if _fila_emite:
                    log_cycle(symbol=None, approved=False,
                              gate_reason='fila_borda', cycle_id=None,
                              fila_n=len(_fila_borda), ocupados=_ocup_log,
                              **({'fila_suprimidas': _fila_sup}
                                 if _fila_sup else {}))
                _idx_borda = 0
                _borda_stats['reentradas'][entry_s] = (
                    _borda_stats['reentradas'].get(entry_s, 0) + 1)

                # v22x37b (decisão registrada): espera o pipeline com teto E-8.
                # Task pendente no teto e cancelada - MENOS com compra em
                # voo (_comprando), que se espera sem teto ate o desfecho.
                _comprando = False  # v22x37b: posto a True no dispatch_once
                _pipe_cancelado = False  # v22x37b: timer E-8 disparou
                # v22x37d (decisão registrada, opcao B): o pipeline roda na
                # PROPRIA task principal (como antes do timer) e o
                # teto E-8 e um watcher separado que, com a borda ALEM
                # do E-8 e sem compra em voo (_comprando), cancela a
                # task principal; o cancel e distinguido de um stop
                # externo pelo flag _e8. Relogio injetado (sleep 1s
                # nao avanca clock fake). Compra em voo NUNCA cancela.
                _e8 = {'cancelou': False, 'despacho_sem_compra': False}
                # Issue #268: marca se o cancelamento ANTECIPADO E-20
                # (frente a) disparou nesta borda - alimenta o rotulo
                # 'timer_e20' das linhas FALLBACK (gatilho real auditavel).
                _fb_antecipado = {'disparou': False}
                _despacho['pronto'] = False
                _main_task = asyncio.current_task()

                # Espera do timer E-8: real por padrao; injetavel nos testes.
                _sleep_e8 = sleep_e8 if sleep_e8 is not None else asyncio.sleep
                async def _timer_e8(_borda=entry_s):
                    # Decide pelo relogio injetado do runner (utc_borda);
                    # espera em tempo REAL do loop (asyncio.sleep): o
                    # relogio fake dos testes nao deve ser empurrado pelo
                    # proprio timer. Cancela so quando passa ESTRITAMENTE
                    # do E-8; confere a cada 0,25s.
                    # `sleep_e8` (injetavel) troca a espera; o padrao e real.
                    while True:
                        _resta = _borda - _teto_fallback_s() - utc_borda()
                        # Issue #268 (decisão registrada 09/12, frente a):
                        # com candidato do forcado pronto (voto da borda),
                        # cancela a pipeline em E-20 para a reserva do
                        # FALLBACK_FORCADO caber antes do guard E-5
                        # (evidencia 09/12: 26 ciclos vetados - preambulo
                        # medido 6.5-7.7s a partir do E-12). Sem candidato
                        # ou antes do E-20: rede E-12/E-8 byte-identica.
                        # Compra em voo, despacho pronto e trade NUNCA
                        # cancelam (mesma regra do timer E-8).
                        if _fallback_antecipado_veredito(
                                utc_borda(), _borda,
                                comprando=_comprando,
                                despacho_pronto=_despacho['pronto'],
                                traded=traded,
                                tem_candidato=bool(_aprovados_borda)
                                ) == 'cancela':
                            _fb_antecipado['disparou'] = True
                            _e8['cancelou'] = True
                            _main_task.cancel()
                            return
                        _v = _e8_veredito(
                            _resta, comprando=_comprando,
                            universo25=bool(getattr(
                                args, 'universo_forex_25', False)),
                            despacho_pronto=_despacho['pronto'],
                            passou_limite=(utc_borda() > _borda
                                           + JANELA_BORDA_TOLERANCIA_S))
                        if _v == 'espera':
                            await _sleep_e8(min(_resta, 1.0) or 0.25)
                            continue
                        if _v == 'reavalia':
                            await _sleep_e8(0.25)
                            continue
                        if _v == 'aborta_sem_compra':
                            _e8['despacho_sem_compra'] = True
                        _e8['cancelou'] = True
                        _main_task.cancel()
                        return

                _timer_task = asyncio.ensure_future(_timer_e8())
                try:
                    try:
                        _rc_pipe = await _pipeline_pares()
                    except asyncio.CancelledError:
                        if not _e8['cancelou']:
                            raise
                        _main_task.uncancel()
                        _pipe_cancelado = True
                        _rc_pipe = asyncio.CancelledError()
                    except Exception as _exc_pipe:
                        _rc_pipe = _exc_pipe
                finally:
                    _timer_task.cancel()
                    _despacho['pronto'] = False
                if _vigia is not None:
                    _vigia.borda_resolvida()
                if (_multi_par_ativo and _staged_3b and not traded
                    and not stop_flag['stop']
                    and _aplicador_3b.get('fn') is not None):
                    # 3B etapa 3b-runner (Quadro 18:38, decisão registrada
                    # orquestracao POS-PIPELINE, PRE-FALLBACK. Gate injetado rele
                    # PAUSAR (hotfix 4: sentinela do dono + PAUSA_NORMAL) e o LIMITE
                    # DIARIO (perda real do dia + intencoes ativas, regra F16) ANTES
                    # DE CADA CONTRATO; aplicador = MESMO tail de compra por contrato
                    # (_tail_compra_borda com o _pk gravado no staging).
                    def _gate_3b():
                        # Fonte UNICA module-level (v22x38c: o dry 3B usa a
                        # MESMA composicao; o match exato de scope lia a
                        # perda SEMPRE como 0 no DEMO multi-par).
                        return _gate_3b_motivo(conn, risk, ref, work_root)
                    async def _aplicar_contrato_3b(_reserva, _fase=None):
                        # Item B lote 1: a confianca BRUTA da selecao
                        # (pre-mapa) acompanha a compra para o livro
                        # borda_confianca_3b - e ela que o mapa calibra.
                        _conf_3b = {
                            'proposal_id': _reserva['proposal_id'],
                            'symbol': _reserva['symbol'],
                            'direction': _reserva['direction'],
                            'confianca_bruta': next(
                                (float(_s['confianca']) for _s in _sels_3b
                                 if _s['symbol'] == _reserva['symbol']),
                                None),
                            'decided_epoch': int(entry_s)}
                        await _aplicador_3b['fn'](
                            (_aprovados_borda.get(_reserva['symbol'])
                             or {}).get('pk_3b'), conf_3b=_conf_3b,
                            fase=_fase)
                    def _reg_sombra_3b(_sombra):
                        log_cycle(symbol=_sombra.get('symbol'),
                                  direction=_sombra.get('direction'), approved=False,
                                  gate_reason='sombra_regra20_3b',
                                  cycle_id=_sombra.get('cycle_id'))
                    def _fechar_pendentes_3b(_fases):
                        # item 8: reserva que NAO chegou ao dispatch fecha como
                        # resolved_no_buy (so toca intent em estado 'intent').
                        for _i3 in _fases.pendentes():
                            _inf3 = _fases.info(_i3)
                            try:
                                _rc3 = _resolve_intent_orfa_sem_compra(
                                    conn, decision_id=_inf3['did'],
                                    now_ms=now_ms(),
                                    pair_scopes={s: ref + ':' + _scope_ns(s) + ':' + s
                                                 for s in symbols},
                                    extra_symbols=extra_syms,
                                    forex_symbols=_forex_reserva,
                                    risk_context=_inf3.get('ctx'))
                            except Exception:
                                _rc3 = 'falha'
                            if _rc3 == 'resolved_no_buy':
                                refusals.record(reason='pendente_fechada_borda')
                                log_cycle(approved=False,
                                          gate_reason='pendente_fechada_borda',
                                          cycle_id='borda3b:%d' % entry_s)
                            elif _rc3 == 'falha':
                                print('pendente_borda: intent nao fechada',
                                      file=sys.stderr)
                    _sels_3b = []
                    for _s3 in _staged_3b:
                        _pk3 = (_aprovados_borda.get(_s3) or {}).get('pk_3b') or {}
                        _dir3 = _pk3.get('direction')
                        _col3 = (_pk3.get('collected') or {}).get('records') or {}
                        _cfs3 = [float(r['confidence']) for r in _col3.values()
                                 if r.get('status') == 'available'
                                 and r.get('action') == _dir3
                                 and r.get('confidence') is not None]
                        _sel3 = {'symbol': _s3, 'direction': _dir3,
                                 'confianca': (sum(_cfs3) / len(_cfs3)
                                               if _cfs3 else 0.5)}
                        # item 14: regime do par vai para a selecao 3B.
                        _reg3 = _regime_para_selecao_3b(_pk3, _s3)
                        if _reg3 is not None:
                            _sel3['regime'] = _reg3
                        _sels_3b.append(_sel3)
                    # Item B lote 1: tiers sobre confianca CALIBRADA.
                    # Mapa isotonico das ops 3B liquidadas: >=100 = mapa e
                    # calibrada=True; abaixo disso None = confianca BRUTA
                    # rotulada e comportamento byte-identico ao anterior.
                    _mapa_3b = mapa_isotonic(_ops_calibracao_3b(conn))
                    _mc3 = montar_candidatos(_sels_3b, mapa=_mapa_3b)
                    # Regra 20: chave da engrenagem relida nesta borda
                    # (ausente/invalida = DESLIGADA, confianca fraca
                    # compra no tier metade; ligada = sombra).
                    _regra20_ativa = _toggles96_ciclo(
                        conn, work_root, entry_s)[
                            'regra20_sombra_confianca_fraca']
                    _out_3b = await executar_borda_async(
                        _mc3['candidatos'], _ativos_abertos(conn),
                        cycle_id='borda3b:%d' % entry_s,
                        calibrada=_mc3['calibrada'],
                        gate=_gate_3b, aplicar=_aplicar_contrato_3b,
                        registrar_sombra=_reg_sombra_3b,
                        regra20_ativa=_regra20_ativa,
                        em_fases=dict(utc=utc, sleep=sleep, entry_s=entry_s,
                                      fechar_pendentes=_fechar_pendentes_3b))
                    if _out_3b['execucao']['executadas']:
                        traded = True
                    # Regra 20 (Quadro + assistente): recusado
                    # por DECISAO (teto/perna/par em operacao) vira sombra
                    # MEDIDA no medidor de acerto, separada por motivo; so
                    # registro, nunca reserva nem BUY; falha de persistencia
                    # NUNCA derruba a borda (recusado auditavel no log).
                    _somb_rec_3b = _registrar_sombra_recusados_3b(
                        _out_3b['recusados'])
                    for _sr3 in _somb_rec_3b:
                        _reg_sombra_3b(dict(_sr3, cycle_id='borda3b:%d'
                                            % entry_s))
                        try:
                            _persist_sombra_decisao_3b(
                                conn, symbol=_sr3['symbol'],
                                direction=_sr3['direction'],
                                epoch=entry_s, motivo=_sr3['motivo'])
                        except Exception:
                            refusals.record(reason='sombra_3b_persist_falhou')
                    _ns_3b = len(_somb_rec_3b)
                    log_cycle(symbol=None,
                                  approved=bool(_out_3b['execucao']['executadas']),
                                  gate_reason='orquestracao_3b',
                                  cycle_id='borda3b:%d' % entry_s,
                                  executadas=len(_out_3b['execucao']['executadas']),
                                  bloqueadas=len(_out_3b['execucao']['bloqueadas']),
                                  sombras=len(_out_3b['sombras']) + _ns_3b,
                                  recusados=len(_out_3b['recusados']),
                                  gate_chamadas=_out_3b['execucao']['gate_chamadas'])

                if os.environ.get('ODT_COBERTURA_JANELA') == '1':
                    # log-only: bordas elegiveis (fila) vs despachadas
                    log_cycle(symbol=None, approved=False,
                              gate_reason='cobertura_janela', cycle_id=None,
                              cob_borda_epoch=int(entry_s),
                              cob_elegiveis=len(_fila_borda),
                              cob_despachadas=1 if traded else 0,
                              cob_pipe_cancelado=bool(_pipe_cancelado))
                if isinstance(_rc_pipe, asyncio.CancelledError):
                    _rc_pipe = None  # teto E-8 cancelou: fallback abaixo
                elif isinstance(_rc_pipe, BaseException):
                    # v22x37b (decisão registrada): QUALQUER saida do pipeline
                    # sem dispatch cai no fallback - inclusive excecao.
                    # O fallback re-executa TODOS os gates (Tokei,
                    # reserva, bind, janela) no candidato: causa
                    # sistemica falha igual na 2a execucao e sobe
                    # (fail-closed preservado). Sanitizado: so a
                    # CLASSE da excecao (str(exc) pode vazar segredo).
                    log_cycle(approved=False,
                              gate_reason='pipeline_excecao',
                              gate_erro=type(_rc_pipe).__name__)
                    _rc_pipe = None
                if _rc_pipe is not None:  # saida do smoke sobe direto
                    return _rc_pipe
                # v22x37b FALLBACK_FORCADO (decisão registrada): o teto E-8
                # cancelou o pipeline OU a fila esgotou sem trade ->
                # despacho imediato (mais margem p/ reserva+compra).
                if not stop_flag['stop']:
                    _conta_fb = (
                        'DEMO'
                        if (auth.get('environment') == 'demo'
                            and auth.get('verified') is True
                            and auth.get('account_type') == 'demo')
                        else None)
                    if (not traded and not _fallback_tentado
                            and not _divergencia_reconnect
                            and not _e8['despacho_sem_compra']
                            and getattr(args, 'universo_forex_25', False)
                            and _perfil_demo96_ativo(args, _conta_fb)):
                        _fallback_tentado = True
                        _cand_fb = None
                        _dir_fb = None
                        _fb_collected = None
                        _fb_sel = None
                        _fb_origem = None
                        _esc = _escolhe_candidato_fallback(
                            _ordem_borda, _aprovados_borda)
                        if _esc is not None:
                            (_cand_fb, _dir_fb, _fb_collected,
                             _fb_sel, _fb_origem) = _esc
                        _restam_borda_s = round(entry_s - utc_borda(), 3)
                        _bloqueio_fb = _fallback_sem_orcamento(
                            _restam_borda_s, _esc)
                        if _bloqueio_fb == 'fallback_fora_da_borda':
                            # Issue #249 (guard B): antes da borda nao ha
                            # despacho do fallback. Documenta e desiste.
                            log_cycle(
                                symbol=_cand_fb,
                                direction=_dir_fb,
                                approved=False,
                                gate_reason='fallback_fora_da_borda',
                                fallback_gatilho=(
                                    _fallback_gatilho_log(
                                        _pipe_cancelado,
                                        antecipado=_fb_antecipado[
                                            'disparou'])))
                        elif utc_borda() > entry_s - 2:
                            # v22x37c (ordem Driver via main 25/11):
                            # sem janela o ramo girava em loop
                            # apertado (~2,5k linhas/s no cycle-log
                            # ate a proxima borda - risco de disco
                            # na PC do host). Log 1x por borda +
                            # pacing real (sleep injetavel; d!=1
                            # tambem avanca o clock fake da suite).
                            # Regra do fallback intacta.
                            if _fb_sem_janela_logado != entry_s:
                                _fb_sem_janela_logado = entry_s
                                log_cycle(
                                    approved=False,
                                    gate_reason=(
                                        'fallback_sem_janela'))
                            await sleep(2)
                        elif _bloqueio_fb == 'fallback_sem_orcamento':
                            # Issue #249 (guard A): sem orcamento de coleta
                            # e sem voto da mesma vela, desiste sem intent.
                            # Ordem da cadeia (decisao registrada): o
                            # guard B (fora da borda) vence tudo, depois
                            # o ramo sem_janela original (restam em (0,2)),
                            # e so entao o guard A (restam em [2,12)).
                            log_cycle(
                                symbol=None,
                                approved=False,
                                gate_reason='fallback_sem_orcamento',
                                fallback_gatilho=(
                                    _fallback_gatilho_log(
                                        _pipe_cancelado,
                                        antecipado=_fb_antecipado[
                                            'disparou'])))
                        else:
                            # decisão registrada (item B): fallback por
                            # fila esgotada NAO ancora cedo. A ancora do
                            # candle M1 tomada ~E-84 expira no gate
                            # cycle_candle_rolled (dry 4, borda 21:45).
                            # Espera ate o mesmo ponto do timer_e8 (E-8,
                            # caminho ja provado) e so entao escolhe o
                            # candidato e ancora no candle ATUAL.
                            if not _pipe_cancelado:
                                await _espera_reancora_fallback(
                                    entry_s, utc_borda, sleep,
                                    lambda: stop_flag['stop'],
                                    lambda: log_cycle(
                                        approved=False,
                                        gate_reason=(
                                            'fallback_reancora_aguarda')),
                                    margem_s=_teto_fallback_s())
                            _cand_fb = None
                            _dir_fb = None
                            _fb_collected = None
                            _fb_sel = None
                            _fb_origem = None
                            _esc_pos = _escolhe_candidato_fallback(
                                _ordem_borda, _aprovados_borda)
                            if _esc_pos is not None:
                                (_cand_fb, _dir_fb, _fb_collected,
                                 _fb_sel, _fb_origem) = _esc_pos
                            else:
                                # decisão registrada (soak 23:15): sem par com
                                # voto da borda NAO compra. O desempate
                                # EURUSD/ultimo candle (quorum 0, votes
                                # vazio) foi removido. Fallback com voto
                                # da borda segue (voto_borda).
                                _cand_fb = None
                            if _cand_fb is None:
                                log_cycle(approved=False,
                                          gate_reason='fallback_sem_voto',
                                          fallback_gatilho=(
                                              _fallback_gatilho_log(
                                                  _pipe_cancelado,
                                                  antecipado=_fb_antecipado[
                                                      'disparou'])))
                            else:
                                log_cycle(symbol=_cand_fb,
                                          direction=_dir_fb,
                                          approved=False,
                                          gate_reason='FALLBACK_FORCADO',
                                          fallback_origem=_fb_origem,
                                          fallback_gatilho=(
                                              _fallback_gatilho_log(
                                                  _pipe_cancelado,
                                                  antecipado=_fb_antecipado[
                                                      'disparou'])))
                                if _cand_fb not in _aprovados_borda:
                                    # Candidato SEM voto da borda
                                    # (ultimo candle fechado): a marca
                                    # forcada precisa existir ANTES do
                                    # pipeline - o corpo le
                                    # _aprovados_borda[symbol]
                                    # ['quorum_forcado'] p/ persistir
                                    # quorum=nao e o binder da reserva
                                    # confere as reasons gravadas
                                    # (sem isso: select() sem votos
                                    # reproduz o lado e a reserva cai
                                    # em direction_mismatch).
                                    _aprovados_borda[_cand_fb] = dict(
                                        direction=_dir_fb,
                                        collected=_fb_collected,
                                        selection=_fb_sel,
                                        quorum_forcado=_dir_fb,
                                        desempate=(
                                            'ultimo_candle_fechado'))
                                # Prova DEMO do binder recompute aqui:
                                # no caminho do timer o no_quorum (que
                                # seta _conta_nq) pode nao ter rodado.
                                _conta_nq = ('DEMO'
                                             if (auth.get('environment')
                                                 == 'demo'
                                                 and auth.get('verified')
                                                 is True
                                                 and auth.get(
                                                     'account_type')
                                                 == 'demo')
                                             else None)
                                _fila_borda = [_cand_fb]
                                _idx_borda = 0
                                _fallback_pendente = _cand_fb
                                _rc_fb = await _pipeline_pares()
                                if _rc_fb is not None:
                                    return _rc_fb
                if _demo96_paralelo:
                    # v22x37d (decisão registrada): cada borda e processada
                    # UMA vez (qualquer desfecho); o loop externo so
                    # entra numa borda maior, dormindo ate ela. Feed
                    # fora em todos os pares NAO e desfecho: o backoff
                    # abaixo repete a janela da mesma borda.
                    # Saida do pipeline sem despacho ANTES do E-8
                    # (feed ainda nao pronto) refaz a janela da borda;
                    # o teto E-8 encerra a borda (cancel + fallback).
                    if (os.environ.get('ODT_RESUMO_FINAL') == '1'
                            and _RESUMO_CTL['pend'] == entry_s):
                        # Resumo final do ciclo: ultimo estado (gate, quorum,
                        # direcao) por par tocado + desfecho. So log.
                        _resumo_emite(log_cycle, entry_s, outcome,
                                      traded, _pipe_cancelado,
                                      _fallback_tentado)
                    if _pipe_cancelado or traded or _fallback_tentado:
                        _entries_puladas.add(entry_s)
                    elif (_borda_encerra_e8_ativa()
                          and _borda_passou_do_teto(
                              entry_s, utc_borda(), _teto_fallback_s())):
                        # Borda alem do teto sem desfecho: registra o
                        # motivo e encerra (nunca reentra na fila).
                        refusals.record(reason='borda_encerrada_e8')
                        _borda_stats['encerradas_teto'] += 1
                        log_cycle(symbol=None, approved=False,
                                  gate_reason='borda_encerrada_e8',
                                  cycle_id=None, fila_n=len(_fila_borda),
                                  entry_s=entry_s,
                                  restam_s=round(entry_s - utc_borda(), 3),
                                  desde_janela_s=round(
                                      utc_borda() - (entry_s
                                                     - _janela_entrada), 3),
                                  reentradas=_borda_stats[
                                      'reentradas'].get(entry_s, 0),
                                  bordas_encerradas_teto=_borda_stats[
                                      'encerradas_teto'],
                                  fases=dict(_fases) if type(
                                      _fases) is dict else None)
                        _entries_puladas.add(entry_s)
                if _pipe_cancelado:
                    # Timer E-8 cancelou o pipeline: a borda conta como
                    # processada SEMPRE (nao so no demo96), senao o loop
                    # reentra na mesma borda sem fim.
                    _entries_puladas.add(entry_s)
                    if not traded:
                        log_cycle(symbol=None, approved=False,
                                  gate_reason=('e8_despacho_sem_compra'
                                               if _e8['despacho_sem_compra']
                                               else 'e8_sem_sinal'),
                                  cycle_id=None, entry_s=entry_s)
                if (traded and not _demo96_paralelo) or outcome in (
                        'settled', 'manual_review_unknown',
                        'stopped_by_owner', 'dry_dispatch_validated'):
                    break
                if feed_down == len(symbols):
                    # Backoff exponencial (1s..30s) + circuit breaker: feed
                    # fora em todas as janelas nao pode girar em loop rapido
                    # nem regravar recusa a cada iteracao.
                    feed_fail_windows += 1
                    if feed_fail_windows >= 8:
                        # Mercado fechado comprovado (agenda verificada) e um
                        # estado limpo, nao uma falha de feed (Driver v15).
                        if market_states() == {'closed'}:
                            refusals.record(reason='market_closed')
                            outcome = 'market_closed'
                            break
                        refusals.record(reason='feed_unavailable_persistent')
                        outcome = 'feed_unavailable_persistent'
                        break
                    delay = min(2 ** (feed_fail_windows - 1), 30)
                    for _ in range(int(delay)):
                        if stop_flag['stop']:
                            break
                        await sleep(1)
                else:
                    feed_fail_windows = 0
            # v22x36zj: desfecho das liquidacoes paralelas. Parada do
            # dono/sentinela: cancela (saida <10s) e o contrato fica
            # bought_unrecorded para o drain do proximo boot (mesmo
            # caminho do crash). Saida normal: espera as tasks (cada
            # uma tem o proprio deadline bounded).
            # v22x36zj: desfecho das liquidacoes paralelas. As tasks
            # seguem a MESMA regra de parada do caminho inline
            # (v22x34: so a sentinela do dono interrompe o poll; elas
            # mesmas saem no proximo poll, <= SETTLE_POLL_S, ou no
            # deadline proprio) - aqui so se aguarda. O que ficar sem
            # liquidar vira bought_unrecorded para o drain do proximo
            # boot (mesmo caminho do crash).
            if _settle_tasks:
                _aguardou_settle = bool(
                    _deadline_atingido and any(not t.done() for t in _settle_tasks))
                if _aguardou_settle:
                    _t_espera_ini = monotonic()
                # Espera cooperativa: a cada fatia a task principal
                # dorme (a suite avanca o relogio pelas tasks de
                # settlement) e honra stop. Com stop pedido, sai e
                # deixa o finally cancelar o restante (contrato fica
                # para o drain do proximo boot).
                while True:
                    _pend = [t for t in _settle_tasks if not t.done()]
                    if not _pend or stop_flag['stop']:
                        break
                    await _sleep_fatiado(2, stop_flag, sleep)
                if _t_espera_ini is not None:
                    _seg_aguardando = max(
                        0, int(monotonic() - _t_espera_ini))
                # v22x37r: o done() da task precede o done-callback que
                # preenche _settle_desfechos (call_soon). Um passo do loop
                # deixa os callbacks ja agendados rodarem antes da leitura.
                await asyncio.sleep(0)
                if 'settled' in _settle_desfechos:
                    outcome = 'settled'
                elif (outcome == 'no_signal_documented'
                        and _settle_desfechos):
                    outcome = ('manual_review_unknown'
                               if 'manual_review_unknown' in _settle_desfechos
                               else _settle_desfechos[-1])
            if pump_state['failed'] and outcome != 'settled':
                if _mercado_fechado_decide(feeds, _probe_result,
                                           orders_sent):
                    outcome = 'market_closed'
                else:
                    refusals.record(reason='feed_pump_failed')
                    log_cycle(approved=False,
                              gate_reason='feed_pump_failed',
                              feed_diag=pump_state['diag'])
                    outcome = 'feed_pump_failed'
            elif (stop_flag['stop'] or (work_root / 'STOP').exists()) and outcome not in (
                    'settled', 'dry_dispatch_validated'):
                stop_flag['stop'] = True
                outcome = ('shutdown_endpoint'
                           if stopped.get('sentinela') == 'ENCERRAR_RUNNER'
                           else 'stopped_by_owner'
                           if stopped['ack'] is not False
                           else 'stop_failed_manual_review')
        finally:
            stop_flag['stop'] = True
            try:
                _motivo_fim = _motivo_fim_terminal(
                    outcome, _deadline_atingido, sys.exc_info()[0] is not None)
                _aguardava = bool(_motivo_fim == 'deadline' and
                                  (_aguardou_settle or
                                   any(not t.done() for t in _settle_tasks) or
                                   _compras_borda > len(_settle_desfechos)))
                log_cycle(motivo_fim=_motivo_fim,
                          aguardava_settle=_aguardava,
                          segundos_desde_borda=(
                              _seg_borda_no_prazo if _seg_borda_no_prazo is not None
                              else max(0, int(monotonic() - locals().get(
                                  '_ultima_borda_mono', monotonic())))),
                          segundos_aguardando_settle=(
                              _seg_aguardando if _seg_aguardando is not None
                              else max(0, int(monotonic() - _t_espera_ini))
                              if _t_espera_ini is not None else 0))
                _motivo_fim_emitido = True
            except Exception:
                pass
            if os.environ.get('ODT_RESUMO_FINAL') == '1':
                _resumo_fecha_parada(
                    log_cycle, str(locals().get('outcome') or 'parada'))
            try:
                refusals.flush()
            except Exception:
                pass
            # Sonda FINAL de token (Driver f8 00:02:03: uma ao final do
            # ensaio): prova de token valido no encerramento gracioso.
            # Roda AQUI porque o cancel da task de sonda nao garantiria
            # a ultima chamada. Se a propria sonda ja falhou, o erro ja
            # esta registrado e nao se repete. Somente leitura.
            if token_probe is not None \
                    and 'token_probe' not in pump_diag:
                await _sonda_uma_vez(session, work_root, utc=utc,
                                     diag=pump_diag)
            # v22x36zj: se o run() foi cancelado por fora, nenhuma task
            # de settlement fica viva atras do fechamento da sessao.
            for _t in _settle_tasks:
                if not _t.done():
                    _t.cancel()
            if _settle_tasks:
                await asyncio.gather(*_settle_tasks,
                                     return_exceptions=True)
            # Cura (sessao propria): runner cancelado e aclose antes do resto.
            try:
                if _cura_runner is not None and _cura_runner.task is not None \
                        and not _cura_runner.task.done():
                    _cura_runner.task.cancel()
                    await asyncio.gather(_cura_runner.task,
                                         return_exceptions=True)
            except Exception:
                pass
            try:
                if _cura_manager is not None:
                    await asyncio.wait_for(_cura_manager.aclose(),
                                           ACLOSE_TIMEOUT_S)
            except asyncio.TimeoutError as _exc:
                _cura_aclose_timeout_log(_exc)
            except Exception:
                pass
            # v22x37a (decisão registrada): tasks de background NAO ficam
            # vivas atras do fechamento da sessao - refresh do stooq
            # e warm-up de boot com cancel+gather no shutdown.
            for _t in (_stooq_task, _warmup_boot_task, _preaquece_task,
                       _rodizio_task, _saude_task, _semente_task,
                       _cot_task):
                if _t is not None and not _t.done():
                    _t.cancel()
            await asyncio.gather(
                *[_t for _t in (_stooq_task, _warmup_boot_task,
                                _preaquece_task, _rodizio_task,
                                _saude_task, _semente_task, _cot_task)
                  if _t is not None], return_exceptions=True)
            # Ultimo estado de saude (marcas em memoria) vai ao arquivo no
            # shutdown limpo; o loop de 60 s ja foi cancelado acima.
            flush_saude_final(work_root, mono=monotonic())
            sentinel_task.cancel()
            ram_task.cancel()
            if limit_task is not None:
                limit_task.cancel()
            pump.cancel()
            relay_task.cancel()
            try:
                await relay_task
            except (asyncio.CancelledError, Exception):
                pass
            if diag_periodico is not None:
                diag_periodico.cancel()
                try:
                    _fin = _snapshot_diag_feed(pump_diag, feeds, monotonic())
                    if _fin:
                        log_cycle(approved=False,
                                  gate_reason='feed_diag_final', **_fin)
                        if pump_state['diag'] is None:
                            pump_state['diag'] = _fin
                except Exception:
                    pass
            if tick_watch is not None:
                tick_watch.cancel()
            if token_probe is not None:
                token_probe.cancel()
            if readonly_keepalive is not None:
                readonly_keepalive.cancel()
            if telemetria is not None:
                telemetria.cancel()
            # retentativa do unknown (opt-in): cancel + gather limpo
            await _cancela_tarefas(_tarefas_unknown)
            try:
                await session.close()
            except Exception:
                pass
            conn.close()
            if conn_real_leitura is not None:
                try:
                    conn_real_leitura.close()
                except Exception:
                    pass
            cycle_log.close()
        if outcome == 'feed_unavailable_persistent':
            return _emit('feed_unavailable_persistent', orders_sent=orders_sent,
                         refusals={'total': refusals.total()},
                         persist_degraded=refusals.persist_degraded,
                         startup_drain=drain_report)
        if outcome == 'market_closed':
            return _emit('market_closed', orders_sent=orders_sent,
                         refusals={'total': refusals.total()},
                         persist_degraded=refusals.persist_degraded,
                         startup_drain=drain_report)
        if outcome == 'feed_pump_failed':
            return _emit('feed_pump_failed', orders_sent=orders_sent,
                         refusals={'total': refusals.total()},
                         feed_diag=pump_state['diag'], startup_drain=drain_report)
        if outcome == 'stop_failed_manual_review':
            return _emit('stop_failed_manual_review', orders_sent=orders_sent,
                         refusals={'total': refusals.total()},
                         startup_drain=drain_report)
        if outcome == 'shutdown_endpoint':
            # v22x36y (decisão registrada): saida limpa do runner pelo
            # endpoint de shutdown do stop-server (ENCERRAR_RUNNER) -
            # rc 0, rotulo proprio, NUNCA stopped_by_owner.
            return _emit('shutdown_endpoint', orders_sent=orders_sent,
                         feed_diag=pump_state['diag'],
                         startup_drain=drain_report)
        if outcome == 'stopped_by_owner':
            # v22x36y (decisão registrada): parada pelo arquivo
            # ENCERRAR_RUNNER (endpoint de shutdown do stop-server) NAO
            # e parada do dono - rotulo proprio, rc 0 (saida limpa).
            if stopped.get('sentinela') == 'ENCERRAR_RUNNER':
                return _emit('shutdown_endpoint', orders_sent=orders_sent,
                             feed_diag=pump_state['diag'],
                             startup_drain=drain_report)
            # v22x16 (decisão registrada): stop causado pela sentinela
            # HALT_SISTEMA NAO e parada do dono - o rotulo
            # stopped_by_owner confunde o historico. Re-le a sentinela
            # no momento do emit; STOP_DONO/STOP seguem como estavam.
            if _parada_solicitada(work_root) == 'HALT_SISTEMA':
                return _emit('halt_sistema', orders_sent=orders_sent,
                             feed_diag=pump_state['diag'],
                             startup_drain=drain_report)
            # v22m2f7 (Driver 23:31 + decisão registrada): o JSON final de
            # SUCESSO tambem leva o feed_diag (reconnect_attempts,
            # last_frames, close_code/pong, resubscribe, gaps, dups) —
            # na (a) v22m2f4 esses campos so saiam no caminho de falha.
            return _emit('stopped_by_owner',
                          orders_sent=len(_run_contract_ids) if _demo96_paralelo else orders_sent,
                          feed_diag=pump_state['diag'],
                          startup_drain=drain_report)
        if outcome == 'dry_dispatch_validated':
            # t1c: dry NUNCA tem ordem (orders_sent=0 estrutural).
            return _emit('dry_dispatch_validated', orders_sent=0,
                         startup_drain=drain_report)
        if outcome == 'settled':
            # v22x36zj: no perfil paralelo o run tem N compras
            # (uma por borda); orders_sent do emit final e o TOTAL.
            return _emit('settled', startup_drain=drain_report,
                         orders_sent=(_compras_borda if _demo96_paralelo
                                      else orders_sent))
        if outcome == 'manual_review_unknown':
            return _emit('manual_review_unknown', orders_sent=orders_sent,
                         orders_unknown=orders_unknown, startup_drain=drain_report)
        if outcome == 'manual_review_reconnect_diverged':
            # v22m (Driver v22m test_10): divergencia pos-reconnect =
            # pausa + alerta; saida manual_review, SEM proximo quote.
            return _emit('manual_review_reconnect_diverged',
                         orders_sent=orders_sent,
                         refusals={'total': refusals.total()},
                         startup_drain=drain_report)
        return _emit('no_signal_documented', orders_sent=0,
                     refusals={'total': refusals.total()},
                     startup_drain=drain_report)
    except DemoReadOnlyError:
        log_cycle(gate_reason='session_failed_auth')
        return _emit('session_failed', orders_sent=0)
    except Exception as exc:
        if not locals().get('_motivo_fim_emitido', False):
            try:
                log_cycle(motivo_fim='error', aguardava_settle=False,
                          segundos_desde_borda=max(
                              0, int(monotonic() - locals().get(
                                  '_ultima_borda_mono', monotonic()))))
                _motivo_fim_emitido = True
            except Exception:
                pass
        diag = _sanitize_exc(exc, roots=(work_root,
                                         Path(__file__).resolve().parent.parent))
        try:
            refusals.flush()
        except Exception:
            pass
        try:
            with open(work_root / 'cycle-log.jsonl', 'a', encoding='utf-8') as clog:
                # v22w (decisão registrada): traceback COMPLETO no log local,
                # nunca so o site sanitizado.
                clog.write(json.dumps(dict(approved=False, gate_reason='fatal_error',
                                           error_diag=diag,
                                           traceback=traceback.format_exc()),
                                      allow_nan=False, sort_keys=True) + '\n')
        except Exception:
            pass
        return _emit('error', code=type(exc).__name__, error_diag=diag,
                     traceback=traceback.format_exc(),
                     persist_degraded=refusals.persist_degraded)


def _perda_real_hoje(conn, scope):
    # v22x36g (assistente): perda acumulada do dia (janela UTC) das
    # operacoes liquidadas do scope (o REAL tem scope proprio, separado
    # do DEMO pelo namespace do ref). Fail-closed: erro de leitura
    # levanta e o guard bloqueia o buy.
    _inicio = int(time.time() // 86400 * 86400)
    _row = conn.execute(
        "SELECT COALESCE(SUM(-CAST(settle_profit AS REAL)), 0)"
        " FROM order_intents WHERE scope=? AND state='settled'"
        " AND settle_epoch >= ? AND CAST(settle_profit AS REAL) < 0",
        (scope, _inicio)).fetchone()
    return float(_row[0])


def _perda_real_hoje_conta(conn, ref):
    # v22x38c (achado do dry 3B, 19:18): MESMA regra do
    # _perda_real_hoje, mas no nivel da CONTA: o DEMO forex multi-par
    # grava scope 'ref:forex:<par>' por intent - match exato com o ref
    # nunca casa e a perda lida seria SEMPRE 0 (o dry 3B pegou: cenario
    # do limite diario nao barrou). (scope = ref) cobre o REAL;
    # (scope LIKE 'ref:%') cobre todos os pares DEMO do dia.
    _inicio = int(time.time() // 86400 * 86400)
    _row = conn.execute(
        "SELECT COALESCE(SUM(-CAST(settle_profit AS REAL)), 0)"
        " FROM order_intents WHERE (scope=? OR scope LIKE ?)"
        " AND state='settled'"
        " AND settle_epoch >= ? AND CAST(settle_profit AS REAL) < 0",
        (ref, ref + ':%', _inicio)).fetchone()
    return float(_row[0])


def _gate_3b_motivo(conn, risk, ref, work_root):
    """Fonte UNICA do gate re-lido ANTES de cada compra da borda multi
    (o dono/assistente): PAUSAR (fonte unica _motivo_pausa_gate,
    hotfix 4) + LIMITE DIARIO (perda real do dia em TODOS os escopos
    da conta - v22x38c - + intencoes ativas, regra F16); ilegivel =
    fail-closed 'limite_diario_ilegivel'. Usada pela orquestracao 3B
    do runner E pelo dry (scripts/dry_3b.py) - composicao unica, sem
    deriva."""
    mp = _motivo_pausa_gate(work_root)
    if mp is not None:
        return mp
    try:
        at = conn.execute(
            "SELECT COUNT(*) FROM order_intents"
            " WHERE state NOT IN ('settled', 'resolved_no_buy')"
            ).fetchone()[0]
        ok, mot = risk.check_forex_session(
            net_pnl_usd=net_dia_conta(conn, ref, inicio_dia_brt_s(int(time.time()))),
            reserved_count=int(at),
            stake_usd=risk.forex_cfg.stake_usd,
            limite_perda_diaria_usd=risk.forex_cfg.limite_perda_diaria_usd)
        if not ok:
            return 'limite_diario_' + '_'.join(mot)
    except Exception:
        return 'limite_diario_ilegivel'  # fail-closed
    return None
def _real_pendente_leitura(work_root, db_path):
    """v22x37zh (decisão registrada, B): pin REAL (str) se existe contrato REAL
    aberto (bought_unrecorded com contract_id) no DB, senao None. SO LEITURA
    do DB (mode=ro). Qualquer erro = None (sessao DEMO normal)."""
    try:
        cfg = real_config.carregar(work_root)
        pin = cfg.get("real_account_pin")
        if not isinstance(pin, str) or not pin.strip():
            return None
        pin = pin.strip()
        db_path = _db_da_conta(db_path, 'real')
        if not Path(db_path).exists():
            return None
        ref = 'dot-' + hmac.new(_derive_local_key(pin),
                                ('deriv:real:' + pin).encode(),
                                hashlib.sha256).hexdigest()[:32]
        con = sqlite3.connect('file:' + Path(db_path).as_posix() + '?mode=ro',
                              uri=True)
        try:
            n = con.execute(
                "SELECT COUNT(*) FROM order_intents WHERE state="
                "'bought_unrecorded' AND contract_id IS NOT NULL"
                " AND scope LIKE ?", (ref + ':%',)).fetchone()[0]
        finally:
            con.close()
        return pin if n > 0 else None
    except Exception:
        return None


def _real_session_factory_clique(args):
    """v22x37zc (decisão registrada): config REAL valida sozinha NUNCA compra REAL.
    Sem o clique registrado na sessao atual do launcher, o REAL e desligado
    e a sessao nasce DEMO. Envolve a factory (que segue intacta).
    v22x37zh (decisão registrada, B): com contrato REAL ABERTO e sem clique a
    sessao nasce REAL em modo LEITURA (so drena/liquida); o buy point
    segue exigindo o clique (real_sem_clique_na_sessao), entao nenhuma
    compra nova e possivel sem clique."""
    _wr = Path(getattr(args, 'work_root', '') or '.')
    try:
        _cfg = real_config.carregar(_wr)
        if (real_config.ativo_e_valido(_cfg)
                and not real_config.clique_na_sessao(_wr)):
            real_config.desativar(_wr)
    except Exception:
        try:
            real_config.desativar(_wr)
        except Exception:
            pass
    _pin_leitura = None
    try:
        if not real_config.clique_na_sessao(_wr):
            _pin_leitura = _real_pendente_leitura(
                _wr, getattr(args, 'db_path', ''))
    except Exception:
        _pin_leitura = None
    if _pin_leitura is not None:
        args.pin_demo = getattr(args, 'pin', None)
        args.pin = _pin_leitura
        args.expected_env = 'real'
        args.real_somente_leitura = True
        try:
            (_wr / 'real-leitura.json').write_text(
                json.dumps({'real_somente_leitura': True,
                            'desde': int(time.time())}), encoding='utf-8')
        except OSError:
            pass
        return _real_session_leitura(args)
    try:
        (_wr / 'real-leitura.json').unlink(missing_ok=True)
    except OSError:
        pass
    return _real_session_factory(args)


def _real_session_leitura(args):
    """Sessao REAL somente leitura (mesmo cliente read-only do DEMO,
    conta REAL pinada). Nao muda nada alem do fluxo de drain."""
    _work_root = Path(getattr(args, 'work_root', '') or '.')
    _stake_ativo, _ = _stake_config_ler(_work_root)
    return DemoReadOnlySession(token_provider=_windows_token(args.service, args.username),
                               account_pin=args.pin,
                               stake=_stake_ativo,
                               expected_environment='real')


def _real_session_factory(args):
    # v22x36f (registroitem 1): stake ativo do odt-config.json
    # (default '1' = legado). O pendente NAO entra aqui: so vira ativo
    # depois da proposal de validacao da Deriv (stake_watch).
    _work_root = Path(getattr(args, 'work_root', '') or '.')
    _stake_ativo, _ = _stake_config_ler(_work_root)
    # v22x36g (assistente): REAL reutiliza EXATAMENTE o cliente de
    # compra do DEMO, parametrizado pela conta pinada (account_id REAL
    # vs DEMO). UMA sessao por conta: REAL ativo => a sessao nasce na
    # conta REAL (o DEMO nao abre). Fail-closed: config ausente ou
    # invalida => DEMO, e nenhum buy sai com a conta REAL.
    _cfg = real_config.carregar(_work_root)
    if real_config.ativo_e_valido(_cfg):
        args.pin = _cfg["real_account_pin"]
        args.expected_env = 'real'
        _stake_ativo = _cfg["real_stake"]
    else:
        args.expected_env = 'demo'
    # v22x36x (Driver 22:46, dry do 9744d6e8): com o universo 25 ON a
    # sessao readonly passa a cobrir os 22 forex alem do trio (antes
    # extra=None => PROPOSAL_SCOPE nos 22, sonda morria antes da rede).
    # Sintetico segue prioridade (opt-in R_100); PAIRS pura segue None
    # (byte-identica). NAO relaxa validacao: fora do universo, rejeita.
    if getattr(args, 'synthetic_r100', False):
        _fx_extra = _fx_universo = None
        _syn = SYNTHETIC_SYMBOLS
    elif getattr(args, 'universo_forex_25', False):
        from engine.data.forex_universe_20261112 import (
            FOREX_UNIVERSE_20261112)
        _fx_extra = FOREX_UNIVERSE_20261112 - PAIRS
        _fx_universo = FOREX_UNIVERSE_20261112
        _syn = None
    else:
        _fx_extra = _fx_universo = _syn = None
    return DemoReadOnlySession(token_provider=_windows_token(args.service, args.username),
                               account_pin=args.pin,
                               stake=_stake_ativo,
                               expected_environment=args.expected_env,
                               extra_symbols=_syn,
                               forex_extra=_fx_extra,
                               reserve_universe=(_fx_universo
                                                 if _fx_universo is not None
                                                 else _syn))


# v22h (decisão registrada): endpoints OpenAI-compatible da cadeia de
# fallback (Ultra -> Gemini Flash free -> OpenRouter free -> Groq).
# Constante do RUNNER (o mapa do engine nao cobre nvidia/gemini).
_PROVIDER_URLS_RUNNER = {
    'nvidia': 'https://integrate.api.nvidia.com/v1/chat/completions',
    'gemini': ('https://generativelanguage.googleapis.com/v1beta/openai/'
               'chat/completions'),
    'openrouter': 'https://openrouter.ai/api/v1/chat/completions',
    'groq': 'https://api.groq.com/openai/v1/chat/completions',
}


def _real_llm_factory(args):
    # Cliente cru: os guardrails de SESSAO (teto diario 200, RPM 40) vivem no
    # HttpLlmClient; o orcamento POR DECISAO (BudgetedLlmClient, teto 1..20 da
    # classe) e aplicado pelo runner a cada candidato. A chave nunca e logada.
    # v20 (decisão registrada): failover de chaves free tier (AI_LLM_USERNAMES,
    # csv de usuarios do Windows Vault — chaves NUNCA em env/log/git) e de
    # modelos (AI_MODELS, csv; o PRIMEIRO e o mais forte free — Nemotron 3
    # Ultra por preferencia do dono). Sem as envs: 1 chave + 1 modelo
    # (comportamento anterior + adaptador de erros + retry 429).
    # v22h (decisão registrada): cadeia de PROVEDORES por env
    # AI_PROVIDERS_CHAIN (csv; default 'nvidia' = comportamento legado
    # byte-identico). Por provedor P: usuarios do Vault em
    # AI_LLM_USERNAMES_<P> (nvidia: cai no legado AI_LLM_USERNAMES /
    # --llm-username) e modelos em AI_MODELS_<P> (nvidia: cai no legado
    # AI_MODELS / --llm-model). Provedor sem usuarios OU sem modelos e
    # PULADO (nunca inventa ID de modelo). Chaves dedicadas do Omni,
    # separadas por username, SEMPRE via Vault por indice.
    from keyring.backends.Windows import WinVaultKeyring
    kr = WinVaultKeyring()
    chain = [p.strip().lower()
             for p in os.environ.get('AI_PROVIDERS_CHAIN', 'nvidia').split(',')
             if p.strip()] or ['nvidia']
    # v22m (decisão registrada): exclusao DIAGNOSTICA de provedores por env
    # AI_PROVIDERS_EXCLUDE (csv; default '' = cadeia intacta,
    # byte-identico). SO smoke/medidor offline de failover forcado
    # (rodadas A/B/C) — NUNCA em producao. Nao toca quorum, limiares
    # nem prompt: so poda a cadeia antes do loop; se a poda esvaziar
    # tudo, a factory falha fechado no 'clients vazio' de sempre.
    excluir = {p.strip().lower()
               for p in os.environ.get('AI_PROVIDERS_EXCLUDE', '').split(',')
               if p.strip()}
    if excluir:
        chain = [p for p in chain if p not in excluir]
    clients = []
    models_per_client = []
    provedores_usados = []
    for prov in chain:
        if prov not in _PROVIDER_URLS_RUNNER:
            continue  # provedor desconhecido: pulado, nunca inventa URL
        env_suf = prov.upper()
        if prov == 'nvidia':
            usernames = [u.strip() for u in
                         os.environ.get('AI_LLM_USERNAMES', '').split(',')
                         if u.strip()] or [args.llm_username]
            models = [m.strip()
                      for m in os.environ.get('AI_MODELS', '').split(',')
                      if m.strip()] or [args.llm_model]
        else:
            usernames = [u.strip() for u in
                         os.environ.get(
                             'AI_LLM_USERNAMES_' + env_suf, '').split(',')
                         if u.strip()]
            models = [m.strip() for m in
                      os.environ.get('AI_MODELS_' + env_suf, '').split(',')
                      if m.strip()]
        if not usernames or not models:
            continue  # sem chave ou sem modelo configurado: rota fora
        # v22f (decisão registrada): timeout 12s (janela de 60s nao
        # comporta ReadTimeout de 30s). v22g (decisão registrada): cache
        # DESLIGADO (chave sem identidade de ciclo reaproveitaria voto
        # de outro candle). v22h (decisão registrada): voto e JSON curto —
        # max_tokens 512 + thinking OFF (NIM: default 16384/reasoning
        # high custava 10-13s). reasoning_effort so na NVIDIA (campo
        # do NIM; os demais endpoints podem rejeita-lo). base_url: o
        # legado nvidia respeita AI_API_BASE_URL (o smoke v22f/v22h no
        # Windows depende dela); os demais provedores usam o mapa.
        if prov == 'nvidia':
            base_url = (os.environ.get('AI_API_BASE_URL')
                        or _PROVIDER_URLS_RUNNER['nvidia'])
        else:
            base_url = _PROVIDER_URLS_RUNNER[prov]
        for u in usernames:
            extra = (dict(reasoning_effort='none') if prov == 'nvidia'
                     else {})
            if prov == 'openrouter':
                # registro: free tier = 20 RPM / 50 RPD
                # COMPARTILHADOS na conta — o limiter do engine (40)
                # estouraria; 429 NUNCA se contorna.
                extra['rpm_limit'] = 20
                extra['openrouter_trade_fallback'] = True
            if prov == 'groq':
                # v22x4 (decisão registrada): JSON mode na Groq - a
                # resposta dos gpt-oss chega como JSON puro (sem
                # raciocinio/texto em volta) e o parser tolerante
                # valida no MESMO schema estrito do voto.
                extra['json_response_format'] = True
                # v22x4 (Driver 02:19, evidencia invalid-responses do
                # DRY): gpt-oss raciocina DENTRO do orcamento de
                # tokens - com 512 vieram rationale truncada e content
                # vazio. reasoning low + 1024 de teto na rota Groq.
                extra['reasoning_effort'] = 'low'
            clients.append(HttpLlmClient(
                provider=prov,
                api_key=kr.get_password(args.llm_service, u),
                base_url=base_url,
                request_timeout_s=12.0,
                cache_enabled=False,
                max_tokens=(1024 if prov == 'groq' else 512),
                **extra))
            models_per_client.append(list(models))
            provedores_usados.append(prov)
    if not clients:
        # Cadeia configurada mas nada utilizavel: falha fechada como o
        # legado (1 rota nvidia basica) NAO — sem cliente nao ha rota;
        # o failover exige clients nao-vazio. Mantem o erro claro.
        raise ValueError('cadeia de provedores vazia: configure '
                         'AI_LLM_USERNAMES[_<PROV>] e AI_MODELS[_<PROV>]')
    todos_modelos = [m for ms in models_per_client for m in ms]
    _fc = _FailoverLlmClient(clients, todos_modelos,
                             provider='+'.join(dict.fromkeys(
                                 provedores_usados)),
                             models_per_client=models_per_client,
                             cooldown_429_s=((60.0, 75.0) if getattr(
                                 args, 'universo_forex_25', False)
                                 else None),
                             anel_papeis=bool(getattr(
                                 args, 'universo_forex_25', False)))
    # v22x4 (decisão registrada): provedor por INDICE de cliente — o
    # cycle-log mapeia calls_log (key_idx) para o nome do provedor.
    _fc.route_providers = list(provedores_usados)
    _loga_llm_model_arg(getattr(args, 'llm_model', None),
                        provedores_usados)
    _fc.cadeia_papeis = _cadeia_papeis_da_env(
        os.environ, provedores_usados, models_per_client,
        llm_model=getattr(args, 'llm_model', None))
    _cad_news = _cadeia_news_da_env(
        os.environ, provedores_usados, models_per_client,
        llm_model=getattr(args, 'llm_model', None))
    if _cad_news is not None:
        # Issue #275 (decisão registrada 09/12): ODT_NEWS_CADEIA=1 sobrepoe
        # SO a entrada analyst_news (cadeia propria free tier, nvidia fora).
        _cp = dict(_fc.cadeia_papeis or {})
        _cp['analyst_news'] = _cad_news
        _fc.cadeia_papeis = _cp
    if getattr(args, 'universo_forex_25', False):
        from engine.agents.medidor_cota import MedidorCota
        from engine.data.saude_fontes import raiz_saude, PASTA_SAUDE
        _fc.medidor = MedidorCota(caminho=(
            raiz_saude(Path(args.work_root)) / PASTA_SAUDE
            / 'medidor_cota.json'))
    _fc.seletor_sombra = _liga_seletor_sombra(
        _fc, args, kr, provedores_usados, models_per_client)
    return _fc


def _print_sombra(tipo, **dados):
    # So numeros, codigos, digest e a selecao canonica: sem chave nem prompt.
    print(json.dumps(dict(type=tipo, **dados), allow_nan=False,
                     sort_keys=True, default=str))


def _liga_seletor_sombra(fc, args, kr, provedores_usados, models_per_client):
    """Pacote 6 onda 1: seletor em sombra, OPT-IN ODT_SELETOR_SOMBRA=1.
    Default OFF: devolve None sem tocar em env de chave, Vault ou rede.
    Usa o MESMO medidor e o MESMO cooldown de 429 dos votantes, so a
    rota Groq do modelo fixo, max_tokens 400, JSON mode, timeout 5 s."""
    # Flag OFF = nem importa o modulo (nada novo em sys.modules): o literal
    # tem teste de igualdade com seletor_sombra.FLAG.
    if os.environ.get('ODT_SELETOR_SOMBRA') != '1':
        return None
    from engine.agents import seletor_sombra as ss
    if not ss.ligado():
        return None
    ki = next((i for i, p in enumerate(provedores_usados)
               if p == 'groq' and ss.MODELO in models_per_client[i]), None)
    medidor = getattr(fc, 'medidor', None)
    users = [u.strip() for u in os.environ.get(
        'AI_LLM_USERNAMES_GROQ', '').split(',') if u.strip()]
    if ki is None or medidor is None or not users:
        _print_sombra('SELETOR_SOMBRA_OFF',
                      motivo='sem_rota_groq_qwen_ou_medidor')
        return None
    from engine.agents.llm import HttpLlmClient
    cli = HttpLlmClient(
        provider='groq', api_key=kr.get_password(args.llm_service, users[0]),
        base_url=_PROVIDER_URLS_RUNNER['groq'], request_timeout_s=ss.TIMEOUT_S,
        cache_enabled=False, max_tokens=ss.MAX_TOKENS,
        json_response_format=True)
    approved = [s for s in os.environ.get(
        'ODT_SELETOR_SOMBRA_SIMBOLOS',
        'frxEURUSD,frxGBPUSD,frxUSDJPY').split(',') if s.strip()]
    return ss.SeletorSombra(
        cli, medidor, approved_symbols=approved,
        cooldown=ss.CooldownCompartilhado(fc, ki),
        historico_db=os.environ.get(ss.ENV_HISTORICO) or None,
        recibos_db=os.environ.get(ss.ENV_RECIBOS) or None,
        registrar=lambda reg: _print_sombra('SELETOR_SOMBRA', **reg))


def _real_calendar_factory(cache_path=None):
    # Cache datado em disco compartilhado entre scan e ciclo (1 req/h global,
    # nao por instancia; last_attempt em disco com lock cobre falha e
    # concorrencia). Nunca fabrica dados: fetched_utc original e preservado
    # e o conteudo e revalidado pelo parse oficial a cada carga.
    return FFCalendarRuntime(_http_client(), ttl_s=3600, timeout_s=10,
                             cache_path=cache_path)


def _real_official_calendar_factory():
    # ECB/FOMC/BEA: TTL 1h por fonte, so allowlist do runtime oficial.
    from engine.data.official_calendar_runtime import OfficialCalendarRuntime
    return OfficialCalendarRuntime(_http_client(), ttl_s=3600, timeout_s=10)


def _reconfigura_streams_utf8():
    # v22i (decisão registrada; Driver: launchers com python -I
    # IGNORAM PYTHONUTF8/PYTHONIOENCODING): razoes dos modelos podem
    # trazer Unicode (U+2011, emoji) para log/stdout — no console
    # cp1252 do Windows o print quebrava (bug do medidor v22h).
    # Reconfiguracao EXPLICITA dos streams: funciona ate com -I.
    # Aditiva e fail-safe: stream sem reconfigure (StringIO de teste,
    # console antigo) segue exatamente como esta.
    for _s in (sys.stdout, sys.stderr):
        try:
            # v22u (Driver 23:16): exec.log 0 bytes ate o fim = stdout
            # block-buffered quando redirecionado p/ arquivo; line
            # buffering mantem o stream duravel por linha. Aditivo e
            # fail-safe: stream sem reconfigure segue como esta.
            _s.reconfigure(encoding='utf-8', errors='replace',
                           line_buffering=True)
        except (AttributeError, ValueError, OSError):
            pass


def main(argv=None):
    _reconfigura_streams_utf8()
    # O cache do calendario segue o --work-root efetivo (nao um caminho fixo).
    pre = argparse.ArgumentParser()
    pre.add_argument('--work-root', default=DEFAULT_WORK_ROOT)
    ns, _ = pre.parse_known_args(argv)
    cache = str(Path(ns.work_root) / 'ff-calendar-cache.json')
    return asyncio.run(run(session_factory=_real_session_factory_clique,
                           llm_factory=_real_llm_factory,
                           calendar_factory=lambda: _real_calendar_factory(cache),
                           official_calendar_factory=_real_official_calendar_factory,
                           sleep=asyncio.sleep, argv=argv,
                           market_probe=_market_hours_probe))


if __name__ == '__main__':
    raise SystemExit(main())
