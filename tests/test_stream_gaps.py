"""GapLedger v2: watermark durável, fechamento só por tick durável pós-quebra,
coverage conservador (base/watermark/unknown), nunca preenche preço."""
import asyncio
import json
import sqlite3

import pytest

from engine.data.stream.gaps import GapLedger, REASONS
from engine.data.stream.wiring import PublicStreamStack
from tests.test_stream_wiring import FakeConn, tick

NOW = 1_700_000_000


def _db(tmp_path):
    c = sqlite3.connect(tmp_path / 'm.sqlite')
    c.executescript(open('engine/storage/schema.sql').read())
    return c


def _row(sym, epoch, rcv):
    return (sym, epoch, 1.0, None, rcv)


def test_sem_base_ou_fora_da_janela_nao_e_coberto(tmp_path):
    g = GapLedger(_db(tmp_path))
    assert g.coverage('R_100', 0, 10)['status'] == 'no_base'       # nenhum gap != coberto
    g.record_durable([_row('R_100', 100, 1000), _row('R_100', 200, 2000)], 3)
    assert g.coverage('R_100', 100, 200)['covered'] is True
    assert g.coverage('R_100', 50, 150)['status'] == 'before_base'
    assert g.coverage('R_100', 150, 300)['status'] == 'beyond_watermark'
    with pytest.raises(ValueError):
        g.coverage('R_100', 5, 5)


def test_gap_abre_do_watermark_idempotente_e_fecha_so_com_tick_duravel_posquebra(tmp_path):
    g = GapLedger(_db(tmp_path))
    g.record_durable([_row('R_100', 100, 1000)], 1)
    assert g.open_from_watermark(['R_100'], 'stale_data', now_ms=5000) == 1
    assert g.open_from_watermark(['R_100'], 'pong_timeout', now_ms=6000) == 0
    # tick ANTIGO (recebido antes da quebra) que só grava agora: não fecha
    assert g.record_durable([_row('R_100', 300, 4000)], 7) == 0
    assert g.coverage('R_100', 100, 300)['status'] == 'gap'
    # tick recebido depois da quebra: fecha no PRIMEIRO epoch pós-quebra > início
    assert g.record_durable([_row('R_100', 400, 7000), _row('R_100', 350, 7001)], 8) == 1
    cov = g.coverage('R_100', 100, 400)
    assert cov['status'] == 'gap' and cov['gaps'][0]['end_epoch'] == 350
    assert g.coverage('R_100', 350, 400)['covered'] is True


def test_repro_dev_a_boot_gap_e_buffer_nao_cobrem(tmp_path):
    c = _db(tmp_path)
    c.execute("INSERT INTO ticks(symbol,epoch,quote,pip_size,received_ms) VALUES('R_100',100,1.0,NULL,1)")
    c.commit()
    g = GapLedger(c)
    assert g.open_on_boot(['R_100'], 10) == 1
    # ticks 200/300 só em buffer (nunca chegam a record_durable): nada coberto
    assert g.coverage('R_100', 200, 300)['covered'] is False
    g.open_from_watermark(['R_100'], 'writer_failed', 20)       # gap já aberto: mantém o antigo
    assert g.coverage('R_100', 200, 300)['covered'] is False


def test_falha_de_persistencia_e_unknown_sticky(tmp_path):
    c = _db(tmp_path)
    g = GapLedger(c)
    g.record_durable([_row('R_100', 100, 1)], 1)
    assert g.coverage('R_100', 100, 100 + 1)['status'] in ('covered', 'beyond_watermark')
    g.mark_unknown('stale_data')
    cov = g.coverage('R_100', 100, 100 + 1)
    assert cov['covered'] is False and cov['status'] == 'unknown'
    g.record_durable([_row('R_100', 200, 9)], 2)                # novos ticks NÃO limpam
    assert g.coverage('R_100', 100, 200)['status'] == 'unknown'
    assert GapLedger(c).unknown == 'stale_data'                 # sobrevive a restart
    g.clear_unknown()
    assert g.coverage('R_100', 100, 200)['covered'] is True


def test_clear_unknown_com_falha_de_sqlite_mantem_a_flag(tmp_path):
    c = _db(tmp_path)
    g = GapLedger(c)
    g.record_durable([_row('R_100', 100, 1), _row('R_100', 200, 2)], 1)
    g.mark_unknown('stale_data')

    class Boom:
        def __init__(self, inner):
            self.inner = inner

        def __enter__(self):
            return self.inner.__enter__()

        def __exit__(self, *a):
            return self.inner.__exit__(*a)

        def execute(self, sql, *a):
            if sql.lstrip().upper().startswith('DELETE'):
                raise sqlite3.DatabaseError('disk I/O error')
            return self.inner.execute(sql, *a)

        def __getattr__(self, n):
            return getattr(self.inner, n)
    real = g.conn
    g.conn = Boom(real)
    with pytest.raises(sqlite3.DatabaseError):
        g.clear_unknown()
    assert g.unknown == 'stale_data'
    assert g.coverage('R_100', 100, 200)['status'] == 'unknown'
    assert GapLedger(real).unknown == 'stale_data'      # DB ainda tem a flag
    g.conn = real
    g.clear_unknown()
    assert g.unknown is None and g.coverage('R_100', 100, 200)['covered'] is True


def test_razao_fora_da_allowlist_vira_transient_other(tmp_path):
    g = GapLedger(_db(tmp_path))
    g.open_gap('R_100', 1, 'segredo-token-xyz', 1)
    assert g.conn.execute("SELECT reason FROM stream_gaps").fetchone()[0] == 'transient_other'


def test_lista_de_gaps_e_limitada(tmp_path):
    from engine.data.stream.gaps import MAX_LISTED_GAPS
    g = GapLedger(_db(tmp_path))
    g.record_durable([_row('R_100', 0, 1), _row('R_100', 10 ** 6, 2)], 1)
    for i in range(MAX_LISTED_GAPS + 20):
        g.conn.execute("INSERT INTO stream_gaps(symbol,start_epoch,end_epoch,reason,opened_ms,closed_ms)"
                       " VALUES('R_100',?,?,'stale_data',1,2)", (i * 10, i * 10 + 5))
    g.conn.commit()
    cov = g.coverage('R_100', 0, 10 ** 5)
    assert len(cov['gaps']) == MAX_LISTED_GAPS and cov['gaps_truncated'] is True


class _Auto(FakeConn):
    def __init__(self, epoch, then=None):
        super().__init__([], auto_pong=True)
        self.epoch, self.then = epoch, then

    async def send(self, data):
        await super().send(data)
        m = json.loads(data)
        if m.get('subscribe'):
            self.script.append(tick(self.epoch, req_id=m['req_id'],
                                    sub=f"sub-{m['req_id']}"))
            if self.then:
                self.script.append(self.then)


@pytest.mark.asyncio
async def test_stack_real_queda_reconexao_fecha_so_apos_flush_duravel(tmp_path):
    from engine.data.stream.supervisor import TransientDisconnect
    conn = _db(tmp_path)
    conns = [_Auto(NOW - 100, TransientDisconnect('socket_closed')),
             _Auto(NOW - 10)]

    async def factory():
        return conns.pop(0)

    mono = [0.0]
    wall = [float(NOW)]

    async def fsleep(s):
        mono[0] += s
        wall[0] += s + 1.0          # relógio de parede avança entre os eventos
        await asyncio.sleep(0)

    stack = PublicStreamStack(conn, ['R_100'], transport_factory=factory,
                              clock=lambda: wall[0], monotonic=lambda: mono[0],
                              sleep=fsleep, heartbeat_s=0.05, stale_after_s=999)
    stop = [False]
    task = asyncio.create_task(stack.run(lambda: stop[0]))
    for _ in range(600):
        await asyncio.sleep(0.01)
        mono[0] += 0.05
        wall[0] += 0.5
        if conn.execute("SELECT COUNT(*) FROM stream_gaps WHERE closed_ms IS NOT NULL").fetchone()[0]:
            break
    stop[0] = True
    await asyncio.wait_for(task, timeout=5)
    rows = conn.execute("SELECT symbol,start_epoch,end_epoch,reason FROM stream_gaps").fetchall()
    assert len(rows) == 1 and rows[0][0] == 'R_100'
    assert rows[0][3] in REASONS - {'process_restart'}
    assert rows[0][1] == NOW - 100          # início = watermark DURÁVEL
    assert rows[0][2] == NOW - 10           # fecha no tick durável pós-quebra
    assert stack.coverage_unknown is None
    assert not stack.gaps.coverage('R_100', NOW - 100, NOW - 10)['covered']


@pytest.mark.asyncio
async def test_stack_falha_ao_abrir_gap_vira_unknown_observavel(tmp_path):
    conn = _db(tmp_path)
    stack = PublicStreamStack(conn, ['R_100'], transport_factory=None,
                              clock=lambda: NOW)
    stack.gaps.record_durable([_row('R_100', 100, 1)], 1)

    def boom(*a, **k):
        raise sqlite3.OperationalError('database is locked')
    stack.gaps.open_from_watermark = boom
    stack._on_disconnect('stale_data')
    assert stack.coverage_unknown == 'stale_data'
    assert stack.gaps.coverage('R_100', 100, 100 + 1)['status'] == 'unknown'
