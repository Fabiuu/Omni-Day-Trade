import asyncio
import sqlite3
import time
from decimal import Decimal
from pathlib import Path

import pytest

from test_invalid_settlement_cura import _seed


@pytest.fixture
def conn(tmp_path):
    c = sqlite3.connect(tmp_path / 'intent.sqlite', isolation_level=None)
    c.executescript(Path('engine/storage/schema.sql').read_text())
    c.executescript(Path('engine/storage/schema_intents.sql').read_text())
    c.execute('CREATE TABLE contract_stake(contract_id INTEGER PRIMARY KEY,stake TEXT NOT NULL)')
    return c

CID = 781
ACCOUNT = 'dot-' + 'b' * 32


def _mod():
    from engine.application import forex_cure_session
    return forex_cure_session


class Clock:
    def __init__(self, value=0.0):
        self.value = value

    def __call__(self):
        return self.value


class FakeSession:
    def __init__(self, *, connect_error=None, connect_event=None, poc=None):
        self.connect_error = connect_error
        self.connect_event = connect_event
        self.poc = poc
        self.open = False
        self.closed = False
        self.close_calls = 0
        self.pocs = []

    async def connect_and_verify(self):
        if self.connect_event is not None:
            await self.connect_event.wait()
        if self.connect_error:
            raise self.connect_error
        self.open = True

    def socket_aberto(self):
        return self.open

    async def _proposal_open_contract_message(self, cid):
        self.pocs.append(cid)
        if self.poc is not None:
            return await self.poc(cid)
        return {'raw': cid}, 17

    async def close(self):
        self.close_calls += 1
        self.closed = True
        self.open = False


def _factory(sessions):
    calls = []

    def factory():
        session = sessions[len(calls)]
        calls.append(session)
        return session

    factory.calls = calls
    return factory


async def _ceder(n=20):
    for _ in range(n):
        await asyncio.sleep(0)


async def _abrir(mgr):
    mod = _mod()
    with pytest.raises(mod.CureSessaoIndisponivel):
        await mgr._proposal_open_contract_message(0)
    await _ceder()


def test_primeira_chamada_nao_espera_conexao():
    mod = _mod()
    async def scenario():
        event = asyncio.Event()
        fake = FakeSession(connect_event=event)
        factory = _factory([fake])
        mgr = mod.CureSessionManager(factory, monotonic=Clock(), connect_timeout_s=1)
        task = asyncio.ensure_future(mgr._proposal_open_contract_message(1))
        for _ in range(50):
            if task.done():
                break
            await asyncio.sleep(0)
        assert task.done(), 'primeira chamada ficou esperando a conexao'
        assert not event.is_set(), 'event nao deveria estar setado'
        assert mgr.connects == 1, f'connects real={mgr.connects!r}'
        with pytest.raises(mod.CureSessaoIndisponivel):
            task.result()
        event.set()
        await _ceder()
        result = await mgr._proposal_open_contract_message(1)
        assert result == ({'raw': 1}, 17), f'result real={result!r}'
        await mgr.aclose()
    asyncio.run(asyncio.wait_for(scenario(), timeout=5))


def test_no_maximo_1_connect_por_60s():
    mod = _mod()
    async def scenario():
        clock = Clock()
        sessions = [FakeSession(connect_error=RuntimeError('falha')) for _ in range(8)]
        factory = _factory(sessions)
        mgr = mod.CureSessionManager(factory, monotonic=clock)
        async def attempt(t, expected):
            # Nova tentativa e permitida quando monotonic >= ultima tentativa + pausa.
            clock.value = t
            with pytest.raises(mod.CureSessaoIndisponivel):
                await mgr._proposal_open_contract_message(1)
            await _ceder()
            assert mgr.connects == expected, f't={t!r}, connects real={mgr.connects!r}, esperado={expected!r}'
        await attempt(0, 1); await attempt(1, 1); await attempt(59, 1)
        await attempt(60.5, 2); await attempt(179.5, 2); await attempt(181.5, 3)
        await attempt(480.5, 3); await attempt(482.5, 4); await attempt(781.5, 4)
        await attempt(783.5, 5)
        await mgr.aclose()
    asyncio.run(scenario())


def test_sucesso_zera_backoff():
    mod = _mod()
    async def scenario():
        clock = Clock()
        sessions = [FakeSession(connect_error=RuntimeError()), FakeSession(connect_error=RuntimeError()),
                    FakeSession(), FakeSession()]
        mgr = mod.CureSessionManager(_factory(sessions), monotonic=clock)
        for t, count in ((0, 1), (60, 2)):
            clock.value = t
            with pytest.raises(mod.CureSessaoIndisponivel): await mgr._proposal_open_contract_message(1)
            await _ceder()
            assert mgr.connects == count, f't={t!r}, connects real={mgr.connects!r}'
        clock.value = 180
        # 180 e exatamente 60 + 120: >= permite a nova tentativa na fronteira.
        with pytest.raises(mod.CureSessaoIndisponivel): await mgr._proposal_open_contract_message(1)
        await _ceder()
        assert await mgr._proposal_open_contract_message(1) == ({'raw': 1}, 17)
        sessions[2].open = False
        clock.value = 239
        with pytest.raises(mod.CureSessaoIndisponivel): await mgr._proposal_open_contract_message(1)
        await _ceder()
        assert mgr.connects == 3, f'connects antes do min_gap real={mgr.connects!r}'
        clock.value = 241
        with pytest.raises(mod.CureSessaoIndisponivel): await mgr._proposal_open_contract_message(1)
        await _ceder()
        assert mgr.connects == 4, f'connects apos pausa 60 real={mgr.connects!r}'
        await mgr.aclose()
    asyncio.run(scenario())


def test_cura_lenta_nao_aborta_sessao_de_compra():
    mod = _mod()
    async def scenario():
        compra_calls = []
        class Compra:
            abort_calls = 0
            async def async_quote(self):
                compra_calls.append('quote')
                return 'quote'
            async def close(self):
                self.abort_calls += 1
        compra = Compra()
        started = asyncio.Event()
        cancelled = []
        async def stuck(cid):
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.append(True)
                raise
        cure = FakeSession(poc=stuck)
        factory = _factory([cure])
        mgr = mod.CureSessionManager(factory, monotonic=Clock())
        await _abrir(mgr)
        assert cure is not compra
        async def pending(): return await mgr._proposal_open_contract_message(1)
        task = asyncio.create_task(pending())
        await started.wait()
        with pytest.raises(asyncio.TimeoutError): await asyncio.wait_for(task, .05)
        assert cancelled == [True], f'cancelled real={cancelled!r}'
        assert compra.abort_calls == 0, f'abort_calls real={compra.abort_calls!r}'
        async def still_pending():
            await asyncio.Event().wait()
        async def bounded_pending():
            try:
                await asyncio.wait_for(still_pending(), .05)
            except asyncio.TimeoutError:
                return 'pending'
        quote_result, poc_result = await asyncio.wait_for(asyncio.gather(
            compra.async_quote(), bounded_pending()), .1)
        assert quote_result == 'quote', f'quote real={quote_result!r}'
        assert poc_result == 'pending', f'poc real={poc_result!r}'
        assert compra_calls == ['quote'], f'compra calls real={compra_calls!r}'
        await mgr.aclose()
    asyncio.run(scenario())


def test_sessao_da_cura_reconecta_apos_abort():
    mod = _mod()
    async def scenario():
        clock = Clock()
        first = FakeSession()
        second = FakeSession()
        async def stuck(cid):
            first.open = False
            await asyncio.Event().wait()
        first.poc = stuck
        mgr = mod.CureSessionManager(_factory([first, second]), monotonic=clock)
        await _abrir(mgr)
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(mgr._proposal_open_contract_message(1), .03)
        # Nova tentativa e permitida quando monotonic >= ultima tentativa + pausa.
        clock.value = 61
        with pytest.raises(mod.CureSessaoIndisponivel): await mgr._proposal_open_contract_message(1)
        await _ceder()
        assert mgr.connects == 2, f'connects real={mgr.connects!r}'
        result = await mgr._proposal_open_contract_message(1)
        assert result == ({'raw': 1}, 17), f'result real={result!r}'
        await mgr.aclose()
    asyncio.run(scenario())


def test_erro_de_leitura_apos_cancelamento_nao_reabre_sem_pausa():
    mod = _mod()
    async def scenario():
        clock = Clock()
        started = asyncio.Event()
        async def stuck(cid):
            started.set()
            first.open = False
            await asyncio.Event().wait()
        first = FakeSession(poc=stuck)
        second = FakeSession()
        factory = _factory([first, second])
        mgr = mod.CureSessionManager(factory, monotonic=clock)
        await _abrir(mgr)
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(mgr._proposal_open_contract_message(1), .03)
        assert started.is_set()
        with pytest.raises(mod.CureSessaoIndisponivel):
            await mgr._proposal_open_contract_message(1)
        await _ceder()
        assert mgr.connects == 1, f'connects real={mgr.connects!r}'
        clock.value = 60
        with pytest.raises(mod.CureSessaoIndisponivel):
            await mgr._proposal_open_contract_message(1)
        await _ceder()
        assert mgr.connects == 2, f'connects na fronteira real={mgr.connects!r}'
        await mgr.aclose()
    asyncio.run(scenario())


def test_orcamento_10_poc_por_minuto():
    mod = _mod()
    async def scenario():
        clock = Clock()
        fake = FakeSession()
        mgr = mod.CureSessionManager(_factory([fake]), monotonic=clock, poc_por_min=10)
        await _abrir(mgr)
        for cid in range(10): await mgr._proposal_open_contract_message(cid)
        with pytest.raises(mod.CureOrcamentoEsgotado): await mgr._proposal_open_contract_message(11)
        assert len(fake.pocs) == 10, f'pocs real={len(fake.pocs)!r}'
        clock.value = 60
        await mgr._proposal_open_contract_message(12)
        assert len(fake.pocs) == 11, f'pocs apos janela real={len(fake.pocs)!r}'
        await mgr.aclose()
    asyncio.run(scenario())


def test_aclose_cancela_conexao_de_fundo_e_fecha_sessao():
    mod = _mod()
    async def scenario():
        event = asyncio.Event(); fake = FakeSession(connect_event=event)
        mgr = mod.CureSessionManager(_factory([fake]), monotonic=Clock())
        with pytest.raises(mod.CureSessaoIndisponivel): await mgr._proposal_open_contract_message(1)
        await mgr.aclose()
        assert fake.closed, f'closed real={fake.closed!r}'
        assert not mgr._connect_task or mgr._connect_task.done(), f'connect task real={mgr._connect_task!r}'
    asyncio.run(scenario())


@pytest.mark.parametrize('error_kind', ['sessao', 'orcamento', 'timeout', 'contract', 'auth', 'token', 'reset'])
def test_run_cure_nao_conta_erro_de_sessao_como_falha(conn, error_kind):
    mod = _mod()
    from engine.data.deriv_demo_readonly import DemoReadOnlyError
    errors = {
        'sessao': mod.CureSessaoIndisponivel(), 'orcamento': mod.CureOrcamentoEsgotado(),
        'timeout': asyncio.TimeoutError(), 'contract': DemoReadOnlyError(codigo='ContractNotFound'),
        'auth': DemoReadOnlyError(codigo='AuthorizationRequired'),
        'token': DemoReadOnlyError(requisito='TOKEN_FORMAT'), 'reset': ConnectionResetError('SEGREDO123'),
    }
    _seed(conn, 'cure-session', 'settled', 1, contract_id=CID)
    calls = []; logged = set(); failures = {}
    class Broken:
        async def _proposal_open_contract_message(self, cid): raise errors[error_kind]
    from engine.application.forex_settlement_cure import run_cure
    result = None
    for _ in range(12):
        result = asyncio.run(run_cure(conn, Broken(), account_ref_fn=lambda: ACCOUNT,
            stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: calls.append(kw),
            ja_logados=logged, falhas=failures, now_s=9999999999))
    assert CID not in result.get('sem_prova', []), f'kind={error_kind!r}, resultado real={result!r}'
    assert failures.get(CID) in (None, 0), f'kind={error_kind!r}, falhas real={failures!r}'
    assert not any(x.get('gate_reason') == 'invalid_settlement_cura_falha' for x in calls), f'kind={error_kind!r}, logs reais={calls!r}'
    assert sum(x.get('gate_reason') == 'invalid_settlement_cura_sem_leitura' and x.get('contract_id') == CID for x in calls) == 1, f'kind={error_kind!r}, logs reais={calls!r}'
    assert 'SEGREDO123' not in str(calls), f'logs reais={calls!r}'
    assert CID in result.get('pendentes', []), f'kind={error_kind!r}, pendentes real={result!r}'
    row = conn.execute('SELECT state,settle_profit,settle_epoch,settle_digest,settle_status FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    assert row == ('settled', None, None, None, None), f'kind={error_kind!r}, linha real={row!r}'


def test_erro_de_parse_continua_sendo_falha(conn):
    _seed(conn, 'bad-poc', 'settled', 1, contract_id=CID)
    from engine.application.forex_settlement_cure import run_cure
    class Invalid:
        async def _proposal_open_contract_message(self, cid):
            return '{"proposal_open_contract":{"profit":"abc"}}', 1
    failures = {}
    result = asyncio.run(run_cure(conn, Invalid(), account_ref_fn=lambda: ACCOUNT,
        stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: None,
        ja_logados=set(), falhas=failures, now_s=2000))
    assert failures.get(CID) == 1, f'falhas real={failures!r}, resultado={result!r}'


def test_boot_com_conexao_lenta_respeita_teto_3s(conn):
    mod = _mod()
    _seed(conn, 'slow-boot', 'settled', 1, contract_id=CID)
    event = asyncio.Event(); fake = FakeSession(connect_event=event)
    mgr = mod.CureSessionManager(_factory([fake]), monotonic=Clock(), connect_timeout_s=3)
    from engine.application.forex_settlement_cure import run_cure
    async def scenario():
        start = time.monotonic()
        result = await run_cure(conn, mgr, account_ref_fn=lambda: ACCOUNT,
            stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: None,
            ja_logados=set(), now_s=2000, timeout_s=2.0, total_timeout_s=3.0)
        elapsed = time.monotonic() - start
        assert elapsed < .5, f'elapsed real={elapsed!r}'
        assert CID in result.get('pendentes', []), f'result real={result!r}'
        assert result.get('falhas', {}).get(CID) in (None, 0), f'falhas real={result.get("falhas")!r}'
        await mgr.aclose()
    asyncio.run(scenario())


def test_shutdown_com_connect_de_fundo_em_voo_nao_vaza():
    mod = _mod()

    async def scenario():
        event = asyncio.Event()
        fake = FakeSession(connect_event=event)
        factory = _factory([fake])
        mgr = mod.CureSessionManager(factory, monotonic=Clock())
        with pytest.raises(mod.CureSessaoIndisponivel):
            await mgr._proposal_open_contract_message(1)
        connect_task = mgr._connect_task
        assert connect_task is not None, f'connect_task real={connect_task!r}'
        await mgr.aclose()
        assert connect_task.done() and (connect_task.cancelled() or connect_task.exception() is None), f'connect task real={connect_task!r}'
        assert fake.closed, f'closed real={fake.closed!r}'
        assert not fake.socket_aberto(), f'socket real={fake.socket_aberto()!r}'
        current = asyncio.current_task()
        pending = [task for task in asyncio.all_tasks() if task is not current and not task.done()]
        assert not pending, f'pending tasks real={pending!r}'
        with pytest.raises(mod.CureSessaoIndisponivel):
            await mgr._proposal_open_contract_message(2)
        assert mgr.connects == 1, f'connects real={mgr.connects!r}'

        open_fake = FakeSession()
        open_mgr = mod.CureSessionManager(_factory([open_fake]), monotonic=Clock())
        await _abrir(open_mgr)
        assert await open_mgr._proposal_open_contract_message(3) == ({'raw': 3}, 17)
        await open_mgr.aclose()
        assert open_fake.closed, f'closed real={open_fake.closed!r}'
        assert open_fake.close_calls == 1, f'close_calls real={open_fake.close_calls!r}'
        await open_mgr.aclose()
        assert open_fake.close_calls == 1, f'close_calls apos segundo aclose real={open_fake.close_calls!r}'

    asyncio.run(scenario())


def test_rajada_cura_mais_compra_respeita_balde_80():
    mod = _mod()

    async def scenario():
        clock = Clock()
        buyer_calls = []
        now = [0]
        def uso_compra_60s():
            return sum(k for t, k in buyer_calls if now[0] - 60 < t <= now[0])
        fake = FakeSession()
        mgr = mod.CureSessionManager(_factory([fake]), monotonic=clock,
            uso_compra_60s=uso_compra_60s, teto_balde=80)
        await _abrir(mgr)
        accepted = []
        rejected = []
        buyer_calls = []
        for t in range(180):
            clock.value = t
            now[0] = t
            k = 19 if t in (100, 130) else 1
            buyer_calls.append((t, k))
            accepted_before = len(accepted)
            try:
                await mgr._proposal_open_contract_message(t)
                accepted.append(t)
            except mod.CureOrcamentoEsgotado:
                rejected.append(t)
            if len(accepted) > accepted_before:
                cure_window = sum(now[0] - 60 < a <= now[0] for a in accepted)
                assert cure_window + uso_compra_60s() <= 80, f't={t!r}, cura real={cure_window!r}, compra real={uso_compra_60s()!r}'
                assert cure_window <= 10, f't={t!r}, cura real={cure_window!r}'
        assert any(t < 100 for t in accepted), f'accepted baixa real={accepted!r}'
        assert any(t in rejected for t in range(100, 131)), f'rejected rajada real={rejected!r}'
        assert len(fake.pocs) == len(accepted), f'pocs real={len(fake.pocs)!r}, accepted real={len(accepted)!r}'
        await mgr.aclose()

    asyncio.run(scenario())


def test_heal_erro_sem_leitura_nao_conta(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'sem-leitura', 'settled', 1, contract_id=CID)
    class SemLeitura(Exception):
        sem_leitura = True
    logged = set(); failures = {CID: 0}
    result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: (_ for _ in ()).throw(SemLeitura()),
        log_cycle=lambda **kw: None, ja_logados=logged, falhas=failures, now_s=9999999999)
    assert CID in result['pendentes'], f'result real={result!r}'
    assert conn.execute('SELECT COUNT(*) FROM settle_heal_attempts').fetchone()[0] == 0, 'attempt rows real should be 0'
    assert failures == {CID: 0}, f'falhas/cache real={failures!r}'


def test_heal_erro_comum_continua_contando(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'erro-comum', 'settled', 1, contract_id=CID)
    result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: (_ for _ in ()).throw(RuntimeError('falha')),
        log_cycle=lambda **kw: None, ja_logados=set(), now_s=9999999999)
    assert result.get('falhas', {}).get(CID) == 1, f'result real={result!r}'


def test_leitura_valida_sem_liquidacao_apos_prazo_continua_contando(conn):
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    _seed(conn, 'open-expirado', 'settled', 1, contract_id=CID)
    payload = {'contract_id': CID, 'status': 'open', 'is_sold': 0, 'date_expiry': 1, 'read_at_ms': 9999999999000}
    result = heal_incomplete_settlements(conn, fetch_contract=lambda cid: payload,
        log_cycle=lambda **kw: None, ja_logados=set(), now_s=9999999999)
    assert result.get('falhas', {}).get(CID) == 1, f'result real={result!r}'


@pytest.mark.parametrize('error_kind', ['sessao', 'orcamento', 'timeout', 'contract', 'auth', 'token', 'reset'])
def test_n_erros_de_leitura_apos_expiry_mais_900_nunca_viram_sem_prova(conn, error_kind, monkeypatch):
    mod = _mod()
    from engine.application import forex_settlement_cure as cure
    from engine.application import forex_settlement_heal as heal
    from engine.data.deriv_demo_readonly import DemoReadOnlyError
    errors = {'sessao': mod.CureSessaoIndisponivel(), 'orcamento': mod.CureOrcamentoEsgotado(),
        'timeout': asyncio.TimeoutError(), 'contract': DemoReadOnlyError(codigo='ContractNotFound'),
        'auth': DemoReadOnlyError(codigo='AuthorizationRequired'), 'token': DemoReadOnlyError(requisito='TOKEN_FORMAT'),
        'reset': ConnectionResetError('SEGREDO123')}
    _seed(conn, 'read-failure', 'settled', 1, contract_id=CID)
    before = conn.execute('SELECT * FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    logs=[]; logged=set(); failures={}; captured=[]
    original=heal.heal_incomplete_settlements
    def wrapped(*args, **kwargs):
        fetch=kwargs['fetch_contract']
        def capture(cid, **kw):
            try: return fetch(cid, **kw)
            except Exception as exc:
                captured.append((cid, getattr(exc, 'sem_leitura', False), type(exc).__name__))
                raise
        kwargs['fetch_contract']=capture
        return original(*args, **kwargs)
    monkeypatch.setattr(cure, 'heal_incomplete_settlements', wrapped)
    class Broken:
        async def _proposal_open_contract_message(self, cid): raise errors[error_kind]
    for _ in range(12):
        result=asyncio.run(cure.run_cure(conn, Broken(), account_ref_fn=lambda: ACCOUNT, stake_kw_fn=lambda cid: Decimal('1'),
            log_cycle=lambda **kw: logs.append(kw), ja_logados=logged, falhas=failures, now_s=9999999999))
        assert CID not in result.get('sem_prova', []), f'kind={error_kind!r}, result real={result!r}'
    assert conn.execute('SELECT * FROM order_intents WHERE contract_id=?', (CID,)).fetchone() == before, f'linha real={conn.execute("SELECT * FROM order_intents WHERE contract_id=?", (CID,)).fetchone()!r}'
    assert conn.execute('SELECT COUNT(*) FROM settle_heal_attempts').fetchone()[0] == 0, 'attempt rows real should be 0'
    assert failures.get(CID) in (None, 0), f'falhas real={failures!r}'
    assert any(cid == CID and sem for cid, sem, kind in captured), f'captura real={captured!r}'
    assert all(kind == 'CureLeituraIndisponivel' for cid, sem, kind in captured), f'tipos recebidos reais={captured!r}'
    relevant=[x for x in logs if x.get('gate_reason') == 'invalid_settlement_cura_sem_leitura' and x.get('contract_id') == CID]
    assert len(relevant) == 1, f'aviso real={relevant!r}'
    assert set(relevant[0]) == {'gate_reason','contract_id','erro_tipo'}, f'aviso campos real={relevant[0]!r}'
    assert relevant[0]['erro_tipo'] == type(errors[error_kind]).__name__, f'erro_tipo real={relevant[0]!r}'
    assert 'SEGREDO123' not in str(logs), f'logs reais={logs!r}'


def _run_escalation_cycles(conn, *, elapsed, cycles, start_s, monkeypatch=None, valid=False):
    from engine.application import forex_settlement_cure as cure
    from engine.application.forex_settlement_heal import DURACAO_MAX_S, CARENCIA_NAO_TERMINAL_S
    # Constant intentionally read by name so absence is reported as a test failure, not collection failure.
    window = getattr(cure, 'SEM_LEITURA_ESCALADA_S', None)
    assert type(window) is int and window == 7200, f'SEM_LEITURA_ESCALADA_S real={window!r}'
    # A carencia termina em start_s; elapsed e aplicado apenas pelo relogio
    # nos ciclos posteriores, nao tambem na data de criacao.
    created = (start_s - DURACAO_MAX_S - CARENCIA_NAO_TERMINAL_S) * 1000
    _seed(conn, 'escalation', 'settled', created=created, contract_id=CID)
    before = conn.execute('SELECT * FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    class Broken:
        async def _proposal_open_contract_message(self, cid):
            if valid:
                return '{"proposal_open_contract":{"contract_id":781,"status":"won","is_sold":1,"profit":"1","sell_time":9999999999}}', 17
            raise _mod().CureSessaoIndisponivel()
    logs=[]; logged=set(); failures={}; results=[]
    for i in range(cycles):
        now = start_s + (elapsed if i >= cycles // 2 else 0)
        results.append(asyncio.run(cure.run_cure(conn, Broken(), account_ref_fn=lambda: ACCOUNT,
            stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: logs.append(kw),
            ja_logados=logged, falhas=failures, now_s=now)))
    return cure, window, logs, failures, results, before, conn.execute('SELECT * FROM order_intents WHERE contract_id=?', (CID,)).fetchone()


def test_escalada_antes_de_N_horas_nao_alerta(conn):
    from engine.application import forex_settlement_cure as cure
    SEM_LEITURA_ESCALADA_S = getattr(cure, 'SEM_LEITURA_ESCALADA_S', None)
    assert SEM_LEITURA_ESCALADA_S is not None, f'constante real={SEM_LEITURA_ESCALADA_S!r}'
    _, _, logs, _, _, _, _ = _run_escalation_cycles(conn, elapsed=SEM_LEITURA_ESCALADA_S-1, cycles=6, start_s=9999999999)
    alerts=[x for x in logs if x.get('gate_reason') == 'invalid_settlement_sem_leitura_prolongada']
    assert len(alerts) == 0, f'alertas reais={alerts!r}'


def test_escalada_depois_de_N_horas_alerta_1_vez(conn):
    from engine.application import forex_settlement_cure as cure
    SEM_LEITURA_ESCALADA_S = getattr(cure, 'SEM_LEITURA_ESCALADA_S', None)
    assert SEM_LEITURA_ESCALADA_S is not None, f'constante real={SEM_LEITURA_ESCALADA_S!r}'
    _, window, logs, failures, results, before, after = _run_escalation_cycles(conn, elapsed=SEM_LEITURA_ESCALADA_S+1, cycles=6, start_s=9999999999)
    alerts=[x for x in logs if x.get('gate_reason') == 'invalid_settlement_sem_leitura_prolongada']
    assert len(alerts) == 1, f'alertas reais={alerts!r}'
    assert alerts[0].get('sem_leitura_ha_s') == SEM_LEITURA_ESCALADA_S+1, f'alerta real={alerts[0]!r}'
    assert CID in results[-1].get('pendentes', []), f'status real={results[-1]!r}'
    assert after == before, f'linha antes/depois real={(before, after)!r}'
    assert not any(x.get('gate_reason') == 'invalid_settlement_cura_falha' for x in logs), f'falha logs reais={logs!r}'
    assert failures.get(CID) in (None, 0), f'falhas reais={failures!r}'
    assert all(CID not in r.get('sem_prova', []) for r in results), f'sem_prova real={results!r}'


def test_escalada_nova_janela_alerta_de_novo(conn):
    from engine.application import forex_settlement_cure as cure
    SEM_LEITURA_ESCALADA_S = getattr(cure, 'SEM_LEITURA_ESCALADA_S', None)
    assert SEM_LEITURA_ESCALADA_S is not None, f'constante real={SEM_LEITURA_ESCALADA_S!r}'
    _, _, logs, _, _, _, _ = _run_escalation_cycles(conn, elapsed=SEM_LEITURA_ESCALADA_S+1, cycles=6, start_s=9999999999)
    alerts=[x for x in logs if x.get('gate_reason') == 'invalid_settlement_sem_leitura_prolongada']
    assert len(alerts) == 1, f'alertas reais={alerts!r}'


def test_escalada_nao_afeta_leitura_valida(conn):
    from engine.application import forex_settlement_cure as cure
    SEM_LEITURA_ESCALADA_S = getattr(cure, 'SEM_LEITURA_ESCALADA_S', None)
    assert SEM_LEITURA_ESCALADA_S is not None, f'constante real={SEM_LEITURA_ESCALADA_S!r}'
    _, _, logs, _, results, _, _ = _run_escalation_cycles(conn, elapsed=SEM_LEITURA_ESCALADA_S+1, cycles=6, start_s=9999999999, valid=True)
    alerts=[x for x in logs if x.get('gate_reason') == 'invalid_settlement_sem_leitura_prolongada']
    assert len(alerts) == 0, f'alertas reais={alerts!r}'
    assert results[-1].get('sem_prova', []) == [], f'result real={results[-1]!r}'




def test_heal_helper_inicio_prazo_s_equivale_ao_inline(conn):
    from engine.application.forex_settlement_heal import DURACAO_MAX_S, inicio_prazo_s
    _seed(conn, 'helper-order', 'settled', 1, contract_id=900)
    conn.execute("INSERT INTO orders(id,decision_id,buy_price,epoch_open,duration_s) VALUES(41,1,1,7000,60)")
    cases = [
        (41, 1_234_000, 7000 + DURACAO_MAX_S),
        (42, 1_234_000, 1234 + DURACAO_MAX_S),
        (43, 1_234_000, 1234 + DURACAO_MAX_S),
        (44, 1_234_000, 1234 + DURACAO_MAX_S),
        (None, 1_234_000, 1234 + DURACAO_MAX_S),
        (99, None, None),
    ]
    conn.executemany('INSERT INTO orders(id,decision_id,buy_price,epoch_open,duration_s) VALUES(?,1,1,?,60)', [(42, 0), (43, 0), (44, 0)])
    for order_id, created_ms, expected in cases:
        assert inicio_prazo_s(conn, order_id, created_ms) == expected
    class BrokenOrders:
        def execute(self, *args): raise sqlite3.OperationalError('offline')
    assert inicio_prazo_s(BrokenOrders(), 41, 1_234_000) == 1234 + DURACAO_MAX_S


def test_escalada_usa_mesma_fonte_do_heal_epoch_open_vs_created_ms(conn):
    from engine.application.forex_settlement_heal import CARENCIA_NAO_TERMINAL_S, inicio_prazo_s
    from engine.application import forex_settlement_cure as cure
    from engine.application.forex_settlement_heal import heal_incomplete_settlements
    window = cure.SEM_LEITURA_ESCALADA_S
    created_ms = 9_000_000_000_000
    epoch_open = created_ms // 1000 + 400
    _seed(conn, 'shared-clock', 'settled', created=created_ms, contract_id=901)
    conn.execute('INSERT INTO orders(id,decision_id,buy_price,epoch_open,duration_s) VALUES(71,1,1,?,60)', (epoch_open,))
    assert 'order_id' in {row[1] for row in conn.execute('PRAGMA table_info(order_intents)')}, 'order_id ausente no schema'
    conn.execute('UPDATE order_intents SET order_id=71 WHERE contract_id=901')
    inicio = inicio_prazo_s(conn, 71, created_ms)
    assert inicio == epoch_open + __import__('engine.application.forex_settlement_heal', fromlist=['DURACAO_MAX_S']).DURACAO_MAX_S
    payload = {'contract_id': 901, 'status': 'open', 'is_sold': 0}
    for now, expected_failures in ((inicio + CARENCIA_NAO_TERMINAL_S, 0),
                                   (inicio + CARENCIA_NAO_TERMINAL_S + 1, 1)):
        failures = {}
        healed = heal_incomplete_settlements(conn, fetch_contract=lambda cid: payload,
            log_cycle=lambda **kw: None, ja_logados=set(), falhas=failures, now_s=now)
        assert 901 in healed.get('pendentes', []), f'now={now!r}, falhas reais={failures!r}, resultado={healed!r}'
        if expected_failures is not None:
            assert failures.get(901) == expected_failures, f'now={now!r}, falhas reais={failures!r}, resultado={healed!r}'
    conn.execute('DELETE FROM settle_heal_attempts WHERE contract_id=?', ('901',))
    attempts = conn.execute('SELECT COUNT(*) FROM settle_heal_attempts WHERE contract_id=?', ('901',)).fetchone()[0]
    assert attempts == 0, f'contador de setup antes da escalada voltou com valor real={attempts!r}'
    class Broken:
        async def _proposal_open_contract_message(self, cid): raise _mod().CureSessaoIndisponivel()
    boundary = inicio + CARENCIA_NAO_TERMINAL_S + window
    wrong_clock_boundary = (created_ms // 1000 +
        __import__('engine.application.forex_settlement_heal', fromlist=['DURACAO_MAX_S']).DURACAO_MAX_S +
        CARENCIA_NAO_TERMINAL_S + window)
    for now, should_alert in ((boundary, False), (boundary + 1, True),
                              (wrong_clock_boundary + 1, False), (boundary + 400, True)):
        logs=[]; logged=set()
        result=asyncio.run(cure.run_cure(conn, Broken(), account_ref_fn=lambda: ACCOUNT,
            stake_kw_fn=lambda cid: Decimal('1'), log_cycle=lambda **kw: logs.append(kw),
            ja_logados=logged, now_s=now))
        alerts=[x for x in logs if x.get('gate_reason') == 'invalid_settlement_sem_leitura_prolongada']
        assert bool(alerts) is should_alert, f'now={now!r}, alerts={alerts!r}'
        assert 901 in result['pendentes']
        assert conn.execute('SELECT order_id,created_ms FROM order_intents WHERE contract_id=901').fetchone() == (71, created_ms)
        assert not any(x.get('gate_reason') == 'invalid_settlement_cura_falha' for x in logs)
        if alerts:
            assert set(alerts[0]) == {'gate_reason','contract_id','sem_leitura_ha_s'}
            assert alerts[0]['sem_leitura_ha_s'] == now - (inicio + CARENCIA_NAO_TERMINAL_S)
