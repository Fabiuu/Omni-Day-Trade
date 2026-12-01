import importlib.util
from pathlib import Path
from types import SimpleNamespace
import pytest

spec=importlib.util.spec_from_file_location('acceptance_runner',Path(__file__).resolve().parents[1]/'scripts/forex_acceptance_mock.py')
runner=importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


@pytest.mark.parametrize('mode',['pass','failed','skipped','empty','missing','timeout'])
def test_runner_never_calls_mock_real_acceptance(tmp_path,monkeypatch,mode):
    def run(command, **kwargs):
        assert command[:3]==[runner.sys.executable,'-m','pytest']
        assert kwargs['timeout']==180 and kwargs['env']['ODT_HOME'].startswith(str(tmp_path))
        target=Path(next(v.split('=',1)[1] for v in command if v.startswith('--junitxml=')))
        if mode=='timeout': raise runner.subprocess.TimeoutExpired(command,180)
        if mode!='missing':
            target.write_text('<testsuites><testsuite tests="{}" failures="{}" errors="0" skipped="{}"/></testsuites>'.format(0 if mode=='empty' else 1,1 if mode=='failed' else 0,1 if mode=='skipped' else 0))
        return SimpleNamespace(returncode=1 if mode=='failed' else 0)
    monkeypatch.setattr(runner.subprocess,'run',run)
    result=runner.run_case('2',tmp_path)
    assert result['status']==('mock_passed' if mode=='pass' else 'mock_failed')
    assert result['timed_out'] is (mode=='timeout')


@pytest.mark.parametrize('case',['1','5','real','DEMO'])
def test_runner_rejects_operational_cases_without_spawn(case,monkeypatch):
    monkeypatch.setattr(runner,'run_case',lambda *a:pytest.fail('spawn'))
    with pytest.raises(SystemExit) as error: runner.main(['--case',case])
    assert error.value.code==2


def test_report_always_disclaims_broker_and_reception(tmp_path,monkeypatch,capsys):
    import json
    monkeypatch.setattr(runner.tempfile,'mkdtemp',lambda **kw:str(tmp_path))
    monkeypatch.setattr(runner,'run_case',lambda case,root:dict(case=case,status='mock_passed'))
    assert runner.main(['--case','all'])==0
    result=json.loads((tmp_path/'report.json').read_text())
    assert result['mode']=='offline_mock'
    assert all(result[k] is False for k in ('broker_acceptance','reception_run','execution_enabled','real_enabled'))
    assert [r['case'] for r in result['results']]==['2','3','4']
