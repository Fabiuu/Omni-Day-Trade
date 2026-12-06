"""Item 5 (ligacao, contrato #143 + multiplicador por par): o multiplicador
do evidence_scorecard vira peso ATIVO por par.

Regras provadas aqui:
- adaptador: ScoredDecision sai do journal (payout) + agents-memory
  (voto por agente), chaveado por contract_id; op sem payout valido,
  voto sem op, voto com par divergente e profit 0 (void) ficam fora.
- agregacao: media ponderada por n das direcoes, piso ATIVO 0,5 (decisao
  #143 — NAO 0,25, o piso sombra); sem evidencia = 1,0 (neutro).
- composicao: media geometrica do peso de entrada (so Beta) e do peso
  com o multiplicador aplicado (Beta + scorecard), clamp [0,5, 2,0];
  sem contagem dupla (revisao do Quest): a mesma evidencia nao empurra
  o peso duas vezes; sem evidencia (mult 1,0) o peso sai byte-identico;
  versao NAO muda; fail-closed.
- ponta a ponta: journal + agents-memory semeados -> scorecard -> peso
  do agente com evidencia sobe (e o sem evidencia fica em 1).
"""
import sqlite3
from pathlib import Path

from engine.agents.evidence_scorecard import (
    AgentScore,
    multiplier,
    score_decisions,
)
from engine.data.peso_scorecard import (
    PISO_ATIVO,
    aplica_peso_scorecard,
    decisoes_scorecard,
    multiplicador_par,
)
from engine.storage.forex_agent_settlement_json import save_agent_settlement

SCHEMA_VIVO = Path(__file__).parent / "fixtures" / "omni_live_schema.sql"
CODE_HASH = 'b' * 40
CTX = dict(broker='deriv', product='forex', environment='demo',
           provenance='demo_verified')


def _journal(tmp_path, ops):
    """DB com o schema vivo + ops liquidadas.

    ops: lista de dicts (contract, symbol, direction, payout, profit,
    decided, settled, duration_s=900). Retorna a conexao aberta.
    """
    n = len(list(tmp_path.glob("test_*.db")))
    db = tmp_path / ("test_%d.db" % n)
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA_VIVO.read_text(encoding="utf-8"))
    for op in ops:
        cur = conn.execute(
            "INSERT INTO signals (symbol, epoch, regime, indicators, conta)"
            " VALUES (?, ?, ?, ?, ?)",
            (op['symbol'], op['decided'], "teste", "{}", "DEMO"))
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
          decided=1700000000, settled=1700000900):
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
    save_agent_settlement(tmp_path / 'agents-memory', rec)


def _op(contract=111, **kw):
    op = dict(contract=contract, symbol='frxEURUSD', direction='CALL',
              payout=1.95, profit=0.95, decided=1700000000,
              settled=1700000900)
    op.update(kw)
    return op


# --- adaptador ------------------------------------------------------------

def test_adaptador_junta_journal_e_voto(tmp_path):
    conn = _journal(tmp_path, [_op()])
    _voto(tmp_path, 111, 'favor', 'CALL')
    _voto(tmp_path, 111, 'contra', 'PUT')
    ds = decisoes_scorecard(conn, tmp_path, **CTX)
    assert len(ds) == 2
    favor = [d for d in ds if d.agent == 'favor'][0]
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
    contra = [d for d in ds if d.agent == 'contra'][0]
    assert contra.approve is False


def test_adaptador_perda_e_void(tmp_path):
    conn = _journal(tmp_path, [
        _op(contract=111, profit=-1.0),
        _op(contract=222, profit=0.0),
    ])
    _voto(tmp_path, 111, 'favor', 'CALL', result='loss', profit=-1.0)
    _voto(tmp_path, 222, 'favor', 'CALL', result='win', profit=0.0)
    ds = decisoes_scorecard(conn, tmp_path, **CTX)
    assert len(ds) == 1
    assert ds[0].outcome == 'loss'
    assert ds[0].agent == 'favor'


def test_adaptador_payout_invalido_fica_fora(tmp_path):
    conn = _journal(tmp_path, [
        _op(contract=111, payout=1.0),
        _op(contract=222, payout=6.0),
        _op(contract=333, payout=1.95),
    ])
    for cid in (111, 222, 333):
        _voto(tmp_path, cid, 'favor', 'CALL')
    ds = decisoes_scorecard(conn, tmp_path, **CTX)
    assert [d.payout for d in ds] == [1.95]


def test_adaptador_voto_sem_op_e_par_divergente_ficam_fora(tmp_path):
    conn = _journal(tmp_path, [_op()])
    _voto(tmp_path, 999, 'favor', 'CALL')
    _voto(tmp_path, 111, 'contra', 'CALL', symbol='frxGBPUSD')
    _voto(tmp_path, 111, 'favor', 'CALL')
    ds = decisoes_scorecard(conn, tmp_path, **CTX)
    assert [d.agent for d in ds] == ['favor']


def test_adaptador_banco_vazio_e_contexto_invalido(tmp_path):
    conn = _journal(tmp_path, [])
    assert decisoes_scorecard(conn, tmp_path, **CTX) == []
    conn2 = _journal(tmp_path, [_op()])
    _voto(tmp_path, 111, 'favor', 'CALL')
    import pytest
    with pytest.raises(ValueError):
        decisoes_scorecard(conn2, tmp_path, broker='', product='forex',
                           environment='demo', provenance='demo_verified')


# --- agregacao ------------------------------------------------------------

def _score(agent='a', symbol='frxEURUSD', direction='CALL', t_stat=0.0,
           n=30):
    return AgentScore(agent=agent, symbol=symbol, direction=direction,
                      duration_s=900, broker='deriv', product='forex',
                      environment='demo', provenance='demo_verified',
                      n=n, win_rate=0.5, mean_return=0.0, t_stat=t_stat,
                      max_drawdown=0.0, multiplier=1.0)


def test_agregacao_media_ponderada_por_n():
    scores = [_score(direction='CALL', t_stat=4.0, n=30),
              _score(direction='PUT', t_stat=0.0, n=10)]
    # CALL: min(2, max(.5, 1+.25*4)) = 2,0; PUT: n<20 -> 1,0.
    # media: (30*2 + 10*1) / 40 = 1,75.
    assert multiplicador_par(scores, agent='a', symbol='frxEURUSD') == 1.75


def test_agregacao_sem_evidencia_neutro():
    assert multiplicador_par([], agent='a', symbol='frxEURUSD') == 1.0
    assert multiplicador_par(
        [_score(t_stat=10.0, n=5)], agent='a',
        symbol='frxEURUSD') == 1.0
    assert multiplicador_par(
        [_score(agent='b', t_stat=4.0, n=30)], agent='a',
        symbol='frxEURUSD') == 1.0
    assert multiplicador_par(
        [_score(symbol='frxGBPUSD', t_stat=4.0, n=30)], agent='a',
        symbol='frxEURUSD') == 1.0


def test_piso_ativo_e_meio_e_nao_um_quarto():
    # Decisao #143: piso ATIVO 0,5 (o piso sombra 0,25 fica no modulo).
    assert PISO_ATIVO == 0.5
    scores = [_score(t_stat=-4.0, n=30)]
    # 1 + .25*(-4) = 0 -> piso ativo 0,5 (com o piso sombra seria 0,25).
    assert multiplicador_par(scores, agent='a', symbol='frxEURUSD') == 0.5
    assert multiplier(-4.0, 30) == 0.25


# --- composicao -----------------------------------------------------------

def test_composicao_sem_evidencia_nao_muda():
    pw, ver = aplica_peso_scorecard((('a', '1'), ('b', '1.5')), 'fixed1',
                                    [], symbol='frxEURUSD')
    assert pw == (('a', '1'), ('b', '1.5'))
    assert ver == 'fixed1'


def test_composicao_sobe_e_desce_com_clamp():
    scores = [_score(agent='a', t_stat=4.0, n=30),
              _score(agent='b', t_stat=-4.0, n=30)]
    pw, ver = aplica_peso_scorecard((('a', '1'), ('b', '1')), 'aprendido_v1',
                                    scores, symbol='frxEURUSD')
    # Media geometrica (revisao Quest, sem contagem dupla): a = 1*sqrt(2)
    # = 1,4142 (nao 2); b = 1*sqrt(0,5) = 0,7071 (nao 0,5).
    assert dict(pw)['a'] == '1.4142'
    assert dict(pw)['b'] == '0.7071'
    assert ver == 'aprendido_v1'
    # clamp no teto: base 1,5 * sqrt(2,0) = 2,12 -> 2,0; no piso:
    # base 0,5 * sqrt(0,5) = 0,35 -> 0,5.
    pw2, _ = aplica_peso_scorecard((('a', '1.5'), ('b', '0.5')),
                                   'aprendido_par_v1', scores,
                                   symbol='frxEURUSD')
    assert dict(pw2)['a'] == '2'
    assert dict(pw2)['b'] == '0.5'


def test_composicao_fail_closed():
    pw, ver = aplica_peso_scorecard((('a', 'lixo'),), 'fixed1', [],
                                    symbol='frxEURUSD')
    assert pw == (('a', 'lixo'),) and ver == 'fixed1'
    pw2, ver2 = aplica_peso_scorecard((('a', '1'),), 'fixed1', [],
                                      symbol='')
    assert pw2 == (('a', '1'),) and ver2 == 'fixed1'
    pw3, _ = aplica_peso_scorecard((('a', '1'),), 'fixed1', None,
                                   symbol='frxEURUSD')
    assert pw3 == (('a', '1'),)


# --- ponta a ponta ----------------------------------------------------------

def test_ponta_a_ponta_peso_sobe_com_evidencia(tmp_path):
    ops = []
    votos = []
    for i in range(25):
        cid = 1000 + i
        payout = (1.80, 1.95, 2.10)[i % 3]
        profit = payout - 1.0
        ops.append(_op(contract=cid, payout=payout, profit=profit,
                       decided=1700000000 + i * 900,
                       settled=1700000900 + i * 900))
        votos.append((cid, 'favor', 'CALL', 'win', profit))
        votos.append((cid, 'contra', 'PUT', 'win', profit))
    conn = _journal(tmp_path, ops)
    for cid, agente, voto_dir, result, profit in votos:
        _voto(tmp_path, cid, agente, voto_dir, result=result,
              profit=profit, decided=1700000000 + (cid - 1000) * 900,
              settled=1700000900 + (cid - 1000) * 900)
    ds = decisoes_scorecard(conn, tmp_path, **CTX)
    assert len(ds) == 50
    scores = score_decisions(ds)
    favor = [s for s in scores if s.agent == 'favor']
    assert favor and favor[0].n == 25
    pw, ver = aplica_peso_scorecard((('favor', '1'), ('contra', '1')),
                                    'aprendido_v1', scores,
                                    symbol='frxEURUSD')
    # Media geometrica (revisao Quest): favor = 1*sqrt(2) = 1,4142
    # (sobe com a evidencia, mas sem contar duas vezes); contra fica.
    assert dict(pw)['favor'] == '1.4142'
    assert dict(pw)['contra'] == '1'
    assert ver == 'aprendido_v1'


def test_composicao_sem_evidencia_byte_identico():
    # Revisao Quest (item 5): sem evidencia no scorecard (mult 1,0) o
    # _pw sai igual ao de entrada, byte a byte — inclusive com peso Beta
    # de 4 casas (o caminho nao toca no valor).
    entrada = (('favor', '1.4545'), ('contra', '0.5455'))
    pw, ver = aplica_peso_scorecard(entrada, 'aprendido_par_v1', [],
                                    symbol='frxEURUSD')
    assert pw == entrada
    assert ver == 'aprendido_par_v1'


def test_composicao_media_geometrica_sem_contagem_dupla(tmp_path):
    """Trava da revisao do Quest (item 5): as mesmas 25 operacoes
    alimentam o Beta (agent_learning) e o scorecard; o peso final fica
    ENTRE o peso so-Beta e o peso so-scorecard (nunca acima do maior).
    Mutante: voltar pra multiplicacao simples (base * mult) faz este
    teste falhar (o final vira o maior, nao fica entre)."""
    import math

    from engine.data.agent_learning import policy_weights_aprendidos_par

    ops = []
    votos = []
    for i in range(25):
        cid = 2000 + i
        win = i < 15
        payout = (1.80, 1.95, 2.10)[i % 3]
        profit = (payout - 1.0) if win else -1.0
        ops.append(_op(contract=cid, payout=payout, profit=profit,
                       decided=1700000000 + i * 900,
                       settled=1700000900 + i * 900))
        # 'favor' vota na direcao operada (CALL): acerta nas vitorias,
        # erra nas derrotas. 'contra' vota PUT: erra nas vitorias.
        votos.append((cid, 'favor', 'CALL',
                      'win' if win else 'loss', profit))
        votos.append((cid, 'contra', 'PUT',
                      'win' if win else 'loss', profit))
    conn = _journal(tmp_path, ops)
    for cid, agente, voto_dir, result, profit in votos:
        _voto(tmp_path, cid, agente, voto_dir, result=result,
              profit=profit, decided=1700000000 + (cid - 2000) * 900,
              settled=1700000900 + (cid - 2000) * 900)
    # Beta (agent_learning) pelas MESMAS 25 operacoes, por par.
    pw_beta, ver_beta = policy_weights_aprendidos_par(
        tmp_path / 'agents-memory', ['favor', 'contra'], 'frxEURUSD')
    w_beta = float(dict(pw_beta)['favor'])
    # Scorecard pelas MESMAS 25 operacoes.
    ds = decisoes_scorecard(conn, tmp_path, **CTX)
    scores = score_decisions(ds)
    mult = multiplicador_par(scores, agent='favor', symbol='frxEURUSD')
    # Pre-condicoes do cenario (sem clamp mascarando a diferenca).
    assert mult > 1.0
    assert w_beta * mult < 2.0
    # Composicao.
    pw_final, ver_final = aplica_peso_scorecard(
        pw_beta, ver_beta, scores, symbol='frxEURUSD')
    final = float(dict(pw_final)['favor'])
    # Media geometrica exata (dentro do arredondamento de 4 casas).
    assert abs(final - w_beta * math.sqrt(mult)) < 1e-4
    # ENTRE os dois candidatos, nunca acima do maior.
    assert w_beta < final < w_beta * mult
    assert ver_final == ver_beta
