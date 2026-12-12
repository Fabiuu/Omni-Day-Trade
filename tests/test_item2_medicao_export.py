"""Item 2 (export da taxa observada, ordem do dono 04:37): o export e
SOMENTE AGREGADO - nunca vaza contract_id nem loginid no relatorio - e
a leitura read-only do journal NUNCA cria nem altera os arquivos do
banco (-wal/-shm). Se a leitura do banco vivo alterar qualquer byte ou
mtime de sidecar, o roteiro manda PARAR e reportar (sem copia
improvisada, sem remover sidecar)."""
import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'analysis'))
import medicao  # noqa: E402

CONTRACT_MARCA = 987654321
LOGINID_MARCA = 'VRTC00998877'


def _banco(db: Path) -> None:
    conn = sqlite3.connect(str(db))
    conn.executescript(
        """
        CREATE TABLE signals (id INTEGER PRIMARY KEY, symbol TEXT);
        CREATE TABLE decisions (id INTEGER PRIMARY KEY, signal_id INTEGER,
                                direction TEXT);
        CREATE TABLE orders (contract_id INTEGER PRIMARY KEY,
                             decision_id INTEGER);
        CREATE TABLE journal (id INTEGER PRIMARY KEY, ts TEXT, kind TEXT,
                              payload TEXT);
        CREATE TABLE votes (signal_id INTEGER, agent_name TEXT,
                            approve INTEGER);
        """
    )
    conn.execute("INSERT INTO signals VALUES (1, 'R_100')")
    conn.execute("INSERT INTO decisions VALUES (1, 1, 'CALL')")
    conn.execute("INSERT INTO orders VALUES (?, 1)", (CONTRACT_MARCA,))
    # loginid de mentira no payload: NUNCA pode vazar no relatorio
    payload = json.dumps({
        'contract_id': CONTRACT_MARCA, 'epoch_close': 1765503600,
        'profit': 0.95, 'won': True, 'status': 'sold',
        'loginid': LOGINID_MARCA, 'conta': LOGINID_MARCA,
    })
    conn.execute("INSERT INTO journal VALUES (1, 't', 'result', ?)",
                 (payload,))
    conn.execute("INSERT INTO votes VALUES (1, 'agente-x', 1)")
    conn.commit()
    conn.close()


def test_relatorio_so_agregados_sem_loginid_nem_contract_id(tmp_path):
    db = tmp_path / 'omni.db'
    _banco(db)
    saida = tmp_path / 'saida'
    assert medicao.main(['--db', str(db), '--saida', str(saida)]) == 0
    bruto_json = (saida / 'relatorio.json').read_text(encoding='utf-8')
    bruto_md = (saida / 'relatorio.md').read_text(encoding='utf-8')
    for texto in (bruto_json, bruto_md):
        assert str(CONTRACT_MARCA) not in texto
        assert LOGINID_MARCA not in texto
        assert 'contract_id' not in texto
        assert 'loginid' not in texto.lower()
    rel = json.loads(bruto_json)
    # estrutura e' so agregados: resumo + 4 cortes + notas
    assert sorted(rel) == ['notas', 'por_agente', 'por_direcao',
                           'por_hora', 'por_par', 'resumo',
                           'schema_version']
    assert rel['resumo']['operacoes'] == 1
    assert rel['por_par']['R_100']['n'] == 1
    assert 'hora = hora UTC do settle/exit' in ' '.join(rel['notas'])


def _mapa_arquivos(pasta: Path) -> dict:
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns)
            for p in pasta.iterdir() if p.is_file()}


def test_leitura_readonly_nao_cria_nem_altera_wal(tmp_path):
    # (a) banco checkpointed, sem sidecar: a leitura NAO cria -wal/-shm
    db = tmp_path / 'omni.db'
    _banco(db)
    antes = _mapa_arquivos(tmp_path)
    assert 'omni.db-wal' not in antes and 'omni.db-shm' not in antes
    medicao.gerar_relatorio(str(db))
    assert _mapa_arquivos(tmp_path) == antes

    # (b) banco WAL FECHADO limpo (sem sidecars): a leitura RECRIA
    # -wal/-shm (o modo WAL persiste no header do banco). Ou seja,
    # para o journal real (WAL) NAO EXISTE leitura direta que nao
    # toque sidecar - motivo da regra do roteiro: export so em copia
    # autorizada, nunca no original.
    writer = sqlite3.connect(str(db))
    writer.execute('PRAGMA journal_mode=WAL')
    writer.execute("INSERT INTO votes VALUES (1, 'agente-y', 1)")
    writer.commit()
    writer.close()  # fecha limpo: sidecars saem
    assert not (tmp_path / 'omni.db-wal').exists()
    rel = medicao.gerar_relatorio(str(db))
    assert rel['resumo']['operacoes'] == 1
    assert (tmp_path / 'omni.db-shm').exists()  # recriado pela leitura


def test_leitura_com_motor_vivo_altera_shm_documentado(tmp_path):
    # PROVADO (motivo da regra do roteiro): com o writer VIVO em WAL, a
    # leitura read-only atualiza o conteudo do -shm (wal-index). Por
    # isso o export NUNCA roda com o motor vivo nem com sidecar
    # presente: PARAR e reportar (sem copia improvisada, sem remover
    # sidecar) - ordem do dono 04:37.
    db = tmp_path / 'omni.db'
    _banco(db)
    writer = sqlite3.connect(str(db))
    writer.execute('PRAGMA journal_mode=WAL')
    writer.execute("INSERT INTO votes VALUES (1, 'agente-y', 1)")
    writer.commit()  # -wal vivo com o writer aberto
    assert (tmp_path / 'omni.db-wal').exists()
    shm_antes = (tmp_path / 'omni.db-shm').read_bytes()
    rel = medicao.gerar_relatorio(str(db))
    assert rel['resumo']['operacoes'] == 1  # a leitura FUNCIONA...
    shm_depois = (tmp_path / 'omni.db-shm').read_bytes()
    writer.close()
    assert shm_depois != shm_antes  # ...mas o -shm NAO sai intacto


def test_banco_ausente_fail_closed(tmp_path):
    with pytest.raises((ValueError, OSError, sqlite3.Error)):
        medicao.gerar_relatorio(str(tmp_path / 'nao-existe.db'))
