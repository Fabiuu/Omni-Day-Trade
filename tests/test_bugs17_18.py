# Bugs 17 e 18 (pos v1.1.2):
# 17: migracao de evidencia legada nao era automatica - a copia para
#     work/arquivo-migracao preservava o legado, mas o gerador da
#     evidencia do commit/conta atuais nao tinha chamador; update por
#     cima caia em HALT gate_evidencia ate rodar script na mao.
# 18: bandeja nao respawnava o motor - subia motor/relay uma vez e
#     nunca vigiava; motor morto (crash, HALT, Retomar) ficava morto
#     com a bandeja viva.
# Sem rede, sem segredo, sem ordem; bandeja provada por leitura
# estatica (padrao dos testes de bandeja existentes).
import hashlib
import json
import pathlib

from engine.application import omni_app_bootstrap as boot
from engine.ops import migracao_update as mig
from scripts import gerar_evidencia_dry_instalado as gerador

RAIZ = pathlib.Path(__file__).resolve().parents[1]
TRAY = (RAIZ / 'ops' / 'painel' / 'omni-tray.ps1').read_text(
    encoding='ascii')
COMMIT = '9' * 40
TOKEN = 'token-fixture-bugs1718'


def _evidencia_valida(ev_dir, commit=COMMIT):
    ev_dir.mkdir(parents=True, exist_ok=True)
    zip_bytes = b'zip-evidencia-fixture'
    (ev_dir / 'ensaio1-evidencia.zip').write_bytes(zip_bytes)
    man = {'schema': 'ensaio1-dry-evidence/v1', 'status': 'dry_ok',
           'checker_rc': 0, 'code_hash': commit, 'trial_id': 'trial-1',
           'symbol': 'frxEURUSD', 'zip_name': 'ensaio1-evidencia.zip',
           'zip_sha256': hashlib.sha256(zip_bytes).hexdigest()}
    (ev_dir / 'dry-evidence.json').write_text(json.dumps(man))
    return ev_dir / 'dry-evidence.json'


# --- bug 17: pre-checagem -------------------------------------------

def test_evidencia_atual_nao_precisa_migrar(tmp_path):
    ev = _evidencia_valida(tmp_path / 'evidence')
    assert mig.evidencia_precisa_migracao(ev, COMMIT) == []


def test_evidencia_legada_precisa_migrar(tmp_path):
    ev_dir = tmp_path / 'evidence'
    ev_dir.mkdir()
    # legado classico do update: outro commit, sem zip/sha/simbolo
    (ev_dir / 'dry-evidence.json').write_text(json.dumps(
        {'code_hash': 'b' * 40, 'status': 'dry_ok'}))
    motivos = mig.evidencia_precisa_migracao(
        ev_dir / 'dry-evidence.json', COMMIT)
    assert 'evidencia_de_outro_commit' in motivos
    assert 'evidencia_zip_nome' in motivos
    assert 'evidencia_sem_sha' in motivos
    assert 'evidencia_sem_simbolo_forex' in motivos


def test_evidencia_ausente_e_adulterada_precisam_migrar(tmp_path):
    assert mig.evidencia_precisa_migracao(
        tmp_path / 'evidence' / 'dry-evidence.json', COMMIT) == [
        'evidencia_ausente']
    ev = _evidencia_valida(tmp_path / 'evidence')
    (tmp_path / 'evidence' / 'ensaio1-evidencia.zip').write_bytes(
        b'adulterado')
    assert mig.evidencia_precisa_migracao(ev, COMMIT) == [
        'evidencia_adulterada']


def test_equivalencia_versionada_dispensa_migracao(tmp_path):
    app = tmp_path / 'app'
    (app / 'ops').mkdir(parents=True)
    outro = 'a' * 40
    (app / 'ops' / 'equivalencia-evidencia.json').write_text(json.dumps(
        {'evidencia_commit': outro,
         'arquivos': ['scripts/launcher_demo_continuo.py',
                      'tests/test_x.py']}))
    equiv = mig.commit_equivalente_evidencia(app)
    assert equiv == outro
    ev = _evidencia_valida(tmp_path / 'evidence', commit=outro)
    assert mig.evidencia_precisa_migracao(
        ev, COMMIT, commit_equivalente=equiv) == []
    # arquivo fora da lista fechada = sem equivalencia (fail-closed)
    (app / 'ops' / 'equivalencia-evidencia.json').write_text(json.dumps(
        {'evidencia_commit': outro,
         'arquivos': ['scripts/aceite_1_live_demo.py']}))
    assert mig.commit_equivalente_evidencia(app) is None
    assert mig.evidencia_precisa_migracao(ev, COMMIT) == [
        'evidencia_de_outro_commit']


# --- bug 17: plano do bootstrap dispara a migracao -------------------

def _instalacao(tmp_path):
    (tmp_path / 'app' / 'scripts').mkdir(parents=True)
    (tmp_path / 'app' / 'ops' / 'painel').mkdir(parents=True)
    (tmp_path / 'work').mkdir()
    (tmp_path / 'data').mkdir()
    (tmp_path / 'COMMIT').write_text(COMMIT)
    return tmp_path


def _plano(tmp_path):
    return boot.montar_plano(
        tmp_path, ler=lambda alvo: TOKEN,
        validar=lambda token: {'loginid': 'VRTC1234567', 'moeda': 'USD'},
        env={'ODT_CFG_LLM_SERVICE': 'svc',
             'ODT_CFG_LLM_USERNAME': 'nvidia-teste'})


def test_plano_com_legado_pede_migracao_e_arquiva_copia(tmp_path):
    _instalacao(tmp_path)
    ev = tmp_path / 'evidence'
    ev.mkdir()
    (ev / 'dry-evidence.json').write_text(json.dumps(
        {'code_hash': 'b' * 40, 'zip_name': 'legado.zip'}))
    (ev / 'legado.zip').write_bytes(b'zip-legado')
    plano = _plano(tmp_path)
    migracao = plano['evidencia_migracao']
    assert migracao['precisa'] is True
    assert 'evidencia_de_outro_commit' in migracao['motivos']
    assert migracao['comando'][1].endswith(
        'gerar_evidencia_dry_instalado.py')
    assert migracao['comando'][-2:] == ['--install-dir', str(tmp_path)]
    assert TOKEN not in json.dumps(plano)
    # legado preservado em copia, original intacto ate o gerador
    copias = list((tmp_path / 'work' / 'arquivo-migracao').glob(
        'evidencia-*/legado.zip'))
    assert len(copias) == 1
    assert (ev / 'dry-evidence.json').exists()


def test_plano_sem_evidencia_pede_migracao_sem_erro_terminal(tmp_path):
    _instalacao(tmp_path)
    plano = _plano(tmp_path)
    assert plano['evidencia_migracao']['precisa'] is True
    assert plano['evidencia_migracao']['motivos'] == ['evidencia_ausente']
    assert plano['motor']  # plano sai; quem segura o motor e a bandeja


def test_plano_com_evidencia_atual_nao_migra(tmp_path):
    _instalacao(tmp_path)
    _evidencia_valida(tmp_path / 'evidence')
    plano = _plano(tmp_path)
    assert plano['evidencia_migracao'] == {
        'precisa': False, 'motivos': [],
        'comando': plano['evidencia_migracao']['comando']}


# --- bug 17: gerador com lock e status -------------------------------

def test_gerador_recusa_segunda_migracao_simultanea(tmp_path, capsys):
    from engine.ops.durable_json import OwnerLease
    (tmp_path / 'work').mkdir()
    lease = OwnerLease(
        tmp_path / 'work' / 'migracao-evidencia.json').acquire()
    try:
        rc = gerador.main(['--install-dir', str(tmp_path)])
    finally:
        lease.release()
    assert rc == 3
    assert json.loads(capsys.readouterr().out) == {
        'status': 'migracao_ja_rodando'}
    # quem nao tem o lock nao sobrescreve o status de quem roda
    assert not (tmp_path / 'work' / 'migracao-evidencia.json').exists()


def test_status_da_migracao_sem_segredo(tmp_path):
    (tmp_path / 'COMMIT').write_text(COMMIT)
    gerador._grava_status(tmp_path, 'rodando', None)
    doc = json.loads(
        (tmp_path / 'work' / 'migracao-evidencia.json').read_text())
    assert doc['status'] == 'rodando' and doc['commit'] == COMMIT
    assert doc['modo'] == 'DEMO' and TOKEN not in json.dumps(doc)


# --- bugs 17/18: bandeja ----------------------------------------------

def test_bandeja_migra_evidencia_antes_do_motor():
    i = TRAY.index('function Start-OmniMotor')
    bloco = TRAY[i:TRAY.index('function Start-OmniPainel', i)]
    assert 'evidencia_migracao.precisa' in bloco
    assert 'Start-MigracaoEvidencia $plano.evidencia_migracao.comando' \
        in bloco
    # migracao decide ANTES de spawnar o motor
    assert bloco.index('evidencia_migracao.precisa') < bloco.index(
        '$script:procMotor=Start-OmniFilho')
    # relay sobe durante a migracao (painel vivo), motor espera
    assert bloco.index('Start-OmniRelay $plano') < bloco.index(
        'Start-MigracaoEvidencia')
    # terminou a migracao com rc 0, o watchdog sobe o motor sozinho
    j = TRAY.index('function Vigiar-Motor')
    vigia = TRAY[j:TRAY.index('$timerMotor=', j)]
    assert '$rcMigracao -eq 0' in vigia
    assert 'Prova DEMO atualizada' in vigia
    # falha agenda retry com backoff (bug 37), lock confere em 1 min
    assert 'migracaoTentativas' in vigia and 'AddMinutes(1)' in vigia
    # balao inicial explica a migracao automatica
    assert 'Atualizando a prova DEMO' in TRAY


def test_bandeja_respawna_motor_morto_com_backoff():
    assert '$timerMotor.Interval=15000' in TRAY
    assert '$timerMotor.Start()' in TRAY
    j = TRAY.index('function Vigiar-Motor')
    vigia = TRAY[j:TRAY.index('$timerMotor=', j)]
    # so respawna o que morreu; vivo dos dois = nada a fazer
    assert 'Test-ProcVivo $script:procMotor' in vigia
    assert 'Test-ProcVivo $script:procRelay' in vigia
    # backoff 15 s dobrando ate 5 min, sem loop apertado
    assert '$espera=15' in vigia
    assert '[Math]::Min(300,$espera*2)' in vigia
    assert '$script:proximoRespawn' in vigia
    assert 'Start-OmniMotor' in vigia
    # Sair desliga o watchdog antes de matar os filhos
    assert '$script:saindo=$true' in TRAY
    assert 'if($script:saindo){return}' in vigia


def test_respawn_respeita_dono_e_halt():
    j = TRAY.index('function Vigiar-Motor')
    vigia = TRAY[j:TRAY.index('$timerMotor=', j)]
    # STOP/STOP_DONO: nunca respawna contra o dono
    assert "'STOP_DONO'" in vigia and "'STOP'" in vigia
    assert vigia.index('STOP_DONO') < vigia.index(
        '$script:respawnTentativas++')
    # HALT fora da lista migravel: avisa 1x e nao entra em loop
    assert "'terminal_sem_prova','gate_evidencia'," \
        "'intents_manual_review'" in vigia
    assert 'nao vou reiniciar em loop' in vigia
    # HALT migravel: no maximo 2 tentativas por HALT
    assert '$script:haltTentativas -ge 2' in vigia
    # gate_evidencia persistente forca evidencia nova (gate profundo)
    assert 'gerar_evidencia_dry_instalado.py' in vigia
    # Retomar religa o motor morto, nao so remove o STOP_DONO
    k = TRAY.index('function Retomar')
    retomar = TRAY[k:TRAY.index('function Parar-Filhos', k)]
    assert 'Start-OmniMotor' in retomar
    assert retomar.index('/api/forex/resume') < retomar.index(
        'Start-OmniMotor')
