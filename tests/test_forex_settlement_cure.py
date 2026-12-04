import asyncio
import json
import time
from decimal import Decimal


from test_invalid_settlement_cura import conn, _seed  # noqa: F401


CID = 555
ACCOUNT = 'dot-' + 'a' * 32
_AUSENTE = object()
_OMITIR = object()


def _poc(status='won', sold=1, sell='1.8', cid=CID, profit=_AUSENTE):
    poc = dict(contract_id=cid, status=status, is_sold=sold,
        buy_price='1', sell_price=sell, purchase_time=1000,
        sell_time=1900, transaction_ids=dict(buy=901, sell=902))
    if profit is _AUSENTE:
        profit = str(Decimal(sell) - Decimal('1'))
    if profit is not _OMITIR:
        poc['profit'] = profit
    return json.dumps(dict(req_id=6, msg_type='proposal_open_contract',
        proposal_open_contract=poc))


class FakeSession:
    def __init__(self, raw=None, error=None):
        self.raw, self.error = raw, error

    async def _proposal_open_contract_message(self, cid):
        if self.error:
            raise self.error
        return self.raw, 6


def _run(c, session, now=1900, calls=None, ja_logados=None, **kwargs):
    from engine.application.forex_settlement_cure import run_cure
    return asyncio.run(run_cure(c, session, account_ref_fn=lambda: ACCOUNT,
        stake_kw_fn=lambda cid: Decimal('1'), log_cycle=(lambda **kw: calls.append(kw)) if calls is not None else (lambda **kw: None),
        ja_logados=set() if ja_logados is None else ja_logados, now_s=now, **kwargs))


def test_cura_terminal_win(conn):
    _seed(conn, 'win', 'settled', 1000000, contract_id=CID)
    result = _run(conn, FakeSession(_poc()), now=2000)
    row = conn.execute('SELECT settle_status,settle_profit,settle_epoch,settle_digest FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    assert set(result) == {'curados', 'pendentes', 'sem_prova'}, f'result={result!r}'
    assert result['curados'] == [CID], f"curados={result['curados']!r}"
    assert row[:2] == ('won', '0.8') and row[2] is not None and row[3], f'row={row!r}'


def test_cura_terminal_loss(conn):
    _seed(conn, 'loss', 'settled', 1000000, contract_id=CID)
    result = _run(conn, FakeSession(_poc('lost', sell='0')), now=2000)
    row = conn.execute('SELECT settle_status,settle_profit,settle_epoch,settle_digest FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    assert set(result) == {'curados', 'pendentes', 'sem_prova'}, f'result={result!r}'
    assert result['curados'] == [CID], f"curados={result['curados']!r}"
    assert row[:2] == ('lost', '-1') and row[2] is not None and row[3], f'row={row!r}'


def test_cura_tie(conn):
    _seed(conn, 'tie', 'settled', 1000000, contract_id=CID)
    result = _run(conn, FakeSession(_poc('sold', sell='1')), now=2000)
    row = conn.execute('SELECT settle_status,settle_profit,settle_epoch,settle_digest FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    assert set(result) == {'curados', 'pendentes', 'sem_prova'}, f'result={result!r}'
    assert result['curados'] == [CID], f"curados={result['curados']!r}"
    assert row[:2] == ('tie', '0') and row[2] is not None and row[3], f'row={row!r}'
    assert row[0] != 'sold', f"status gravado={row[0]!r}"


def test_cura_nao_vencido_e_pendente_sem_falha(conn):
    _seed(conn, 'recent', 'settled', 1000000, contract_id=CID)
    before = conn.execute('SELECT * FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    result = _run(conn, FakeSession(_poc()), now=1000)
    after = conn.execute('SELECT * FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    assert set(result) == {'curados', 'pendentes', 'sem_prova'}, f'result={result!r}'
    assert result['pendentes'] == [CID] and 'falhas' not in result, f'result={result!r}'
    assert before == after, f'before={before!r}, after={after!r}'
    exists = conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='settle_heal_attempts'").fetchone()[0]
    count = conn.execute('SELECT count(*) FROM settle_heal_attempts').fetchone()[0] if exists else 0
    assert count == 0, f'tentativas registradas={count}'


def test_cura_status_bruto_sold_zero_grava_tie(conn):
    _seed(conn, 'tie', 'settled', 1000000, contract_id=CID)
    _run(conn, FakeSession(_poc(status='sold', sold=1, sell='1')), now=1900)
    row = conn.execute('SELECT settle_status,settle_profit FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    assert row == ('tie', '0'), f'row={row!r}'


def test_cura_status_bruto_sold_positivo_grava_won(conn):
    _seed(conn, 'sold-positive', 'settled', 1000000, contract_id=CID)
    _run(conn, FakeSession(_poc(status='sold', sold=1, sell='1.5')), now=1900)
    row = conn.execute('SELECT settle_status,settle_profit FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    assert row == ('won', '0.5'), f'row={row!r}'


def test_cura_profit_divergente_liquida_com_valor_da_corretora_e_avisa(conn):
    _seed(conn, 'profit-conflict', 'settled', 1000000, contract_id=CID)
    calls = []
    result = _run(conn, FakeSession(_poc(sell='1.8', profit='0.85')), now=2000, calls=calls)
    row = conn.execute('SELECT settle_status,settle_profit FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    expected = {'gate_reason': 'profit_divergente', 'contract_id': CID,
        'profit_corretora': '0.85', 'profit_calculado': '0.8'}
    assert result['curados'] == [CID], f"curados real={result['curados']!r}"
    assert row == ('won', '0.85'), f'linha real={row!r}'
    assert calls.count(expected) == 1 and calls == [expected], f'avisos reais={calls!r}'


def test_cura_profit_dentro_da_tolerancia_nao_avisa(conn):
    _seed(conn, 'profit-close', 'settled', 1000000, contract_id=CID)
    calls = []
    result = _run(conn, FakeSession(_poc(profit='0.805')), now=2000, calls=calls)
    row = conn.execute('SELECT settle_status,settle_profit FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    assert result['curados'] == [CID], f"curados real={result['curados']!r}"
    assert row == ('won', '0.805'), f'linha real={row!r}'
    assert calls == [], f'avisos reais={calls!r}'


def test_cura_profit_ausente_usa_fallback_e_marca_origem(conn):
    _seed(conn, 'profit-missing', 'settled', 1000000, contract_id=CID)
    calls = []
    result = _run(conn, FakeSession(_poc(profit=_OMITIR)), now=2000, calls=calls)
    row = conn.execute('SELECT settle_status,settle_profit FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    expected = [{'gate_reason': 'invalid_settlement_profit_fallback', 'contract_id': CID}]
    assert result['curados'] == [CID], f"curados real={result['curados']!r}"
    assert row == ('won', '0.8'), f'linha real={row!r}'
    assert calls == expected, f'avisos reais={calls!r}'


def test_cura_profit_none_conta_como_ausente(conn):
    _seed(conn, 'profit-none', 'settled', 1000000, contract_id=CID)
    calls = []
    result = _run(conn, FakeSession(_poc(profit=None)), now=2000, calls=calls)
    row = conn.execute('SELECT settle_status,settle_profit FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    expected = [{'gate_reason': 'invalid_settlement_profit_fallback', 'contract_id': CID}]
    assert result['curados'] == [CID], f"curados real={result['curados']!r}"
    assert row == ('won', '0.8'), f'linha real={row!r}'
    assert calls == expected, f'avisos reais={calls!r}'


def test_cura_profit_nan_vira_falha(conn):
    _seed(conn, 'profit-nan', 'settled', 1000000, contract_id=CID)
    calls = []
    result = _run(conn, FakeSession(_poc(profit='NaN')), now=2000, calls=calls)
    row = conn.execute('SELECT settle_status FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    assert result['curados'] == [], f"curados real={result['curados']!r}"
    assert result['falhas'] == {CID: 1}, f"falhas real={result.get('falhas')!r}"
    assert row == (None,), f'linha real={row!r}'
    assert not any(c.get('gate_reason') == 'profit_divergente' for c in calls), f'avisos reais={calls!r}'


def test_cura_profit_nao_interpretavel_vira_falha(conn):
    _seed(conn, 'profit-invalid', 'settled', 1000000, contract_id=CID)
    calls = []
    result = _run(conn, FakeSession(_poc(profit='abc')), now=2000, calls=calls)
    row = conn.execute('SELECT settle_status FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    assert result['curados'] == [], f"curados real={result['curados']!r}"
    assert result['falhas'] == {CID: 1}, f"falhas real={result.get('falhas')!r}"
    assert row == (None,), f'linha real={row!r}'
    assert not any(c.get('gate_reason') == 'profit_divergente' for c in calls), f'avisos reais={calls!r}'


def test_cura_profit_da_corretora_tie_passa_pelo_derive(conn):
    _seed(conn, 'profit-tie', 'settled', 1000000, contract_id=CID)
    result = _run(conn, FakeSession(_poc(status='sold', sell='1', profit='0')), now=2000)
    row = conn.execute('SELECT settle_status,settle_profit FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    assert result['curados'] == [CID], f"curados real={result['curados']!r}"
    assert row == ('tie', '0'), f'linha real={row!r}'


def test_cura_aviso_divergente_nao_repete_com_mesmo_ja_logados(conn):
    _seed(conn, 'profit-conflict', 'settled', 1000000, contract_id=CID)
    calls, ja_logados = [], set()
    _run(conn, FakeSession(_poc(sell='1.8', profit='0.85')), now=2000, calls=calls, ja_logados=ja_logados)
    # Re-seed as pending fixture row while retaining the dedup set for the second observation.
    conn.execute('UPDATE order_intents SET settle_status=NULL,settle_profit=NULL,state=\'settled\' WHERE contract_id=?', (CID,))
    _run(conn, FakeSession(_poc(sell='1.8', profit='0.85')), now=2000, calls=calls, ja_logados=ja_logados)
    matches = [c for c in calls if (c.get('gate_reason'), c.get('contract_id')) == ('profit_divergente', CID)]
    assert len(matches) == 1, f'avisos para a mesma chave reais={matches!r}'


def test_cura_poc_nao_terminal_apos_vencido_pendente_sem_falha(conn):
    _seed(conn, 'open', 'settled', 1000000, contract_id=CID)
    raw = json.dumps(dict(req_id=6, msg_type='proposal_open_contract', proposal_open_contract=dict(contract_id=CID,status='open',is_sold=0)))
    result = _run(conn, FakeSession(raw), now=1900)
    assert set(result) == {'curados', 'pendentes', 'sem_prova'}, f'result={result!r}'
    assert result['pendentes'] == [CID] and 'falhas' not in result, f'result={result!r}'
    assert conn.execute("SELECT count(*) FROM settle_heal_attempts").fetchone()[0] == 0, 'tentativa registrada'


def test_cura_timeout_fica_pendente_sem_falha(conn):
    _seed(conn, 'timeout', 'settled', 1000000, contract_id=CID)
    class Slow:
        async def _proposal_open_contract_message(self, cid):
            await asyncio.sleep(5)
    start = time.monotonic()
    result = _run(conn, Slow(), now=2000, timeout_s=0.05)
    elapsed = time.monotonic() - start
    assert elapsed < 1, f'elapsed={elapsed!r}'
    assert result['pendentes'] == [CID], f"pendentes={result.get('pendentes')!r}"
    assert not result.get('falhas'), f"falhas={result.get('falhas')!r}"
    n = conn.execute("SELECT count(*) FROM settle_heal_attempts WHERE contract_id='555'").fetchone()[0]
    assert n == 0, f'tentativas gravadas={n!r}'


def test_cura_excecao_da_sessao_conta_falha(conn):
    _seed(conn, 'error', 'settled', 1000000, contract_id=CID)
    result = _run(conn, FakeSession(error=RuntimeError('x')), now=2000)
    err = conn.execute("SELECT ultimo_erro FROM settle_heal_attempts WHERE contract_id='555'").fetchone()[0]
    assert result['falhas'] == {CID: 1}, f"falhas={result.get('falhas')!r}"
    assert err == 'RuntimeError: x', f'ultimo_erro={err!r}'


def test_cura_quarta_falha_vira_sem_prova(conn):
    _seed(conn, 'fourth', 'settled', 1000000, contract_id=CID, ask=1)
    last = None
    for _ in range(4):
        last = _run(conn, FakeSession(error=RuntimeError('x')), now=2000)
    row = conn.execute('SELECT state,settle_status,settle_profit FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    assert last['sem_prova'] == [CID], f"sem_prova={last['sem_prova']!r}"
    assert row == ('settled', 'lost', '-1'), f'row={row!r}'


def test_cura_nao_usa_profit_table(conn):
    _seed(conn, 'readonly', 'settled', 1000000, contract_id=CID)
    class OnlyPoc:
        async def _proposal_open_contract_message(self, cid):
            return _poc(), 6
        def __getattr__(self, name):
            raise AssertionError(f'atributo inesperado: {name}')
    result = _run(conn, OnlyPoc(), now=2000)
    assert result['curados'] == [CID], f'result={result!r}'


def test_runner_pula_se_anterior_rodando():
    from engine.application.forex_settlement_cure import CureRunner
    async def cure():
        await gate.wait()
    gate = asyncio.Event()
    async def scenario():
        runner = CureRunner(cure)
        first = runner.launch()
        second = runner.launch()
        assert isinstance(first, asyncio.Task), f'first={first!r}'
        assert second is None and runner.skipped == 1, f'second={second!r}, skipped={runner.skipped!r}'
        gate.set()
        await first
        third = runner.launch()
        assert isinstance(third, asyncio.Task), f'third={third!r}'
        await third
    asyncio.run(scenario())


def test_runner_excecao_nao_propaga():
    from engine.application.forex_settlement_cure import CureRunner
    async def cure():
        raise ValueError('boom')
    async def scenario():
        runner = CureRunner(cure)
        task = runner.launch()
        assert isinstance(task, asyncio.Task), f'task={task!r}'
        await task
        assert runner.last_error == 'ValueError: boom', f'last_error={runner.last_error!r}'
    asyncio.run(scenario())


def test_cura_won_com_profit_negativo_da_corretora_grava_lost_e_avisa(conn):
    _seed(conn, 'contradict-won-negative', 'settled', 1000000, contract_id=CID)
    calls = []
    result = _run(conn, FakeSession(_poc(status='won', sell='1.8', profit='-1')), now=2000, calls=calls)
    row = conn.execute('SELECT settle_status,settle_profit FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    matches = [c for c in calls if c.get('gate_reason') == 'status_profit_contraditorio']
    assert result['curados'] == [CID], f"curados real={result['curados']!r}"
    assert row == ('lost', '-1'), f'linha real={row!r}'
    assert len(matches) == 1, f'avisos contraditorios reais={matches!r}'
    assert matches[0] == {'gate_reason': 'status_profit_contraditorio', 'contract_id': CID, 'status_bruto': 'won', 'status_derivado': 'lost'}, f'aviso real={matches[0]!r}'


def test_cura_lost_com_profit_positivo_da_corretora_grava_won_e_avisa(conn):
    _seed(conn, 'contradict-lost-positive', 'settled', 1000000, contract_id=CID)
    calls = []
    result = _run(conn, FakeSession(_poc(status='lost', sell='0.4', profit='0.5')), now=2000, calls=calls)
    row = conn.execute('SELECT settle_status,settle_profit FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    matches = [c for c in calls if c.get('gate_reason') == 'status_profit_contraditorio']
    assert result['curados'] == [CID], f"curados real={result['curados']!r}"
    assert row == ('won', '0.5'), f'linha real={row!r}'
    assert len(matches) == 1, f'avisos contraditorios reais={matches!r}'
    assert matches[0] == {'gate_reason': 'status_profit_contraditorio', 'contract_id': CID, 'status_bruto': 'lost', 'status_derivado': 'won'}, f'aviso real={matches[0]!r}'


def test_cura_won_com_profit_zero_da_corretora_grava_tie_e_avisa(conn):
    _seed(conn, 'contradict-won-zero', 'settled', 1000000, contract_id=CID)
    calls = []
    result = _run(conn, FakeSession(_poc(status='won', sell='1.8', profit='0')), now=2000, calls=calls)
    row = conn.execute('SELECT settle_status,settle_profit FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    matches = [c for c in calls if c.get('gate_reason') == 'status_profit_contraditorio']
    assert result['curados'] == [CID], f"curados real={result['curados']!r}"
    assert row == ('tie', '0'), f'linha real={row!r}'
    assert len(matches) == 1, f'avisos contraditorios reais={matches!r}'
    assert matches[0] == {'gate_reason': 'status_profit_contraditorio', 'contract_id': CID, 'status_bruto': 'won', 'status_derivado': 'tie'}, f'aviso real={matches[0]!r}'


def test_cura_status_concordante_nao_emite_status_profit_contraditorio(conn):
    _seed(conn, 'concordant-won', 'settled', 1000000, contract_id=CID)
    calls = []
    _run(conn, FakeSession(_poc(status='won', sell='1.8', profit='0.8')), now=2000, calls=calls)
    assert not any(c.get('gate_reason') == 'status_profit_contraditorio' for c in calls), f'avisos reais={calls!r}'
    conn.execute('UPDATE order_intents SET settle_status=NULL,settle_profit=NULL,state=\'settled\' WHERE contract_id=?', (CID,))
    calls.clear()
    _run(conn, FakeSession(_poc(status='lost', sell='0.4', profit='-0.6')), now=2000, calls=calls)
    assert not any(c.get('gate_reason') == 'status_profit_contraditorio' for c in calls), f'avisos reais={calls!r}'


def test_cura_aviso_contraditorio_nao_repete_com_mesmo_ja_logados(conn):
    _seed(conn, 'contradict-dedup', 'settled', 1000000, contract_id=CID)
    calls, ja_logados = [], {('status_profit_contraditorio', CID)}
    result = _run(conn, FakeSession(_poc(status='won', sell='1.8', profit='-1')), now=2000, calls=calls, ja_logados=ja_logados)
    row = conn.execute('SELECT settle_status,settle_profit FROM order_intents WHERE contract_id=?', (CID,)).fetchone()
    assert result['curados'] == [CID], f"curados real={result['curados']!r}"
    assert row == ('lost', '-1'), f'linha real={row!r}'
    assert not any(c.get('gate_reason') == 'status_profit_contraditorio' for c in calls), f'avisos reais={calls!r}'


def test_cura_contradicao_nao_conta_falha(conn):
    _seed(conn, 'contradict-no-failure', 'settled', 1000000, contract_id=CID)
    calls = []
    result = _run(conn, FakeSession(_poc(status='won', sell='1.8', profit='-1')), now=2000, calls=calls)
    assert 'falhas' not in result or not result['falhas'], f"falhas reais={result.get('falhas')!r}"
