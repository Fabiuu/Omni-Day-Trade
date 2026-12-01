"""Mesma invariante do guarda antigo (test_guarda_lock_unico), com as excecoes
novas lidas de docs/LOCKS_JUSTIFICADOS.txt (arquivo | motivo obrigatorio).
Qualquer arquivo com lock fora da lista antiga e da lista versionada falha."""
from pathlib import Path

from test_guarda_lock_unico import EXCECOES, _usos

ROOT = Path(__file__).resolve().parents[1]


def le_locks_justificados(caminho):
    out = {}
    try:
        linhas = Path(caminho).read_text(encoding='utf-8').splitlines()
    except OSError:
        return out
    for ln in linhas:
        ln = ln.strip()
        if not ln or ln.startswith('#') or '|' not in ln:
            continue
        nome, motivo = (x.strip() for x in ln.split('|', 1))
        if nome and motivo:
            out[nome] = motivo
    return out


def test_lock_de_arquivo_so_nas_excecoes_conhecidas_e_justificadas():
    just = le_locks_justificados(ROOT / 'docs' / 'LOCKS_JUSTIFICADOS.txt')
    fora = sorted({a[0] for a in _usos() if a[0] not in EXCECOES and a[0] not in just})
    assert fora == [], fora


def test_coletor_e_a_primeira_linha_e_so_usa_lock_nao_bloqueante():
    just = le_locks_justificados(ROOT / 'docs' / 'LOCKS_JUSTIFICADOS.txt')
    assert 'engine/ops/coleta_publica_deriv.py' in just
    assert all((ROOT / n).is_file() for n in just)
    usos = [a for a in _usos() if a[0] == 'engine/ops/coleta_publica_deriv.py']
    assert usos and all(a[1] in ('msvcrt.locking', 'fcntl.flock') for a in usos)
    assert [a for a in _usos() if a[1] == 'msvcrt.LK_LOCK'] == []


def test_linha_sem_motivo_ou_sem_barra_e_ignorada(tmp_path):
    f = tmp_path / 'l.txt'
    f.write_text('# c\na.py | motivo\nb.py |\nc.py\n | so motivo\n', encoding='utf-8')
    assert le_locks_justificados(f) == {'a.py': 'motivo'}
    assert le_locks_justificados(tmp_path / 'nao_existe.txt') == {}
