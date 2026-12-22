"""Migracao segura de update (bugs 1, 2 e 7): HALT/evidencia legados
arquivados sem apagar, intent orfa reconciliada so com prova DEMO no
boot, setup de usuario antigo migrado sem inventar prova, revisao de
HALT na interface local gated. Sem rede, sem segredo, sem ordem."""
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from engine.ops import migracao_update as mig
from engine.ops.setup_state import SetupState
import scripts.launcher_demo_continuo as launcher


def _halt(work, motivo='terminal_sem_prova'):
    corpo = json.dumps({'motivo': motivo, 'ts': 1}, sort_keys=True)
    (work / 'HALT_SISTEMA').write_text(corpo, encoding='utf-8')
    return corpo


def _db(path, intents=(), orders=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.execute('CREATE TABLE order_intents(state TEXT, contract_id INTEGER)')
    c.execute('CREATE TABLE orders(status TEXT)')
    c.executemany('INSERT INTO order_intents VALUES(?,?)', intents)
    c.executemany('INSERT INTO orders VALUES(?)', [(o,) for o in orders])
    c.commit()
    c.close()
    return path


# --- arquivamento de HALT -------------------------------------------

def test_arquiva_halt_migravel_sem_apagar(tmp_path):
    corpo = _halt(tmp_path)
    (tmp_path / 'HALT_SISTEMA.medicao.json').write_text('{"m":1}')
    halt = mig.ler_halt(tmp_path)
    out = mig.arquivar_halt(
        tmp_path, motivo_esperado='terminal_sem_prova',
        sha256_esperado=halt['sha256'],
        provas=('evidencia_dry_valida', 'audit_limpo'), agora=100)
    assert out is not None
    assert not (tmp_path / 'HALT_SISTEMA').exists()
    destino = Path(out['arquivo'])
    assert (destino / 'HALT_SISTEMA').read_text() == corpo
    assert (destino / 'HALT_SISTEMA.medicao.json').read_text() == '{"m":1}'
    manifesto = json.loads(
        (destino / 'manifesto-migracao.json').read_text())
    assert manifesto['sha256'] == hashlib.sha256(
        corpo.encode()).hexdigest()
    assert manifesto['provas'] == ['evidencia_dry_valida', 'audit_limpo']
    assert manifesto['modo'] == 'DEMO'


@pytest.mark.parametrize('motivo', ['stake_divergente', 'rate_limited',
                                    'rc_manual_review', 'update_in_place'])
def test_halt_fora_da_lista_nao_migra(tmp_path, motivo):
    _halt(tmp_path, motivo)
    assert mig.arquivar_halt(
        tmp_path, motivo_esperado=motivo, provas=('audit_limpo',),
        agora=100) is None
    assert (tmp_path / 'HALT_SISTEMA').exists()


def test_parada_do_dono_bloqueia_e_nunca_e_tocada(tmp_path):
    _halt(tmp_path)
    (tmp_path / 'STOP_DONO').write_text('dono')
    assert mig.arquivar_halt(
        tmp_path, motivo_esperado='terminal_sem_prova',
        provas=('audit_limpo',), agora=100) is None
    assert (tmp_path / 'HALT_SISTEMA').exists()
    assert (tmp_path / 'STOP_DONO').read_text() == 'dono'


def test_hash_divergente_e_sem_prova_nao_arquivam(tmp_path):
    _halt(tmp_path)
    assert mig.arquivar_halt(
        tmp_path, motivo_esperado='terminal_sem_prova',
        sha256_esperado='0' * 64, provas=('audit_limpo',),
        agora=100) is None
    assert mig.arquivar_halt(
        tmp_path, motivo_esperado='terminal_sem_prova', provas=(),
        agora=100) is None
    assert (tmp_path / 'HALT_SISTEMA').exists()


# --- evidencia legada ------------------------------------------------

def test_copia_evidencia_legada_idempotente_sem_apagar(tmp_path):
    ev = tmp_path / 'evidence'
    ev.mkdir()
    man = {'code_hash': 'b' * 40, 'zip_name': 'legado.zip',
           'status': 'dry_ok'}
    (ev / 'dry-evidence.json').write_text(json.dumps(man))
    (ev / 'legado.zip').write_bytes(b'zip-legado')
    work = tmp_path / 'work'
    work.mkdir()
    um = mig.arquivar_copia_evidencia(
        ev / 'dry-evidence.json', work, agora=100)
    dois = mig.arquivar_copia_evidencia(
        ev / 'dry-evidence.json', work, agora=200)
    assert um['novo'] is True and dois['novo'] is False
    assert um['arquivo'] == dois['arquivo']
    destino = Path(um['arquivo'])
    assert json.loads((destino / 'dry-evidence.json').read_text()) == man
    assert (destino / 'legado.zip').read_bytes() == b'zip-legado'
    # original intacto: o gate continua decidindo sobre ele
    assert (ev / 'dry-evidence.json').exists()
    assert (ev / 'legado.zip').exists()


# --- classificacao e reconciliacao de boot ---------------------------

def test_classifica_intent_orfa_reconciliavel(tmp_path):
    k = launcher.classifica_pendencias
    assert k(str(_db(tmp_path / 'a.db', [('intent', None)]))) \
        == 'reconciliavel'
    assert k(str(_db(tmp_path / 'b.db',
                     [('intent', None), ('bought_unrecorded', 9)]))) \
        == 'reconciliavel'
    assert k(str(_db(tmp_path / 'c.db', [('intent', 9)]))) == 'bloqueado'
    assert k(str(_db(tmp_path / 'd.db', [('unknown', None)]))) \
        == 'bloqueado'
    assert k(str(_db(tmp_path / 'e.db', [('intent', None)],
                     orders=('open',)))) == 'bloqueado'


def test_reconcilia_no_boot_usa_perfil_do_instalador(monkeypatch):
    monkeypatch.delenv('ODT_RECONCILIA_NO_BOOT', raising=False)
    monkeypatch.setattr(launcher, '_registra', lambda cfg, rec: None)
    chamadas = []

    class R:
        returncode = 0
        odt_run_id = 'ep-1-a1-l1'

    def spawn(cfg, borda, reconcile=False):
        chamadas.append(reconcile)
        return R()

    cfg = type('C', (), {'db_path': 'x', 'work_root': '.'})()
    ok, motivo = launcher.reconcilia_no_boot(
        cfg, agora=lambda: 100, spawn=spawn,
        status_final=lambda cfg, run_id=None: 'reconcile_only',
        audit_limpo=lambda db: True,
        classifica=lambda db: 'reconciliavel')
    assert (ok, motivo) == (True, None)
    assert chamadas == [True]


class _Cfg:
    def __init__(self, work, db, evidence):
        self.work_root = str(work)
        self.db_path = str(db)
        self.evidence_path = str(evidence)


def test_boot_arquiva_halt_com_evidencia_valida_e_audit_limpo(
        tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, '_registra', lambda cfg, rec: None)
    _halt(tmp_path, 'gate_evidencia')
    cfg = _Cfg(tmp_path, tmp_path / 'd.db', tmp_path / 'ev.json')
    launcher._migracao_halt_legado(
        cfg, agora=lambda: 100,
        valida=lambda cfg: ('dry_evidence_ok', []),
        audit_limpo=lambda db: True, spawn=None, status_final=None)
    assert not (tmp_path / 'HALT_SISTEMA').exists()
    arquivados = list((tmp_path / 'arquivo-migracao').glob('halt-*'))
    assert len(arquivados) == 1
    assert (arquivados[0] / 'HALT_SISTEMA').exists()


def test_boot_sem_evidencia_valida_mantem_halt_e_copia_legado(
        tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, '_registra', lambda cfg, rec: None)
    _halt(tmp_path, 'gate_evidencia')
    ev = tmp_path / 'evidence'
    ev.mkdir()
    (ev / 'dry-evidence.json').write_text(json.dumps(
        {'code_hash': 'b' * 40, 'zip_name': 'l.zip'}))
    (ev / 'l.zip').write_bytes(b'zip')
    cfg = _Cfg(tmp_path, tmp_path / 'd.db', ev / 'dry-evidence.json')
    launcher._migracao_halt_legado(
        cfg, agora=lambda: 100,
        valida=lambda cfg: ('dry_evidence_invalida',
                            ['evidencia_de_outro_commit']),
        audit_limpo=lambda db: True, spawn=None, status_final=None)
    assert (tmp_path / 'HALT_SISTEMA').exists()
    copias = list((tmp_path / 'arquivo-migracao').glob('evidencia-*'))
    assert len(copias) == 1
    assert (copias[0] / 'l.zip').read_bytes() == b'zip'


def test_boot_reconcilia_intent_orfa_antes_de_arquivar(
        tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, '_registra', lambda cfg, rec: None)
    _halt(tmp_path)
    db = _db(tmp_path / 'data' / 'omni.db', [('intent', None)])
    cfg = _Cfg(tmp_path, db, tmp_path / 'ev.json')
    audits = iter([False, True])
    spawns = []

    class R:
        returncode = 0
        odt_run_id = 'ep-1-a1-l1'

    def spawn(cfg, borda, reconcile=False):
        spawns.append(reconcile)
        return R()

    launcher._migracao_halt_legado(
        cfg, agora=lambda: 100,
        valida=lambda cfg: ('dry_evidence_ok', []),
        audit_limpo=lambda db: next(audits), spawn=spawn,
        status_final=lambda cfg, run_id=None: 'reconcile_only')
    assert spawns == [True]
    assert not (tmp_path / 'HALT_SISTEMA').exists()
    manifesto = json.loads(next(
        (tmp_path / 'arquivo-migracao').glob(
            'halt-*/manifesto-migracao.json')).read_text())
    assert 'reconciliacao_boot_demo' in manifesto['provas']


def test_boot_pendencia_sem_prova_mantem_halt(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, '_registra', lambda cfg, rec: None)
    _halt(tmp_path)
    db = _db(tmp_path / 'data' / 'omni.db', [('unknown', None)])
    cfg = _Cfg(tmp_path, db, tmp_path / 'ev.json')
    launcher._migracao_halt_legado(
        cfg, agora=lambda: 100,
        valida=lambda cfg: ('dry_evidence_ok', []),
        audit_limpo=lambda db: False,
        spawn=lambda *a, **k: pytest.fail('spawn nao deveria rodar'),
        status_final=None)
    assert (tmp_path / 'HALT_SISTEMA').exists()


# --- setup legado -----------------------------------------------------

def _setup_legado(tmp_path, *, com_banco=True, termos=True):
    work = tmp_path / 'work'
    work.mkdir()
    prefs = {'concluida': False, 'termos_cboe': termos,
             'retencao_dias': 7, 'chave_legada': 'preservar'}
    (work / 'config-local.json').write_text(json.dumps(prefs))
    if com_banco:
        _db(tmp_path / 'data' / 'omni.db', [('settled', 1)])
    return work


def test_setup_legado_migra_preservando_config(tmp_path):
    work = _setup_legado(tmp_path)
    out = mig.migrar_setup_legado(
        work, token_demo_validado=True, rotulo_ia_resolvido=True,
        agora=100)
    assert out == {'migrado': True, 'motivo': 'setup_legado_migrado'}
    prefs = json.loads((work / 'config-local.json').read_text())
    assert prefs['concluida'] is True
    assert prefs['retencao_dias'] == 7
    assert prefs['chave_legada'] == 'preservar'
    etapas = SetupState(work / 'setup-state.json').status()
    assert etapas['deriv_demo']['status'] == 'ok'
    assert etapas['termos_cboe']['status'] == 'ok'
    # prova nao inventada: backup e chaves seguem pendentes
    assert etapas['backup_recovery']['status'] == 'pendente'
    assert etapas['api_keys']['status'] == 'pendente'
    # idempotente
    assert mig.migrar_setup_legado(
        work, token_demo_validado=True, rotulo_ia_resolvido=True,
        agora=200)['motivo'] == 'ja_concluida'


def test_setup_novo_sem_uso_anterior_nao_migra(tmp_path):
    work = _setup_legado(tmp_path, com_banco=False, termos=False)
    out = mig.migrar_setup_legado(
        work, token_demo_validado=True, rotulo_ia_resolvido=True,
        agora=100)
    assert out['migrado'] is False
    prefs = json.loads((work / 'config-local.json').read_text())
    assert prefs['concluida'] is False


def test_setup_sem_prova_demo_ou_ia_nao_migra(tmp_path):
    work = _setup_legado(tmp_path)
    for kw in ({'token_demo_validado': False, 'rotulo_ia_resolvido': True},
               {'token_demo_validado': True, 'rotulo_ia_resolvido': False}):
        assert mig.migrar_setup_legado(work, agora=100, **kw)['migrado'] \
            is False
    prefs = json.loads((work / 'config-local.json').read_text())
    assert prefs['concluida'] is False


def test_bootstrap_migra_setup_legado(tmp_path):
    from engine.application import omni_app_bootstrap as boot
    (tmp_path / 'app').mkdir()
    (tmp_path / 'evidence').mkdir()
    (tmp_path / 'evidence' / 'dry-evidence.json').write_text('{}')
    (tmp_path / 'COMMIT').write_text('9' * 40)
    work = _setup_legado(tmp_path)
    plano = boot.montar_plano(
        tmp_path, ler=lambda alvo: 'token-fixture',
        validar=lambda token: {'loginid': 'VRTC1234567', 'moeda': 'USD'},
        env={'ODT_CFG_LLM_SERVICE': 'svc',
             'ODT_CFG_LLM_USERNAME': 'nvidia-teste'})
    assert plano['motor']
    prefs = json.loads((work / 'config-local.json').read_text())
    assert prefs['concluida'] is True


# --- revisao de HALT na interface local -------------------------------

@pytest.fixture()
def painel_local(tmp_path, monkeypatch):
    work = tmp_path / 'work'
    work.mkdir()
    db = _db(tmp_path / 'data' / 'omni.db', [('settled', 1)])
    monkeypatch.setenv('OMNIDAYT_FOREX_ROOT', str(work))
    monkeypatch.setenv('OMNIDAYT_DB', str(db))
    monkeypatch.setenv('OMNIDAYT_CONFIG_LOCAL', '1')
    monkeypatch.delenv('OMNIDAYT_PAINEL_ESTATICO_DIR', raising=False)
    from engine.api.painel_readonly import create_app
    return work, db, TestClient(create_app())


def test_revisao_halt_interface_arquiva_com_confirmacao(painel_local):
    work, _db_path, api = painel_local
    corpo = _halt(work)
    rev = api.get('/config/halt/revisao').json()
    assert rev['revisavel'] is True
    assert rev['modo_padrao'] == 'DEMO'
    sem_confirmar = api.post('/config/halt/revisar', json={
        'motivo': rev['motivo'], 'sha256': rev['sha256']})
    assert sem_confirmar.status_code == 422
    assert (work / 'HALT_SISTEMA').exists()
    out = api.post('/config/halt/revisar', json={
        'confirmar': True, 'motivo': rev['motivo'],
        'sha256': rev['sha256']}).json()
    assert out == {'ok': True, 'motivo': 'terminal_sem_prova',
                   'arquivado': True, 'modo_padrao': 'DEMO'}
    assert not (work / 'HALT_SISTEMA').exists()
    arquivado = next((work / 'arquivo-migracao').glob('halt-*/HALT_SISTEMA'))
    assert arquivado.read_text() == corpo


def test_revisao_halt_audit_sujo_recusa(painel_local):
    work, db, api = painel_local
    _halt(work)
    c = sqlite3.connect(db)
    c.execute("INSERT INTO order_intents VALUES('unknown', NULL)")
    c.commit()
    c.close()
    rev = api.get('/config/halt/revisao').json()
    assert rev['revisavel'] is False
    out = api.post('/config/halt/revisar', json={
        'confirmar': True, 'motivo': rev['motivo'],
        'sha256': rev['sha256']}).json()
    assert out == {'ok': False, 'motivo': 'audit_nao_limpo'}
    assert (work / 'HALT_SISTEMA').exists()


def test_revisao_halt_motivo_nao_migravel_recusa(painel_local):
    work, _db_path, api = painel_local
    _halt(work, 'rate_limited')
    rev = api.get('/config/halt/revisao').json()
    assert rev['revisavel'] is False
    out = api.post('/config/halt/revisar', json={
        'confirmar': True, 'motivo': rev['motivo'],
        'sha256': rev['sha256']}).json()
    assert out == {'ok': False, 'motivo': 'halt_nao_migravel'}
    assert (work / 'HALT_SISTEMA').exists()


def test_setup_copia_evidencia_antes_de_sobrescrever():
    iss = (Path(__file__).resolve().parents[1]
           / 'installer' / 'omni_day_trade.iss').read_text(
               encoding='utf-8')
    copia = iss.index('arquivo-migracao\\evidencia-')
    assert 'Copy-Item -LiteralPath' in iss
    assert copia < iss.index("DelTree(Raiz + '\\app'")
    # dados/cofre fora do setup: work e data nunca apagados aqui
    assert "DelTree(Raiz + '\\work'" not in iss
    assert "DelTree(Raiz + '\\data'" not in iss
