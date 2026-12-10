# Ordem 09:42 09/12 (dono): a corrida do HALT terminal_sem_prova vira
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
    # dica do dono: cobrir o caso limite exato — 2,9s (< 3,0)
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
                # dica do dono: o abort grava motivo proprio no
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


# Opcao A (ordem 09/12, corrida terminal_sem_prova): RE-CHECK da margem
# de envio DEPOIS do corte e ANTES do buy. Entre a reserva e o dispatch
# o episodio pode encostar no fim: comprar deixaria a prova fora do
# episodio; nao comprar e nao resolver deixaria a intent orfa (o HALT
# original). Saida unica: descartar a intent SEM ordem pelo caminho do
# corte (_descarta_sem_margem_envio -> _resolve_corte_sem_compra),
# abortar a decisao com motivo proprio e seguir o ciclo.


def test_descarta_sem_margem_envio_usa_o_caminho_do_corte(monkeypatch):
    # O descarte resolve a intent SEM ordem pelo MESMO helper do corte,
    # com o relogio avaliado NA CHAMADA (now_ms() do chamador, nunca
    # capturado) — mesmo contrato do hotfix 4.
    from scripts import aceite_1_live_demo as R
    captura = {}

    def espia(conn, *, binding, ctx, now_ms, extra_syms, forex_syms,
               resolve=None):
        captura.update(binding=binding, ctx=ctx, now_ms=now_ms,
                       extra_syms=extra_syms, forex_syms=forex_syms)
        return True

    monkeypatch.setattr(R, '_resolve_corte_sem_compra', espia)
    assert R._descarta_sem_margem_envio(
        'CONN', binding='B', ctx='C', now_ms=lambda: 123,
        extra_syms='X', forex_syms='F') is True
    assert captura == {'binding': 'B', 'ctx': 'C', 'now_ms': 123,
                       'extra_syms': 'X', 'forex_syms': 'F'}


def test_descarta_propaga_falha_de_resolucao(monkeypatch):
    # Falha de resolucao = False: o chamador escala manual_review,
    # nunca segue (mesmo contrato do corte).
    from scripts import aceite_1_live_demo as R
    monkeypatch.setattr(R, '_resolve_corte_sem_compra',
                        lambda *a, **k: False)
    assert R._descarta_sem_margem_envio(
        None, binding=None, ctx=None, now_ms=lambda: 0,
        extra_syms=None, forex_syms=None) is False


def test_recheck_ligado_depois_do_corte_e_antes_do_buy():
    # Guarda de ligacao: o mutante 'remove o re-check pre-buy' TEM que
    # morrer aqui. O re-check fica DEPOIS do gate unico de pausa/stop
    # (o corte do dispatch) e ANTES do dispatch_validated; o ramo de
    # abort tem recusado + log proprio + abortada + retry_borda, e o
    # descarte avalia o relogio NA CHAMADA (now_ms()).
    arvore = ast.parse(inspect.getsource(aceite))
    fonte = inspect.getsource(aceite)
    i_gate = fonte.index('_motivo = _motivo_pausa_gate(work_root)')
    i_recheck = fonte.index('_sem_margem_buy = _episodio_sem_margem_envio(')
    i_val = fonte.index("gate_reason='dispatch_validated'")
    i_buy = fonte.index('await kernel.dispatch_once()')
    assert i_gate < i_recheck < i_val < i_buy
    achou = False
    for no in ast.walk(arvore):
        if not isinstance(no, ast.If):
            continue
        teste = no.test
        if not (isinstance(teste, ast.Name)
                and teste.id == '_sem_margem_buy'):
            continue
        recusado = logado = abortada = descarte = retorno = False
        for sub in ast.walk(no):
            if isinstance(sub, ast.Call):
                nome = getattr(sub.func, 'id', None)
                if nome is None:
                    nome = getattr(sub.func, 'attr', None)
                if nome == 'record':
                    for arg in sub.keywords:
                        if (isinstance(arg, ast.keyword)
                                and arg.arg == 'reason'
                                and isinstance(arg.value, ast.Constant)
                                and arg.value.value
                                == 'episodio_sem_margem_envio_recheck'):
                            recusado = True
                if nome == 'log_cycle':
                    for arg in sub.keywords:
                        if (isinstance(arg, ast.keyword)
                                and arg.arg == 'gate_reason'
                                and isinstance(arg.value, ast.Constant)
                                and arg.value.value
                                == 'episodio_sem_margem_envio_recheck'):
                            logado = True
                if nome == '_marca_decisao_abortada':
                    for arg in sub.args:
                        if (isinstance(arg, ast.Constant)
                                and arg.value
                                == 'episodio_sem_margem_envio_recheck'):
                            abortada = True
                if nome == '_descarta_sem_margem_envio':
                    for arg in sub.keywords:
                        if (isinstance(arg, ast.keyword)
                                and arg.arg == 'now_ms'
                                and isinstance(arg.value, ast.Name)
                                and arg.value.id == 'now_ms'):
                            descarte = True
            if isinstance(sub, ast.Return) and isinstance(
                    sub.value, ast.Constant):
                if sub.value.value == 'retry_borda':
                    retorno = True
        if recusado and logado and abortada and descarte and retorno:
            achou = True
    assert achou, ('re-check pre-buy da margem de envio NAO ligado '
                   '(recusada + log proprio + abortada + descarte '
                   'sem ordem com now_ms() + retry)')


def test_recheck_sem_resolucao_escala_manual_review():
    # Falha de resolucao no re-check: manual_review_unknown + stop_borda
    # (nunca segue sem resolver, nunca compra sem margem).
    fonte = inspect.getsource(aceite)
    i_recheck = fonte.index('_sem_margem_buy = _episodio_sem_margem_envio(')
    i_val = fonte.index("gate_reason='dispatch_validated'")
    trecho = fonte[i_recheck:i_val]
    assert 'episodio_sem_margem_envio_recheck_sem_resolucao' in trecho
    assert trecho.count("'manual_review_unknown'") >= 1
    assert trecho.count("return 'stop_borda'") >= 1


def test_dispatch_validated_grava_recheck_buy_ms():
    # Telemetria aditiva: a linha dispatch_validated grava o custo do
    # re-check (recheck_buy_ms) — campo na allowlist do log_cycle.
    fonte = inspect.getsource(aceite)
    i_val = fonte.index("gate_reason='dispatch_validated'")
    trecho = fonte[i_val - 200:i_val + 400]
    assert 'recheck_buy_ms=_recheck_buy_ms' in trecho
    arvore = ast.parse(fonte)
    achou = False
    for no in ast.walk(arvore):
        if isinstance(no, ast.Constant) and no.value == 'recheck_buy_ms':
            achou = True
    assert achou, 'recheck_buy_ms fora da allowlist do log_cycle'


def test_recheck_buy_ms_sempre_int_nao_negativo():
    # Pin (dica do dono): recheck_buy_ms e round() SEM ndigits (int no
    # py3) de um delta de monotonic (>= 0) — nunca float, nunca
    # negativo; o proximo repin nao pega ninguem de surpresa.
    arvore = ast.parse(inspect.getsource(aceite))
    achou = False
    for no in ast.walk(arvore):
        if not (isinstance(no, ast.Assign) and len(no.targets) == 1
                and isinstance(no.targets[0], ast.Name)
                and no.targets[0].id == '_recheck_buy_ms'):
            continue
        chamada = no.value
        assert isinstance(chamada, ast.Call)
        assert getattr(chamada.func, 'id', None) == 'round'
        assert len(chamada.args) == 1, 'round com ndigits devolve float'
        achou = True
    assert achou, '_recheck_buy_ms nao achado'
    assert type(round(2.7 * 1000)) is int


def test_checker_dry_tolerante_a_recheck_buy_ms_ausente(tmp_path):
    # Pin (dica do dono): a linha dispatch_validated SEM a chave
    # recheck_buy_ms (runs anteriores ao campo) segue validando no
    # checker do dry — campo aditivo, nunca obrigatorio.
    from scripts.check_ensaio1_live_demo import _verifica_ciclo
    ciclo = 'frxAUDJPY:1796063340:1796063400'
    clog = [
        {'approved': True, 'signal': {'id': 1, 'epoch': 1796063398},
         'symbol': 'frxAUDJPY', 'cycle_id': ciclo},
        {'approved': True, 'gate_reason': 'dispatch_validated',
         'cycle_id': ciclo, 'symbol': 'frxAUDJPY', 'direction': 'PUT',
         'atraso_s': 0.0},
    ]
    dec = {'signal_id': 1, 'direction': 'PUT'}
    sinal = {'epoch': 1796063398}
    motivos = []
    assert _verifica_ciclo(str(tmp_path), clog, dec, sinal,
                           'frxAUDJPY', motivos) == ciclo
    assert motivos == []


def test_regressao_09_12_recheck_descarta_sem_orfa_e_sem_halt(tmp_path):
    # REGRESSAO do caso real 09/12 (episodio 58, frxGBPCAD decisao 304:
    # intent criada 1,1s antes da borda alvo; buy NUNCA enviado; audit
    # derrubou o sistema com terminal_sem_prova). Com a intent
    # RESERVADA e o episodio encostado no fim no instante do dispatch,
    # o re-check pre-buy (opcao A) recusa a compra e descarta a intent
    # SEM ordem: sem orfa, sem HALT.
    from decimal import Decimal
    from engine.application.forex_demo_dispatch_ledger import (
        ReservedDemoIntent)
    conn = _db_com_orfa_do_incidente(tmp_path)
    db_path = str(tmp_path / 'omni.sqlite')
    agora_mono = BORDA_EPOCH + 900 - 1.1
    deadline_mono = BORDA_EPOCH + 900
    # margem no instante do dispatch: 1,1s para o fim (< 3s) = SEM margem
    assert _episodio_sem_margem_envio(deadline_mono, agora_mono) is True
    # ANTI-FALSO-VERDE: com a intent pendente o audit REPROVA (= o HALT
    # do incidente). Se o descarte sumir, este teste morre aqui.
    assert _prova_terminal_db(db_path, rc=8, desde_s=0) is False
    assert _audit_episodio_limpo(db_path, exige_db=True) is False
    key = SCOPE + ':decision:1'
    binding = ReservedDemoIntent(
        key=key, scope=SCOPE, proposal_id='prop_corrida', symbol=SYMBOL,
        decision_row=(1, 1, SYMBOL, BORDA_EPOCH - 900, 'CALL', 1, 900, 1,
                      1),
        created_ms=ORFA_CREATED_MS, stake_usd=Decimal('1'))
    ctx = load_or_create_risk_context(conn, pair_scopes=SCOPES,
                                      now_ms=ORFA_CREATED_MS,
                                      forex_symbols=FOREX)
    # o descarte do re-check: mesma resolucao do corte, relogio avaliado
    # na chamada
    assert aceite._descarta_sem_margem_envio(
        conn, binding=binding, ctx=ctx,
        now_ms=lambda: int(agora_mono * 1000), extra_syms=None,
        forex_syms=FOREX) is True
    assert conn.execute('SELECT state FROM order_intents').fetchone()[0] \
        == 'resolved_no_buy'
    # sem orfa pendente e audit limpo: NUNCA mais terminal_sem_prova
    out = aceite._resolve_orfas_sem_ordem(
        conn, now_ms=int(time.time() * 1000), prova=PROVA_ZERADA,
        pair_scopes=SCOPES, forex_symbols=FOREX)
    assert out == []
    assert _prova_terminal_db(db_path, rc=8, desde_s=0) is True
    assert _audit_episodio_limpo(db_path, exige_db=True) is True


def test_gemeo_margem_mais_1ms_compra_normal():
    # Gemeo da regressao (ordem do dono): com o episodio a
    # margem+1ms no instante do dispatch, o re-check NAO recusa — a
    # compra segue NORMAL (a margem nao recusa entradas validas nem
    # derruba a cadencia de 15 min). A prova comportamental do buy
    # feliz e o golden byte-a-byte (dispatch_validated -> ordem).
    deadline = BORDA_EPOCH + 900
    # 2,999s para o fim: SEM margem (recusa) — limiar estrito
    assert _episodio_sem_margem_envio(deadline, deadline - 2.999) is True
    # exatamente 3,0s: margem EXATA — compra segue
    assert _episodio_sem_margem_envio(deadline, deadline - 3.0) is False
    # 3,001s (margem+1ms): compra segue normal
    assert _episodio_sem_margem_envio(deadline, deadline - 3.001) is False
    # longe do fim: compra segue normal
    assert _episodio_sem_margem_envio(deadline, deadline - 450) is False
