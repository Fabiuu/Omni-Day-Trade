"""Item 416 (ordem expressa do dono): o build do pacote e
BYTE-REPRODUTIVEL - duas execucoes do MESMO commit geram o MESMO
sha256. mtime fixo (epoch do commit), uid/gid/uname zerados, ordem de
arquivos deterministica e gzip com mtime=0."""
import gzip
import hashlib
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import empacota_runner as emp  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
EPOCH = 1765500000

# Mapa de modos da arvore _arvore como o GIT os versionaria
# (100755 -> 0755, 100644 -> 0644). Na correcao da paridade Windows x
# Linux (divergencia provada no run 48957358632: o Windows perde os
# bits executaveis na extracao), o modo vem DESTE mapa, nunca do disco.
MODOS_ARVORE = {
    'a.txt': 0o644,
    'sub/b.py': 0o644,
    'run.sh': 0o755,
    'a/b.txt': 0o644,
}


def _arvore(base: Path, mtime: int) -> Path:
    pkg = base / 'pkg'
    (pkg / 'sub').mkdir(parents=True)
    (pkg / 'a.txt').write_text('alfa\n', encoding='utf-8')
    (pkg / 'sub' / 'b.py').write_text('x = 1\n', encoding='utf-8')
    # modos herdados da maquina (0664/0775) NAO podem vazar pro tar
    # (achado da Muse) + um executavel preserva 0755
    os.chmod(pkg, 0o775)
    os.chmod(pkg / 'sub', 0o775)
    os.chmod(pkg / 'a.txt', 0o664)
    os.chmod(pkg / 'sub' / 'b.py', 0o664)
    (pkg / 'run.sh').write_text('#!/bin/sh\n', encoding='utf-8')
    os.chmod(pkg / 'run.sh', 0o775)
    # cache NUNCA entra no tar (achado da Muse: bate com o MANIFEST)
    (pkg / '__pycache__').mkdir()
    (pkg / '__pycache__' / 'b.cpython-313.pyc').write_bytes(b'00')
    # ordem por caminho COMPLETO (nao por nivel): 'a.txt' < 'sub' < 'sub/b.py'
    # mas 'a' (dir) < 'a.txt' < 'a/b.txt' expoe a ordem por nivel
    (pkg / 'a').mkdir()
    (pkg / 'a' / 'b.txt').write_text('nivel\n', encoding='utf-8')
    for p in sorted(pkg.rglob('*')):
        os.utime(p, (mtime, mtime))
    os.utime(pkg, (mtime, mtime))
    return pkg


def test_duas_arvores_iguais_com_mtimes_diferentes_mesmo_sha(tmp_path):
    a = _arvore(tmp_path / 'um', 100000)
    b = _arvore(tmp_path / 'dois', 999999999)
    o1, o2 = tmp_path / 'p1.tar.gz', tmp_path / 'p2.tar.gz'
    emp.tar_gz_deterministico(a, 'pkg', o1, EPOCH, dict(MODOS_ARVORE))
    emp.tar_gz_deterministico(b, 'pkg', o2, EPOCH, dict(MODOS_ARVORE))
    assert o1.read_bytes() == o2.read_bytes()
    # gzip SEM timestamp no header (bytes 4-7 = mtime zero)
    assert o1.read_bytes()[4:8] == b'\x00\x00\x00\x00'
    # membros normalizados: uid/gid 0, uname/gname vazios, mtime fixo
    with tarfile.open(fileobj=__import__('io').BytesIO(
            gzip.decompress(o1.read_bytes()))) as tf:
        for m in tf.getmembers():
            assert (m.uid, m.gid, m.uname, m.gname) == (0, 0, '', '')
            assert m.mtime == EPOCH
    # ordem deterministica: mesma sequencia de nomes nas duas geracoes,
    # e a sequencia E a ordenada por nome (guarda anti-regressao)
    def nomes(blob):
        with tarfile.open(fileobj=__import__('io').BytesIO(
                gzip.decompress(blob))) as tf:
            return [m.name for m in tf.getmembers()]
    seq = nomes(o1.read_bytes())
    assert seq == nomes(o2.read_bytes())
    assert seq == sorted(seq)
    # permissoes normalizadas: so 0644 (arquivo) ou 0755 (dir/executavel)
    # - 0664/0775 herdados NUNCA vazam; executavel preserva 0755
    with tarfile.open(fileobj=__import__('io').BytesIO(
            gzip.decompress(o1.read_bytes()))) as tf:
        for m in tf.getmembers():
            assert m.mode in (0o644, 0o755), (m.name, oct(m.mode))
        modos = {m.name: m.mode for m in tf.getmembers()}
    assert modos['pkg'] == 0o755 and modos['pkg/sub'] == 0o755
    assert modos['pkg/a.txt'] == 0o644 and modos['pkg/sub/b.py'] == 0o644
    # modo VERSIONADO, nao do disco: 0755 em qualquer host (o guard
    # os.name saiu com a correcao da paridade Windows x Linux)
    assert modos['pkg/run.sh'] == 0o755
    # cache filtrado: nada de __pycache__/.pyc no tar
    assert not any('__pycache__' in n or n.endswith('.pyc') for n in modos)
    # ordem pelo caminho COMPLETO: 'pkg/a' < 'pkg/a.txt' < 'pkg/a/b.txt'
    # (a ordem por nivel daria pkg/a, pkg/a/b.txt, pkg/a.txt)
    i_dir = seq.index('pkg/a')
    i_arq = seq.index('pkg/a.txt')
    i_filho = seq.index('pkg/a/b.txt')
    assert i_dir < i_arq < i_filho
    # SOURCE_DATE_EPOCH: o mtime dos membros e o epoch fixo dado ao
    # empacotador (na integracao: o epoch do commit), nunca o relogio
    with tarfile.open(fileobj=__import__('io').BytesIO(
            gzip.decompress(o1.read_bytes()))) as tf:
        assert all(m.mtime == EPOCH for m in tf.getmembers())


def test_empacota_duas_vezes_no_mesmo_commit_mesmo_sha(tmp_path):
    if not (RAIZ / '.git').exists():
        pytest.fail('checkout sem .git: a prova de reprodutibilidade '
                    'precisa do repo completo')
    sha = subprocess.run(
        ['git', '-C', str(RAIZ), 'rev-parse', 'HEAD'],
        capture_output=True, text=True, check=True).stdout.strip()
    o1, o2 = tmp_path / 'e1.tar.gz', tmp_path / 'e2.tar.gz'
    n1, s1 = emp.empacota(RAIZ, sha, o1)
    n2, s2 = emp.empacota(RAIZ, sha, o2)
    assert n1 == n2 and n1 > 0
    assert s1 == s2
    assert s1 == hashlib.sha256(o1.read_bytes()).hexdigest()
    assert s2 == hashlib.sha256(o2.read_bytes()).hexdigest()
    # o tar REAL bate com o MANIFEST (achado da Muse): cada membro do
    # tar (fora o MANIFEST) e uma linha do MANIFEST, sem sobra/falta,
    # sem .pyc/__pycache__, e os nomes vem em ordem pelo caminho completo
    with tarfile.open(fileobj=__import__('io').BytesIO(
            gzip.decompress(o1.read_bytes()))) as tf:
        membros = [m.name for m in tf.getmembers()]
    raiz_nome = membros[0]
    assert membros == sorted(membros)
    assert not any('__pycache__' in m or m.endswith('.pyc')
                   for m in membros)
    with tarfile.open(fileobj=__import__('io').BytesIO(
            gzip.decompress(o1.read_bytes()))) as tf:
        man = tf.extractfile(raiz_nome + '/MANIFEST.sha256').read().decode()
    linhas = [l.split('  ./', 1)[1] for l in man.splitlines()
              if '  ./' in l]
    arquivos = {raiz_nome + '/' + l for l in linhas}
    dirs = set()
    for a in arquivos:
        partes = a.split('/')
        for i in range(1, len(partes)):
            dirs.add('/'.join(partes[:i]))
    esperados = ({raiz_nome} | arquivos | dirs
                 | {raiz_nome + '/MANIFEST.sha256'})
    assert set(membros) == esperados
    assert membros == sorted(membros)


def test_modos_do_tar_batem_com_o_indice_git(tmp_path):
    # ordem do dono 04:44: FALHA se o modo de qualquer membro do tar
    # divergir do INDICE do git (git ls-files -s: 100755 -> 0755,
    # 100644 -> 0644); MANIFEST.sha256 (gerado) e sempre 0644.
    if not (RAIZ / '.git').exists():
        pytest.fail('checkout sem .git: a prova precisa do repo completo')
    sha = subprocess.run(
        ['git', '-C', str(RAIZ), 'rev-parse', 'HEAD'],
        capture_output=True, text=True, check=True).stdout.strip()
    indice = {}
    # ls-tree (a arvore do COMMIT, nao o index de trabalho):
    # '<modo> blob <sha>\t<rel>' por linha
    lst = subprocess.run(['git', '-C', str(RAIZ), 'ls-tree', '-r', '-z', sha],
                         capture_output=True, check=True).stdout
    for entrada in lst.decode('utf-8').split('\0'):
        if entrada:
            meta, rel = entrada.split('\t', 1)
            indice[rel] = 0o755 if meta.split()[0] == '100755' else 0o644
    assert len(indice) > 2000  # arvore real lida (guarda contra lista vazia)
    o1 = tmp_path / 'i.tar.gz'
    emp.empacota(RAIZ, sha, o1)
    with tarfile.open(fileobj=__import__('io').BytesIO(
            gzip.decompress(o1.read_bytes()))) as tf:
        membros = tf.getmembers()
    prefixo = membros[0].name + '/'
    conferidos = 0
    for m in membros:
        if m.isdir():
            assert m.mode == 0o755, m.name
            continue
        rel = m.name[len(prefixo):]
        if rel == 'MANIFEST.sha256':
            assert m.mode == 0o644, m.name
            continue
        assert rel in indice, 'membro fora do indice git: ' + rel
        assert m.mode == indice[rel], (rel, oct(m.mode), oct(indice[rel]))
        conferidos += 1
    assert conferidos > 2000  # pacote real, cobertura ampla
    # formato do tar FIXADO: sem pax header (nenhum membro tipo 'x'/'g')
    tipos = {m.type for m in membros}
    assert not tipos.intersection({b'x', b'g'}), tipos


def test_cli_documentada_sem_flag_b_mesmo_sha_e_tar_limpo(tmp_path):
    # a CLI documentada, SEM -B, nao gera bytecode no estagio (achado da
    # Muse): o tar nao traz cache fora do MANIFEST
    if not (RAIZ / '.git').exists():
        pytest.fail('checkout sem .git: a prova de reprodutibilidade '
                    'precisa do repo completo')
    sha = subprocess.run(
        ['git', '-C', str(RAIZ), 'rev-parse', 'HEAD'],
        capture_output=True, text=True, check=True).stdout.strip()
    o1 = tmp_path / 'cli1.tar.gz'
    o2 = tmp_path / 'cli2.tar.gz'
    env = dict(os.environ)
    env.pop('PYTHONDONTWRITEBYTECODE', None)
    env['SOURCE_DATE_EPOCH'] = str(EPOCH)
    cmd = [sys.executable, str(RAIZ / 'scripts' / 'empacota_runner.py'),
           '--sha', sha]
    r1 = subprocess.run(cmd + ['--out', str(o1)], env=env,
                        capture_output=True, text=True)
    r2 = subprocess.run(cmd + ['--out', str(o2)], env=env,
                        capture_output=True, text=True)
    assert r1.returncode == 0, r1.stderr[-500:]
    assert r2.returncode == 0, r2.stderr[-500:]
    assert hashlib.sha256(o1.read_bytes()).hexdigest() == \
        hashlib.sha256(o2.read_bytes()).hexdigest()
    # SOURCE_DATE_EPOCH explicito manda: todos os mtimes sao o EPOCH
    with tarfile.open(fileobj=__import__('io').BytesIO(
            gzip.decompress(o1.read_bytes()))) as tf:
        membros = tf.getmembers()
        assert all(m.mtime == EPOCH for m in membros)
        nomes = [m.name for m in membros]
    assert not any('__pycache__' in n or n.endswith('.pyc') for n in nomes)


def test_normalizacao_de_modo_por_tarinfo_controlado():
    # portavel (revisao da Muse): a normalizacao de modo e provada com
    # TarInfo CONTROLADO, sem depender de chmod POSIX no host; o modo
    # sai do mapa versionado (ou da regra de gerados), nunca do disco
    f = emp._info_deterministico(EPOCH, dict(MODOS_ARVORE), 'pkg')
    d = tarfile.TarInfo('pkg/d')
    d.type = tarfile.DIRTYPE
    d.mode = 0o775
    assert f(d).mode == 0o755
    a = tarfile.TarInfo('pkg/a.txt')
    a.mode = 0o664
    assert f(a).mode == 0o644
    e = tarfile.TarInfo('pkg/run.sh')
    e.mode = 0o666  # disco SEM exec (Windows): o mapa manda, sai 0755
    assert f(e).mode == 0o755
    b = tarfile.TarInfo('pkg/sub/b.py')
    b.mode = 0o600
    assert f(b).mode == 0o644
    # arquivo gerado: regra explicita 0644, mesmo com disco 0777
    g = tarfile.TarInfo('pkg/MANIFEST.sha256')
    g.mode = 0o777
    assert f(g).mode == 0o644
    # membro fora do mapa e fora da regra de gerados: fail-closed
    x = tarfile.TarInfo('pkg/estranho.bin')
    x.mode = 0o644
    with pytest.raises(SystemExit):
        f(x)
    # e a normalizacao basica segue junta: uid/gid 0, nomes vazios, mtime
    for info in (d, a, e, b):
        assert (info.uid, info.gid, info.uname, info.gname,
                info.mtime) == (0, 0, '', '', EPOCH)


def test_modos_iguais_com_filesystem_diferente(tmp_path):
    # a divergencia REAL da CI: mesmo conteudo, filesystems que
    # preservam (Linux) ou perdem (Windows) o bit executavel. Com o
    # modo vindo do mapa versionado, os dois tars sao byte a byte
    # iguais e o executavel sai 0755 nos dois.
    a = _arvore(tmp_path / 'um', 100000)
    b = _arvore(tmp_path / 'dois', 100000)
    if os.name == 'posix':
        # simula a extracao do Windows: zera TODO bit executavel do disco
        for p in b.rglob('*'):
            if p.is_file():
                os.chmod(p, 0o666)
    o1, o2 = tmp_path / 'w1.tar.gz', tmp_path / 'w2.tar.gz'
    emp.tar_gz_deterministico(a, 'pkg', o1, EPOCH, dict(MODOS_ARVORE))
    emp.tar_gz_deterministico(b, 'pkg', o2, EPOCH, dict(MODOS_ARVORE))
    assert o1.read_bytes() == o2.read_bytes()
    with tarfile.open(fileobj=__import__('io').BytesIO(
            gzip.decompress(o2.read_bytes()))) as tf:
        modos = {m.name: m.mode for m in tf.getmembers()}
    assert modos['pkg/run.sh'] == 0o755
    assert modos['pkg/a.txt'] == 0o644


def test_arquivo_gerado_regra_explicita_e_desconhecido_falha(tmp_path):
    pkg = _arvore(tmp_path / 'um', 100000)
    # MANIFEST.sha256 gerado no estagio com modo herdado 0775: regra
    # explicita manda 0644
    (pkg / 'MANIFEST.sha256').write_text('commit: x\n', encoding='utf-8')
    if os.name == 'posix':
        os.chmod(pkg / 'MANIFEST.sha256', 0o775)
    o1 = tmp_path / 'g.tar.gz'
    emp.tar_gz_deterministico(pkg, 'pkg', o1, EPOCH, dict(MODOS_ARVORE))
    with tarfile.open(fileobj=__import__('io').BytesIO(
            gzip.decompress(o1.read_bytes()))) as tf:
        modos = {m.name: m.mode for m in tf.getmembers()}
    assert modos['pkg/MANIFEST.sha256'] == 0o644
    # arquivo desconhecido (fora dos archives e fora de GERADOS_0644)
    # aborta o empacotamento, nunca entra com modo adivinhado
    (pkg / 'estranho.bin').write_bytes(b'x')
    with pytest.raises(SystemExit):
        emp.tar_gz_deterministico(pkg, 'pkg', tmp_path / 'x.tar.gz',
                                  EPOCH, dict(MODOS_ARVORE))
