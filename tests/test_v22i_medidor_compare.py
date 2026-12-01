# Testes OFFLINE do medidor v22i (scripts/smoke_llm_latencia_v22i.py).
# Transporte FAKE: keyring e engine.agents.team stubados em sys.modules
# (o medidor importa os dois DENTRO das funcoes). Nenhuma chamada de
# rede; nenhum segredo real (a chave do stub e um placeholder fake).
import importlib.util
import json
import os
import subprocess
import sys
import types

import pytest

_SCRIPT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..',
                                       'scripts',
                                       'smoke_llm_latencia_v22i.py'))
_RAIZ = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _carrega_modulo():
    spec = importlib.util.spec_from_file_location('medidor_v22i', _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _KeyringFake:
    def get_password(self, service, username):
        return 'sk-teste-medidor-v22i'  # fixture fake (gitleaks: allow)


class _AgenteFake:
    RATIONALE = 'voto fixture fake'

    def __init__(self, nome, registrados):
        self.name = nome
        self.source_keys = ('indicators', 'specialist_votes',
                            'synthesis_vote', 'close')
        self._registrados = registrados

    async def analyze_direction(self, candidate, contexto):
        self._registrados.append(json.dumps(contexto, sort_keys=True))
        return {'status': 'available', 'direction': 'CALL',
                'confidence': 0.66, 'rationale': self.RATIONALE}


def _instala_stubs(monkeypatch, registrados, chamadas_team):
    kr_mod = types.ModuleType('keyring.backends.Windows')
    kr_mod.WinVaultKeyring = _KeyringFake
    monkeypatch.setitem(sys.modules, 'keyring', types.ModuleType('keyring'))
    monkeypatch.setitem(sys.modules, 'keyring.backends',
                        types.ModuleType('keyring.backends'))
    monkeypatch.setitem(sys.modules, 'keyring.backends.Windows', kr_mod)

    team_mod = types.ModuleType('engine.agents.team')

    def build_team(client, model, **kwargs):
        chamadas_team.append(dict(client=client, model=model,
                                  kwargs=kwargs))
        return [_AgenteFake('synthesis', registrados),
                _AgenteFake('risk_debate', registrados)]

    team_mod.build_team = build_team
    monkeypatch.setitem(sys.modules, 'engine.agents.team', team_mod)


def _roda(monkeypatch, capsys, tmp_path, argv):
    registrados = []
    chamadas_team = []
    _instala_stubs(monkeypatch, registrados, chamadas_team)
    mod = _carrega_modulo()
    log = str(tmp_path / 'saida.log')
    monkeypatch.setattr(sys, 'argv', argv + ['--out-log', log])
    rc = mod.main()
    out = capsys.readouterr().out
    bloco = out[out.index('{'):out.rindex('}') + 1]
    return rc, json.loads(bloco), out, registrados, chamadas_team, log


_ARGV_BASE = ['medidor', '--llm-service', 'svc-fake',
              '--llm-usernames', 'u1,u2', '--models', 'modelo-fake']


def test_compare_tres_niveis_todas_chaves_snapshots_distintos(monkeypatch,
                                                              capsys,
                                                              tmp_path):
    rc, dados, out, registrados, chamadas_team, _ = _roda(
        monkeypatch, capsys, tmp_path, _ARGV_BASE + ['--compare-reasoning'])
    assert rc == 0
    assert dados['smoke'] == 'llm_latencia_v22i_compare'
    assert dados['niveis'] == ['high', 'none', 'medium']
    assert dados['max_tokens'] == 512
    linhas = dados['snapshots']
    # 4 snapshots distintos presentes
    snaps = {l['snapshot'] for l in linhas}
    assert snaps == {'snap-1-alta', 'snap-2-baixa', 'snap-3-neutro',
                     'snap-4-rompimento'}
    # TODAS as chaves medidas (antes: so clients[0])
    assert {l['key_index'] for l in linhas} == {0, 1}
    # 3 niveis x 2 agentes por (snapshot, modelo, chave)
    por_snap = [l for l in linhas if l['snapshot'] == 'snap-1-alta']
    assert {(l['reasoning'], l['agente'], l['key_index'])
            for l in por_snap} == {
        (m, a, k) for m in ('high', 'none', 'medium')
        for a in ('synthesis', 'risk_debate') for k in (0, 1)}
    # max_tokens do runner em TODAS as linhas e clientes
    assert all(l['max_tokens'] == 512 for l in linhas)
    assert chamadas_team, 'build_team nao foi chamado'
    assert all(c['client']._max_tokens == 512 for c in chamadas_team)
    assert {c['client']._reasoning_effort
            for c in chamadas_team} == {'high', 'none', 'medium'}
    # default do compare = 1 rodada por celula
    assert all(len(l['latencias_s']) == 1 for l in linhas)
    # snapshots REALMENTE distintos chegaram ao agente
    assert len(set(registrados)) >= 4
    # votos completos na saida (direcao/confianca/razao por snapshot)
    assert all('rationale' in v for l in linhas for v in l['votos'])
    assert '== snap-1-alta ==' in out


def test_compare_rounds_configuravel(monkeypatch, capsys, tmp_path):
    rc, dados, _, _, _, _ = _roda(
        monkeypatch, capsys, tmp_path,
        _ARGV_BASE + ['--compare-reasoning', '--compare-rounds', '2'])
    assert rc == 0
    assert all(len(l['latencias_s']) == 2 for l in dados['snapshots'])


def test_modo_normal_intacto(monkeypatch, capsys, tmp_path):
    rc, dados, out, _, chamadas_team, _ = _roda(
        monkeypatch, capsys, tmp_path,
        ['medidor', '--llm-service', 'svc-fake', '--llm-username', 'u1',
         '--models', 'modelo-fake', '--rounds', '1'])
    assert rc == 0
    assert dados['smoke'] == 'llm_latencia_v22i'
    assert len(dados['rotas']) == 1
    # modo normal NAO aplica cap de tokens (comportamento legado)
    assert all(c['client']._max_tokens is None for c in chamadas_team)
    assert all(c['client']._reasoning_effort is None
               for c in chamadas_team)


def test_modo_normal_exit_1_quando_rota_falha(monkeypatch, capsys,
                                              tmp_path):
    registrados = []
    chamadas_team = []
    _instala_stubs(monkeypatch, registrados, chamadas_team)
    team_mod = sys.modules['engine.agents.team']

    class _AgenteFalho(_AgenteFake):
        async def analyze_direction(self, candidate, contexto):
            raise TimeoutError('timeout fake')

    team_mod.build_team = lambda client, model, **kw: [
        _AgenteFalho('synthesis', registrados),
        _AgenteFalho('risk_debate', registrados)]
    mod = _carrega_modulo()
    monkeypatch.setattr(sys, 'argv',
                        ['medidor', '--llm-service', 'svc-fake',
                         '--llm-username', 'u1', '--models', 'm1',
                         '--rounds', '1',
                         '--out-log', str(tmp_path / 'saida.log')])
    assert mod.main() == 1
    assert 'ROTAS COM FALHA TOTAL' in capsys.readouterr().out


def test_log_gravado_com_json_parseavel(monkeypatch, capsys, tmp_path):
    # Driver: stdout/stderr gravados em arquivo ANTES do parse — o
    # arquivo tem o JSON mesmo se o console falhar.
    rc, dados, out, _, _, log = _roda(
        monkeypatch, capsys, tmp_path, _ARGV_BASE + ['--compare-reasoning'])
    assert rc == 0
    conteudo = open(log, encoding='utf-8').read()
    bloco = conteudo[conteudo.index('{'):conteudo.rindex('}') + 1]
    assert json.loads(bloco)['smoke'] == 'llm_latencia_v22i_compare'


def test_subprocess_stdout_cp1252_razao_unicode(tmp_path):
    # Bug real do Driver (Windows PS5.1, stdout redirecionado cp1252):
    # razao com U+2011 derrubava o print (UnicodeEncodeError), stdout
    # vazio, rc 1. Agora: rc 0, stdout com JSON parseavel, log UTF-8.
    child = tmp_path / 'child_cp1252.py'
    log = tmp_path / 'saida_sub.log'
    child.write_text(
        "import importlib.util, sys, types\n"
        "kr = types.ModuleType('keyring.backends.Windows')\n"
        "kr.WinVaultKeyring = type('K', (), {\n"
        "    'get_password': lambda self, s, u: 'sk-teste-medidor-v22i'})\n"
        "sys.modules['keyring'] = types.ModuleType('keyring')\n"
        "sys.modules['keyring.backends'] = types.ModuleType('kb')\n"
        "sys.modules['keyring.backends.Windows'] = kr\n"
        "class Ag:\n"
        "    def __init__(self, n):\n"
        "        self.name = n\n"
        "        self.source_keys = ('close',)\n"
        "    async def analyze_direction(self, c, ctx):\n"
        "        return {'status': 'available', 'direction': 'CALL',\n"
        "                'confidence': 0.5,\n"
        "                'rationale': 'razao com hifen inquebravel ‑'}\n"
        "tm = types.ModuleType('engine.agents.team')\n"
        "tm.build_team = lambda client, model, **kw: [Ag('synthesis'),\n"
        "                                             Ag('risk_debate')]\n"
        "sys.modules['engine.agents.team'] = tm\n"
        "spec = importlib.util.spec_from_file_location(\n"
        "    'med', r'%s')\n"
        "m = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(m)\n"
        "sys.argv = ['med', '--llm-service', 's', '--llm-username', 'u',\n"
        "            '--models', 'm1', '--compare-reasoning',\n"
        "            '--out-log', r'%s']\n"
        "sys.exit(m.main())\n" % (_SCRIPT, log), encoding='utf-8')
    env = dict(os.environ, PYTHONIOENCODING='cp1252')
    cp = subprocess.run([sys.executable, str(child)],
                        capture_output=True, env=env, cwd=_RAIZ)
    assert cp.returncode == 0, cp.stderr.decode('utf-8', 'replace')
    out = cp.stdout.decode('utf-8', 'replace')
    assert out.strip(), 'stdout vazio (sintoma do bug do Driver)'
    bloco = out[out.index('{'):out.rindex('}') + 1]
    assert json.loads(bloco)['smoke'] == 'llm_latencia_v22i_compare'
    conteudo_log = log.read_text(encoding='utf-8')
    bloco_log = conteudo_log[conteudo_log.index('{'):
                             conteudo_log.rindex('}') + 1]
    assert json.loads(bloco_log)['smoke'] == 'llm_latencia_v22i_compare'


_RUNNER = os.path.abspath(os.path.join(os.path.dirname(__file__), '..',
                                       'scripts', 'aceite_1_live_demo.py'))


def test_medidor_json_ascii_puro(tmp_path):
    # decisão registrada: ensure_ascii=True (garantia dupla com o UTF-8).
    child = tmp_path / 'child_ascii.py'
    child.write_text(
        "import sys\nsys.path.insert(0, r'%s')\n"
        "sys.argv = ['x', '--help']\n" % _RAIZ, encoding='utf-8')
    # verificacao estatica: os 2 json.dumps usam ensure_ascii=True
    src = open(_SCRIPT, encoding='utf-8').read()
    assert src.count('ensure_ascii=True, indent=1, sort_keys=True') == 2
    assert 'ensure_ascii=False, indent=1' not in src


def test_runner_reconfigura_streams_sob_menos_I_e_cp1252(tmp_path):
    # Driver: launchers com python -I IGNORAM PYTHONUTF8 e
    # PYTHONIOENCODING — so -Xutf8 ou reconfigure explicito resolve.
    # Simula console cp1252 embrulhando o buffer ANTES do helper do
    # runner real; razao com U+2011 + emoji no caminho real.
    child = tmp_path / 'child_runner_utf8.py'
    child.write_text(
        "import io, sys\n"
        "sys.stdout = io.TextIOWrapper(sys.stdout.buffer,\n"
        "                              encoding='cp1252')\n"
        "sys.stderr = io.TextIOWrapper(sys.stderr.buffer,\n"
        "                              encoding='cp1252')\n"
        "sys.path.insert(0, r'%s')\n"
        "import importlib.util\n"
        "spec = importlib.util.spec_from_file_location(\n"
        "    'runner', r'%s')\n"
        "m = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(m)\n"
        "m._reconfigura_streams_utf8()\n"
        "print('razao com hifen ‑ e emoji 🚀')\n"
        "sys.stdout.flush()\n" % (_RAIZ, _RUNNER), encoding='utf-8')
    env = dict(os.environ, PYTHONIOENCODING='cp1252', PYTHONUTF8='0')
    cp = subprocess.run([sys.executable, '-I', str(child)],
                        capture_output=True, env=env)
    assert cp.returncode == 0, cp.stderr.decode('utf-8', 'replace')
    saida = cp.stdout.decode('utf-8')
    assert 'hifen ‑ e emoji 🚀' in saida
