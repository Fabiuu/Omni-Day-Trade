"""Trava a trava de ativos vetados: o .lst dos baselines nao vira ponto cego.

Os baselines do guard de nodeids usam .lst porque um nodeid de teste que
AFIRMA a ausencia de um ativo vetado (nome com termo vetado no parametro)
reprovaria a varredura de .txt. Aqui:
1. a varredura de ativos vetados continua cobrindo todo tipo de arquivo de
   codigo/config (py, toml, yml, json, md, txt);
2. .lst so existe nos DOIS caminhos exatos dos baselines (nada de .lst
   em outro lugar do repo);
3. esses .lst so podem conter linhas de nodeid (tests/...py::...) ou
   nodeid + TAB + motivo, e comentarios '#': prosa livre/termo vetado escondido
   nao passa.
"""
import re
from pathlib import Path

from tests import test_v22x37zz33_sem_cripto as trava
from tests.helpers.arquivos_rastreados import rastreados

ROOT = Path(__file__).resolve().parents[1]
LST_PERMITIDOS = {'scripts/nodeids_baseline.lst', 'scripts/skips_baseline.lst'}
NODEID = re.compile(r'^tests/[\w/]+\.py::[^\t]+$')


def test_varredura_sem_cripto_cobre_todo_codigo_e_config():
    for ext in ('.py', '.toml', '.yml', '.yaml', '.json', '.md', '.txt'):
        assert ext in trava.EXT, ext
    assert '.lst' not in trava.EXT  # ignorado SO nos 2 caminhos abaixo


def test_lst_so_nos_caminhos_exatos_dos_baselines():
    lst = {r for r in rastreados(ROOT) if r.endswith('.lst')}
    assert lst == LST_PERMITIDOS, lst


def test_baselines_lst_so_tem_nodeid_ou_nodeid_com_motivo():
    for rel in sorted(LST_PERMITIDOS):
        for i, linha in enumerate(
                (ROOT / rel).read_text(encoding='utf-8').splitlines(), 1):
            if not linha.strip() or linha.startswith('#'):
                continue
            nid = linha.split('\t', 1)[0]
            assert NODEID.match(nid), f'{rel}:{i}: linha fora do formato'
