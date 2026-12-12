"""Item 13 (ordem do dono 04:54 12/12): TODO artefato de medicao da
sonda carrega metadados de maquina - machine-id e hostname SOMENTE em
sha256 com dominio ('omni-item13-v1' + NUL), kernel/OS descritivos,
tipo/fonte do ID marcado, ausencia explicita. Nunca valor bruto, nunca
fallback inventado. Rota offline/Linux; aceite Windows e' rota separada
com o MESMO esquema."""
import hashlib
import json
from pathlib import Path

import pytest

from scripts import sonda_item13_v1 as sonda

CHAVES = ['hostname_sha256', 'kernel_release', 'machine_id_kind',
          'machine_id_sha256', 'os_family']


def test_esquema_exato_e_hashes_com_dominio(monkeypatch, tmp_path):
    conteudo = 'b3f1c2d4e5a6\n'
    monkeypatch.setattr(sonda.Path, 'read_text', lambda self, **k: conteudo)
    monkeypatch.setattr(sonda.socket, 'gethostname', lambda: 'vm-teste-01')
    monkeypatch.setattr(sonda.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(sonda.platform, 'release', lambda: '6.8.0-test')
    m = sonda.metadados_maquina()
    assert sorted(m) == CHAVES
    esperado = lambda v: hashlib.sha256(
        b'omni-item13-v1\x00' + v.encode('utf-8')).hexdigest()
    assert m['machine_id_kind'] == 'etc-machine-id'
    assert m['machine_id_sha256'] == esperado('b3f1c2d4e5a6')
    assert m['hostname_sha256'] == esperado('vm-teste-01')
    assert m['os_family'] == 'linux'
    assert m['kernel_release'] == '6.8.0-test'


def test_nenhum_valor_bruto_no_artefato(monkeypatch, tmp_path):
    monkeypatch.setattr(sonda.Path, 'read_text',
                        lambda self, **k: 'ID-SEGREDO-DA-MAQUINA\n')
    monkeypatch.setattr(sonda.socket, 'gethostname', lambda: 'HOST-SEGREDO')
    texto = json.dumps(sonda.metadados_maquina())
    assert 'ID-SEGREDO-DA-MAQUINA' not in texto
    assert 'HOST-SEGREDO' not in texto


def test_indisponibilidade_explicita_sem_inventar(monkeypatch):
    def _explode(self, **k):
        raise OSError('sem machine-id')
    monkeypatch.setattr(sonda.Path, 'read_text', _explode)
    monkeypatch.setattr(sonda.socket, 'gethostname', lambda: '')
    m = sonda.metadados_maquina()
    assert m['machine_id_kind'] == 'indisponivel'
    assert m['machine_id_sha256'] is None
    assert m['hostname_sha256'] is None
    # kernel/OS continuam descritivos (nao identificam maquina)
    assert m['os_family']
    assert m['kernel_release']


def _serie_valida(indice):
    envios = []
    for aquecimento in (True, False):
        for simbolo in ('AAA', 'BBB', 'CCC'):
            envios.append({
                'episodio': indice, 'aquecimento': aquecimento,
                'simbolo': simbolo, 'decisao_ns': 100,
                'escrita_ns': 200_000_100,
                'esperas': [{'ident': 'w', 'fase': 'A0',
                             'inicio_ns': 110, 'fim_ns': 160}]})
    return envios


def _artefato(tmp_path, indice, maquina='auto', versao=None):
    if maquina == 'auto':
        maquina = sonda.metadados_maquina()
    dados = {'versao': versao or sonda.VERSAO, 'envios': _serie_valida(indice)}
    if maquina is not None:
        dados['maquina'] = maquina
    base = tmp_path / f'episodio-{indice:02}'
    base.with_suffix('.json').write_text(json.dumps(dados), encoding='utf-8')
    base.with_suffix('.xml').write_text(
        '<testsuite><testcase name="t"/></testsuite>', encoding='utf-8')


def test_resumo_exige_metadados_em_todos_os_episodios(tmp_path, capsys):
    for i in range(sonda.EPISODIOS):
        _artefato(tmp_path, i)
    assert sonda.main([str(tmp_path)]) == 0
    resumo = json.loads(capsys.readouterr().out)
    assert resumo['versao'] == sonda.VERSAO
    # um episodio sem metadados derruba o resumo (fail-closed)
    _artefato(tmp_path, 0, maquina=None)
    with pytest.raises(ValueError, match='metadados de maquina'):
        sonda.main([str(tmp_path)])
    # e machine_id invalido tambem (kind presente sem hash de 64 hex)
    _artefato(tmp_path, 0, maquina={
        'machine_id_kind': 'etc-machine-id', 'machine_id_sha256': 'curto',
        'hostname_sha256': None, 'os_family': 'linux',
        'kernel_release': 'x'})
    with pytest.raises(ValueError, match='machine_id invalido'):
        sonda.main([str(tmp_path)])


def test_metadados_da_maquina_real_tem_forma_valida():
    # sem monkeypatch: a captura real nao explode e segue o esquema
    m = sonda.metadados_maquina()
    assert sorted(m) == CHAVES
    assert m['machine_id_kind'] in ('etc-machine-id', 'indisponivel')
    if m['machine_id_sha256'] is not None:
        assert len(m['machine_id_sha256']) == 64
        int(m['machine_id_sha256'], 16)
    if m['hostname_sha256'] is not None:
        assert len(m['hostname_sha256']) == 64
