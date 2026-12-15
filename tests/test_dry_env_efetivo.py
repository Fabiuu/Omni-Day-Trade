"""Paridade: o env do wrapper do DRY e o env que o launcher monta."""
import ast
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import dry_env_efetivo as de  # noqa: E402

LAUNCHER = ROOT / 'scripts' / 'launcher_demo_continuo.py'
BASE = {'PATH': os.environ.get('PATH', ''), 'ODT_CFG_PIN': 'x'}


def _constantes_spawn():
    """env['ODT_X'] = 'lit' dentro de _spawn_default (leitura por AST)."""
    arv = ast.parse(LAUNCHER.read_text(encoding='utf-8'))
    out = {}
    for fn in ast.walk(arv):
        if isinstance(fn, ast.FunctionDef) and fn.name == '_spawn_default':
            for n in ast.walk(fn):
                if (isinstance(n, ast.Assign)
                        and isinstance(n.targets[0], ast.Subscript)
                        and getattr(n.targets[0].value, 'id', '') == 'env'
                        and isinstance(n.value, ast.Constant)):
                    out[n.targets[0].slice.value] = n.value.value
    return out


def test_env_do_wrapper_traz_perfil_pool_e_linhas_do_spawn(tmp_path):
    env = de.env_do_launcher(ROOT, tmp_path, dict(BASE))
    mod = de.importa_launcher(ROOT)
    for k, v in mod._PERFIL_ENV_FIXA.items():
        assert env[k] == v
    for k, v in mod._PERFIL_ENV_POOL_LLM.items():
        assert env[k] == v
    consts = _constantes_spawn()
    assert consts, 'nenhuma atribuicao env[...] achada: parser quebrou'
    assert 'ODT_DEBATE_GROQ_PRIMEIRO' in consts
    for k, v in consts.items():
        assert env[k] == v
    assert env['ODT_FOREX_NEWS_DB'].startswith(str(tmp_path))
    assert 'ODT_RUN_ID' in env


def test_lista_efetiva_segredo_so_como_definida(tmp_path):
    base = dict(BASE, ODT_CFG_SERVICE='s', ODT_CFG_USERNAME='u',
                AI_API_KEY_GROQ='SEGREDOGROQ123', ODT_ALGO_TOKEN='SEGREDOTOK1',
                ODT_CFG_VAZIA='')
    env = de.env_do_launcher(ROOT, tmp_path, base)
    lista = de.lista_efetiva(env)
    for k, v in lista.items():
        if re.search(r'(PIN|PASS|SECRET|TOKEN|KEY|CFG_)', k, re.I):
            assert v in ('definida', 'vazia', 'ausente'), k
    assert lista['ODT_CFG_PIN'] == 'definida'
    assert lista['AI_API_KEY_GROQ'] == 'definida'
    assert lista['ODT_CFG_VAZIA'] == 'vazia'
    assert 'SEGREDOGROQ123' not in repr(lista) and 'SEGREDOTOK1' not in repr(lista)
    # configuracao aparece com valor
    assert lista['ODT_DEBATE_GROQ_PRIMEIRO'] == '1'
    assert lista['ODT_APRENDIZADO_LLM'] == '1'
    assert 'AI_LLM_USERNAMES_GEMINI' in lista and lista['AI_LLM_USERNAMES_GEMINI'] != 'definida'
    assert list(lista) == sorted(lista)


def test_captura_nao_lanca_processo_nem_deixa_env_vazar(tmp_path):
    antes = dict(os.environ)
    de.env_do_launcher(ROOT, tmp_path, dict(BASE))
    assert dict(os.environ) == antes


def test_main_grava_lista_antes_de_chamar_o_controlador(tmp_path):
    out = tmp_path / 'lista.json'
    rc = de.main(['--launcher-root', str(ROOT), '--work-root', str(tmp_path),
                  '--lista-out', str(out), '--', sys.executable, '-c',
                  'import os,sys; sys.exit(0 if '
                  'os.environ.get("ODT_DEBATE_GROQ_PRIMEIRO")=="1" and '
                  '"ODT_RUN_ID" not in os.environ else 3)',
                  '-UniversoForexCompleto'])
    assert rc == 0 and out.exists()
    assert '"ODT_SINTESE_RAPIDA_PRIMEIRO": "1"' in out.read_text()


def test_cmd_recusa_r100_synthetic_e_exige_universo_forex_25():
    import pytest
    ok = ['powershell', '-File', 'c.ps1', '-UniversoForexCompleto']
    de.valida_cmd_sem_sintetico(ok)
    de.valida_cmd_sem_sintetico(['x', '--universo-forex-25'])
    for ruim in (ok + ['-Symbol', 'R_100'], ok + ['-symbol', 'r_100'],
                 ok + ['--synthetic-r100'], ok + ['R100'],
                 ok + ['-Symbol', 'frxEURUSD'], ok + ['-symbols', 'x'],
                 ['powershell', '-File', 'c.ps1'],
                 ['powershell', '-File', 'c.ps1', '-Symbol', 'frxEURUSD']):
        with pytest.raises(SystemExit):
            de.valida_cmd_sem_sintetico(ruim)


def test_main_recusa_antes_de_montar_env_ou_gravar_lista(tmp_path):
    import pytest
    out = tmp_path / 'l.json'
    with pytest.raises(SystemExit):
        de.main(['--launcher-root', str(ROOT), '--work-root', str(tmp_path),
                 '--lista-out', str(out), '--', 'x', '-Symbol', 'R_100'])
    assert not out.exists()


def test_modo_so_env_grava_lista_e_sai_sem_chamar_controlador(tmp_path,
                                                             monkeypatch):
    def _proibido(*a, **k):
        raise AssertionError('controlador chamado no modo so env')
    monkeypatch.setattr(de.subprocess, 'run', _proibido)
    out = tmp_path / 'lista.json'
    rc = de.main(['--launcher-root', str(ROOT), '--work-root', str(tmp_path),
                  '--lista-out', str(out)])
    assert rc == 0 and out.exists()
    import json
    lista = json.loads(out.read_text())
    assert lista['ODT_DEBATE_GROQ_PRIMEIRO'] == '1'
    assert 'ODT_RUN_ID' not in lista
    assert all(v in ('definida', 'vazia', 'ausente') for k, v in lista.items()
               if re.search(r'(PIN|PASS|SECRET|TOKEN|KEY|CFG_)', k, re.I))


def test_pythonioencoding_fixo_e_credenciais_esperadas_ausentes(tmp_path):
    base = {'PATH': os.environ.get('PATH', ''), 'PYTHONIOENCODING': 'cp1252'}
    env = de.env_do_launcher(ROOT, tmp_path, base)
    assert env['PYTHONIOENCODING'] == 'utf-8'
    lista = de.lista_efetiva(env)
    assert lista['PYTHONIOENCODING'] == 'utf-8'
    for k in ('ODT_CFG_SERVICE', 'ODT_CFG_USERNAME', 'ODT_CFG_PIN',
              'ODT_CFG_LLM_SERVICE', 'ODT_CFG_LLM_USERNAME'):
        assert lista[k] == 'ausente'
    # lista identica com e sem PYTHONIOENCODING herdado (SSH x CRD)
    env2 = de.env_do_launcher(ROOT, tmp_path, {'PATH': base['PATH']})
    for e in (env, env2):
        e.pop('ODT_RUN_ID', None)
    assert de.lista_efetiva(env2) == de.lista_efetiva(env)
