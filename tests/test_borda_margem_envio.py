# Ordem 09:42 09/12 (Fabin): a corrida do HALT terminal_sem_prova vira
# PR (nao hotfix no PC). Caso real 09/12: intent criada a 1,1s da borda
# (decisao 304, frxGBPCAD), buy NUNCA enviado (reconciliado read-only na
# Deriv: profit_table/portfolio sem candidato), episodio seguinte sem
# dreno e o audit haltou terminal_sem_prova.
# 1) Margem de envio: faltando < _MARGEM_ENVIO_BORDA_S para a borda o
#    runner NAO cria intent (decisao abortada com motivo, ciclo segue).
# 2) O episodio seguinte DRENA a orfa reconciliando na Deriv (prova
#    read-only de exposicao zerada) ANTES do audit.
import ast
import inspect
import sqlite3
import time
from pathlib import Path

import scripts.aceite_1_live_demo as aceite
from scripts.aceite_1_live_demo import (
    _MARGEM_ENVIO_EPISODIO_S, _episodio_sem_margem_envio,
    _resolve_orfas_sem_ordem)
from engine.risk.forex_persistent_session import load_or_create_risk_context
from scripts.launcher_demo_continuo import (
    _audit_episodio_limpo, _prova_terminal_db)

SYMBOL = 'frxGBPCAD'
ACCOUNT = 'dot-' + '3b' * 16
SCOPE = ACCOUNT + ':forex:' + SYMBOL
SCOPES = {SYMBOL: SCOPE}
FOREX = frozenset({SYMBOL})
BORDA_EPOCH = 1796824800
# a intent do incidente nasceu 1,1s ANTES da borda alvo
ORFA_CREATED_MS = int((BORDA_EPOCH - 1.1) * 1000)
PROVA_ZERADA = {'candidatos_portfolio': 0, 'candidatos_profit_table': 0}
_STORAGE = Path(__file__).resolve().parents[1] / 'engine' / 'storage'


def test_repro_intent_a_1_1s_do_fim_do_episodio_nao_e_criada():
    # REPRO do incidente: reserva 1,1s antes do FIM do episodio (a borda
    # de entrada ERA a borda alvo do episodio 58) -> sem margem de envio
    # -> o runner NAO cria a intent (sem intent, sem orfa, sem HALT).
    assert _episodio_sem_margem_envio(BORDA_EPOCH, BORDA_EPOCH - 1.1) is True


def test_caso_limite_exato_2_9s_recusa():
    # dica do Fabin 10:00: cobrir o caso limite exato — 2,9s (< 3,0)
    # RECUSA, 3,0s (margem exata) ainda cria
    assert _episodio_sem_margem_envio(BORDA_EPOCH, BORDA_EPOCH - 2.9) is True


def test_margem_exata_e_folgada_permitem_intent():
    # na margem exata (3,0s) a intent AINDA e criada; meio do episodio
    # (centenas de s para o fim) segue criando normalmente
    assert _episodio_sem_margem_envio(
        BORDA_EPOCH, BORDA_EPOCH - _MARGEM_ENVIO_EPISODIO_S) is False
    assert _episodio_sem_margem_envio(BORDA_EPOCH, BORDA_EPOCH - 450) is False


def _db_com_orfa_do_incidente(tmp_path):
    conn = sqlite3.connect(tmp_path / 'omni.sqlite', isolation_level=None)
    conn.executescript((_STORAGE / 'schema.sql').read_text())
    conn.executescript((_STORAGE / 'schema_intents.sql').read_text())
    # a tabela orders (vazia no caminho Forex) e exigida pelo audit
    conn.execute('CREATE TABLE IF NOT EXISTS orders('
                 'epoch_open INTEGER, status TEXT)')
    conn.execute(
        "INSERT INTO signals(id,symbol,epoch,regime,indicators,conta)"
        " VALUES(1,?,?,?,'{}','DEMO')", (SYMBOL, BORDA_EPOCH - 900, 'range'))
    conn.execute(
        "INSERT INTO decisions(id,signal_id,direction,payout,duration_s,"
        "approved,stake,reasons,conta)"
        " VALUES(1,1,'CALL',1,900,1,1,'[]','DEMO')")
    load_or_create_risk_context(conn, pair_scopes=SCOPES,
                                now_ms=ORFA_CREATED_MS, forex_symbols=FOREX)
    conn.execute(
        "INSERT INTO order_intents(idempotency_key,scope,decision_id,"
        "proposal_id,ask_price,created_ms,state)"
        " VALUES(?,?,?,?,?,?,'intent')",
        (SCOPE + ':decision:1', SCOPE, 1, 'prop_corrida', 1,
         ORFA_CREATED_MS))
    return conn


def test_episodio_seguinte_drena_orfa_antes_do_audit(tmp_path):
    conn = _db_com_orfa_do_incidente(tmp_path)
    db_path = str(tmp_path / 'omni.sqlite')
    # ANTI-FALSO-VERDE: com a orfa pendente o audit REPROVA (= o HALT
    # do incidente). Se o dreno sumir, este teste morre aqui.
    assert _prova_terminal_db(db_path, rc=8, desde_s=0) is False
    assert _audit_episodio_limpo(db_path, exige_db=True) is False
    # episodio seguinte: dreno no inicio, reconciliando na Deriv —
    # prova read-only de exposicao zerada (buy nunca existiu) ->
    # resolved_no_buy, ANTES do audit.
    out = _resolve_orfas_sem_ordem(
        conn, now_ms=int(time.time() * 1000), prova=PROVA_ZERADA,
        pair_scopes=SCOPES, forex_symbols=FOREX)
    assert [r['result'] for r in out] == ['settled']
    assert conn.execute('SELECT state FROM order_intents').fetchone()[0] \
        == 'resolved_no_buy'
    # audit do launcher limpo DEPOIS do dreno: sem HALT
    assert _prova_terminal_db(db_path, rc=8, desde_s=0) is True
    assert _audit_episodio_limpo(db_path, exige_db=True) is True


def test_gate_da_margem_ligado_antes_da_reserva():
    # Guarda de ligacao: o mutante 'remove o gate da margem do ciclo de
    # compra' TEM que morrer aqui - os testes de banco nao cobrem a
    # ligacao. O gate vem ANTES da reserva (prepare_demo_reservation /
    # reservar_em_fases), aborta a decisao com o motivo proprio e segue
    # o ciclo (retry_borda).
    arvore = ast.parse(inspect.getsource(aceite))
    linha_reserva = None
    for no in ast.walk(arvore):
        if isinstance(no, ast.Call):
            nome = getattr(no.func, 'id', None) or getattr(
                no.func, 'attr', None)
            if nome in ('prepare_demo_reservation', 'reservar_em_fases'):
                if linha_reserva is None or no.lineno < linha_reserva:
                    linha_reserva = no.lineno
    assert linha_reserva is not None
    achou = False
    for no in ast.walk(arvore):
        if not isinstance(no, ast.If):
            continue
        teste = no.test
        if not (isinstance(teste, ast.Call)
                and getattr(teste.func, 'id', None)
                == '_episodio_sem_margem_envio'):
            continue
        if no.lineno >= linha_reserva:
            continue
        motivo = retorno = logado = False
        for sub in ast.walk(no):
            if isinstance(sub, ast.Call):
                nome = getattr(sub.func, 'id', None)
                if nome == '_marca_decisao_abortada':
                    for arg in sub.args:
                        if (isinstance(arg, ast.Constant)
                                and arg.value == 'episodio_sem_margem_envio'):
                            motivo = True
                if nome == 'record':
                    for arg in sub.keywords:
                        if (isinstance(arg, ast.keyword)
                                and arg.arg == 'reason'
                                and isinstance(arg.value, ast.Constant)
                                and arg.value.value
                                == 'episodio_sem_margem_envio'):
                            motivo = motivo and True
                # dica do Fabin 10:00: o abort grava motivo proprio no
                # log de ciclo (o painel consome) pra contar ocorrencias
                if nome == 'log_cycle':
                    for arg in sub.keywords:
                        if (isinstance(arg, ast.keyword)
                                and arg.arg == 'gate_reason'
                                and isinstance(arg.value, ast.Constant)
                                and arg.value.value
                                == 'episodio_sem_margem_envio'):
                            logado = True
            if isinstance(sub, ast.Return) and isinstance(
                    sub.value, ast.Constant):
                if sub.value.value == 'retry_borda':
                    retorno = True
        if motivo and retorno and logado:
            achou = True
    assert achou, ('gate da margem de envio NAO ligado antes da reserva '
                   'no ciclo de compra (abort + log proprio + retry)')
