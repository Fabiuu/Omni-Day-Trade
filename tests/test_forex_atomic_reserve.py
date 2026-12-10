import ast,inspect,sqlite3
from decimal import Decimal,localcontext
import pytest
from engine.risk.manager import RiskManager
from engine.risk.manager import RiskLimits
from engine.risk.forex_stake_cfg import ForexCfg
from engine.execution.executor import install_intent_schema
from test_forex_session_net_risk import risk
from test_forex_intent_exposure import PAIRS,seed as raw_seed
from engine.risk.forex_control import install_control,set_kill
from engine.risk.forex_streak import install_streak,record_settlement
DAY=86_400_000

def seed(c,key,**kwargs):
    args=dict(created=DAY+2000,epoch=DAY//1000+3);args.update(kwargs)
    return raw_seed(c,key,**args)

@pytest.fixture
def conn(tmp_path):
    c=sqlite3.connect(tmp_path/'intent.sqlite',isolation_level=None,timeout=.01)
    install_intent_schema(c)
    c.execute("PRAGMA busy_timeout=5000");install_control(c,"s",DAY+1000);install_streak(c,"s")
    yield c
    c.close()

def reserve(c,**kwargs):
    args=dict(pair_scopes=PAIRS,session_start_ms=DAY+1000,day_start_ms=DAY,symbol='frxEURUSD',decision_id=1,proposal_id='p',created_ms=DAY+2000,control_session_id='s')
    args.update(kwargs);return risk().reserve_forex_intent(c,**args)

def reserve_with_limit(c,**kwargs):
    args=dict(pair_scopes=PAIRS,session_start_ms=DAY+1000,day_start_ms=DAY,symbol='frxEURUSD',decision_id=1,proposal_id='p',created_ms=DAY+2000,control_session_id='s')
    args.update(kwargs)
    limited_risk=RiskManager(RiskLimits(),allow_fixture_no_intent_conn=True,
                             forex_cfg=ForexCfg(Decimal("1"),Decimal("10"),Decimal("10")))
    return limited_risk.reserve_forex_intent(c,**args)

def test_three_pairs_then_same_pair_blocked(conn):
    ddl=conn.execute('SELECT name,sql FROM sqlite_master ORDER BY name').fetchall()
    for i,p in enumerate(PAIRS):assert reserve(conn,symbol=p,decision_id=i+1)==PAIRS[p]+':slot:87300'
    assert conn.execute('SELECT count(*) FROM order_intents WHERE state=\'intent\' AND ask_price=1').fetchone()[0]==3
    with pytest.raises(ValueError,match='active_pair'):reserve(conn,decision_id=4)
    assert conn.execute('SELECT name,sql FROM sqlite_master ORDER BY name').fetchall()==ddl
    assert not conn.in_transaction

def test_net_boundary_sem_bloqueio_de_exposure_na_demo(conn):
    # v22x36s (o dono + decisão registrada item 3): o teto de US$10
    # da sessao (net e exposicao reservada contra o mesmo teto) NAO
    # bloqueia a DEMO - a 2a reserva passa e tudo segue persistido.
    seed(conn,'loss',state='settled',profit='-9',epoch=DAY//1000+3)
    assert reserve(conn)=='eur:slot:87300'
    assert reserve(conn,symbol='frxGBPUSD',decision_id=2)=='gbp:slot:87300'
    assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0]==3
    assert not conn.in_transaction

ACC={'frxEURUSD':'dot-a:forex:frxEURUSD','frxGBPUSD':'dot-a:forex:frxGBPUSD','frxUSDJPY':'dot-a:forex:frxUSDJPY'}

def test_net_limit_latched_registrado_e_bloqueia(conn):
    # Ordem de limite manual (stake A+): limite configurado (sessao 10 estoura primeiro) BLOQUEIA a reserva
    # (mesmo caminho da DEMO e REAL); o loss_latched segue registrado; sem rollback da seed.
    seed(conn,'loss',scope='dot-a:forex:frxEURUSD',state='settled',profit='-10',epoch=DAY//1000+3)
    with pytest.raises(ValueError,match="forex_session_net_loss_limit"):reserve_with_limit(conn,pair_scopes=ACC)
    assert conn.execute('SELECT idempotency_key FROM order_intents ORDER BY rowid').fetchall()==[('loss',)]
    assert not conn.in_transaction

def test_limites_desligados_reserva_atomica_formato_real(conn):
    # Propriedade original (atomicidade da reserva) com limites VAZIOS (DESLIGADO) e escopos no
    # formato real ref:ns:par: perda de -10 nao bloqueia, a seed fica intacta, sem rollback,
    # e a reserva e gravada inteira (1 linha por par, mesmo par de novo e recusado).
    seed(conn,'loss',scope='dot-a:forex:frxEURUSD',state='settled',profit='-10',epoch=DAY//1000+3)
    assert reserve(conn,pair_scopes=ACC)=='dot-a:forex:frxEURUSD:slot:87300'
    assert conn.execute('SELECT idempotency_key FROM order_intents ORDER BY rowid').fetchall()==[('loss',),('dot-a:forex:frxEURUSD:slot:87300',)]
    assert not conn.in_transaction
    with pytest.raises(ValueError,match='active_pair'):reserve(conn,pair_scopes=ACC,decision_id=2)
    assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0]==2
    assert not conn.in_transaction

def test_limites_desligados_reopen_ganho_e_dia_seguinte_formato_real(conn):
    seed(conn,'loss',scope='dot-a:forex:frxEURUSD',state='settled',profit='-10',epoch=DAY//1000+3)
    assert reserve(conn,pair_scopes=ACC)=='dot-a:forex:frxEURUSD:slot:87300'
    path=conn.execute('PRAGMA database_list').fetchone()[2]
    other=sqlite3.connect(path,isolation_level=None)
    try:
        other.execute("UPDATE order_intents SET settle_profit='2',settle_status='won' WHERE idempotency_key='loss'")
        assert reserve(other,pair_scopes=ACC,symbol='frxGBPUSD',decision_id=2)=='dot-a:forex:frxGBPUSD:slot:87300'
        assert other.execute("SELECT count(*) FROM order_intents WHERE state='intent'").fetchone()[0]==2
        assert reserve(other,pair_scopes=ACC,symbol='frxUSDJPY',created_ms=2*DAY+2000,day_start_ms=2*DAY,decision_id=3)=='dot-a:forex:frxUSDJPY:slot:173700'
    finally:other.close()

def test_limites_desligados_lock_de_escrita_nao_grava_nada_formato_real(conn):
    path=conn.execute('PRAGMA database_list').fetchone()[2]
    other=sqlite3.connect(path,isolation_level=None,timeout=.01);other.execute('PRAGMA busy_timeout=10')
    try:
        conn.execute('BEGIN IMMEDIATE')
        with pytest.raises(sqlite3.OperationalError):reserve(other,pair_scopes=ACC)
        conn.rollback()
        assert other.execute('SELECT count(*) FROM order_intents').fetchone()[0]==0
        assert reserve(other,pair_scopes=ACC)=='dot-a:forex:frxEURUSD:slot:87300'
    finally:other.close()

def test_limite_diario_configurado_com_refs_misturados_e_fail_closed(conn):
    # Fail-closed proprio: limite diario configurado + pair_scopes com refs diferentes (fixture antiga eur/gbp/jpy).
    with pytest.raises(ValueError,match='invalid_pair_scopes_ref'):reserve_with_limit(conn)
    assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0]==0
    assert not conn.in_transaction

def test_replay_after_resolved_no_buy_keeps_primary_key(conn):
    reserve(conn);conn.execute("UPDATE order_intents SET state='resolved_no_buy'")
    with pytest.raises(ValueError,match='slot_ja_reservado'):reserve(conn)
    assert conn.execute('SELECT state FROM order_intents').fetchall()==[('resolved_no_buy',)]
    assert not conn.in_transaction

def test_two_connections_lock_and_rollback(conn):
    path=conn.execute('PRAGMA database_list').fetchone()[2]
    other=sqlite3.connect(path,isolation_level=None,timeout=.01)
    other.execute('PRAGMA busy_timeout=10')
    try:
        conn.execute('BEGIN IMMEDIATE');seed(conn,'uncommitted')
        with pytest.raises(sqlite3.OperationalError):reserve(other,symbol='frxGBPUSD')
        assert not other.in_transaction
        assert other.execute('SELECT count(*) FROM order_intents').fetchone()[0]==0
        conn.rollback();reserve(other,symbol='frxGBPUSD')
        assert conn.execute('SELECT scope FROM order_intents').fetchall()==[('gbp',)]
    finally:other.close()

def test_caller_owned_transaction_is_not_rolled_back(conn):
    conn.execute('BEGIN IMMEDIATE');seed(conn,'mine')
    with pytest.raises(RuntimeError):reserve(conn)
    assert conn.in_transaction
    assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0]==1
    conn.rollback()

@pytest.mark.parametrize('changes',[{'symbol':'R_100'},{'decision_id':True},{'decision_id':0},{'decision_id':2**53+1},{'proposal_id':''},{'proposal_id':' p'},{'proposal_id':'x'*129},{'created_ms':False},{'created_ms':500},{'pair_scopes':{}},{'session_start_ms':0}])
def test_invalid_inputs_leave_no_intent(conn,changes):
    with pytest.raises(ValueError):reserve(conn,**changes)
    assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0]==0
    assert not conn.in_transaction

@pytest.mark.parametrize('value',['NaN','sNaN','Infinity','-Infinity','1000000000.0001','-1000000000.0001'])
def test_decimal_invalid(value):
    with localcontext() as ctx:
        ctx.prec=2
        with pytest.raises(ValueError):risk().check_forex_session(net_pnl_usd=Decimal(value),reserved_count=0)

def test_decimal_precision_and_no_execution_path():
    with localcontext() as ctx:
        ctx.prec=2
        assert risk().check_forex_session(net_pnl_usd=Decimal('-9'),reserved_count=0,limite_perda_sessao_usd=Decimal("10"))[0]
        assert not risk().check_forex_session(net_pnl_usd=Decimal('-9.00000000001'),reserved_count=0,limite_perda_sessao_usd=Decimal("10"))[0]
        assert ctx.prec==2
    tree=ast.parse(inspect.getsource(RiskManager))
    method=next(n for n in tree.body[0].body if isinstance(n,ast.FunctionDef) and n.name=='reserve_forex_intent')
    assert not any(isinstance(n,ast.Await) for n in ast.walk(method))
    assert not any(isinstance(n,ast.Attribute) and n.attr in ('client','call','buy','execute_order') for n in ast.walk(method))


def test_mandatory_control(conn):
    with pytest.raises(ValueError,match='control_session_id'):reserve(conn,control_session_id=None)
    with pytest.raises(ValueError,match='missing_control_state'):reserve(conn,control_session_id='missing')
    assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0]==0


def test_thread_barriers_kill_between_reservations(conn):
    import threading
    path=conn.execute('PRAGMA database_list').fetchone()[2]
    barrier=threading.Barrier(2,timeout=10);errors=[]
    def worker_a():
        c=sqlite3.connect(path,isolation_level=None,timeout=5);c.execute('PRAGMA busy_timeout=5000')
        try:
            reserve(c)
            barrier.wait();barrier.wait()
            with pytest.raises(ValueError,match='kill_switch'):reserve(c,symbol='frxGBPUSD',decision_id=2)
            assert c.execute('SELECT count(*) FROM order_intents').fetchone()[0]==1
        except BaseException as e:errors.append(e);barrier.abort()
        finally:c.close()
    def worker_b():
        c=sqlite3.connect(path,isolation_level=None,timeout=5);c.execute('PRAGMA busy_timeout=5000')
        try:
            barrier.wait();set_kill(c,'s',DAY+2000,True);barrier.wait()
        except BaseException as e:errors.append(e);barrier.abort()
        finally:c.close()
    a=threading.Thread(target=worker_a);b=threading.Thread(target=worker_b)
    a.start();b.start();a.join(15);b.join(15)
    assert not a.is_alive() and not b.is_alive()
    assert not errors,errors
    assert conn.execute('SELECT count(*) FROM order_intents').fetchone()[0]==1


def test_limite_diario_reopen_ganho_e_dia_seguinte(conn):
    # Ordem de limite manual (stake A+): a perda do dia bloqueia tambem por conexao reaberta;
    # o ganho no mesmo dia (net) libera; e no dia BRT seguinte a conta reinicia.
    seed(conn,'loss',scope='dot-a:forex:frxEURUSD',state='settled',profit='-10',epoch=DAY//1000+3)
    path=conn.execute('PRAGMA database_list').fetchone()[2]
    other=sqlite3.connect(path,isolation_level=None)
    try:
        with pytest.raises(ValueError,match="forex_session_net_loss_limit"):reserve_with_limit(other,pair_scopes=ACC)
        other.execute("UPDATE order_intents SET settle_profit='2',settle_status='won' WHERE idempotency_key='loss'")
        assert reserve_with_limit(other,pair_scopes=ACC,symbol='frxGBPUSD',decision_id=2)=='dot-a:forex:frxGBPUSD:slot:87300'
        assert reserve_with_limit(other,pair_scopes=ACC,symbol='frxUSDJPY',created_ms=2*DAY+2000,day_start_ms=2*DAY,decision_id=3)=='dot-a:forex:frxUSDJPY:slot:173700'
    finally:other.close()


def test_pause_reopen_does_not_block_new_intent(conn):
    # v22x36q (o dono + assistente): na DEMO NAO ha pausa por
    # streak - 5 perdas seguidas NAO bloqueiam a reserva, nem lendo por
    # outra conexao (a pausa nunca e armada nem aplicada).
    for i in range(5):
        record_settlement(conn,session_id='s',event_id=str(i),symbol=tuple(PAIRS)[i%3],settled_ms=DAY+1000+i,profit=-1)
    path=conn.execute('PRAGMA database_list').fetchone()[2]
    other=sqlite3.connect(path,isolation_level=None)
    try:
        assert reserve(other)=='eur:slot:87300'
        assert other.execute('SELECT count(*) FROM order_intents').fetchone()[0]==1
    finally:other.close()


def test_uncommitted_kill_write_lock_not_stale_read(conn):
    path=conn.execute('PRAGMA database_list').fetchone()[2]
    other=sqlite3.connect(path,isolation_level=None,timeout=.01);other.execute('PRAGMA busy_timeout=10')
    try:
        conn.execute('BEGIN IMMEDIATE');conn.execute("UPDATE forex_control SET kill=1 WHERE session_id='s'")
        with pytest.raises(sqlite3.OperationalError):reserve(other)
        conn.commit()
        with pytest.raises(ValueError,match='kill_switch'):reserve(other)
        assert other.execute('SELECT count(*) FROM order_intents').fetchone()[0]==0
    finally:other.close()


def test_slot_key_fronteiras():
    # Candle fix 1.1.0 (ordem do dono 13:35:04): a chave e por
    # (scope=par, abertura do slot); o epoch do sinal pertence ao slot
    # que ABRE na proxima fronteira de duration_s; sinal exatamente na
    # fronteira pertence ao slot que abre nela.
    from engine.execution.executor import slot_intent_key
    assert slot_intent_key('eur', 87300, 900) == 'eur:slot:87300'
    assert slot_intent_key('eur', 87299, 900) == 'eur:slot:87300'
    assert slot_intent_key('eur', 86401, 900) == 'eur:slot:87300'
    assert slot_intent_key('eur', 86400, 900) == 'eur:slot:86400'
    for ruim in (0, -1, True, 1.5, 'x'):
        with pytest.raises(ValueError):
            slot_intent_key('eur', ruim, 900)
    with pytest.raises(ValueError):
        slot_intent_key('', 87300, 900)
    with pytest.raises(ValueError):
        slot_intent_key('eur', 87300, 0)


def test_double_reserve_mesmo_slot_so_um_passa(conn):
    # Ordem do dono 13:49:28 + 13:51:15 (o double-reserve E o teste de
    # concorrencia): dois disparos no MESMO slot com decisions
    # DISTINTAS (o caso do restart no meio do slot, que recria a
    # decision) — o INSERT puro da reserva deixa passar SO 1; o
    # perdedor recebe ValueError('slot_ja_reservado') com ZERO buy e a
    # linha gravada segue a do vencedor, pendente (contract_id NULL).
    k1 = reserve(conn, decision_id=1)
    assert k1 == 'eur:slot:87300'
    # Restart: a linha pendente (contract_id NULL) foi reconciliada com a
    # Deriv (portfolio/profit_table) e marcou resolved_no_buy — estado
    # terminal que o active_pair NAO cobre. O 2o disparo no mesmo slot
    # (decision nova, recriada no boot) so chega ao INSERT: a chave do
    # slot e a mesma, o INSERT puro deixa passar SO 1.
    conn.execute("UPDATE order_intents SET state='resolved_no_buy'")
    with pytest.raises(ValueError, match='slot_ja_reservado'):
        reserve(conn, decision_id=2)
    rows = conn.execute(
        'SELECT idempotency_key,decision_id,state,contract_id'
        ' FROM order_intents').fetchall()
    assert rows == [('eur:slot:87300', 1, 'resolved_no_buy', None)]
    # O slot SEGUINTE do mesmo par segue livre (chave por slot).
    k2 = reserve(conn, decision_id=3, created_ms=DAY + 2000 + 900_000)
    assert k2 == 'eur:slot:88200'


def test_chaves_legadas_decision_coexistem_pos_migracao(conn):
    # Ordem do dono 14:16:01: a #291 (migracao 1.0.0 -> 1.1.0) importa
    # historico com chaves no formato ':decision:'. No restart
    # pos-migracao a reserva por slot CONVIVE com elas:
    # (a) linha legada SETTLED de slot antigo NAO bloqueia a reserva do
    #     slot novo por engano (as chaves nunca colidem — formatos
    #     distintos, e o slot_open do slot novo e outro);
    seed(conn, 'dot-a:forex:frxEURUSD:decision:41', scope='eur',
         state='settled', profit='1', epoch=DAY // 1000 + 3)
    assert reserve(conn) == 'eur:slot:87300'
    # (b) linha legada ATIVA ('intent', pendente com contract_id NULL)
    #     segue bloqueando o par via active_pair — a exposure le
    #     scope+state, o FORMATO da chave e irrelevante = nao duplica.
    seed(conn, 'dot-a:forex:frxGBPUSD:decision:42', scope='gbp',
         state='intent')
    with pytest.raises(ValueError, match='active_pair'):
        reserve(conn, symbol='frxGBPUSD', decision_id=2)
    assert conn.execute(
        "SELECT count(*) FROM order_intents WHERE state='intent'"
        ).fetchone()[0] == 2
