"""Guarda: msvcrt.locking / fcntl.flock so em arquivos conhecidos; msvcrt.LK_LOCK
(bloqueante, faz fome no Windows) em lugar nenhum. Codigo novo usa
engine.ops.filelock.file_lock. Ao adicionar excecao, escreva o motivo aqui."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PASTAS = ('engine', 'scripts', 'portable')

EXCECOES = {
    'engine/ops/filelock.py': 'o proprio helper',
    'engine/bridge/pc_cloud_bridge.py': 'LocalQueue: flock POSIX bloqueante coberto por testes R22 antigos; no Windows usa filelock._trava_win',
    'engine/ops/durable_json.py': 'dono exclusivo NAO bloqueante (StatusOwnerBusy), semantica diferente de secao critica',
    'engine/ops/backup_durable.py': 'dono exclusivo NAO bloqueante do backup (LK_NBLCK/LOCK_NB)',
    'scripts/launcher_demo_continuo.py': 'instancia unica do launcher (LOCK_NB/LK_NBLCK)',
    # update1 (decisão registrada): mesma semantica ja registrada de durable_json/
    # backup_durable - dono exclusivo NAO bloqueante do coletor
    # (Refused COLLECTOR_ALREADY_OWNED), nao secao critica bloqueante.
    'engine/ops/coleta_publica_deriv.py': 'dono exclusivo NAO bloqueante do coletor publico (Refused COLLECTOR_ALREADY_OWNED)',
    'engine/ops/coleta_universo.py': 'dono exclusivo NAO bloqueante do coletor universo (Refused COLLECTOR_ALREADY_OWNED)',
}


def _usos():
    achados = []
    for pasta in PASTAS:
        for p in (ROOT / pasta).rglob('*.py'):
            try:
                arv = ast.parse(p.read_text(encoding='utf-8'))
            except Exception:
                continue
            rel = p.relative_to(ROOT).as_posix()
            for n in ast.walk(arv):
                if (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
                        and (n.value.id, n.attr) in (
                            ('msvcrt', 'locking'), ('fcntl', 'flock'),
                            ('msvcrt', 'LK_LOCK'))):
                    achados.append((rel, n.value.id + '.' + n.attr))
    return achados


def test_lk_lock_bloqueante_nao_existe():
    assert [a for a in _usos() if a[1] == 'msvcrt.LK_LOCK'] == []


def test_lock_de_arquivo_so_nas_excecoes_conhecidas():
    fora = sorted({a[0] for a in _usos() if a[0] not in EXCECOES})
    assert fora == [], ('use engine.ops.filelock.file_lock ou registre a '
                        'excecao com motivo: %s' % fora)


def test_excecoes_ainda_existem():
    for rel in EXCECOES:
        assert (ROOT / rel).is_file(), rel
