"""Item 17 (regime de mercado ajusta pesos): o regime modula o peso de
politica do agente por media geometrica, sem contagem dupla.

Regras provadas aqui:
- adaptador: (ScoredDecision, regime) sai do journal (payout + regime
  do sinal) + agents-memory (voto por agente), chaveado por contract_id;
  op sem payout valido, voto sem op, voto com par divergente, profit 0
  (void) e op sem regime valido ('trend'/'sideways'/'volatile') ficam
  fora.
- agregacao: por agente+regime, SEM par (os pares somam na mesma
  celula); amostra minima 30 ops (decisao do Quest); sem amostra = 1,0
  (neutro); piso ATIVO 0,5 (decisao #143 — NAO 0,25, o piso sombra).
- composicao: media geometrica do peso de entrada (Beta + scorecard) e
  do peso com o multiplicador de regime: final = base * sqrt(mult),
  clamp [0,5, 2,0]; sem regime (None/'unknown') ou sem evidencia o peso
  sai byte-identico; versao NAO muda; fail-closed.
- ponta a ponta + anti-contagem-dupla: as mesmas ops alimentam Beta +
  scorecard + regime; o peso final fica ENTRE o peso so-Beta e o peso
  totalmente multiplicado, nunca acima do maior peso de um unico fator.
"""
import math
import sqlite3
from pathlib import Path

import pytest

from engine.agents.evidence_scorecard import ScoredDecision, multiplier
from engine.data.peso_regime import (
    MIN_AMOSTRA_REGIME,
    PISO_ATIVO,
    aplica_peso_regime,
    decisoes_regime,
    multiplicador_regime,
)
from engine.data.peso_scorecard import (
    aplica_peso_scorecard,
    decisoes_scorecard,
    multiplicador_par,
)
from engine.agents.evidence_scorecard import score_decisions
from engine.storage.forex_agent_settlement_json import save_agent_settlement

SCHEMA_VIVO = Path(__file__).parent / "fixtures" / "omni_live_schema.sql"
CODE_HASH = 'b' * 40
CTX = dict(broker='deriv', product='forex', environment='demo',
           provenance='demo_verified')


def _journal(tmp_path, ops):
    """DB com o schema vivo + ops liquidadas.

    ops: lista de dicts (contract, symbol, regime, direction, payout,
    profit, decided, settled, duration_s=900). Retorna a conexao aberta.
    """
    n = len(list(tmp_path.glob("test_*.db")))
    db = tmp_path / ("test_%d.db" % n)
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA_VIVO.read_text(encoding="utf-8"))
    for op in ops:
        cur = conn.execute(
            "INSERT INTO signals (symbol, epoch, regime, indicators, conta)"
            " VALUES (?, ?, ?, ?, ?)",
            (op['symbol'], op['decided'], op.get('regime', 'sideways'),
             "{}", "DEMO"))
        signal_id = cur.lastrowid
        cur = conn.execute(
            "INSERT INTO decisions (signal_id, direction, payout,"
            " duration_s, approved, stake, reasons, conta)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (signal_id, op['direction'], op['payout'],
             op.get('duration_s', 900), 1, 1.0, "[]", "DEMO"))
        decision_id = cur.lastrowid
        conn.execute(
            "INSERT INTO order_intents (idempotency_key, scope,"
            " decision_id, proposal_id, ask_price, created_ms, state,"
            " contract_id, order_id, settle_profit, settle_status,"
            " settle_epoch, settle_digest) VALUES (?, ?, ?, ?, ?, ?, ?, ?,"
            " ?, ?, ?, ?, ?)",
            ("op:%d" % op['contract'], "teste:%d" % op['contract'],
             decision_id, "prop:%d" % op['contract'], 1.0,
             op['decided'] * 1000, "settled", op['contract'], None,
             str(op['profit']), "won" if op['profit'] > 0 else "lost",
             op['settled'], "digest"))
    conn.commit()
    return conn


def _voto(tmp_path, cid, agente, voto_dir, direction='CALL',
          symbol='frxEURUSD', result='win', profit=0.95,
          decided=1700000000, settled=1700000900, regime=None):
    rec = dict(schema_version=1, memory_id='op:%d:%s' % (cid, agente),
               conta='DEMO', operation_id='op:%d' % cid,
               contract_id=cid, cycle_id='ciclo-%d' % cid,
               symbol=symbol, direction=direction,
               decided_at=decided, settled_at=settled,
               result=result, profit=profit, agent=agente,
               agent_kind='vote',
               vote={'direction': voto_dir, 'confidence': 0.81,
                     'rationale': 'teste', 'status': 'ok'},
               control=None, provenance='demo_verified',
               code_hash=CODE_HASH)
    if regime is not None:
        rec['regime'] = regime
    save_agent_settlement(tmp_path / 'agents-memory', rec)


def _op(contract=111, **kw):
    op = dict(contract=contract, symbol='frxEURUSD', regime='sideways',
              direction='CALL', payout=1.95, profit=0.95,
              decided=1700000000, settled=1700000900)
    op.update(kw)
    return op


def _decisao(agent='a', regime='sideways', outcome='win', payout=1.95,
             approve=True, symbol='frxEURUSD', direction='CALL'):
    """(ScoredDecision, regime) sintetico, sem journal."""
    return (ScoredDecision(
        agent=agent, symbol=symbol, direction=direction, duration_s=900,
        broker='deriv', product='forex', environment='demo',
        provenance='demo_verified', approve=approve, outcome=outcome,
        payout=payout, decided_ts=1700000000, resolved_ts=1700000900,
        generated_ts=1700000900), regime)


def _lote(agent='a', regime='sideways', vitorias=25, derrotas=5,
          symbol='frxEURUSD'):
    """Lista de (ScoredDecision, regime) com o placar dado."""
    out = []
    for _ in range(vitorias):
        out.append(_decisao(agent=agent, regime=regime, outcome='win',
                            symbol=symbol))
    for _ in range(derrotas):
        out.append(_decisao(agent=agent, regime=regime, outcome='loss',
                            symbol=symbol))
    return out


# --- adaptador ------------------------------------------------------------

def test_adaptador_junta_journal_e_voto_com_regime(tmp_path):
    conn = _journal(tmp_path, [_op()])
    _voto(tmp_path, 111, 'favor', 'CALL')
    _voto(tmp_path, 111, 'contra', 'PUT')
    ds = decisoes_regime(conn, tmp_path, **CTX)
    assert len(ds) == 2
    favor, regime = [d for d in ds if d[0].agent == 'favor'][0]
    assert regime == 'sideways'
    assert favor.symbol == 'frxEURUSD'
    assert favor.direction == 'CALL'
    assert favor.approve is True
    assert favor.outcome == 'win'
    assert favor.payout == 1.95
    assert favor.duration_s == 900
    assert favor.decided_ts == 1700000000
    assert favor.resolved_ts == 1700000900
    assert favor.generated_ts == 1700000900
    assert favor.broker == 'deriv' and favor.environment == 'demo'
    contra, regime_c = [d for d in ds if d[0].agent == 'contra'][0]
    assert regime_c == 'sideways'
    assert contra.approve is False


def test_adaptador_regime_invalido_fica_fora(tmp_path):
    conn = _journal(tmp_path, [
        _op(contract=111, regime='sideways'),
        _op(contract=222, regime='unknown'),
        _op(contract=333, regime='teste'),
        _op(contract=444, regime='trend'),
    ])
    for cid in (111, 222, 333, 444):
        _voto(tmp_path, cid, 'favor', 'CALL')
    ds = decisoes_regime(conn, tmp_path, **CTX)
    assert sorted(d[1] for d in ds) == ['sideways', 'trend']


def test_adaptador_fallback_regime_da_memoria_item17(tmp_path):
    # Item 17: signals.regime legado/invalido nao descarta op liquidada
    # real quando a agents-memory gravou o regime real da mesma op,
    # valido e consistente entre os registros dela.
    conn = _journal(tmp_path, [
        _op(contract=111, regime='live'),
        _op(contract=222, regime='unknown'),
        _op(contract=333, regime='volatile'),
    ])
    _voto(tmp_path, 111, 'favor', 'CALL', regime='trend')
    _voto(tmp_path, 111, 'contra', 'PUT', regime='trend')
    _voto(tmp_path, 222, 'favor', 'CALL', regime='sideways')
    _voto(tmp_path, 333, 'favor', 'CALL', regime='volatile')
    ds = decisoes_regime(conn, tmp_path, **CTX)
    assert sorted((d[0].agent, d[1]) for d in ds) == [
        ('contra', 'trend'), ('favor', 'sideways'),
        ('favor', 'trend'), ('favor', 'volatile')]


def test_adaptador_fallback_divergencia_fica_fora_item17(tmp_path):
    # Item 17: qualquer divergencia deixa a op fora (fail-closed):
    # registros da mesma op divergentes, memoria divergente de signals
    # valido, regime de memoria invalido e legado sem regime na memoria.
    conn = _journal(tmp_path, [
        _op(contract=111, regime='live'),
        _op(contract=222, regime='trend'),
        _op(contract=333, regime='live'),
        _op(contract=444, regime='live'),
        _op(contract=555, regime='live'),
    ])
    _voto(tmp_path, 111, 'favor', 'CALL', regime='trend')
    _voto(tmp_path, 111, 'contra', 'PUT', regime='sideways')
    _voto(tmp_path, 222, 'favor', 'CALL', regime='sideways')
    _voto(tmp_path, 333, 'favor', 'CALL', regime='live')
    _voto(tmp_path, 444, 'favor', 'CALL')
    _voto(tmp_path, 555, 'favor', 'CALL', regime='trend')
    _voto(tmp_path, 555, 'contra', 'PUT')
    ds = decisoes_regime(conn, tmp_path, **CTX)
    # So a 555 entra: um registro com regime valido consistente e outro
    # sem regime (ausencia nao e divergencia).
    assert sorted((d[0].agent, d[1]) for d in ds) == [
        ('contra', 'trend'), ('favor', 'trend')]


def test_adaptador_perda_e_void(tmp_path):
    conn = _journal(tmp_path, [
        _op(contract=111, profit=-1.0),
        _op(contract=222, profit=0.0),
    ])
    _voto(tmp_path, 111, 'favor', 'CALL', result='loss', profit=-1.0)
    _voto(tmp_path, 222, 'favor', 'CALL', result='win', profit=0.0)
    ds = decisoes_regime(conn, tmp_path, **CTX)
    assert len(ds) == 1
    assert ds[0][0].outcome == 'loss'
    assert ds[0][0].agent == 'favor'
    assert ds[0][1] == 'sideways'


def test_adaptador_payout_invalido_fica_fora(tmp_path):
    conn = _journal(tmp_path, [
        _op(contract=111, payout=1.0),
        _op(contract=222, payout=6.0),
        _op(contract=333, payout=1.95),
    ])
    for cid in (111, 222, 333):
        _voto(tmp_path, cid, 'favor', 'CALL')
    ds = decisoes_regime(conn, tmp_path, **CTX)
    assert [d[0].payout for d in ds] == [1.95]


def test_adaptador_voto_sem_op_e_par_divergente_ficam_fora(tmp_path):
    conn = _journal(tmp_path, [_op()])
    _voto(tmp_path, 999, 'favor', 'CALL')
    _voto(tmp_path, 111, 'contra', 'CALL', symbol='frxGBPUSD')
    _voto(tmp_path, 111, 'favor', 'CALL')
    ds = decisoes_regime(conn, tmp_path, **CTX)
    assert [d[0].agent for d in ds] == ['favor']


def test_adaptador_banco_vazio_e_contexto_invalido(tmp_path):
    conn = _journal(tmp_path, [])
    assert decisoes_regime(conn, tmp_path, **CTX) == []
    conn2 = _journal(tmp_path, [_op()])
    _voto(tmp_path, 111, 'favor', 'CALL')
    with pytest.raises(ValueError):
        decisoes_regime(conn2, tmp_path, broker='', product='forex',
                        environment='demo', provenance='demo_verified')


# --- agregacao ------------------------------------------------------------

def test_agregacao_regime_conhecido_sobe_e_outro_fica(tmp_path):
    # 25 vitorias e 5 derrotas em sideways (n=30): t alto, fator no teto.
    ds = _lote(vitorias=25, derrotas=5)
    mult = multiplicador_regime(ds, agent='a', regime='sideways')
    assert mult == 2.0
    # O mesmo agente, sem evidencia em trend, fica neutro.
    assert multiplicador_regime(ds, agent='a', regime='trend') == 1.0
    # O mesmo agente, com evidencia ruim em trend, desce.
    ds2 = ds + _lote(vitorias=5, derrotas=25, regime='trend')
    assert multiplicador_regime(ds2, agent='a', regime='trend') == 0.5


def test_agregacao_sem_amostra_neutro():
    # n=29 (abaixo do minimo 30) nao ajusta.
    ds = _lote(vitorias=25, derrotas=4)
    assert len(ds) == 29
    assert multiplicador_regime(ds, agent='a', regime='sideways') == 1.0
    assert multiplicador_regime([], agent='a', regime='sideways') == 1.0
    assert multiplicador_regime(
        _lote(vitorias=25, derrotas=5), agent='b',
        regime='sideways') == 1.0
    assert multiplicador_regime(
        _lote(vitorias=25, derrotas=5), agent='a',
        regime=None) == 1.0
    assert multiplicador_regime(
        _lote(vitorias=25, derrotas=5), agent='a',
        regime='unknown') == 1.0
    assert multiplicador_regime(
        _lote(vitorias=25, derrotas=5), agent='a',
        regime='lateral') == 1.0


def test_agregacao_sem_par_soma_os_pares():
    # Granularidade agente+regime, SEM par (decisao do Quest): 15 ops em
    # EURUSD + 15 em GBPUSD, mesmo regime, somam n=30 e ajustam. Se
    # fosse por par, cada par teria n=15 < 30 e o fator seria 1,0.
    ds = (_lote(vitorias=13, derrotas=2, symbol='frxEURUSD')
          + _lote(vitorias=12, derrotas=3, symbol='frxGBPUSD'))
    assert len(ds) == 30
    mult = multiplicador_regime(ds, agent='a', regime='sideways')
    assert mult > 1.0


def test_agregacao_voto_rejeitado_nao_conta():
    # Voto contra a direcao operada (approve=False) nao entra na serie.
    ds = _lote(vitorias=25, derrotas=5)
    ds += [_decisao(agent='a', regime='sideways', outcome='win',
                    approve=False) for _ in range(30)]
    assert multiplicador_regime(ds, agent='a', regime='sideways') == 2.0


def test_piso_ativo_e_meio_e_nao_um_quarto():
    # Decisao #143: piso ATIVO 0,5 (o piso sombra 0,25 fica no modulo).
    assert PISO_ATIVO == 0.5
    assert MIN_AMOSTRA_REGIME == 30
    ds = _lote(vitorias=5, derrotas=25)
    assert multiplicador_regime(ds, agent='a', regime='sideways') == 0.5
    assert multiplier(-4.0, 30) == 0.25


# --- composicao -----------------------------------------------------------

def test_composicao_sem_regime_byte_identico():
    entrada = (('favor', '1.4545'), ('contra', '0.5455'))
    for regime in (None, 'unknown', '', 'lateral'):
        pw, ver = aplica_peso_regime(entrada, 'aprendido_par_v1', [],
                                     regime=regime)
        assert pw == entrada
        assert ver == 'aprendido_par_v1'


def test_composicao_sem_evidencia_nao_muda():
    pw, ver = aplica_peso_regime((('a', '1'), ('b', '1.5')), 'fixed1',
                                 [], regime='sideways')
    assert pw == (('a', '1'), ('b', '1.5'))
    assert ver == 'fixed1'


def test_composicao_sobe_e_desce_com_clamp():
    ds = (_lote(agent='a', vitorias=25, derrotas=5)
          + _lote(agent='b', vitorias=5, derrotas=25))
    pw, ver = aplica_peso_regime((('a', '1'), ('b', '1')),
                                 'aprendido_v1', ds, regime='sideways')
    # Media geometrica: a = 1*sqrt(2) = 1,4142 (nao 2); b = 1*sqrt(0,5)
    # = 0,7071 (nao 0,5).
    assert dict(pw)['a'] == '1.4142'
    assert dict(pw)['b'] == '0.7071'
    assert ver == 'aprendido_v1'
    # clamp no teto: base 1,5 * sqrt(2,0) = 2,12 -> 2,0; no piso:
    # base 0,5 * sqrt(0,5) = 0,35 -> 0,5.
    pw2, _ = aplica_peso_regime((('a', '1.5'), ('b', '0.5')),
                                'aprendido_par_v1', ds, regime='sideways')
    assert dict(pw2)['a'] == '2'
    assert dict(pw2)['b'] == '0.5'


def test_composicao_fail_closed():
    pw, ver = aplica_peso_regime((('a', 'lixo'),), 'fixed1', [],
                                 regime='sideways')
    assert pw == (('a', 'lixo'),) and ver == 'fixed1'
    pw2, ver2 = aplica_peso_regime((('a', '1'),), 'fixed1', [],
                                   regime='sideways')
    assert pw2 == (('a', '1'),) and ver2 == 'fixed1'
    pw3, _ = aplica_peso_regime((('a', '1'),), 'fixed1', None,
                                regime='sideways')
    assert pw3 == (('a', '1'),)


# --- ponta a ponta + anti-contagem-dupla -----------------------------------

def test_composicao_media_geometrica_sem_contagem_dupla(tmp_path):
    """Trava do item 17 (licao do item 5): as mesmas 60 operacoes
    alimentam o Beta (agent_learning), o scorecard (item 5) e o regime;
    o peso final fica ENTRE o peso so-Beta e o peso totalmente
    multiplicado, nunca acima do maior peso de um unico fator.
    Mutante: voltar pra multiplicacao simples (base * mult) no regime
    faz este teste falhar (o final vira o maior, nao fica entre)."""
    from engine.data.agent_learning import policy_weights_aprendidos_par

    ops = []
    votos = []
    for i in range(60):
        cid = 3000 + i
        regime = 'sideways' if i < 30 else 'trend'
        win = (i % 30) < 18
        payout = (1.80, 1.95, 2.10)[i % 3]
        profit = (payout - 1.0) if win else -1.0
        ops.append(_op(contract=cid, regime=regime, payout=payout,
                       profit=profit, decided=1700000000 + i * 900,
                       settled=1700000900 + i * 900))
        votos.append((cid, 'favor', 'CALL',
                      'win' if win else 'loss', profit))
        votos.append((cid, 'contra', 'PUT',
                      'win' if win else 'loss', profit))
    conn = _journal(tmp_path, ops)
    for cid, agente, voto_dir, result, profit in votos:
        _voto(tmp_path, cid, agente, voto_dir, result=result,
              profit=profit, decided=1700000000 + (cid - 3000) * 900,
              settled=1700000900 + (cid - 3000) * 900)
    # Beta (agent_learning) pelas MESMAS 60 operacoes, por par.
    pw_beta, ver_beta = policy_weights_aprendidos_par(
        tmp_path / 'agents-memory', ['favor', 'contra'], 'frxEURUSD')
    w_beta = float(dict(pw_beta)['favor'])
    # Scorecard (item 5) pelas MESMAS 60 operacoes.
    ds = decisoes_scorecard(conn, tmp_path, **CTX)
    scores = score_decisions(ds)
    mult_s = multiplicador_par(scores, agent='favor', symbol='frxEURUSD')
    # Regime (item 17) pelas MESMAS 60 operacoes (30 em sideways).
    dr = decisoes_regime(conn, tmp_path, **CTX)
    assert len(dr) == 120
    mult_r = multiplicador_regime(dr, agent='favor', regime='sideways')
    # Pre-condicoes do cenario (sem clamp mascarando a diferenca).
    assert mult_s > 1.0
    assert mult_r > 1.0
    assert mult_s != mult_r
    assert w_beta * math.sqrt(mult_s) * math.sqrt(mult_r) < 2.0
    # Composicao na ordem definida (5 depois 17).
    pw1, ver1 = aplica_peso_scorecard(pw_beta, ver_beta, scores,
                                      symbol='frxEURUSD')
    pw_final, ver_final = aplica_peso_regime(pw1, ver1, dr,
                                             regime='sideways')
    final = float(dict(pw_final)['favor'])
    # Media geometrica exata (dentro do arredondamento de 4 casas).
    esperado = w_beta * math.sqrt(mult_s) * math.sqrt(mult_r)
    assert abs(final - esperado) < 1e-4
    # ENTRE o so-Beta e o totalmente multiplicado, nunca acima do maior
    # peso de um unico fator.
    assert w_beta < final < w_beta * mult_s * mult_r
    assert final <= max(w_beta * mult_s, w_beta * mult_r)
    assert ver_final == ver_beta
    # O 'contra' vota contra a direcao operada (approve=False): o Beta
    # dele se move (acerta nas derrotas do CALL), mas o scorecard e o
    # regime NAO o tocam — o peso final dele e o Beta puro.
    assert dict(pw_final)['contra'] == dict(pw_beta)['contra']
