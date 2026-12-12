"""Synthetic end-to-end PowerShell test. No broker, motor, or credentials."""
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_item2_medicao_export import CONTRACT_MARCA, LOGINID_MARCA, _banco

ROOT = Path(__file__).resolve().parents[1]
BUILD = 'a' * 40
TAR = 'b' * 64
BASE = 1797206400


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _json(p, model):
    p.write_text(json.dumps(model), encoding='utf-8')
    return _sha(p)


def _prepare(tmp, scenario):
    omni = tmp / 'Omni tests'
    work = omni / 'work-longa'
    work.mkdir(parents=True)
    repo = omni / 'repo'
    for rel in ('scripts/item2_snapshot_offline.py', 'analysis/medicao.py',
                'engine/ops/backup_durable.py', 'engine/ops/linkguard.py'):
        dst = repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dst)
    # A full runtime keeps its own standard library and shared libraries.
    shutil.copytree(Path(sys.base_prefix), omni / 'runtime', symlinks=False)
    py = omni / 'runtime' / ('python.exe' if os.name == 'nt' else 'bin/python3.13')
    db = work / 'omni.db'
    _banco(db, vazio=scenario == 'amostra')
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE order_intents(state TEXT, settle_profit REAL)')
        c.execute('INSERT INTO order_intents VALUES (?,?)',
                  ('pending' if scenario == 'reconciliacao' else 'settled', 0.95))
    c.close()
    a, b = [dict(schema=1, build=BUILD, exe_sha256=TAR, parte=part,
                 inicio_utc=BASE + i * 12600, fim_utc=BASE + (i + 1) * 12600,
                 totais={'settled': i, 'resolved_no_buy': 0}) for i, part in enumerate('AB')]
    ah = _json(work / 'checkpoint-A.json', a)
    bh = _json(work / 'checkpoint-B.json', b)
    parts = [dict(parte=p['parte'], inicio_utc=p['inicio_utc'], fim_utc=p['fim_utc'],
                  trades=i, acertos=i, resolved_no_buy=0, checkpoint=h)
             for i, (p, h) in enumerate(((a, ah), (b, bh)))]
    parts[1]['checkpoint_anterior'] = ah
    rh = _json(work / 'resumo-longa.json', {'schema': 1, 'partes': parts})
    _json(work / 'item2-fechamento.json', dict(schema=1,
          exit_code=1 if scenario == 'encerramento_demo' else 0, filhos_ativos=0,
          outros_escritores=0, intents_pendentes=0, demonstrado_demo=True,
          build=BUILD, pacote_sha256=TAR, db_rel='omni.db', journal_sha256=_sha(db),
          fechamento_epoch=BASE + 25200,
          ultima_linha=f'decisao=concluida partes=A,B resumo_sha256={rh} encerramento=ok'))
    if scenario == 'origem_diverge':
        # Change one byte after attestation and preserve size and mtime.
        stat = db.stat()
        with db.open('r+b') as f:
            f.seek(-1, os.SEEK_END)
            last = f.read(1)
            f.seek(-1, os.SEEK_END)
            f.write(bytes([last[0] ^ 1]))
        os.utime(db, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert db.stat().st_size == stat.st_size
        assert db.stat().st_mtime_ns == stat.st_mtime_ns
        assert _sha(db) != json.loads((work / 'item2-fechamento.json').read_text())['journal_sha256']
    if scenario == 'copia_journal':
        db.with_name('omni.db-wal').touch()
    if scenario == 'revisoes':
        with (repo / 'analysis/medicao.py').open('ab') as f:
            f.write(b'# fixture divergente\n')
    return omni, db, py.relative_to(omni)


def rodar_powershell_pos_ensaio_sintetico():
    shell = os.getenv('ITEM2_TEST_POWERSHELL') or shutil.which('powershell') or shutil.which('pwsh')
    assert shell, 'PowerShell required for synthetic integration'
    import tempfile

    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        for scenario in ('ok', 'revisoes', 'encerramento_demo', 'copia_journal', 'origem_diverge', 'reconciliacao', 'amostra'):
            omni, db, py = _prepare(tmp / scenario, scenario)
            before = (_sha(db), db.stat().st_mtime_ns, sorted(p.name for p in db.parent.iterdir()))
            cmd = [shell, '-NoProfile', '-NonInteractive', '-File',
                   str(ROOT / 'scripts/item2_pos_ensaio.ps1'), '-PastaOmni', str(omni),
                   '-Ensaio', 'work-longa', '-PythonRel', str(py), '-RepoRel', 'repo',
                   '-Fechamento', datetime.fromtimestamp(BASE + 25200, UTC).isoformat()]
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
            after = (_sha(db), db.stat().st_mtime_ns, sorted(q.name for q in db.parent.iterdir()))
            assert before == after
            ev = omni / 'item2' / 'evidencia'
            gates = json.loads((ev / 'gates.json').read_text(encoding='utf-8'))['gates']
            assert all(g['utc'] for g in gates)
            assert all(g['ok'] for g in gates[:-1])
            if scenario != 'ok':
                stage = 'copia_journal' if scenario == 'origem_diverge' else scenario
                assert p.returncode == 1 and f'item 2 pendente: {stage}' in p.stderr, p
                assert gates[-1]['gate'] == stage and not gates[-1]['ok']
                assert not (omni / 'item2' / 'saida').exists()
                if stage in {'revisoes', 'encerramento_demo', 'copia_journal'}:
                    assert not (omni / 'item2' / 'entrada' / 'entrada-destacada.sqlite').exists()
                if scenario == 'origem_diverge':
                    assert not (omni / 'item2' / 'par-gerado').exists()
                    evidence = ev / 'gates.json'
                    saved = (evidence.read_bytes(), evidence.stat().st_mtime_ns)
                    retry = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
                    assert retry.returncode == 1 and 'item 2 pendente' in retry.stderr
                    assert (evidence.read_bytes(), evidence.stat().st_mtime_ns) == saved
                    assert not (omni / 'item2' / 'saida').exists()
                    assert not (omni / 'item2' / 'par-gerado').exists()
                    print('synthetic one-byte mutation: pending; no copy or export; rerun preserved gates.json')
                continue
            assert p.returncode == 0, p.stderr
            assert gates[-1]['gate'] == 'export' and gates[-1]['ok']
            report = (omni / 'item2' / 'saida' / 'relatorio.json').read_text(encoding='utf-8')
            assert json.loads(report)['resumo']['operacoes'] == 1
            report += (omni / 'item2' / 'saida' / 'relatorio.md').read_text(encoding='utf-8')
            assert LOGINID_MARCA not in report and str(CONTRACT_MARCA) not in report
            assert json.loads((ev / 'manifesto-export.json').read_text(encoding='utf-8'))['sha256_sqlite'] == before[0]


@pytest.mark.parametrize('rel', ['scripts/item2_pos_ensaio.ps1', '.github/workflows/item2-pos-ensaio-windows.yml'])
def test_declaracao_sem_credenciais_ou_caminho_de_pc(rel):
    data = (ROOT / rel).read_text(encoding='ascii')
    for prefix in (r'C:\Users', 'secrets.', 'DerivToken'):
        assert prefix not in data


def test_contrato_comandos_e_gates():
    script = (ROOT / 'scripts/item2_pos_ensaio.ps1').read_text(encoding='ascii')
    for part in ("$ErrorActionPreference = 'Stop'", 'Set-StrictMode', 'FileShare]::None',
                 'gates.json', 'mode=ro&immutable=1', 'sha256_par', 'manifesto-export.json'):
        assert part in script


if __name__ == '__main__':
    rodar_powershell_pos_ensaio_sintetico()
    print('Windows/PowerShell synthetic: 1 positive, 6 fail-closed cases')
