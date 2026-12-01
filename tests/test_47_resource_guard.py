from engine.relay.resource_guard import ResourceGuard,Sample
import pytest
class Fake:
    def __init__(self): self.rss=100;self.cpu=0.;self.priority_calls=0;self.fail=False
    def lower_priority(self):self.priority_calls+=1
    def sample(self):
        if self.fail:raise RuntimeError('secret must not be passed to callback')
        return Sample(self.rss,self.cpu)

def make():
    b=Fake();clock=[0.];events=[]
    g=ResourceGuard(events.append,backend=b,clock=lambda:clock[0],cpu_count=4)
    return g,b,clock,events

def test_normal_and_start_idempotent():
    g,b,t,e=make();assert g.start();assert g.start();assert b.priority_calls==1
    t[0]=1;b.cpu=.1;assert g.check_once();assert not e

def test_memory_trip_callback_once_no_restart():
    g,b,t,e=make();g.start();b.rss=500*1024**2;t[0]=1
    assert not g.check_once();assert e==['limite_de_memoria']
    assert not g.check_once();assert not g.start();assert len(e)==1

def test_cpu_normalized_four_threads_sustained():
    g,b,t,e=make();g.start()
    for i in range(1,10):
        t[0]=i;b.cpu=2*i;assert g.check_once()
    assert g.last_cpu_percent==50
    t[0]=10;b.cpu=20;assert not g.check_once();assert e==['cpu_alta_sustentada']

def test_cpu_window_resets():
    g,b,t,e=make();g.start();t[0]=5;b.cpu=10;assert g.check_once()
    t[0]=6;b.cpu=10;assert g.check_once()
    t[0]=11;b.cpu=20;assert g.check_once();assert not e

def test_sample_failure_sanitized():
    g,b,t,e=make();g.start();b.fail=True;t[0]=1
    assert not g.check_once();assert e==['falha_de_amostragem']

def test_priority_failure():
    g,b,t,e=make()
    def fail():raise RuntimeError('private')
    b.lower_priority=fail
    assert not g.start();assert e==['falha_ao_aplicar_vigilancia']

@pytest.mark.parametrize('value',[-1,float('nan'),float('inf')])
def test_invalid_cpu(value):
    g,b,t,e=make();g.start();b.cpu=value;t[0]=1
    assert not g.check_once();assert e==['amostra_invalida']

def test_clock_regression_fails_closed():
    g,b,t,e=make();g.start();t[0]=-1
    assert not g.check_once();assert e==['relogio_ou_cpu_invalido']

def test_stop_has_no_callback():
    g,b,t,e=make();g.start();g.stop();assert not g.check_once();assert not e

def test_callback_failure_latched_not_retried():
    g,b,t,e=make()
    def fail(reason):e.append(reason);raise RuntimeError('callback failed')
    g.on_trip=fail;g.start();t[0]=1;b.rss=500*1024**2
    with pytest.raises(RuntimeError,match='callback failed'):g.check_once()
    assert g.tripped;assert not g.check_once();assert len(e)==1
