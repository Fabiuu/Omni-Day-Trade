"""Trava a cobertura do seletor sem precisar rodar a suite inteira no teste."""
import runpy
import subprocess
from pathlib import Path
from unittest.mock import Mock

RAIZ = Path(__file__).resolve().parents[1]


def _main(monkeypatch, delta, resultado_rg, *, ci=False, rc_teste=23):
    seletor = runpy.run_path(str(RAIZ / 'scripts/pre_pr_testes_modulos.py'))
    execucao = Mock(side_effect=[
        subprocess.CompletedProcess([], 0, delta, b''), *resultado_rg,
    ])
    suite = Mock(return_value=rc_teste)
    monkeypatch.setattr(subprocess, 'run', execucao)
    monkeypatch.setattr(subprocess, 'call', suite)
    return seletor['main']('origin/main', ci=ci), execucao, suite


def test_busca_nome_curto_e_qualificado_roda_uniao_sem_duplicata(monkeypatch):
    rc, execucao, suite = _main(
        monkeypatch, b'engine/llm/resolver.py\0scripts/wizard.py\0', [
            subprocess.CompletedProcess([], 0,
                b'tests/test_import_relativo.py\0tests/test_patch_string.py\0', b''),
            subprocess.CompletedProcess([], 0,
                b'tests/wizard_test.py\0tests/test_patch_string.py\0tests/helper.py\0', b''),
        ])
    buscas = [x.args[0] for x in execucao.call_args_list[1:]]
    assert buscas[0][-5:] == ['-e', 'resolver', '-e', 'engine.llm.resolver', 'tests/']
    assert buscas[1][-5:] == ['-e', 'wizard', '-e', 'scripts.wizard', 'tests/']
    assert '--no-renames' in execucao.call_args_list[0].args[0]
    assert suite.call_args.args[0][5:] == [
        'tests/test_import_relativo.py', 'tests/test_patch_string.py',
        'tests/wizard_test.py',
    ]
    assert rc == 23


def test_falta_de_testes_para_um_modulo_roda_full(monkeypatch):
    for retorno in [
        subprocess.CompletedProcess([], 1, b'', b''),
        subprocess.CompletedProcess([], 2, b'', b'erro'),
        subprocess.CompletedProcess([], 0, b'tests/helper.py\0', b''),
        subprocess.CompletedProcess([], 0, b'tests/conftest.py\0', b''),
        FileNotFoundError('rg'),
    ]:
        rc, _, suite = _main(monkeypatch, b'engine/a.py\0scripts/b.py\0', [
            subprocess.CompletedProcess([], 0, b'tests/test_a.py\0', b''),
            retorno,
        ])
        assert suite.call_args.args[0] == [
            'bash', 'scripts/run_tests.sh', '-q', '-p', 'no:cacheprovider',
        ]
        assert rc == 23


def test_sem_modulo_python_alterado_nao_duplica_suite(monkeypatch):
    rc, _, suite = _main(monkeypatch, b'scripts/pre_pr.sh\0', [])
    assert rc == 0
    suite.assert_not_called()


def test_modo_ci_encaminha_fallback_a_suite_oficial(monkeypatch, capsys):
    rc, _, suite = _main(monkeypatch, b'engine/a.py\0', [
        subprocess.CompletedProcess([], 1, b'', b''),
    ], ci=True)
    suite.assert_not_called()
    assert rc == 0
    assert 'FULL em suite-completa neste commit' in capsys.readouterr().out


def test_modo_ci_limita_selecao_sem_mascarar_falhas(monkeypatch, capsys):
    achado = [subprocess.CompletedProcess([], 0, b'tests/test_a.py\0', b'')]
    for rc_teste in (1, 124, 137):
        rc, _, suite = _main(monkeypatch, b'engine/a.py\0', achado,
                             ci=True, rc_teste=rc_teste)
        assert suite.call_args.kwargs['env']['RUN_TESTS_TIMEOUT'] == '210'
        assert rc == (1 if rc_teste == 1 else 0)
        assert ('FULL em suite-completa' in capsys.readouterr().out) == (rc_teste != 1)
