"""v22x37z: update in-place em diretorio SIMULADO (nao e prova no Windows).

Prova local: troca do app\\ inteiro (arquivo removido some), backup datado,
rollback exato, work\\ e data\\ intactos byte a byte, staging invalido
recusado antes de tocar, token so do cofre e nunca gravado.
Nao provado aqui: parada limpa real, rename com arquivo aberto, smoke com o
python embed, keyring real.
"""
import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    'update_inplace',
    Path(__file__).resolve().parents[1] / 'installer' / 'update_inplace.py')
U = importlib.util.module_from_spec(_SPEC)
sys.modules['update_inplace'] = U
_SPEC.loader.exec_module(U)

C1 = 'a' * 40
C2 = 'b' * 40


def _manifest(app, commit):
    linhas = ['commit: ' + commit]
    for rel, h in sorted(U.hash_arvore(app).items()):
        if rel != 'MANIFEST.sha256':
            linhas.append('%s  ./%s' % (h, rel))
    (app / 'MANIFEST.sha256').write_text('\n'.join(linhas) + '\n',
                                         encoding='utf-8')


def _versao(raiz, commit, arquivos, ver):
    raiz.mkdir(parents=True, exist_ok=True)
    app = raiz / 'app'
    for rel, txt in arquivos.items():
        p = app / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding='utf-8')
    _manifest(app, commit)
    (raiz / 'painel').mkdir(exist_ok=True)
    (raiz / 'painel' / 'index.html').write_text('p' + ver, encoding='utf-8')
    (raiz / 'COMMIT').write_text(commit, encoding='utf-8')
    (raiz / 'VERSION').write_text(ver, encoding='utf-8')
    (raiz / 'llm-labels.json').write_text('{}', encoding='utf-8')
    (raiz / 'evidence').mkdir(exist_ok=True)
    (raiz / 'evidence' / 'dry-evidence.json').write_text(
        '{"c":"%s"}' % commit, encoding='utf-8')


def _estado(raiz):
    for nome in ('work', 'data'):
        (raiz / nome).mkdir(exist_ok=True)
    (raiz / 'work' / 'agents-memory').mkdir(exist_ok=True)
    (raiz / 'work' / 'agents-memory' / 'm.sqlite').write_bytes(b'mem' * 100)
    (raiz / 'work' / 'ops' / '_dias' / '20261126').mkdir(parents=True,
                                                          exist_ok=True)
    (raiz / 'work' / 'ops' / '_dias' / '20261126' / 'x.json').write_text('{}')
    (raiz / 'work' / 'votes-2026-11-26.jsonl').write_text('v\n')
    (raiz / 'data' / 'omni.db').write_bytes(b'db' * 50)


def _cenario(tmp_path):
    inst = tmp_path / 'inst'
    _versao(inst, C1, {'engine/a.py': 'a1', 'engine/velho.py': 'velho',
                       'scripts/r.py': 'r1'}, '1.0.0')
    _estado(inst)
    stg = tmp_path / 'stg'
    _versao(stg, C2, {'engine/a.py': 'a2', 'scripts/r.py': 'r2',
                      'engine/novo.py': 'novo'}, '1.0.1')
    return inst, stg


def _ok(_):
    return True


def test_update_troca_app_inteiro_e_remove_arquivo_antigo(tmp_path):
    inst, stg = _cenario(tmp_path)
    st0 = U.hash_arvore(inst / 'work'), U.hash_arvore(inst / 'data')
    ev = []
    r = U.aplica_update(inst, stg, parar=lambda d: ev.append('parar'),
                        iniciar=lambda d: ev.append('iniciar'), smoke=_ok,
                        log=lambda m: None)
    assert r['status'] == 'atualizado' and r['commit_novo'] == C2
    assert ev == ['parar', 'iniciar']
    assert not (inst / 'app' / 'engine' / 'velho.py').exists()
    assert (inst / 'app' / 'engine' / 'novo.py').read_text() == 'novo'
    assert U.hash_arvore(inst / 'app') == U.hash_arvore(stg / 'app')
    assert (inst / 'COMMIT').read_text() == C2
    assert (inst / 'VERSION').read_text() == '1.0.1'
    assert (inst / 'evidence' / 'dry-evidence.json').read_text() == (
        '{"c":"%s"}' % C2)
    assert (U.hash_arvore(inst / 'work'), U.hash_arvore(inst / 'data')) == st0


def test_backup_datado_tem_a_versao_antiga_sem_work_nem_data(tmp_path):
    inst, stg = _cenario(tmp_path)
    antes = U.hash_arvore(inst / 'app')
    r = U.aplica_update(inst, stg, parar=lambda d: None,
                        iniciar=lambda d: None, smoke=_ok,
                        log=lambda m: None, agora=1795000000)
    bk = Path(r['backup'])
    assert bk.parent.name == 'update-backups'
    assert bk.name == '20261118-110640'
    assert U.hash_arvore(bk / 'app') == antes
    assert not (bk / 'work').exists() and not (bk / 'data').exists()


def test_smoke_falha_rollback_exato(tmp_path):
    inst, stg = _cenario(tmp_path)
    app0 = U.hash_arvore(inst / 'app')
    todo0 = {n: U.hash_arvore(inst / n)
             for n in ('painel', 'evidence', 'work', 'data')}
    ev = []
    r = U.aplica_update(inst, stg, parar=lambda d: ev.append('parar'),
                        iniciar=lambda d: ev.append('iniciar'),
                        smoke=lambda d: False, log=lambda m: None)
    assert r['status'] == 'rollback' and r['motivo'] == 'smoke_falhou'
    assert ev == ['parar', 'iniciar']
    assert U.hash_arvore(inst / 'app') == app0
    assert (inst / 'app' / 'engine' / 'velho.py').exists()
    assert (inst / 'COMMIT').read_text() == C1
    assert (inst / 'VERSION').read_text() == '1.0.0'
    for n, h in todo0.items():
        assert U.hash_arvore(inst / n) == h


def test_falha_no_meio_da_troca_rollback(tmp_path, monkeypatch):
    inst, stg = _cenario(tmp_path)
    app0 = U.hash_arvore(inst / 'app')
    real = U._copia
    estado = {'n': 0}

    def quebra(o, d):
        estado['n'] += 1
        if 'staging' in str(o) or str(o).startswith(str(stg)):
            if Path(o).name == 'painel':
                raise OSError('disco')
        return real(o, d)
    monkeypatch.setattr(U, '_copia', quebra)
    r = U.aplica_update(inst, stg, parar=lambda d: None,
                        iniciar=lambda d: None, smoke=_ok,
                        log=lambda m: None)
    assert r['status'] == 'rollback'
    assert r['motivo'] == 'troca_falhou:OSError'
    assert U.hash_arvore(inst / 'app') == app0
    assert (inst / 'painel' / 'index.html').read_text() == 'p1.0.0'


def test_staging_com_manifest_adulterado_recusa_sem_tocar(tmp_path):
    inst, stg = _cenario(tmp_path)
    (stg / 'app' / 'engine' / 'a.py').write_text('adulterado')
    app0 = U.hash_arvore(inst / 'app')
    ev = []
    with pytest.raises(U.UpdateError):
        U.aplica_update(inst, stg, parar=lambda d: ev.append('parar'),
                        iniciar=lambda d: None, smoke=_ok,
                        log=lambda m: None)
    assert ev == [] and U.hash_arvore(inst / 'app') == app0
    assert not (inst / 'update-backups').exists()


def test_staging_com_arquivo_extra_recusa(tmp_path):
    inst, stg = _cenario(tmp_path)
    (stg / 'app' / 'extra.py').write_text('x')
    with pytest.raises(U.UpdateError):
        U.confere_manifesto_staging(stg)


def test_staging_nao_pode_levar_work_nem_data(tmp_path):
    inst, stg = _cenario(tmp_path)
    (stg / 'work').mkdir()
    with pytest.raises(U.UpdateError):
        U.aplica_update(inst, stg, parar=lambda d: None,
                        iniciar=lambda d: None, smoke=_ok,
                        log=lambda m: None)


def test_parada_falha_nao_toca_nada(tmp_path):
    inst, stg = _cenario(tmp_path)
    app0 = U.hash_arvore(inst / 'app')

    def para(d):
        raise RuntimeError('ainda rodando')
    with pytest.raises(U.UpdateError):
        U.aplica_update(inst, stg, parar=para, iniciar=lambda d: None,
                        smoke=_ok, log=lambda m: None)
    assert U.hash_arvore(inst / 'app') == app0
    assert not (inst / 'update-backups').exists()


def test_token_so_do_cofre_e_nada_gravado(tmp_path):
    chamadas = []

    def ler(alvo):
        chamadas.append(alvo)
        return 'tok-fake-cofre'
    assert U.token_do_cofre(ler) == 'tok-fake-cofre'
    assert chamadas == [U.SERVICO_TOKEN_REPO]
    assert U.token_do_cofre(lambda a: None) is None
    assert U.token_do_cofre(lambda a: '  ') is None

    def quebra(a):
        raise RuntimeError('sem cofre')
    assert U.token_do_cofre(quebra) is None
    assert list(tmp_path.iterdir()) == []


def test_modulo_nao_le_token_de_arquivo_nem_env():
    src = (Path(U.__file__)).read_text(encoding='utf-8')
    import inspect
    assert 'environ' not in src and 'getenv' not in src
    assert 'open(' not in inspect.getsource(U.token_do_cofre)


def test_dois_updates_seguidos_acumulam_backups(tmp_path):
    inst, stg = _cenario(tmp_path)
    U.aplica_update(inst, stg, parar=lambda d: None, iniciar=lambda d: None,
                    smoke=_ok, log=lambda m: None, agora=1795000000)
    stg2 = tmp_path / 'stg2'
    _versao(stg2, 'c' * 40, {'engine/a.py': 'a3'}, '1.0.2')
    r = U.aplica_update(inst, stg2, parar=lambda d: None,
                        iniciar=lambda d: None, smoke=_ok,
                        log=lambda m: None, agora=1795000000)
    assert r['status'] == 'atualizado'
    assert len(list((inst / 'update-backups').iterdir())) == 2
    assert not (inst / 'app' / 'engine' / 'novo.py').exists()


# ---- zip de staging + ligacao no updater.py ----------------------------
import zipfile as _zf


def _payload_para_zip(tmp_path):
    pay = tmp_path / 'pay'
    _versao(pay, C2, {'engine/a.py': 'a2', 'engine/novo.py': 'novo'}, '1.0.1')
    return pay


def test_zip_monta_e_aplica_com_arquivo_removido(tmp_path):
    inst, _ = _cenario(tmp_path)
    pay = _payload_para_zip(tmp_path)
    (pay / 'work').mkdir()
    (pay / 'work' / 'lixo.txt').write_text('nao deve ir')
    z = tmp_path / 'omni-update-1.0.1-bbbbbbbb.zip'
    h = U.monta_staging_zip(pay, z)
    nomes = set(_zf.ZipFile(z).namelist())
    assert not any(n.startswith('work') or n.startswith('data')
                   for n in nomes)
    w0 = U.hash_arvore(inst / 'work')
    r = U.aplica_zip(inst, z, h, parar=lambda d: None,
                     iniciar=lambda d: None, smoke=_ok, log=lambda m: None)
    assert r['status'] == 'atualizado'
    assert not (inst / 'app' / 'engine' / 'velho.py').exists()
    assert U.hash_arvore(inst / 'app') == U.hash_arvore(pay / 'app')
    assert U.hash_arvore(inst / 'work') == w0


def test_zip_sha_errado_recusa_sem_tocar(tmp_path):
    inst, _ = _cenario(tmp_path)
    pay = _payload_para_zip(tmp_path)
    z = tmp_path / 'z.zip'
    U.monta_staging_zip(pay, z)
    app0 = U.hash_arvore(inst / 'app')
    with pytest.raises(U.UpdateError):
        U.aplica_zip(inst, z, '0' * 64, parar=lambda d: None,
                     iniciar=lambda d: None, smoke=_ok, log=lambda m: None)
    assert U.hash_arvore(inst / 'app') == app0


@pytest.mark.parametrize('nome', ['../fora.txt', 'work/x.txt',
                                  'data/omni.db', '/abs.txt',
                                  'app\\..\\x', 'app/../../x'])
def test_zip_entradas_perigosas_recusadas(tmp_path, nome):
    z = tmp_path / 'm.zip'
    with _zf.ZipFile(z, 'w') as f:
        f.writestr(nome, 'x')
    with pytest.raises(U.UpdateError):
        U.extrai_zip_seguro(z, tmp_path / 'dest')
    assert not (tmp_path / 'fora.txt').exists()


def test_updater_zip_hooks_ausentes_falha_fechada(tmp_path):
    sys.path.insert(0, str(Path(U.__file__).parent))
    import updater
    (tmp_path / 'VERSION').write_text('1.0.0')
    with pytest.raises(updater.UpdaterError):
        updater.check_and_update_zip('r/r', str(tmp_path), token='t',
                                     hooks={'parar': lambda d: None})


def test_updater_pick_zip_assets():
    sys.path.insert(0, str(Path(U.__file__).parent))
    import updater
    rel = {'assets': [
        {'name': 'omni-update-1.0.1-bbbbbbbb.zip', 'url': 'u1'},
        {'name': 'SHA256SUMS.txt', 'url': 'u2'}]}
    assert updater.pick_zip_assets(rel) == ('u1',
                                            'omni-update-1.0.1-bbbbbbbb.zip',
                                            'u2')
    with pytest.raises(updater.UpdaterError):
        updater.pick_zip_assets({'assets': [{'name': 'x.exe', 'url': 'u'}]})
