import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import zipfile
import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = load('display_builder', 'portable/build_forex_display_source.py')
launcher = load('display_launcher', 'portable/forex_display_launcher.py')


def test_archive_manifest_and_no_trading_surface(tmp_path):
    output = builder.build_candidate(ROOT, tmp_path / 'source.zip')
    with zipfile.ZipFile(output) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names))
        manifest = json.loads(archive.read('manifest.json'))
        assert manifest['kind'] == 'windows_source_display_candidate'
        assert manifest['trading_enabled'] is False
        assert manifest['windows_native_verified'] is False
        assert {f['path'] for f in manifest['files']} == set(names) - {'manifest.json'}
        for item in manifest['files']:
            body = archive.read(item['path'])
            assert item['size'] == len(body)
            assert item['sha256'] == hashlib.sha256(body).hexdigest()
        page = archive.read('web/app/page.tsx').decode()
        assert 'ForexStatusPanel' in page
        assert '/start' not in page and '/stop' not in page and 'fetch(' not in page
        assert set(n for n in names if n.startswith('engine/api/')) == {'engine/api/__init__.py','engine/api/forex_readonly.py'}
        assert not any(x in n for n in names for x in ('.env','.sqlite','node_modules/','.next/','.git/','broker','controller','main.py'))
        for font in ('Inter-OFL.txt','Orbitron-OFL.txt','FONT-NOTICES.txt'):
            assert len(archive.read('web/public/v7/fonts/' + font)) > 100
        assert all(i.date_time == (1980,1,1,0,0,0) for i in archive.infolist())
    second = builder.build_candidate(ROOT, tmp_path / 'second.zip')
    assert output.read_bytes() == second.read_bytes()


def test_existing_output_preserved(tmp_path):
    output = tmp_path / 'source.zip'
    output.write_bytes(b'preserve')
    with pytest.raises(ValueError, match='output_exists'):
        builder.build_candidate(ROOT, output)
    assert output.read_bytes() == b'preserve'


def test_output_cannot_be_inside_repository():
    with pytest.raises(ValueError, match='outside_repo'):
        builder.build_candidate(ROOT, ROOT / 'forbidden-candidate.zip')
    assert not (ROOT / 'forbidden-candidate.zip').exists()


def test_missing_source_does_not_create_archive(tmp_path,monkeypatch):
    monkeypatch.setattr(builder,'SOURCE_FILES',('missing-file',))
    with pytest.raises(ValueError, match='source_required'):
        builder.build_candidate(ROOT,tmp_path / 'missing.zip')
    assert not (tmp_path / 'missing.zip').exists()


def test_symlink_repository_rejected(tmp_path):
    link = tmp_path / 'repo'
    link.symlink_to(ROOT,target_is_directory=True)
    with pytest.raises(ValueError, match='symlink_forbidden'):
        builder.build_candidate(link,tmp_path / 'source.zip')
    assert not (tmp_path / 'source.zip').exists()


def prepare_launcher(tmp_path,monkeypatch):
    monkeypatch.setattr(launcher,'__file__',str(tmp_path / 'iniciar_painel.py'))
    python = tmp_path / '.venv' / ('Scripts/python.exe' if launcher.os.name == 'nt' else 'bin/python')
    python.parent.mkdir(parents=True)
    python.touch()
    build = tmp_path / 'web/.next/BUILD_ID'
    build.parent.mkdir(parents=True)
    build.write_text('fixture')
    monkeypatch.setattr(launcher.shutil,'which',lambda _: '/fixture/node')


def test_launcher_missing_dependencies_starts_nothing(tmp_path,monkeypatch):
    monkeypatch.setattr(launcher,'__file__',str(tmp_path / 'iniciar_painel.py'))
    def forbidden(*args,**kwargs):
        raise AssertionError('must not spawn')
    monkeypatch.setattr(launcher.subprocess,'Popen',forbidden)
    assert launcher.main() == 1


def test_launcher_occupied_port_starts_nothing(tmp_path,monkeypatch):
    prepare_launcher(tmp_path,monkeypatch)
    closed=[]
    class Socket:
        def bind(self,address):
            raise OSError('occupied')
        def close(self):
            closed.append(True)
    monkeypatch.setattr(launcher.socket,'socket',Socket)
    def forbidden(*args,**kwargs):
        raise AssertionError('must not spawn')
    monkeypatch.setattr(launcher.subprocess,'Popen',forbidden)
    assert launcher.main() == 1
    assert closed == [True]


def test_launcher_partial_startup_cleans_only_own_child(tmp_path,monkeypatch):
    prepare_launcher(tmp_path,monkeypatch)
    class Socket:
        def bind(self,address):
            pass
        def close(self):
            pass
    monkeypatch.setattr(launcher.socket,'socket',Socket)
    events=[]
    child=SimpleNamespace(poll=lambda:None,terminate=lambda:events.append('terminate'),wait=lambda timeout:events.append('wait'))
    calls=[]
    def spawn(command,**kwargs):
        calls.append((command,kwargs))
        if len(calls)==2:
            raise OSError('second spawn failed')
        return child
    monkeypatch.setattr(launcher.subprocess,'Popen',spawn)
    assert launcher.main() == 1
    assert events == ['terminate','wait']
    assert calls[0][0][3] == 'engine.api.forex_readonly:app'
    assert calls[0][1]['env']['OMNIDAYT_API_URL'] == 'http://127.0.0.1:8011'
    assert all('buy' not in str(c[0]) and 'controller' not in str(c[0]) for c in calls)
