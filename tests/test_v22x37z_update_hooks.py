"""v22x37z: hooks do update com primitivas FALSAS (nenhum processo, rede
ou Windows real). Prova a logica: janela, sentinela proprio HALT_SISTEMA do
update, motor nunca forcado, abort sem trocar nada, religar, STOP_DONO
(PARAR do dono) nunca criado/removido/alterado, ativo antes = ativo depois.
Nao provado aqui: CIM/taskkill/Start real, rota do painel viva, M15."""
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pytest

D = Path(__file__).resolve().parents[1] / 'installer'
sys.path.insert(0, str(D))


def _load(nome):
    spec = importlib.util.spec_from_file_location(nome, D / (nome + '.py'))
    m = importlib.util.module_from_spec(spec)
    sys.modules[nome] = m
    spec.loader.exec_module(m)
    return m


UI = _load('update_inplace')
H = _load('update_hooks')


class Mundo:
    """Relogio, processos, contratos e rota do painel simulados."""

    def __init__(self, work, t=1_000_000 + 300):
        self.t = t
        self.work = work
        self.contratos = 0
        self.api_exposicao = False
        self.procs = {1: ('python.exe', 'launcher_demo_continuo.py'),
                      2: ('python.exe', 'relay_demo_continuo.py'),
                      3: ('python.exe', 'painel_readonly_main'),
                      4: ('powershell.exe', 'omni-tray.ps1')}
        self.motor_sai_apos_stop = True
        self.opera = None
        self.mortos = []
        self.subiu = 0
        self.api_status = 200
        self.segura = False

    def agora(self):
        return self.t

    def sleep(self, s):
        self.t += s

    def contratos_db(self, db):
        return self.contratos

    def http(self, metodo, url, timeout=5):
        assert '/forex/stop' not in url and '/forex/resume' not in url, \
            'updater nao usa as rotas de STOP_DONO'
        if url.endswith('/api/forex/relay/status'):
            return 200, json.dumps({'contrato_aberto': (
                {'contract_id': 1} if self.api_exposicao else None)}).encode()
        raise AssertionError(url)

    def processos(self, inst):
        if (self.work / 'HALT_SISTEMA').exists() and self.motor_sai_apos_stop:
            self.procs.pop(1, None)
        return [(pid, n, c) for pid, (n, c) in self.procs.items()]

    def encerra(self, pid):
        assert 'launcher' not in self.procs.get(pid, ('', ''))[1], \
            'motor nunca e forcado'
        self.mortos.append(pid)
        if not self.segura:
            self.procs.pop(pid, None)

    def sobe(self, inst):
        self.subiu += 1
        # o motor so opera se nenhuma sentinela de parada existir
        self.opera = not any((self.work / n).exists()
                             for n in ('STOP_DONO', 'STOP', 'HALT_SISTEMA'))

    def smoke(self, inst):
        return True

    def prims(self):
        return H.Prims(contratos_db=self.contratos_db, http=self.http,
                       processos=self.processos, encerra=self.encerra,
                       sobe=self.sobe, smoke=self.smoke, sleep=self.sleep,
                       agora=self.agora)


def _hooks(tmp_path, mundo, **op):
    work = tmp_path / 'work'
    work.mkdir(exist_ok=True)
    mundo.work = work
    opc = H.Opcoes(**op)
    return H.Hooks(work, tmp_path / 'data' / 'omni.db', prims=mundo.prims(),
                   opcoes=opc, log=lambda m: None)


def test_parada_ok_na_ordem_certa(tmp_path):
    m = Mundo(tmp_path / 'work')
    (tmp_path / 'work').mkdir()
    h = _hooks(tmp_path, m)
    h.parar(str(tmp_path))
    assert (tmp_path / 'work' / 'HALT_SISTEMA').exists()
    assert not (tmp_path / 'work' / 'STOP_DONO').exists()
    assert m.procs == {}
    assert m.mortos[0] == 4  # tray primeiro
    assert 1 not in m.mortos  # motor saiu sozinho
    assert h.criei_halt is True


def test_espera_janela_ate_liquidar(tmp_path):
    m = Mundo(tmp_path / 'work')
    m.contratos = 1
    h = _hooks(tmp_path, m, poll_s=5.0, janela_timeout_s=100.0)
    orig = m.sleep

    def sleep(s):
        orig(s)
        if m.t > 1_000_000 + 330:
            m.contratos = 0
    m.sleep = sleep
    m.prims = lambda: H.Prims(contratos_db=m.contratos_db, http=m.http,
                              processos=m.processos, encerra=m.encerra,
                              sobe=m.sobe, smoke=m.smoke, sleep=sleep,
                              agora=m.agora)
    h.p = m.prims()
    h.parar(str(tmp_path))
    assert h.criei_halt is True and m.t > 1_000_000 + 330


def test_janela_nao_vem_aborta_sem_parar_nada(tmp_path):
    m = Mundo(tmp_path / 'work')
    m.contratos = 1
    h = _hooks(tmp_path, m, janela_timeout_s=30.0)
    with pytest.raises(H.HookError):
        h.parar(str(tmp_path))
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists()
    assert m.mortos == [] and 1 in m.procs


def test_api_diz_exposicao_mesmo_com_banco_zerado_nao_para(tmp_path):
    m = Mundo(tmp_path / 'work')
    m.api_exposicao = True
    h = _hooks(tmp_path, m, janela_timeout_s=20.0)
    with pytest.raises(H.HookError):
        h.parar(str(tmp_path))
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists()


def test_banco_ilegivel_falha_fechada(tmp_path):
    m = Mundo(tmp_path / 'work')
    m.contratos = None
    h = _hooks(tmp_path, m, janela_timeout_s=20.0)
    with pytest.raises(H.HookError):
        h.parar(str(tmp_path))
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists()


def test_perto_da_borda_espera(tmp_path):
    m = Mundo(tmp_path / 'work', t=1_000_000 + 780)  # 20s antes da borda
    h = _hooks(tmp_path, m, janela_timeout_s=10.0)
    with pytest.raises(H.HookError):
        h.parar(str(tmp_path))
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists()


def test_motor_que_nao_sai_aborta_sem_forcar(tmp_path):
    m = Mundo(tmp_path / 'work')
    m.motor_sai_apos_stop = False
    h = _hooks(tmp_path, m, motor_timeout_s=30.0)
    with pytest.raises(H.HookError, match='motor_nao_saiu'):
        h.parar(str(tmp_path))
    assert m.mortos == [] and 1 in m.procs


def test_exposicao_aparece_depois_da_parada_nao_encerra_nada(tmp_path):
    m = Mundo(tmp_path / 'work')
    orig = m.processos

    def processos(inst):
        r = orig(inst)
        if (m.work / 'HALT_SISTEMA').exists():
            m.contratos = 1  # contrato aparece depois do sentinela
        return r
    m.processos = processos
    h = _hooks(tmp_path, m)
    h.p = m.prims()
    with pytest.raises(H.HookError, match='exposicao_apos_parada'):
        h.parar(str(tmp_path))
    assert m.mortos == []


def test_processo_que_segura_app_aborta(tmp_path):
    m = Mundo(tmp_path / 'work')
    m.segura = True
    h = _hooks(tmp_path, m, pos_timeout_s=20.0)
    with pytest.raises(H.HookError, match='processos_seguram_app'):
        h.parar(str(tmp_path))


def test_stop_dono_ativo_antes_continua_ativo_e_motor_nao_opera(tmp_path):
    m = Mundo(tmp_path / 'work')
    (tmp_path / 'work').mkdir()
    sf = tmp_path / 'work' / 'STOP_DONO'
    sf.write_text('do dono')
    m.procs.pop(1)  # com o STOP do dono o motor ja tinha parado
    h = _hooks(tmp_path, m)
    h.parar(str(tmp_path))
    assert h.criei_halt is True  # meu sentinela convive com o dele
    h.iniciar(str(tmp_path))
    assert sf.read_text() == 'do dono'  # intocado
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists()  # so o meu saiu
    assert m.subiu == 1 and m.opera is False  # motor NAO volta sozinho


def test_stop_dono_inativo_motor_volta_a_operar_apos_update(tmp_path):
    m = Mundo(tmp_path / 'work')
    h = _hooks(tmp_path, m)
    h.parar(str(tmp_path))
    h.iniciar(str(tmp_path))
    assert not (tmp_path / 'work' / 'STOP_DONO').exists()  # nunca criado
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists()
    assert m.subiu == 1 and m.opera is True


def test_halt_alheio_nao_e_sobrescrito_nem_removido(tmp_path):
    m = Mundo(tmp_path / 'work')
    (tmp_path / 'work').mkdir()
    halt = tmp_path / 'work' / 'HALT_SISTEMA'
    halt.write_text('{"motivo": "halt_real"}')
    m.procs.pop(1)
    h = _hooks(tmp_path, m)
    h.parar(str(tmp_path))
    assert h.criei_halt is False
    h.iniciar(str(tmp_path))
    assert halt.read_text() == '{"motivo": "halt_real"}'
    assert m.opera is False


def test_so_remove_halt_se_for_o_meu_nonce(tmp_path):
    m = Mundo(tmp_path / 'work')
    h = _hooks(tmp_path, m)
    h.parar(str(tmp_path))
    halt = tmp_path / 'work' / 'HALT_SISTEMA'
    halt.write_text('{"motivo": "update_in_place", "nonce": "outro"}')
    h.iniciar(str(tmp_path))
    assert halt.exists()  # nonce diferente: nao e meu


def test_stop_dono_criado_durante_o_update_fica(tmp_path):
    m = Mundo(tmp_path / 'work')
    h = _hooks(tmp_path, m)
    h.parar(str(tmp_path))
    (tmp_path / 'work' / 'STOP_DONO').write_text('clicou agora')
    h.iniciar(str(tmp_path))
    assert (tmp_path / 'work' / 'STOP_DONO').read_text() == 'clicou agora'
    assert m.opera is False


def test_banco_real_sqlite_conta_abertos(tmp_path):
    db = tmp_path / 'omni.db'
    assert H.contratos_abertos_db(db) == 0  # ainda nao existe
    c = sqlite3.connect(db)
    c.execute('CREATE TABLE order_intents (id INTEGER, state TEXT)')
    c.executemany('INSERT INTO order_intents VALUES (?,?)',
                  [(1, 'settled'), (2, 'bought'), (3, 'bought_unrecorded')])
    c.commit()
    c.close()
    assert H.contratos_abertos_db(db) == 2
    (tmp_path / 'ruim.db').write_bytes(b'nao e sqlite')
    assert H.contratos_abertos_db(tmp_path / 'ruim.db') is None


def test_fluxo_completo_com_update_inplace_e_rollback_religa(tmp_path):
    sys.path.insert(0, str(Path(__file__).parent))
    import test_v22x37z_update_inplace as T
    inst, stg = T._cenario(tmp_path)
    m = Mundo(inst / 'work')
    h = _hooks(inst, m)
    app0 = UI.hash_arvore(inst / 'app')
    r = UI.aplica_update(inst, stg, parar=h.parar, iniciar=h.iniciar,
                         smoke=lambda d: False, log=lambda s: None)
    assert r['status'] == 'rollback'
    assert UI.hash_arvore(inst / 'app') == app0
    assert m.subiu == 1 and m.opera is True
    assert not (inst / 'work' / 'HALT_SISTEMA').exists()


def test_parada_falha_religa_e_nao_troca(tmp_path):
    sys.path.insert(0, str(Path(__file__).parent))
    import test_v22x37z_update_inplace as T
    inst, stg = T._cenario(tmp_path)
    m = Mundo(inst / 'work')
    m.motor_sai_apos_stop = False
    h = _hooks(inst, m, motor_timeout_s=10.0)
    app0 = UI.hash_arvore(inst / 'app')
    with pytest.raises(UI.UpdateError):
        UI.aplica_update(inst, stg, parar=h.parar, iniciar=h.iniciar,
                         smoke=lambda d: True, log=lambda s: None)
    assert UI.hash_arvore(inst / 'app') == app0
    assert m.subiu == 1 and m.opera is True
    assert not (inst / 'update-backups').exists()
    assert not (inst / 'work' / 'HALT_SISTEMA').exists()


def test_registra_atualizado_grava_so_em_work(tmp_path):
    m = Mundo(tmp_path / 'work')
    h = _hooks(tmp_path, m)
    h.registra_atualizado('1.0.1', 'b' * 40)
    d = json.loads((tmp_path / 'work' / 'update-status.json').read_text())
    assert d['versao'] == '1.0.1' and d['status'] == 'atualizado'


def test_smoke_script_compila_e_sem_aspas_problematicas():
    compile(H.SMOKE_PY, 'smoke', 'exec')
    assert 'SMOKE_OK' in H.SMOKE_PY and '-B' not in H.SMOKE_PY.split('\n')[0]
