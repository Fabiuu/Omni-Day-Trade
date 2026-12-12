"""Empacotamento unico do runner (decisão registrada): gera o MANIFEST.sha256
no formato EXATO que o _confere_manifesto do launcher aceita e roda o
proprio checker do launcher antes de entregar o tar - se o checker falhar,
NAO entrega (fail-closed). Erro do pacote 45de2ec/b369 v1 nao volta.

Uso: python scripts/empacota_runner.py [--sha SHA40] [--out SAIDA.tar.gz]

Formato (passo 1b do installer/build_payload.ps1):
  linha 1: 'commit: <SHA40>'
  demais : '<sha256>  ./<rel>' para todo arquivo do estagio, ordenado,
           fora o proprio MANIFEST.sha256 e caches __pycache__/.pytest_cache
UTF-8 sem BOM, quebras \n, newline final. O tar NAO leva COMMIT_SHA.txt
(extra reprovado pelo conjunto exato) nem vendor/, EXCETO os arquivos de
referencia que engine/agents/knowledge.py cita (ROLE_KNOWLEDGE.sources, hoje
23): sem eles o agente roda sem excertos de referencia no PC.
"""
import argparse
import hashlib
import importlib.util
import os
import re
import subprocess
import sys
import gzip
import io
import tarfile
import tempfile
from pathlib import Path

SHA40 = re.compile(r'^[0-9a-f]{40}$')
CACHES = ('__pycache__', '.pytest_cache')


def _entradas(estagio: Path):
    # Mesma lista do passo 1b: tudo sob o estagio, fora MANIFEST e caches.
    achados = []
    for dirpath, _dirs, files in os.walk(estagio):
        for nome in files:
            rel = (Path(dirpath) / nome).relative_to(estagio).as_posix()
            if rel == 'MANIFEST.sha256':
                continue
            if set(rel.split('/')) .intersection(CACHES):
                continue
            achados.append(rel)
    achados.sort()
    return achados


def gera_manifesto(estagio: Path, commit: str) -> int:
    """Escreve estagio/MANIFEST.sha256 no formato do launcher. Retorna n de arquivos."""
    if type(commit) is not str or SHA40.match(commit) is None:
        raise ValueError('commit precisa ser sha1 hex de 40 chars')
    linhas = ['commit: ' + commit]
    rels = _entradas(estagio)
    for rel in rels:
        h = hashlib.sha256((estagio / rel).read_bytes()).hexdigest()
        linhas.append(h + '  ./' + rel)
    (estagio / 'MANIFEST.sha256').write_text(
        '\n'.join(linhas) + '\n', encoding='utf-8', newline='\n')
    return len(rels)


def confere_com_launcher(estagio: Path, commit: str) -> bool:
    """Roda o _confere_manifesto do launcher DA ARVORE EMPACOTADA (fail-closed).
    exec_module em processo NUNCA grava bytecode (revisao da Muse: um
    __pycache__ no estagio ia para o tar fora do MANIFEST)."""
    launcher = estagio / 'scripts' / 'launcher_demo_continuo.py'
    spec = importlib.util.spec_from_file_location('launcher_pkg', launcher)
    mod = importlib.util.module_from_spec(spec)
    antes = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = antes
    return bool(mod._confere_manifesto(estagio, commit))


def confere_fontes_leves(estagio: Path) -> dict:
    """Preflight do fechamento de fontes (portable.windows_manifest) sobre o ESTAGIO,
    em subprocesso com o codigo EMPACOTADO. Fail-closed: erro (link/junction, fonte
    faltando) ou source_lightweight falso => SystemExit. Retorna resumo."""
    codigo = ("import json;from portable import windows_manifest as m;"
              "p=m.plan_windows_sources('.');"
              "print(json.dumps({'ok':bool(p['source_lightweight']),'n':len(p['files']),"
              "'externas':p['third_party_imports'],"
              "'desconhecidas':p['unreviewed_third_party_imports']}))")
    r = subprocess.run([sys.executable, '-B', '-c', codigo], cwd=str(estagio),
                       capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=str(estagio),
                                PYTHONDONTWRITEBYTECODE='1'))
    if r.returncode != 0:
        raise SystemExit('preflight de fontes (windows_manifest) REPROVOU - NAO entregar')
    import json
    res = json.loads(r.stdout.strip().splitlines()[-1])
    if res.get('ok') is not True:
        raise SystemExit('fontes nao sao leves (dependencia desconhecida/import dinamico) - NAO entregar')
    return res


def confere_pins_coletor(estagio: Path) -> int:
    """Pins do coletor (engine/ops/coleta_publica_pins.json) x arquivos pinados, ambos lidos
    do ESTAGIO (o que vai no tar), pelo valida_pins DA ARVORE EMPACOTADA. Fail-closed: pin e
    arquivo pinado nunca saem em versoes diferentes. Retorna o numero de pins."""
    codigo = ("import importlib.util as u,json;"
              "s=u.spec_from_file_location('cl','scripts/coletor_launch.py');"
              "m=u.module_from_spec(s);s.loader.exec_module(m);"
              "print(len(m.valida_pins()))")
    r = subprocess.run([sys.executable, '-B', '-c', codigo], cwd=str(estagio),
                       capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=str(estagio),
                                PYTHONDONTWRITEBYTECODE='1'))
    if r.returncode != 0:
        raise SystemExit('pins do coletor divergem dos arquivos pinados - NAO entregar')
    return int(r.stdout.strip().splitlines()[-1])


def vendor_referenciado(estagio: Path) -> list:
    """Caminhos vendor/... citados por ROLE_KNOWLEDGE, lidos da ARVORE
    EMPACOTADA (mesmo codigo que vai rodar). Fail-closed se vier vazio."""
    codigo = ("import json;from engine.agents.knowledge import ROLE_KNOWLEDGE as R;"
              "print(json.dumps(sorted({s for r in R.values() for s in r.sources})))")
    saida = subprocess.run([sys.executable, '-B', '-c', codigo], cwd=str(estagio),
                           capture_output=True, text=True, check=True,
                           env=dict(os.environ, PYTHONPATH=str(estagio)))
    import json
    caminhos = json.loads(saida.stdout)
    if not caminhos or any(type(c) is not str or not c.startswith('vendor/')
                           or '..' in c.split('/') for c in caminhos):
        raise SystemExit('lista de referencias do vendor invalida - NAO entregar')
    return caminhos


def epoch_do_commit(repo: Path, sha: str) -> int:
    """Epoch UTC do commit - o mtime FIXO de todos os membros do tar
    (build reprodutivel, ordem do dono: mtime fixo = epoch do commit)."""
    return int(subprocess.run(
        ['git', '-C', str(repo), 'show', '-s', '--format=%ct', sha],
        capture_output=True, text=True, check=True).stdout.strip())


def epoch_do_pacote(repo: Path, sha: str, env=None) -> int:
    """Contrato SOURCE_DATE_EPOCH (revisao da Muse): se a env esta
    definida, ela manda (epoch explicito); senao, o epoch do commit.
    NUNCA a data da maquina. Valor invalido = falha (int())."""
    if env is None:
        env = os.environ
    sde = str(env.get('SOURCE_DATE_EPOCH') or '').strip()
    if sde:
        return int(sde)
    return epoch_do_commit(repo, sha)


# Arquivos gerados no estagio (nao vem de nenhum git archive): regra
# explicita de modo, sempre 0644. Qualquer outro arquivo fora dos
# archives e' erro de cobertura (fail-closed), nunca modo adivinhado.
GERADOS_0644 = ('MANIFEST.sha256',)


def _modos_versionados(archive_bytes: bytes) -> dict:
    """Mapa rel -> modo a partir dos MEMBROS do git archive (NAO do
    filesystem). Divergencia provada na CI da #420 (run 48957358632):
    no Windows o extractall perde os bits executaveis e o modo lido do
    disco classifica so .bat/.cmd como executavel (4 vs 18 no Linux).
    A fonte do modo e' o git (100755 -> 0755, 100644 -> 0644), igual
    nas duas plataformas."""
    modos = {}
    with tarfile.open(fileobj=io.BytesIO(archive_bytes)) as tf:
        for m in tf.getmembers():
            # strip do prefixo './' EXATO (lstrip comeria o ponto de
            # diretorios ocultos tipo .devcontainer - achado do teste)
            rel = m.name[2:] if m.name.startswith('./') else m.name
            if m.isdir() or (m.mode & 0o111):
                modos[rel] = 0o755
            else:
                modos[rel] = 0o644
    return modos


def _info_deterministico(epoch: int, modos: dict, nome: str):
    """Normaliza o TarInfo (revisao da Muse): uid/gid 0, uname/gname
    vazios, mtime fixo e MODO EXPLICITO. O modo vem da ARVORE GIT
    (mapa `modos`, revisao paridade Windows x Linux): dir 0755,
    arquivo gerado (GERADOS_0644) 0644, arquivo do archive com o modo
    versionado; membro fora dessas fontes = SystemExit (cobertura)."""
    prefixo = nome + '/'
    def filtro(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.uid = 0
        info.gid = 0
        info.uname = ''
        info.gname = ''
        info.mtime = epoch
        if info.isdir():
            info.mode = 0o755
            return info
        rel = info.name[len(prefixo):] if info.name.startswith(prefixo) else info.name
        if rel in GERADOS_0644:
            info.mode = 0o644
        elif rel in modos:
            info.mode = modos[rel]
        else:
            raise SystemExit(
                'arquivo fora dos git archives e fora da regra de gerados: '
                + rel)
        return info
    return filtro


def _membros_ordenados(estagio: Path, nome: str):
    """(caminho, arcname) em ORDEM LEXICOGRAFICA pelo caminho completo
    (revisao da Muse: o tf.add recursivo ordena por NIVEL, o que nao e
    a ordem do caminho completo). Sem recursao implicita e SEM caches
    (revisao da Muse: nenhum __pycache__/.pyc entra no tar - o tar tem
    que bater com o MANIFEST, que tambem os exclui)."""
    yield estagio, nome
    todos = sorted(estagio.rglob('*'),
                   key=lambda p: p.relative_to(estagio).as_posix())
    for p in todos:
        rel = p.relative_to(estagio).as_posix()
        partes = rel.split('/')
        if set(partes).intersection(CACHES) or p.suffix == '.pyc':
            continue
        yield p, nome + '/' + rel


def tar_gz_deterministico(estagio: Path, nome: str, out: Path,
                          epoch: int, modos: dict) -> None:
    """tar.gz BYTE-REPRODUTIVEL (ordem do dono): mesma entrada -> mesmo
    sha256 em qualquer build. Gzip com mtime=0 (sem timestamp no
    header), membros adicionados JA ORDENADOS pelo caminho completo e
    normalizados (modo versionado da arvore git, dono, mtime)."""
    buf = io.BytesIO()
    # Formato FIXADO (ordem do dono 04:44): USTAR, sem pax header
    # variavel entre plataformas; encoding fixo utf-8 (nunca o do
    # host). Bytes identicos ao PAX sem extensoes (prova: nenhum
    # membro tipo 'x' no tar historico), entao o sha do Linux nao muda.
    with tarfile.open(fileobj=buf, mode='w',
                      format=tarfile.USTAR_FORMAT,
                      encoding='utf-8') as tf:
        for caminho, arco in _membros_ordenados(estagio, nome):
            tf.add(caminho, arcname=arco, recursive=False,
                   filter=_info_deterministico(epoch, modos, nome))
    out.write_bytes(gzip.compress(buf.getvalue(), compresslevel=9,
                                  mtime=0))


def empacota(repo: Path, sha: str, out: Path) -> tuple:
    """Archive sem vendor/ (so as referencias citadas) + MANIFEST + checker do launcher. Retorna (n_arquivos, sha256_tar)."""
    if SHA40.match(sha) is None:
        raise SystemExit('sha precisa ser sha1 hex de 40 chars')
    nome = 'omnidayt-' + sha[:8]
    with tempfile.TemporaryDirectory() as tmp:
        estagio = Path(tmp) / nome
        estagio.mkdir()
        ar = subprocess.run(
            ['git', '-C', str(repo), 'archive', sha, '--', '.', ':(exclude)vendor/'],
            capture_output=True, check=True)
        # Modos lidos dos MEMBROS dos dois archives ANTES de extrair
        # (o disco do Windows perde o bit executavel na extracao).
        modos = _modos_versionados(ar.stdout)
        with tarfile.open(fileobj=io.BytesIO(ar.stdout)) as tf:
            tf.extractall(estagio)
        refs = vendor_referenciado(estagio)
        ar2 = subprocess.run(['git', '-C', str(repo), 'archive', sha, '--'] + refs,
                             capture_output=True, check=True)
        modos.update(_modos_versionados(ar2.stdout))
        with tarfile.open(fileobj=io.BytesIO(ar2.stdout)) as tf:
            tf.extractall(estagio)
        n_pins = confere_pins_coletor(estagio)
        print('pins do coletor conferidos no estagio: %d' % n_pins)
        fontes = confere_fontes_leves(estagio)
        print('fontes leves: %d arquivos, externas %s' % (fontes['n'], fontes['externas']))
        n = gera_manifesto(estagio, sha)
        if not confere_com_launcher(estagio, sha):
            raise SystemExit('checker do launcher REPROVOU o pacote - NAO entregar')
        tar_gz_deterministico(estagio, nome, out,
                              epoch_do_pacote(repo, sha), modos)
    return n, hashlib.sha256(out.read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--sha', default=None)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    repo = Path(__file__).resolve().parent.parent
    sha = a.sha or subprocess.run(
        ['git', '-C', str(repo), 'rev-parse', 'HEAD'],
        capture_output=True, text=True, check=True).stdout.strip()
    n, digest = empacota(repo, sha, Path(a.out))
    print('commit:', sha)
    print('arquivos no manifest:', n)
    print('sha256 do pacote:', digest)
    print('checker do launcher: True')


if __name__ == '__main__':
    sys.exit(main())
