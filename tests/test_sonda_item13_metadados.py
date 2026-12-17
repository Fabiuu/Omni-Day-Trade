"""Item 13 (ordem do dono 04:54 12/12): TODO artefato de medicao da
sonda carrega metadados de maquina - machine-id e hostname SOMENTE em
sha256 com dominio ('omni-item13-v1' + NUL), kernel/OS descritivos,
tipo/fonte do ID marcado, ausencia explicita. Nunca valor bruto, nunca
fallback inventado. Fixtures Linux/Windows; sem prova de duas maquinas reais."""
import hashlib
import json
from types import SimpleNamespace
import sys

import pytest

from scripts import sonda_item13_v1 as sonda

CHAVES = ['hostname_sha256', 'kernel_release', 'machine_id_kind',
          'machine_id_sha256', 'os_family']


def test_esquema_exato_e_hashes_com_dominio(monkeypatch, tmp_path):
    conteudo = 'f1c2d4e5' * 4 + '\n'
    monkeypatch.setattr(sonda.Path, 'read_text', lambda self, **k: conteudo)
    monkeypatch.setattr(sonda.socket, 'gethostname', lambda: 'vm-teste-01')
    monkeypatch.setattr(sonda.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(sonda.platform, 'release', lambda: '6.8.0-test')
    m = sonda.metadados_maquina()
    assert sorted(m) == CHAVES
    esperado = lambda v: hashlib.sha256(
        b'omni-item13-v1\x00' + v.encode('utf-8')).hexdigest()
    assert m['machine_id_kind'] == 'etc-machine-id'
    assert m['machine_id_sha256'] == esperado(conteudo.strip())
    assert m['hostname_sha256'] == esperado('vm-teste-01')
    assert m['os_family'] == 'linux'
    assert m['kernel_release'] == '6.8.0-test'


def test_nenhum_valor_bruto_no_artefato(monkeypatch):
    id_fixture = 'acce' * 8
    monkeypatch.setattr(sonda.platform, 'system', lambda: 'Linux')
    monkeypatch.setattr(sonda.Path, 'read_text',
                        lambda self, **k: id_fixture + '\n')
    monkeypatch.setattr(sonda.socket, 'gethostname', lambda: 'HOST-SEGREDO')
    texto = json.dumps(sonda.metadados_maquina())
    assert id_fixture not in texto
    assert 'HOST-SEGREDO' not in texto


def test_indisponibilidade_explicita_sem_inventar(monkeypatch):
    monkeypatch.setattr(sonda.platform, 'system', lambda: 'Linux')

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
        for simbolo in ('AAA', 'BBB', 'CCC', 'DDD'):
            envios.append({
                'episodio': indice, 'aquecimento': aquecimento,
                'simbolo': simbolo, 'decisao_ns': 100,
                'escrita_ns': 200_000_100,
                'esperas': [{'ident': 'w', 'fase': 'A0',
                             'inicio_ns': 110, 'fim_ns': 160}]})
    return envios


def _artefato(tmp_path, indice, maquina='auto', versao=None):
    if maquina == 'auto':
        maquina = dict(machine_id_kind='indisponivel', machine_id_sha256=None,
                       hostname_sha256=None, os_family='linux', kernel_release='synthetic')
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


@pytest.mark.parametrize('guid', ['12345678-1234-1234-1234-123456789abc', None],
                         ids=['id-presente', 'id-ausente'])
def test_windows_sintetico_identificacao_e_ausencia(monkeypatch, guid):
    from contextlib import nullcontext

    chamadas = []

    def open_key(hive, subkey, reserved, mode):
        chamadas.append((hive, subkey, reserved, mode))
        if guid is None:
            raise FileNotFoundError('chave ausente na fixture')
        return nullcontext(object())

    def query_value(_key, nome):
        assert nome == 'MachineGuid'
        return guid, 1

    monkeypatch.setitem(sys.modules, 'winreg', SimpleNamespace(
        HKEY_LOCAL_MACHINE=1, KEY_READ=2, KEY_WOW64_64KEY=4, REG_SZ=1,
        OpenKey=open_key, QueryValueEx=query_value))
    monkeypatch.setattr(sonda.platform, 'system', lambda: 'Windows')
    monkeypatch.setattr(sonda.platform, 'release', lambda: 'windows-sintetico')
    monkeypatch.setattr(sonda.socket, 'gethostname', lambda: 'host-windows-fixture')
    m = sonda.metadados_maquina()
    assert m == sonda.metadados_maquina()
    sonda.valida_metadados_maquina(m)
    assert len(chamadas) == 2
    assert all(c == (1, r'SOFTWARE\Microsoft\Cryptography', 0, 6) for c in chamadas)
    assert m['os_family'] == 'windows' and m['kernel_release'] == 'windows-sintetico'
    assert 'host-windows-fixture' not in json.dumps(m)
    if guid is None:
        assert m['machine_id_kind'] == 'indisponivel'
        assert m['machine_id_sha256'] is None
    else:
        assert m['machine_id_kind'] == 'windows-machineguid'
        assert m['machine_id_sha256'] == hashlib.sha256(
            b'omni-item13-v1\x00' + guid.encode()).hexdigest()
        assert guid not in json.dumps(m)


@pytest.mark.parametrize('substituicao', [
    {'machine_id_kind': 'etc-machine-id', 'machine_id_sha256': 'a' * 64},
    {'machine_id_kind': 'windows-machineguid', 'machine_id_sha256': 'z' * 64},
    {'machine_id_sha256': 'a' * 64},
    {'hostname_sha256': 'id-em-claro'},
    {'kernel_release': ''},
])
def test_metadados_invalidos_ou_fonte_incompativel(substituicao):
    m = dict(machine_id_kind='indisponivel', machine_id_sha256=None,
             hostname_sha256=None, os_family='windows', kernel_release='sintetico')
    with pytest.raises(ValueError):
        sonda.valida_metadados_maquina({**m, **substituicao})
