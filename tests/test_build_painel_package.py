# f9s (Driver 08:16): provenance.json/BUILD_ID do pacote do painel
# sao GERADOS do estagio + commit - NUNCA herdados de pacote anterior.
import json
import zipfile

import pytest

from scripts.build_painel_package import build_package

COMMIT = 'a' * 40
ANTIGO = 'b' * 40


def _stage(tmp_path, com_build_id=True):
    stage = tmp_path / 'stage'
    (stage / 'painel' / '.next').mkdir(parents=True)
    (stage / 'painel' / 'server.js').write_text('// server', 'utf-8')
    if com_build_id:
        (stage / 'painel' / '.next' / 'BUILD_ID').write_text(
            'build-xyz\n', 'utf-8')
    # provenance VELHO no estagio (herdado de zip anterior): precisa
    # ser SUBSTITUIDO, nunca carregado
    (stage / 'provenance.json').write_text(json.dumps(
        {'artifact': 'painel-t5c-v5-ba78785', 'source_commit': ANTIGO,
         'build_id': ''}), 'utf-8')
    (stage / 'iniciar-painel.ps1').write_text('# launcher', 'utf-8')
    return stage


def _abre(out):
    return zipfile.ZipFile(str(out))


def test_provenance_gerado_do_estagio_e_commit(tmp_path):
    out = tmp_path / 'p.zip'
    r = build_package(str(_stage(tmp_path)), COMMIT,
                      'painel-t5c-v7-aaaaaa', str(out), 'nota base')
    z = _abre(out)
    prov = json.loads(z.read('provenance.json'))
    assert prov['source_commit'] == COMMIT
    assert prov['artifact'] == 'painel-t5c-v7-aaaaaa'
    assert prov['build_id'] == 'build-xyz'
    assert prov['base'] == 'nota base'
    man = json.loads(z.read('MANIFEST.json'))
    assert man['commit'] == COMMIT
    # provenance entra no MANIFEST com o hash do conteudo GERADO
    import hashlib
    assert man['files']['provenance.json'] == hashlib.sha256(
        z.read('provenance.json')).hexdigest()
    assert r['files'] == 4  # server.js + BUILD_ID + iniciar + provenance


def test_provenance_sem_build_id_fica_visivel(tmp_path):
    out = tmp_path / 'p.zip'
    r = build_package(str(_stage(tmp_path, com_build_id=False)), COMMIT,
                      'painel-t5c-v7-bbbbbb', str(out), 'nota')
    prov = json.loads(_abre(out).read('provenance.json'))
    assert prov['build_id'] == ''
    assert r['build_id'] == ''


def test_commit_invalido_recusado(tmp_path):
    with pytest.raises(SystemExit):
        build_package(str(_stage(tmp_path)), 'curto', 'x',
                      str(tmp_path / 'p.zip'), 'nota')
