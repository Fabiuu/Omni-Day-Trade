"""3B golden byte-a-byte: borda real 15:45 BRT 30/11 (frxAUDJPY PUT,
payout 1.9, contrato 22361801119 - fixture golden_pack_borda1545).

Requisito (o dono via assistente, Quadro): a flag ODT_MULTI_PAR=0
(rollback) reproduz a saida serial PRE-CIRURGIA byte-a-byte. Este teste
(1) roda a borda 2x e prova determinismo, (2) confere o digest sha256
pinado no HEAD pre-cirurgia. Digest = ciclo-journal + decisions +
order_intents + outbox + evidencias + stdout do run, canonico, sem
campos volateis (caminhos de tmp).
"""
import asyncio
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest
from websockets.server import ServerProtocol
from websockets.protocol import OPEN

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import scripts.aceite_1_live_demo as runner
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from test_aceite1_live_dry_run import (
    FakeHttp,
    _fake_contexts,
    _make_role_inputs,
    _wire_socket,
)
from engine.data.deriv_demo_readonly import DemoReadOnlySession, PAIRS


def _session_factory_golden(ws_holder):
    """Mesma factory do dry-modelo, mas com o universo forex 25
    (forex_extra): sem ele a sessao aborta a proposal com
    PROPOSAL_SCOPE (default = trio pinado PAIRS)."""
    forex_extra = frozenset(s for s in FOREX_UNIVERSE_20261112
                            if s not in PAIRS)

    def factory(args):
        async def token():
            return 'pat_' + 'a' * 64

        def socket_factory(url):
            class Ctx:
                async def __aenter__(self):
                    ws = _wire_socket()
                    ws_holder['ws'] = ws
                    pronto = ws_holder.get('ws_pronto')
                    if pronto is not None:
                        pronto.set()
                    return ws

                async def __aexit__(self, *a):
                    pass
            return Ctx()
        return DemoReadOnlySession(token_provider=token,
                                   account_pin='DOT_TEST',
                                   http_factory=FakeHttp,
                                   socket_factory=socket_factory,
                                   forex_extra=forex_extra)
    return factory

FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'golden_borda1545'
EPISODIO = json.loads((FIXTURE / 'episodio.json').read_text())
CANDLES = json.loads((FIXTURE / 'candles_frxaudjpy.json').read_text())['candles']
# borda real gravada: 18:45:00 UTC (15:45 BRT). Relogio INJETADO e
# deterministico (padrao NOW constante do fix CMC/test_vix_fixture_real,
# regra o dono/assistente): T0 ancora no borda_epoch da FIXTURE e o
# tempo so avanca pelo sleep injetado - NUNCA relogio real. O loop
# episodico precisa de avanco monotonico para cruzar as esperas ate a
# janela de entrada; NOW congelado estagnaria o ciclo (fase 960s =
# coleta fecha antes de E-8, roll de 1 candle tolerado como na DEMO).
BORDA = EPISODIO['borda_epoch']
T0 = float(BORDA - 960)

# Pin do HEAD pre-cirurgia (2af30f37, 30/11): borda real 15:45 BRT
# (frxAUDJPY PUT, contrato 22361801119) -> settled com 1 ordem.
# Re-pinado apos ordenar rows do db por conteudo (digest nao depende
# mais da ordem de insercao, que varia com o scheduling async).
# Re-pinado em 04/12: motivo_fim adicionado ao cycle-log (linha unica no fim da
# sessao). Sem essa linha o digest e o pre-cirurgia 2f18b1de7bef746b0a3fbbaa94e7b7f742a707f3c4d64db0251ccbff900513e8.
# Re-pinado na #260 (aprovado 00:17): a chave do cycle-log
# candle_confirm_lag_ms foi renomeada para candle_anchor_offset_ms (#250)
# e o nome da chave faz parte dos bytes serializados (sort_keys). Diff
# cycle-log OFF main x branch: 10 linhas, mesma ordem, mesmos valores;
# unica diferenca = o nome da chave (valor 60000 igual; posicao na linha
# muda pela ordenacao alfabetica). Digest 75cac722... -> 9ad66d53....
# Candle fix 1.1.0 (mudanca ORDENADA pelo dono 13:35:04 + 13:49:28 +
# 14:07:35): a chave idempotente da intent passa de ':decision:<id>' para
# ':slot:<epoch_abertura>' (par + abertura do slot de 15 min) e TEM que
# valer tambem no caminho OFF/serial — e o caminho de producao de hoje e
# a protecao contra dupla compra no restart nao pode depender de flag.
# Prova com _explica_diff (branch vs main f40bece): a UNICA divergencia
# da arvore inteira do digest (stdout, DB, arquivos) sao as 5 ocorrencias
# da chave da intent (order_intents, forex_demo_json_ack,
# forex_demo_terminal_outbox x2, forex_streak_events) — zero vazamento
# dos campos novos do log_cycle ou do fallback de vela com a flag OFF.
# Digest 9ad66d53... -> 2da143d1....
# Re-pin opcao A (ordem 09/12, corrida terminal_sem_prova): campo
# aditivo recheck_buy_ms (custo do re-check da margem de envio pre-buy)
# na linha dispatch_validated. Diff cycle-log pre x pos: 10 linhas,
# mesma ordem, mesmos valores; unica diferenca = a chave aditiva
# (valor 0 com relogio fake; posicao na linha pela ordenacao
# alfabetica). Digest 2da143d1... -> 44fbbd06....
# Re-pin item 343 (ordem expressa do dono): coluna aditiva settled_at
# na forex_demo_terminal_outbox (chegada UTC da liquidacao DEMO na 1a
# persistencia). Diff completo main x branch via _explica_diff: UNICA
# divergencia = /db/forex_demo_terminal_outbox/cols: len 4 vs 5.
# Deterministico: digest_a == digest_b entre runs. Digest
# 44fbbd06... -> 65135846....
# Re-pin votos dos 11 papeis (ordem expressa): a decisao de compra
# passa a gravar os votos dos 11 papeis na mesma transacao (antes
# sem_agente no export) e o boot do runner aplica as migracoes
# aditivas por user_version (colunas abstain em votes, tabelas
# episodio_flags/medidor_acertos vazias). Diff conferido via
# _digest_run: unica divergencia de conteudo = votes 0 -> 11 linhas
# (abstencoes marcadas) + schema aditivo das migracoes; decisions,
# order_intents, outbox, journal e stdout identicos. Digest
# 65135846... -> 6e1b9d4a....
# Re-pin sem limite de entradas (ordem expressa): chave idempotente
# passa de ':slot:<epoch>' para ':slot:<epoch>:dec:<decision_id>'
# (sem cadencia 1/par/slot). Digest 6e1b9d4a... -> a0b38d5d....
# Re-pin frente 1 (11 agentes votando): volatilidade, entry_timer e
# contexto passam a votar CALL/PUT/ESPERAR e o placar ganha n_esperar;
# a fixture segue deterministica (digest_a == digest_b), settled com
# 1 ordem. Digest a0b38d5d... -> 185afabe....
# Re-pin issue 432: mono_ns/_mono_ns aditivos (valor normalizado).
# Digest a0b38d5d... -> ae48a85e....
# Merge frente 1 + issue 432: os dois re-pins somados geram digest
# proprio, recalculado na arvore mesclada (deterministico, settled
# com 1 ordem). Digest combinado 52bd486e....
# Re-pin bug 25: profiling_etapas/deadline_global_s aditivos no
# cycle-log e marca prep_contexto_paralelo_s (prep em paralelo);
# decisao, ordem e desfecho identicos (deterministico, settled com
# 1 ordem). Digest 52bd486e... -> b701d1c2....
# Re-pin bug 32: quorum5 direcional como regra unica. Diff completo
# main x branch via _digest_run/_explica_diff: UNICA divergencia =
# cycle-log linha 5, quorum_limiar_dir 7 -> 5 e quorum_regra
# 'legado' -> 'quorum5_direcional' (quorum_dir 9, decisao, ordem e
# desfecho identicos, settled com 1 ordem). Digest
# b701d1c2... -> 0ab5d69c....
# Re-pin bug 33: corte de 35s. Diff completo via _digest_run:
# UNICA divergencia = cycle-log deadline_global_s/deadline_s
# 40.0 -> 35.0 e campos aditivos corte_ciclo_s=35.0 e
# relogio_deriv_offset_s=null (sem --clock-sync no golden);
# decisao, ordem e desfecho identicos. Digest
# 0ab5d69c... -> c88dc925....
# Re-pin bug 35: migracao v5 aditiva votes.late (NULL no golden OFF;
# janela/late so no multi-par). UNICA divergencia = schema/cols de
# votes + late NULL nas linhas; decisao, ordem e desfecho identicos.
# Digest c88dc925... -> f9386aad....
DIGEST_ESPERADO = ('f9386aad3497a21886bc5a507a9d8b4c8b398168ac64e2ac661'
                   '9a0666b3f777d')


class FeedFixture:
    """Feed do par da fixture: candles M1 reais da borda 15:45 BRT."""

    def snapshot(self, now_epoch, now_mono):
        import math as _m
        ancora = int(_m.floor(now_epoch / 60) * 60) - 60
        fechados = [c for c in CANDLES if c[0] <= ancora][-300:]
        batch = type('Batch', (), {})()
        bars = []
        for c in fechados:
            bar = type('Bar', (), {})()
            bar.epoch = c[0]
            bar.granularity_s = 60
            bars.append(bar)
        batch.closed = bars
        return dict(snapshot_status='available', candle_batch=batch,
                    tick_age_s=1, candle_age_s=1)


class FeedDown:
    """Par fora da borda: mercado fechado (broker_status False -> skip)."""

    def snapshot(self, now_epoch, now_mono):
        return dict(snapshot_status='unavailable', market_status='closed',
                    tick_age_s=9999, candle_age_s=9999)


class LlmFixture:
    async def complete(self, system, user, model):
        return json.dumps({'direction': EPISODIO['direction'],
                           'confidence': 0.9, 'rationale': 'fixture-borda1545'})


async def _responder_golden(ws_holder, stop_flag, clock, *, side_proof=False):
    server = ServerProtocol(state=OPEN)
    state = {}
    consumed = 0
    while not stop_flag['stop']:
        ws = ws_holder.get('ws')
        if ws is None:
            pronto = ws_holder.get('ws_pronto')
            if pronto is None:
                await asyncio.sleep(0)
            else:
                await pronto.wait()
            continue
        if ws is not state.get('ws_vivo'):
            state['ws_vivo'] = ws
            consumed = 0
        while consumed < len(ws.transport.sent):
            server.receive_data(ws.transport.sent[consumed])
            consumed += 1
        for ev in server.events_received():
            if not isinstance(ev.data, (str, bytes)):
                continue
            req = json.loads(ev.data)
            rid = req.get('req_id')
            base = state.get('buy_time', int(clock['t']) - 915)
            if 'proposal_open_contract' in req:
                reply = dict(req_id=rid, msg_type='proposal_open_contract',
                             echo_req=req,
                             proposal_open_contract=dict(
                                 contract_id=req['contract_id'],
                                 status='won', is_sold=1,
                                 buy_price=EPISODIO['ask_price'],
                                 sell_price=EPISODIO['payout'],
                                 purchase_time=base, sell_time=base + 900,
                                 transaction_ids=dict(buy=901, sell=902)))
            elif 'balance' in req:
                reply = dict(req_id=rid, msg_type='balance', echo_req=req,
                             balance=dict(balance=10000, currency='USD'))
            elif 'proposal' in req:
                reply = dict(req_id=rid, msg_type='proposal', echo_req=req,
                             proposal=dict(id=EPISODIO['proposal_id'],
                                           ask_price=EPISODIO['ask_price'],
                                           payout=EPISODIO['payout']))
            elif 'buy' in req:
                state['buy_time'] = int(clock['t'])
                reply = dict(req_id=rid, msg_type='buy', echo_req=req,
                             buy=dict(contract_id=EPISODIO['contract_id'],
                                      buy_price=EPISODIO['ask_price']))
            elif 'profit_table' in req:
                reply = dict(req_id=rid, msg_type='profit_table',
                             profit_table=dict(count=1, transactions=[dict(
                                 contract_id=EPISODIO['contract_id'],
                                 transaction_id=902,
                                 buy_price=EPISODIO['ask_price'],
                                 sell_price=EPISODIO['payout'],
                                 purchase_time=base, sell_time=base + 896)]))
            else:
                continue
            if side_proof and 'buy' in reply:
                reply['buy']['transaction_id'] = 901
            if side_proof and 'proposal_open_contract' in reply:
                reply['proposal_open_contract']['contract_type'] = (
                    'PUT' if EPISODIO['direction'] == 'CALL' else 'CALL')
            sp = ServerProtocol(state=OPEN)
            sp.send_text(json.dumps(reply).encode())
            for chunk in sp.data_to_send():
                ws.data_received(chunk)
        await asyncio.sleep(0)


# Arquivos com hora/estado REAL do ambiente (nao fazem parte da saida de
# decisao do motor): fora do digest.
ARQUIVOS_VOLATEIS = ('crash-faulthandler.log', 'runner-ram-metrics.csv',
                     'telemetria.jsonl', 'saude-fontes/')


def _variantes_path(tmp_path):
    p = str(tmp_path)
    vs = {p, p.replace('\\', '/')}
    if os.name == 'nt':
        # runner do GitHub expoe TEMP com short name 8.3
        # (C:\Users\RUNNER~1\...): os logs podem carregar essa forma.
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        ctypes.windll.kernel32.GetShortPathNameW(p, buf, 1024)
        if buf.value:
            vs.update({buf.value, buf.value.replace('\\', '/')})
        rp = os.path.realpath(p)
        vs.update({rp, rp.replace('\\', '/')})
    return vs


def _normaliza(obj, tmp_path):
    if isinstance(obj, dict):
        return {k: _normaliza(v, tmp_path) for k, v in sorted(obj.items())}
    if isinstance(obj, (list, tuple)):
        return [_normaliza(v, tmp_path) for v in obj]
    if isinstance(obj, str):
        import re as _re
        s = obj
        for v in _variantes_path(tmp_path):
            s = s.replace(v, '<TMP>')
        # pid do processo (cycle-log, logs) e req_id aleatorio do
        # protocolo WS NUNCA sao parte da decisao: fora do digest.
        s = _re.sub(r'"pid":\s*\d+', '"pid":<PID>', s)
        # issue 432: mono_ns e monotonico por desenho, nao deterministico
        s = _re.sub(r'"mono_ns":\s*\d+', '"mono_ns":<MONO>', s)
        s = _re.sub(r'"_mono_ns":\s*\d+', '"_mono_ns":<MONO>', s)
        s = _re.sub(r'\bpid \d+', 'pid <PID>', s)
        s = _re.sub(r'"req_id":\s*\d+', '"req_id":<REQ>', s)
        return s
    return obj


def _e_volatil(rel_posix):
    """True se o path (SEMPRE posix) e volatil: hora/estado real do
    ambiente, fora do digest."""
    return any(v in rel_posix for v in ARQUIVOS_VOLATEIS)


def _digest_run(tmp_path, out):
    partes = {'stdout': _normaliza(out, tmp_path), 'db': {}, 'arquivos': {}}
    db_path = tmp_path / 'a.sqlite'
    if db_path.exists():
        conn = sqlite3.connect(db_path)
        tabelas = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        for t in tabelas:
            cols = [c[1] for c in conn.execute(f'PRAGMA table_info({t})')]
            # ordem de insercao pode variar com o scheduling async do
            # ProactorEventLoop no Windows: digest e sobre CONTEUDO.
            ordem = ', '.join('"%s"' % c for c in cols)
            rows = conn.execute(
                f'SELECT * FROM {t} ORDER BY {ordem}').fetchall()
            partes['db'][t] = _normaliza(
                {'cols': cols, 'rows': rows}, tmp_path)
        conn.close()
    work = tmp_path / 'work'
    if work.exists():
        for p in sorted(work.rglob('*')):
            if p.is_file():
                # as_posix: no Windows rel viria com backslash e furaria
                # o filtro de volateis ('saude-fontes/' nao casa com
                # 'saude-fontes\\...') e divergiria do digest do Linux.
                rel = p.relative_to(work).as_posix()
                if _e_volatil(rel):
                    continue
                try:
                    txt = p.read_text(encoding='utf-8', errors='replace')
                except OSError:
                    continue
                partes['arquivos'][rel] = _normaliza(txt, tmp_path)
    canon = json.dumps(partes, sort_keys=True, default=str)
    return hashlib.sha256(canon.encode()).hexdigest(), partes


def _explica_diff(a, b, caminho=''):
    """Primeira diferenca entre duas arvores de digest (diagnostico de
    nao-determinismo: mostra O QUE diverge entre 2 runs, nao so o hash)."""
    if type(a) is not type(b):
        return '%s: tipo %r vs %r' % (caminho, type(a).__name__,
                                      type(b).__name__)
    if isinstance(a, dict):
        ka, kb = set(a), set(b)
        if ka != kb:
            return '%s: chaves a+=%r b+=%r' % (caminho, sorted(ka - kb),
                                              sorted(kb - ka))
        for k in sorted(a):
            r = _explica_diff(a[k], b[k], '%s/%s' % (caminho, k))
            if r:
                return r
        return ''
    if isinstance(a, list):
        if len(a) != len(b):
            return '%s: len %d vs %d' % (caminho, len(a), len(b))
        for i, (x, y) in enumerate(zip(a, b)):
            r = _explica_diff(x, y, '%s[%d]' % (caminho, i))
            if r:
                return r
        return ''
    if a != b:
        return '%s: %r vs %r' % (caminho, str(a)[:160], str(b)[:160])
    return ''


async def _dirige_borda_fixture(tmp_path, monkeypatch, capsys, *, side_proof=False):
    monkeypatch.setattr(runner, '_feed_contexts', _fake_contexts)
    clock = {'t': T0}
    monkeypatch.setattr(runner, 'collect_context_role_inputs',
                        _make_role_inputs(clock))

    async def fake_sleep(d):
        if d != 1:
            clock['t'] += max(d, 0.001)
        await asyncio.sleep(0)

    ws_holder = {'ws_pronto': asyncio.Event()}
    stop_flag = {'stop': False}
    responder = None

    async def fake_pump(feeds, sf):
        return None

    original_run = runner.run

    async def run_with_responder(**kw):
        nonlocal responder
        responder = asyncio.ensure_future(
            _responder_golden(ws_holder, stop_flag, clock, side_proof=side_proof))
        try:
            return await original_run(**kw)
        finally:
            stop_flag['stop'] = True
            responder.cancel()

    code = await run_with_responder(
        session_factory=_session_factory_golden(ws_holder),
        llm_factory=lambda args: LlmFixture(),
        calendar_factory=lambda: None,
        sleep=fake_sleep, feed_pump=fake_pump,
        utc=lambda: clock['t'], now_ms=lambda: int(clock['t'] * 1000),
        monotonic=lambda: clock['t'],
        feeds_factory=lambda: {
                  s: (FeedFixture() if s == 'frxAUDJPY' else FeedDown())
                  for s in FOREX_UNIVERSE_20261112},
        argv=['--aceite1-live-demo', '--service', 'svc', '--username', 'usr',
              '--pin', 'DOT_TEST', '--llm-service', 'lsvc',
              '--llm-username', 'lusr',
              '--db-path', str(tmp_path / 'a.sqlite'),
              '--work-root', str(tmp_path / 'work'),
              '--universo-forex-25', '--max-minutes', '30'])
    out = json.loads(capsys.readouterr().out)
    assert code == 0, out
    assert out['status'] == 'settled' and out['orders_sent'] == 1, out
    return out


@pytest.mark.asyncio
async def test_golden_off_byte_a_byte(tmp_path, monkeypatch, capsys):
    # rollback explicito: ODT_MULTI_PAR=0 (pre-cirurgia a flag nao existe;
    # pos-cirurgia prova o caminho serial congelado)
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    # replay explicito (regra registrada 03/12): a revisao semanal (item C)
    # so roda no ciclo VIVO; aqui o relogio e injetado numa segunda
    # historica e o job seria disparado com ts real, furando o digest.
    # Deteccao por flag, NUNCA por relogio: atraso no vivo nao pode
    # suprimir o relatorio de domingo.
    monkeypatch.setenv('ODT_GOLDEN_REPLAY', '1')
    # tooling que honra SOURCE_DATE_EPOCH fica deterministico entre runs
    monkeypatch.setenv('SOURCE_DATE_EPOCH', '1700000000')
    # rollback explicito do item 6 (gate payout->confianca): flag OFF =
    # legado byte-identico, o digest esperado nao muda.
    monkeypatch.setenv('ODT_ITEM6_PAYOUT_CONF', '0')
    out_a = await _dirige_borda_fixture(tmp_path / 'a', monkeypatch, capsys)
    digest_a, _ = _digest_run(tmp_path / 'a', out_a)
    out_b = await _dirige_borda_fixture(tmp_path / 'b', monkeypatch, capsys)
    digest_b, partes_b = _digest_run(tmp_path / 'b', out_b)
    if digest_a != digest_b:
        raise AssertionError('run da fixture nao e deterministico: ' +
                             _explica_diff(_digest_run(tmp_path / 'a',
                                                       out_a)[1],
                                           partes_b))
    assert digest_a == DIGEST_ESPERADO
