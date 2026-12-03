"""Item A (lote 1, aprovado pelo dono (lote 1)): medidor de acerto ON no
fechamento de episodio DEMO. 1 atualizacao por episodio liquidado,
idempotente por position_id; falha do medidor NUNCA afeta o ciclo
(conta em falha_memoria['medidor_acerto'] + warning). Fonte DEMO
aditiva: paper_positions resolvidas com proxy stake=1 em convencao
TOTAL (win = payout-1, loss = -1)."""
import sqlite3
import time

import pytest

from engine.agents.paper_reconciler import PaperOutcome
from engine.data.falha_memoria import contadores, reinicia_para_teste
from engine.jobs.paper_cycle import _SCHEMA
from engine.orchestrator import Orchestrator
from engine.storage.medidor_acerto import MedidorAcerto


@pytest.fixture(autouse=True)
def _limpa_contadores():
    reinicia_para_teste()
    yield
    reinicia_para_teste()


def _db(tmp_path):
    path = tmp_path / 'db.sqlite'
    conn = sqlite3.connect(str(path))
    conn.execute(_SCHEMA)
    conn.commit()
    return conn, str(path)


def _insere_paper(conn, pid, outcome, payout=1.95, symbol='EURUSD',
                  direction='CALL', exit_ts=1764748800):
    conn.execute(
        "INSERT INTO paper_positions (position_id, symbol, direction, payout,"
        " decided_ts, entry_ts, entry_spot, duration_s, status, exit_ts,"
        " exit_spot, outcome, latency_s, recorded_ts) VALUES"
        " (?,?,?,?,?,?,?,?,'resolved',?,?,?,?,?)",
        (pid, symbol, direction, payout, exit_ts - 900, exit_ts - 900, 100.0,
         900, exit_ts, 100.5, outcome, 0, int(time.time())))
    conn.commit()


def test_fonte_paper_entra_nos_segmentos(tmp_path):
    """paper_positions resolvida aparece no medidor com proxy TOTAL."""
    conn, path = _db(tmp_path)
    _insere_paper(conn, 'p1', 'win', payout=1.95)
    _insere_paper(conn, 'p2', 'loss', payout=1.80)
    medidor = MedidorAcerto(path)
    segmentos = medidor.computa_segmentos(conn)
    assert len(segmentos) == 1
    seg = next(iter(segmentos.values()))
    assert seg['total'] == 2 and seg['wins'] == 1 and seg['losses'] == 1
    assert seg['taxa_acerto'] == pytest.approx(0.5)
    # EV medio: ((1.95-1) + (-1)) / 2 = -0.025
    assert seg['ev'] == pytest.approx(-0.025)


def test_payout_invalido_no_paper_e_ignorado(tmp_path):
    """Payout <=1 (taxa/lixo) na posicao paper nao vira operacao."""
    conn, path = _db(tmp_path)
    _insere_paper(conn, 'p1', 'win', payout=0.95)
    medidor = MedidorAcerto(path)
    assert medidor.computa_segmentos(conn) == {}


def test_update_no_fechamento_grava_episodio(tmp_path):
    """Fechamento win/loss dispara 1 gravacao por position_id."""
    conn, path = _db(tmp_path)
    _insere_paper(conn, 'ep-1', 'win')
    orch = Orchestrator(conn=conn, agents=[])
    out = PaperOutcome(position_id='ep-1', outcome='win', exit_ts=1764748800,
                       exit_spot=100.5)
    orch._medidor_acerto_update([out])
    rows = conn.execute(
        "SELECT COUNT(*) FROM medidor_acertos WHERE episodio_id='ep-1'"
    ).fetchone()[0]
    assert rows == 1
    assert contadores().get('medidor_acerto', 0) == 0


def test_update_idempotente_por_episodio(tmp_path):
    """Re-run do mesmo episodio nao duplica linhas."""
    conn, path = _db(tmp_path)
    _insere_paper(conn, 'ep-1', 'loss')
    orch = Orchestrator(conn=conn, agents=[])
    out = PaperOutcome(position_id='ep-1', outcome='loss', exit_ts=1764748800,
                       exit_spot=99.5)
    orch._medidor_acerto_update([out])
    n1 = conn.execute("SELECT COUNT(*) FROM medidor_acertos").fetchone()[0]
    orch._medidor_acerto_update([out])
    n2 = conn.execute("SELECT COUNT(*) FROM medidor_acertos").fetchone()[0]
    assert n1 == n2 == 1


def test_outcome_void_nao_grava(tmp_path):
    """Void nao e win/loss: nenhuma gravacao."""
    conn, path = _db(tmp_path)
    orch = Orchestrator(conn=conn, agents=[])
    out = PaperOutcome(position_id='ep-v', outcome='void', exit_ts=1764748800,
                       exit_spot=100.0)
    orch._medidor_acerto_update([out])
    assert contadores().get('medidor_acerto', 0) == 0


def test_falha_do_medidor_nao_quebra_ciclo_e_conta(tmp_path, monkeypatch):
    """Excecao no medidor: sem propagacao, contador registra."""
    conn, path = _db(tmp_path)
    orch = Orchestrator(conn=conn, agents=[])

    class _Explode:
        def __init__(self, *a, **k):
            raise RuntimeError('db indisponivel')

    monkeypatch.setattr(
        'engine.storage.medidor_acerto.MedidorAcerto', _Explode)
    out = PaperOutcome(position_id='ep-1', outcome='win', exit_ts=1764748800,
                       exit_spot=100.5)
    orch._medidor_acerto_update([out])  # nao levanta
    assert contadores().get('medidor_acerto', 0) == 1


def test_origem_paper_e_real_nunca_se_misturam(tmp_path):
    """Mesmo par/hora/direcao em paper e em order_intents = 2 segmentos
    separados por origem (condicao do dono (lote 1))."""
    conn, path = _db(tmp_path)
    _insere_paper(conn, 'p1', 'win', payout=1.95)
    # linha real minima no mesmo segmento
    conn.execute("CREATE TABLE signals (id INTEGER PRIMARY KEY, symbol TEXT)")
    conn.execute("CREATE TABLE decisions (id INTEGER PRIMARY KEY, signal_id INTEGER, direction TEXT)")
    conn.execute("CREATE TABLE order_intents (idempotency_key TEXT, decision_id INTEGER, state TEXT, settle_profit REAL, settle_epoch INTEGER)")
    conn.execute("INSERT INTO signals VALUES (1, 'EURUSD')")
    conn.execute("INSERT INTO decisions VALUES (1, 1, 'CALL')")
    conn.execute("INSERT INTO order_intents VALUES ('r1', 1, 'settled', 0.90, 1764748800)")
    conn.commit()
    medidor = MedidorAcerto(path)
    segmentos = medidor.computa_segmentos(conn)
    assert len(segmentos) == 2
    origens = sorted(k.rsplit(':', 1)[1] for k in segmentos)
    assert origens == ['paper', 'real']
    for chave, seg in segmentos.items():
        assert seg['total'] == 1
        if chave.endswith(':paper'):
            assert seg['ev'] == pytest.approx(0.95)
        else:
            assert seg['ev'] == pytest.approx(0.90)
