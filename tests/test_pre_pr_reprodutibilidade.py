"""Testa a guarda do tar, inclusive falsos verdes possiveis em tar sintetico."""
import gzip
import hashlib
import io
import json
import runpy
import tarfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
EPOCH = 1765500000
SHA = 'a' * 40
PREFIXO = 'omnidayt-' + SHA[:8]


@pytest.mark.parametrize(('entradas', 'gzip_mtime', 'defeito', 'erro'), [
    ([('a.py', 0o644, EPOCH), ('z.sh', 0o755, EPOCH)], 0, None, None),
    ([('a.py', 0o664, EPOCH)], 0, None, 'modo nao normalizado'),
    ([('z.py', 0o644, EPOCH), ('a.py', 0o644, EPOCH)], 0, None, 'ordem'),
    ([('a.py', 0o644, EPOCH), ('a.py', 0o644, EPOCH)], 0, None, 'duplicados'),
    ([('a.py', 0o644, EPOCH + 1)], 0, None, 'SOURCE_DATE_EPOCH'),
    ([('a.py', 0o644, EPOCH)], 1, None, 'header gzip'),
    ([('__pycache__/a.pyc', 0o644, EPOCH)], 0, None, 'cache nao pode entrar'),
    ([('a.py', 0o644, EPOCH)], 0, 'commit', 'commit do MANIFEST'),
    ([('a.py', 0o644, EPOCH)], 0, 'duplicata', 'linha invalida ou duplicada'),
    ([('a.py', 0o644, EPOCH)], 0, 'falta', 'conjunto de arquivos'),
    ([('a.py', 0o644, EPOCH)], 0, 'hash', 'sha256 diverge'),
])
def test_valida_tar_real_e_manifesto(tmp_path, entradas, gzip_mtime, defeito, erro):
    validar = runpy.run_path(str(RAIZ / 'scripts/pre_pr_reprodutibilidade.py'))['valida_tar']
    corpo = b'conteudo'
    digest = hashlib.sha256(b'outro' if defeito == 'hash' else corpo).hexdigest()
    manifesto = [f'commit: {"0" * 40 if defeito == "commit" else SHA}']
    manifesto.extend(f'{digest}  ./{nome}' for nome, _, _ in entradas)
    if defeito == 'duplicata':
        manifesto.append(manifesto[-1])
    if defeito == 'falta':
        manifesto.append(f'{digest}  ./ausente.py')
    bruto = io.BytesIO()
    with tarfile.open(fileobj=bruto, mode='w') as tar:
        raiz = tarfile.TarInfo(PREFIXO)
        raiz.type = tarfile.DIRTYPE
        raiz.mode = 0o755
        raiz.mtime = EPOCH
        tar.addfile(raiz)
        dados_man = ('\n'.join(manifesto) + '\n').encode()
        for nome, modo, epoch, dados in [
            ('MANIFEST.sha256', 0o644, EPOCH, dados_man),
            *((nome, modo, epoch, corpo) for nome, modo, epoch in entradas),
        ]:
            info = tarfile.TarInfo(f'{PREFIXO}/{nome}')
            info.mode = modo
            info.mtime = epoch
            info.size = len(dados)
            tar.addfile(info, io.BytesIO(dados))
    pacote = tmp_path / 'pacote.tar.gz'
    pacote.write_bytes(gzip.compress(bruto.getvalue(), mtime=gzip_mtime))
    if erro is None:
        assert validar(pacote, EPOCH, SHA) == len(entradas)
    else:
        with pytest.raises(ValueError, match=erro):
            validar(pacote, EPOCH, SHA)


def test_paridade_exige_mesma_entrada_e_bytes(tmp_path):
    compara = runpy.run_path(str(RAIZ / 'scripts/pre_pr_reprodutibilidade.py'))['_compara_plataformas']
    linux = tmp_path / 'linux.json'
    windows = tmp_path / 'windows.json'
    dados = {'commit': SHA, 'epoch': EPOCH, 'sha256': 'a', 'arquivos': 1,
             'manifest_sha256': 'b', 'tar_sha256': 'c', 'modos': {'pkg/test': '0644'}}
    linux.write_text(json.dumps(dados), encoding='utf-8')
    windows.write_text(json.dumps(dados), encoding='utf-8')
    assert compara(linux, windows) == 0
    for campo in dados:
        valor = {'pkg/test': '0755'} if campo == 'modos' else 'divergente'
        windows.write_text(json.dumps({**dados, campo: valor}), encoding='utf-8')
        with pytest.raises(ValueError, match=campo):
            compara(linux, windows)


def test_diagnostico_historico_nao_vira_paridade(tmp_path, capsys):
    compara = runpy.run_path(str(RAIZ / 'scripts/pre_pr_reprodutibilidade.py'))['_compara_plataformas']
    linux = tmp_path / 'linux.json'
    windows = tmp_path / 'windows.json'
    dados = {'commit': '19d48aa97a7d361fbbe3801ea9c64b303ad4c52f', 'epoch': EPOCH,
             'sha256': 'a', 'arquivos': 1, 'manifest_sha256': 'b', 'tar_sha256': 'c',
             'modos': {'pkg/test': '0644'}}
    linux.write_text(json.dumps(dados), encoding='utf-8')
    windows.write_text(json.dumps({**dados, 'modos': {'pkg/test': '0755'}}), encoding='utf-8')
    assert compara(linux, windows, historico=True) == 0
    log = capsys.readouterr().out
    assert 'RESULTADO HISTORICO' in log and 'DIVERGENTE' in log
    assert '0644  0755  pkg/test' in log
    assert 'paridade Linux/Windows: OK' not in log
    with pytest.raises(ValueError, match='modos'):
        compara(linux, windows)
