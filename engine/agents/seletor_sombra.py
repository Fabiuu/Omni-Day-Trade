"""Seletor de analise em SOMBRA (pacote 6, onda 1). OPT-IN, default OFF.

Flag ODT_SELETOR_SOMBRA=1 (fora do perfil). A cada N ciclos (padrao 5) pede
ao modelo Groq qwen/qwen3.8-27b (max_tokens 400, JSON mode, configurados no
cliente injetado) uma AnalysisSelection em JSON, valida com o parser estrito
existente (AnalysisSelection.from_json) e so REGISTRA o resultado. NUNCA
decide, NUNCA altera voto, contrato, stake, risco, latch ou fonte de precos,
e nunca usa o provedor de cota pequena (50/dia): o modelo e fixo e qualquer outro e recusado.

Cota: usa o MedidorCota compartilhado. Passou de 70% do dia (requisicoes ou
tokens) => desliga sozinho ate reiniciar (trava, nao reabre no mesmo processo).
Contador proprio: chave '<modelo>#seletor' no mesmo medidor (alem da chave do
modelo, para a cota total ficar correta).
Falha sempre vira registro, nunca excecao para o ciclo.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import sqlite3
import time
from pathlib import Path

from engine.agents.analysis_selection import AnalysisSelection, SelectionError

FLAG = 'ODT_SELETOR_SOMBRA'
MODELO = 'qwen/qwen3.8-27b'
A_CADA = 5
MAX_TOKENS = 400
LIMIAR_COTA = 0.70
MAX_RESPOSTA = 4096
TIMEOUT_S = 5.0
ENV_HISTORICO = 'ODT_SELETOR_HISTORICO_DB'
ENV_RECIBOS = 'ODT_SELETOR_RECIBOS_DB'
NOME_RECIBOS = 'selector_shadow.sqlite'
ESCOPO = 'sombra:demo'
# linhagem declarada pelo host: o que SE SABE (arquivo local lido em ro), sem
# afirmar que veio do coletor do universo
LINHAGEM = ('seletor_sombra:historico_local_ro',)

SYSTEM = (
    'Voce propoe COMO LER o historico local de candles. Responda somente um '
    'JSON com exatamente os campos: symbol, granularity_s, candle_type '
    '(standard_ohlc ou heikin_ashi), display_type (candlestick, ohlc_bar ou '
    'close_line), history_start_epoch, history_end_epoch (inteiros) e '
    'evidence_refs (lista de strings). Nao decida compra nem venda.')


def ligado(env=None) -> bool:
    e = os.environ if env is None else env
    return e.get(FLAG) == '1'


def abre_historico_ro(caminho):
    """Abre o sqlite de candles SOMENTE LEITURA (uri mode=ro + query_only).
    Arquivo ausente falha (mode=ro nunca cria)."""
    uri = Path(caminho).resolve().as_uri() + '?mode=ro'
    conn = sqlite3.connect(uri, uri=True, timeout=0)
    conn.execute('PRAGMA query_only=ON')
    return conn


INDICADORES = (('sma', 14), ('ema', 14), ('rsi', 14), ('atr', 14))


def _indicadores(pages):
    """Indicadores de auditoria sobre as paginas servidas (so leitura, via
    engine.data.selection_indicators). Falha de um vira codigo, nunca excecao.
    Valor None = barras insuficientes ou serie nao continua (honesto)."""
    from engine.data.selection_indicators import compute_over_pages
    out = {}
    for nome, n in INDICADORES:
        try:
            r = compute_over_pages(pages, nome, n)
            out['%s%d' % (nome, n)] = {
                'valor': r['value'], 'barras_usadas': r['bars_used'],
                'continuidade': r['continuity']}
        except Exception as exc:
            out['%s%d' % (nome, n)] = {
                'erro': getattr(exc, 'reason', type(exc).__name__)}
    return out


def comparacao(par_atual, sel, reg):
    """Linha da tabela de concordancia por ciclo (so registro, nada decide):
    par do seletor atual, par que a sombra proporia, indicadores usados e
    concordancia sim/nao/indeterminado."""
    par_sombra = getattr(sel, 'symbol', None)
    if not isinstance(par_atual, str) or not par_atual \
            or not isinstance(par_sombra, str):
        conc = 'indeterminado'
    else:
        conc = 'sim' if par_atual.upper() == par_sombra.upper() else 'nao'
    ind = reg.get('indicadores')
    usados = sorted(ind) if isinstance(ind, dict) else []
    return {'par_atual': par_atual if isinstance(par_atual, str) and par_atual
            else None,
            'par_sombra': par_sombra, 'concordancia': conc,
            'indicadores_usados': usados,
            'selecao_id': reg.get('selection_id'),
            'artefato_digest': reg.get('artefato_digest')}


def _artefato(round_id, receipt, pages, saida):
    """Artefato de decisao do round (1 agente: o sombra), com cada indicador
    verificado contra o recibo (compute_for_selection). Memoria so: nada
    grava. Falha vira codigo. Se 'saida' for um dict, recebe receipt, pages e
    artefato completos (para o proximo modulo)."""
    try:
        from engine.data.analysis_receipt import content_hash
        from engine.data.selection_decision_artifact import (
            build_decision_artifact, compute_for_selection)
        rec = dict(receipt.to_dict(), collector_lineage=list(LINHAGEM))
        itens = [compute_for_selection(rec, pages, nome, n)
                 for nome, n in INDICADORES]
        art = build_decision_artifact(round_id, [{
            'proposed_by': 'seletor_sombra', 'selection': rec,
            'indicators': itens, 'pages_served': len(pages)}])
        if isinstance(saida, dict):
            saida.update({'receipt': rec, 'pages': pages, 'artefato': art})
        return {'artefato': 'ok', 'artefato_digest': content_hash(art),
                'selection_id': rec.get('selection_id')}
    except Exception as exc:
        return {'artefato': 'erro',
                'artefato_motivo': getattr(exc, 'reason', type(exc).__name__)}


class _Recibos:
    """Recibos da sombra SO no sqlite proprio selector_shadow.sqlite (nunca no
    MemoryLedger real): o nome do arquivo e fixo e nao pode ser o historico.
    Reusa LedgerReceiptHook sobre um MemoryLedger criado NESSE arquivo.
    Falha vira codigo (erro), nunca excecao."""

    def __init__(self, caminho, historico):
        self.erro = None
        self.ref = None
        self._conn = None
        self._hook = None
        try:
            alvo = Path(caminho).resolve()
            if alvo.name != NOME_RECIBOS:
                raise ValueError('nome_invalido')
            if historico and alvo == Path(historico).resolve():
                raise ValueError('igual_ao_historico')
            from engine.agents.memory_ledger import MemoryLedger
            from engine.data.selection_receipt_store import LedgerReceiptHook
            self._conn = sqlite3.connect(str(alvo), timeout=2.0)
            self._ledger = MemoryLedger(self._conn)
            self._rid = None
            self._cls = LedgerReceiptHook
        except Exception as exc:
            self._fecha()
            self.erro = getattr(exc, 'reason', None) or str(
                exc) if isinstance(exc, ValueError) else type(exc).__name__

    def hook(self, round_id):
        if self.erro is not None:
            return None
        try:
            self._hook = self._cls(self._ledger, round_id=round_id,
                                   account_ref='seletor_sombra')
        except Exception as exc:
            self.erro = getattr(exc, 'reason', type(exc).__name__)
            return None
        return self

    @property
    def account_scope(self):
        return self._hook.account_scope

    def persist_selection_receipt(self, receipt):
        # chamado de dentro de serve(): nunca levanta para nao perder paginas
        try:
            self.ref = self._hook.persist_selection_receipt(receipt)
        except Exception as exc:
            self.erro = getattr(exc, 'reason', type(exc).__name__)
            self.ref = 'p1:erro'
        return self.ref

    def _fecha(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except sqlite3.Error:
                self.erro = self.erro or 'close'
            self._conn = None

    def fecha(self):
        self._fecha()


def servir_historico(sel, ciclo, caminho, symbols, agora=None, saida=None,
                     recibos=None):
    """Serve a janela pedida pela selecao valida via AgentSelectionRuntime
    (leitura local, orcamento do host, recibo em NullReceiptHook: nada grava).
    Nunca levanta: devolve um resumo numerico."""
    try:
        from engine.data.agent_selection_runtime import AgentSelectionRuntime
        cutoff = int(agora if agora is not None else time.time())
        cutoff -= cutoff % 60
        conn = abre_historico_ro(caminho)
        rec = _Recibos(recibos, caminho) if recibos else None
        try:
            rid = 'sombra-%d' % ciclo
            hook = rec.hook(rid) if rec is not None else None
            with AgentSelectionRuntime(
                    conn, approved_symbols=list(symbols), round_id=rid,
                    account_scope=(hook.account_scope if hook is not None
                                   else ESCOPO)) as rt:
                pages, receipt, _ref = rt.serve(
                    sel, proposed_by='seletor_sombra', round_id=rid,
                    cutoff_epoch=cutoff, receipt_hook=hook)
            barras = sum(p.get('bar_count', 0) for p in pages)
            res = {'historico': 'servido', 'paginas': len(pages),
                    'barras': barras, 'cutoff': cutoff,
                    'indicadores': _indicadores(pages)}
            res.update(_artefato(rid, receipt, pages, saida))
            if rec is not None:
                res['recibo'] = 'erro' if rec.erro else 'gravado'
                if rec.erro:
                    res['recibo_motivo'] = rec.erro
                else:
                    res['recibo_ref'] = rec.ref
            return res
        finally:
            conn.close()
            if rec is not None:
                rec.fecha()
    except Exception as exc:
        return {'historico': 'erro',
                'motivo': getattr(exc, 'reason', type(exc).__name__)}


class CooldownCompartilhado:
    """Liga a sombra ao MESMO cooldown de 429 dos votantes (o cliente de
    failover). A rota e (indice do cliente Groq, modelo). Sombra em cooldown
    nao chama; 429 da sombra marca o cooldown para os votantes tambem."""

    def __init__(self, failover, ki, modelo=MODELO):
        self._fc = failover
        self._rota = (ki, modelo)

    def ativo(self):
        return bool(self._fc._rota_em_cooldown(self._rota))

    def marca_429(self, exc):
        self._fc._exhausted.add(self._rota)
        self._fc._marca_cooldown_429(self._rota, exc)


def _status(exc):
    r = getattr(exc, 'response', None)
    for v in (getattr(r, 'status_code', None), getattr(exc, 'status', None),
              getattr(exc, 'status_code', None)):
        if type(v) is int:
            return v
    return None


class SeletorSombra:
    def __init__(self, llm, medidor, *, approved_symbols, a_cada=A_CADA,
                 limiar=LIMIAR_COTA, modelo=MODELO, cooldown=None,
                 timeout_s=TIMEOUT_S, registrar=None, historico_db=None,
                 recibos_db=None):
        if modelo != MODELO:
            raise ValueError('seletor sombra so usa ' + MODELO)
        if type(a_cada) is not int or a_cada < 1:
            raise ValueError('a_cada invalido')
        self._llm = llm
        self._med = medidor
        self._symbols = tuple(approved_symbols)
        self._a_cada = a_cada
        self._limiar = float(limiar)
        self._modelo = modelo
        self._chave_propria = modelo + '#seletor'
        self._cooldown = cooldown
        self._timeout_s = float(timeout_s)
        self._tarefa = None
        self._registrar = registrar
        self._historico_db = historico_db
        self._recibos_db = recibos_db
        self._n_ciclos = 0
        self.desligado_cota = False
        self.contagem = {'chamadas': 0, 'validas': 0, 'invalidas': 0,
                         'erros': 0, 'puladas_ciclo': 0, 'puladas_cota': 0,
                         'puladas_cooldown': 0, 'timeouts': 0, 'limites_429': 0}
        self.registros = []

    def fracao_cota(self):
        snap = self._med.snapshot().get(self._modelo) or {}
        fr = []
        if snap.get('rpd'):
            fr.append(snap.get('req_24h', 0) / snap['rpd'])
        if snap.get('tpd'):
            fr.append(snap.get('tok_24h', 0) / snap['tpd'])
        return max(fr) if fr else 0.0

    def _registra_uso(self, tokens):
        for chave in (self._modelo, self._chave_propria):
            self._med.registra(chave, tokens)

    async def rodar(self, ciclo, contexto, par_atual=None):
        """ciclo: inteiro >= 1. contexto: texto curto (sem segredo). Devolve o
        registro (dict) ou None se pulou. Nunca levanta."""
        try:
            reg = await self._rodar(ciclo, contexto, par_atual)
        except Exception as exc:  # sombra nunca derruba o ciclo
            self.contagem['erros'] += 1
            reg = {'resultado': 'erro', 'tipo': type(exc).__name__}
            self.registros.append(reg)
        if reg is not None and self._registrar is not None:
            try:
                self._registrar(reg)
            except Exception:
                self.contagem['erros'] += 1  # registro nunca derruba nada
        return reg

    async def _rodar(self, ciclo, contexto, par_atual=None):
        if type(ciclo) is not int or ciclo < 1 or ciclo % self._a_cada:
            self.contagem['puladas_ciclo'] += 1
            return None
        if self.desligado_cota or self.fracao_cota() > self._limiar:
            self.desligado_cota = True
            self.contagem['puladas_cota'] += 1
            return None
        if self._cooldown is not None and self._cooldown.ativo():
            self.contagem['puladas_cooldown'] += 1
            return None
        ok, _mot = self._med.pode(self._modelo, MAX_TOKENS)
        if not ok:
            self.contagem['puladas_cota'] += 1
            return None
        self.contagem['chamadas'] += 1
        try:
            texto = await asyncio.wait_for(
                self._llm.complete(SYSTEM, str(contexto)[:2000], self._modelo),
                timeout=self._timeout_s)
        except asyncio.TimeoutError:
            self.contagem['timeouts'] += 1
            reg = {'resultado': 'timeout', 'ciclo': ciclo}
            self.registros.append(reg)
            return reg
        except Exception as exc:
            if _status(exc) == 429 and self._cooldown is not None:
                self.contagem['limites_429'] += 1
                self._cooldown.marca_429(exc)
            raise
        uso = getattr(self._llm, 'last_uso', None)
        tokens = uso.get('total_tokens', MAX_TOKENS) if isinstance(
            uso, dict) and type(uso.get('total_tokens')) is int else MAX_TOKENS
        self._registra_uso(tokens)
        digest = hashlib.sha256(str(texto).encode('utf-8', 'replace')
                                ).hexdigest()
        try:
            sel = AnalysisSelection.from_json(
                texto if isinstance(texto, str) else '',
                approved_symbols=self._symbols)
        except SelectionError as exc:
            self.contagem['invalidas'] += 1
            reg = {'resultado': 'invalida', 'motivo': exc.reason,
                   'digest': digest, 'ciclo': ciclo}
        else:
            self.contagem['validas'] += 1
            reg = {'resultado': 'valida', 'digest': digest, 'ciclo': ciclo,
                   'selecao': sel.canonical()}
            if self._historico_db:
                reg.update(await asyncio.to_thread(
                    servir_historico, sel, ciclo, self._historico_db,
                    self._symbols, recibos=self._recibos_db))
            reg['comparacao'] = comparacao(par_atual, sel, reg)
        self.registros.append(reg)
        return reg

    def disparar(self, ciclo, contexto, par_atual=None):
        """Agenda a rodada em segundo plano e volta NA HORA: o ciclo nunca
        espera a sombra. No maximo 1 rodada em voo. Sem loop ativo, nao faz
        nada. Devolve True se agendou."""
        if self._tarefa is not None and not self._tarefa.done():
            return False
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        self._tarefa = loop.create_task(self.rodar(ciclo, contexto, par_atual))
        return True

    def tick(self, contexto, par_atual=None):
        """Chamado uma vez por ciclo do runner: conta o ciclo e dispara.
        Nunca espera, nunca levanta."""
        try:
            self._n_ciclos += 1
            return self.disparar(self._n_ciclos, contexto, par_atual)
        except Exception:
            return False
