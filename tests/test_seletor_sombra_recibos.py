"""Seletor sombra + receipt_store (pacote 6 onda 1, modulo 4). Recibos so em
selector_shadow.sqlite; MemoryLedger real nunca e tocado."""
import hashlib
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.agents import seletor_sombra as ss  # noqa: E402
from test_seletor_sombra_artefato import T0, _db, _sel  # noqa: E402


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _real_ledger(tmp_path):
    from engine.agents.memory_ledger import MemoryLedger
    p = tmp_path / 'real_ledger.sqlite'
    c = sqlite3.connect(p)
    MemoryLedger(c)
    c.close()
    return p


def _serve(tmp_path, ciclo, recibos, db=None):
    return ss.servir_historico(_sel(T0, T0 + 2400), ciclo, db or _db(tmp_path),
                               ['EURUSD'], agora=T0 + 86400, recibos=recibos)


def test_default_off_nao_cria_arquivo_de_recibos(tmp_path):
    antes = sorted(x.name for x in tmp_path.iterdir())
    r = _serve(tmp_path, 9201, None)
    assert 'recibo' not in r
    assert sorted(x.name for x in tmp_path.iterdir()) == sorted(
        antes + ['c.sqlite'])


def test_recibo_gravado_so_no_arquivo_da_sombra_e_ledger_real_identico(tmp_path):
    real = _real_ledger(tmp_path)
    h_real = _sha(real)
    alvo = tmp_path / ss.NOME_RECIBOS
    r = _serve(tmp_path, 9202, str(alvo))
    assert r['recibo'] == 'gravado' and r['recibo_ref'].startswith(
        'p1:selection_receipt:')
    c = sqlite3.connect(alvo)
    n = c.execute("SELECT count(*) FROM selection_receipts").fetchone()[0]
    sid = c.execute("SELECT selection_id FROM selection_receipts").fetchone()[0]
    c.close()
    assert n == 1 and sid == r['selection_id']
    assert _sha(real) == h_real          # ledger real byte-identico


def test_historico_continua_byte_identico_e_replay_nao_duplica(tmp_path):
    db = _db(tmp_path)
    h = _sha(db)
    alvo = tmp_path / ss.NOME_RECIBOS
    r1 = _serve(tmp_path, 9203, str(alvo), db)
    r2 = _serve(tmp_path, 9204, str(alvo), db)
    assert r1['recibo'] == r2['recibo'] == 'gravado'
    c = sqlite3.connect(alvo)
    n = c.execute("SELECT count(*) FROM selection_receipts").fetchone()[0]
    c.close()
    assert n == 2 and _sha(db) == h


def test_nome_diferente_e_recusado_e_nao_cria_nada(tmp_path):
    alvo = tmp_path / 'memory_ledger.sqlite'
    r = _serve(tmp_path, 9205, str(alvo))
    assert r['historico'] == 'servido' and r['recibo'] == 'erro'
    assert r['recibo_motivo'] == 'nome_invalido' and not alvo.exists()


def test_igual_ao_historico_e_recusado(tmp_path):
    db = tmp_path / ss.NOME_RECIBOS
    _db_real = _db(tmp_path)
    _db_real.rename(db)
    h = _sha(db)
    r = _serve(tmp_path, 9206, str(db), db)
    assert r['recibo'] == 'erro' and r['recibo_motivo'] == 'igual_ao_historico'
    assert _sha(db) == h


def test_falha_do_recibo_nao_perde_historico_nem_artefato(tmp_path):
    alvo = tmp_path / 'sub' / ss.NOME_RECIBOS     # diretorio inexistente
    r = _serve(tmp_path, 9207, str(alvo))
    assert r['historico'] == 'servido' and r['artefato'] == 'ok'
    assert r['recibo'] == 'erro'


def test_import_do_receipt_store_e_lazy():
    src = Path(ss.__file__).read_text(encoding='utf-8')
    assert 'selection_receipt_store' not in src.split('class _Recibos')[0]
    assert 'memory_ledger' not in src.split('class _Recibos')[0]
