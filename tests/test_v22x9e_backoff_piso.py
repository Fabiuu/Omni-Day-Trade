"""v22x 9e (Driver 05:02, decisão registrada): piso de backoff do reconnect
do feed ACIMA dos 2,4s que martelaram o DRY 05:00 - escada deterministica
5/10/20/40/60 (jitter 'none': com jitter full o sorteio [0,delay] furava
o piso)."""
from engine.deriv.reconexao import ReconnectPolicy


def test_escada_piso_5_sem_jitter():
    p = ReconnectPolicy(base_delay=5.0, max_delay=60.0, max_attempts=0,
                        jitter='none')
    assert [p.next_delay(i) for i in range(1, 8)] == [
        5.0, 10.0, 20.0, 40.0, 60.0, 60.0, 60.0]
    assert all(d > 2.4 for d in (p.next_delay(i) for i in range(1, 20)))


def test_limite_de_tempo_total_preservedo():
    p = ReconnectPolicy(base_delay=5.0, max_delay=60.0, max_attempts=0,
                        max_total_s=120.0, jitter='none')
    assert p.tempo_esgotado(119.9) is False
    assert p.tempo_esgotado(120.0) is True
