"""Pacote 5: nenhuma chamada de desativar/ativar do real_config sem raiz, exceto
as que rodam no stop_server (o main dele fixa OMNI_REAL_CONFIG_ROOT = --work-root).
Cobre .ps1/.cmd/.py (varredura estatica) e o CLI desativar-ao-reiniciar."""
import json
import re
from pathlib import Path

import pytest

from engine.ops import real_config as rc

RAIZ = Path(__file__).resolve().parents[1]
SUP = (RAIZ / 'ops' / 'host' / 'supervisor_producao.ps1').read_text(encoding='utf-8-sig')
# o stop_server so roda depois do main que seta a env da raiz (testado em
# test_real_config_raiz_producao_launcher_stop.py)
PERMITIDOS_SEM_RAIZ = {'engine/application/forex_demo_stop_server.py'}


def _arquivos(globs):
    for g in globs:
        for p in RAIZ.rglob(g):
            rel = p.relative_to(RAIZ).as_posix()
            if rel.startswith(('tests/', 'web/node_modules', '.git/')) or '__pycache__' in rel:
                continue
            yield rel, p


def test_supervisor_passa_work_root_na_chamada_do_cli():
    i = SUP.index("'desativar-ao-reiniciar' '--work-root' $realRoot")
    assert 'param(' in SUP and '[string]$WorkRoot' in SUP
    assert 'WorkRoot = $WorkRoot' in SUP
    assert '$env:ODT_WORK_ROOT' in SUP[:i]          # fallback declarado
    assert i < SUP.index('New-TrialDir', SUP.index('function Invoke-SupervisorProducao'))


def test_todo_cli_real_config_em_ps1_cmd_tem_work_root_ou_fallback_env():
    achou = 0
    for rel, p in _arquivos(['*.ps1', '*.cmd', '*.bat']):
        txt = p.read_text(encoding='utf-8-sig', errors='ignore')
        for m in re.finditer(r"engine\.ops\.real_config", txt):
            achou += 1
            janela = txt[max(0, m.start() - 400):m.end() + 300]
            assert ('--work-root' in janela or 'ODT_WORK_ROOT' in janela), rel
    assert achou >= 1


def test_chamadas_python_sem_raiz_so_nos_permitidos():
    ruins = []
    for rel, p in _arquivos(['*.py']):
        if rel == 'engine/ops/real_config.py':
            continue
        for n, linha in enumerate(p.read_text(encoding='utf-8', errors='ignore').splitlines(), 1):
            if re.search(r'real_config\.(desativar|ativar|registrar_clique|nova_sessao)\(\s*(\)|[^)]*\))', linha):
                args = linha.split('(', 1)[1]
                tem_raiz = ('root=' in args or 'work_root' in args or '_wr' in args
                            or '_work_root' in args or args.strip().startswith('_wr'))
                if not tem_raiz and rel not in PERMITIDOS_SEM_RAIZ:
                    ruins.append('%s:%d' % (rel, n))
    assert ruins == []


def test_cli_com_work_root_grava_na_raiz_e_sem_raiz_falha(tmp_path, monkeypatch):
    monkeypatch.delenv('OMNI_REAL_CONFIG_ROOT', raising=False)
    monkeypatch.delenv('ODT_WORK_ROOT', raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(rc.RaizRealAusente):
        rc.main(['desativar-ao-reiniciar'])
    work = tmp_path / 'w'
    work.mkdir()
    rc.ativar(10.0, 50.0, 'pin-x', root=work)
    assert rc.main(['desativar-ao-reiniciar', '--work-root', str(work)]) == 0
    assert json.loads((work / 'config' / 'real.json').read_text())['real_ativo'] is False
    assert [p.name for p in tmp_path.iterdir()] == ['w']
