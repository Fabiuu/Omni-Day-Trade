import asyncio
import pytest
from engine.relay.guarded_runner import GuardedRunner,GuardedRunnerConfig,GuardedRunnerError
from engine.relay.resource_guard import Sample
class Backend:
    rss=100;fail=False
    def lower_priority(self):
        if self.fail:raise RuntimeError('priority')
    def sample(self):return Sample(self.rss,0)

def runner(work=None,block=None):
    b=Backend();clock=[0];step=asyncio.Event();calls=[]
    async def sleep(seconds):
        assert seconds>=1
        await step.wait();step.clear();clock[0]+=1
    async def default():await asyncio.Event().wait()
    r=GuardedRunner(work or default,block or calls.append,backend=b,clock=lambda:clock[0],sleep=sleep,
                    config=GuardedRunnerConfig(shutdown_timeout_s=.1))
    return r,b,step,calls
@pytest.mark.asyncio
async def test_normal_cleanup():
    async def work():return
    r,_,_,c=runner(work);assert await r.start();await r.wait()
    assert r.work_task.done() and r.poll_task.done() and not r.guard.started
    assert not r.started and not c and not await r.start()
@pytest.mark.asyncio
async def test_memory_trip_sync_latch_and_cleanup():
    r,b,s,c=runner();assert await r.start();b.rss=500*1024**2;s.set()
    with pytest.raises(GuardedRunnerError,match='limite_de_memoria'):await r.wait()
    assert c==['limite_de_memoria'] and not await r.start()
    assert r.work_task.done() and r.poll_task.done()
@pytest.mark.asyncio
async def test_start_failure_never_starts_work():
    r,b,_,c=runner();b.fail=True;assert not await r.start()
    assert r.work_task is None and len(c)==1 and not await r.start()
@pytest.mark.asyncio
async def test_work_error_preserved():
    async def work():raise ValueError('workerror')
    r,_,_,_=runner(work);await r.start()
    with pytest.raises(ValueError,match='workerror'):await r.wait()
    assert r.poll_task.done()
@pytest.mark.asyncio
async def test_external_wait_cancellation_cleans_tasks():
    r,_,_,_=runner();await r.start();t=asyncio.create_task(r.wait());await asyncio.sleep(0);t.cancel()
    with pytest.raises(asyncio.CancelledError):await t
    assert r.work_task.done() and r.poll_task.done()
@pytest.mark.asyncio
async def test_block_exception_visible_and_cleanup():
    def block(reason):raise ValueError('blockerror')
    r,b,s,_=runner(block=block);await r.start();b.rss=500*1024**2;s.set()
    with pytest.raises(ValueError,match='blockerror'):await r.wait()
    assert r.work_task.done()
@pytest.mark.asyncio
async def test_sampling_error_latched():
    r,b,s,c=runner();await r.start()
    def fail():raise RuntimeError('private')
    b.sample=fail;s.set()
    with pytest.raises(GuardedRunnerError,match='falha_de_amostragem'):await r.wait()
    assert c==['falha_de_amostragem']
@pytest.mark.parametrize('interval',[0,.1,float('nan'),float('inf')])
def test_no_fast_poll(interval):
    with pytest.raises(ValueError):GuardedRunner(None,None,config=GuardedRunnerConfig(interval))
@pytest.mark.asyncio
async def test_start_idempotent_stop_before_start():
    r,b,_,_=runner();assert await r.start();task=r.work_task;assert await r.start();assert r.work_task is task
    await r.stop();await r.stop();assert not await r.start()
