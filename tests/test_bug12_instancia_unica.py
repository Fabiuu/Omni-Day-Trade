# Bug 12: duas pilhas coexistindo (relay/painel antigos orfaos +
# launcher/motor novos), bandeja nao identificavel e instancia unica
# so parcial na PR #596 (mutex da bandeja + foco de janela). Correcao:
# bandeja nova encerra relay/painel orfaos da mesma instalacao e fecha
# janelas da pilha anterior antes de subir a nova; mutex abandonado nao
# derruba a bandeja nova; relay e painel tem posse exclusiva propria;
# launcher do painel nao aceita HTTP do painel antigo como prontidao;
# bandeja mostra nome+versao+modo (tooltip, balao, menu, icone
# versionado); parar-processos re-varre ate nao restar processo.
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]
TRAY = (RAIZ / 'ops' / 'painel' / 'omni-tray.ps1').read_text(
    encoding='ascii')
PARAR = (RAIZ / 'ops' / 'painel' / 'omni-parar-processos.ps1').read_text(
    encoding='utf-8')
INICIAR = (RAIZ / 'ops' / 'painel' / 'iniciar-painel.ps1').read_text(
    encoding='utf-8-sig')


def test_bandeja_nova_encerra_backend_orfao_antes_da_pilha_nova():
    i = TRAY.index('# --- sobe os filhos ---')
    bloco = TRAY[i:TRAY.index('Start-OmniPainel', i)]
    assert 'Parar-BackendOrfao' in bloco
    assert bloco.index('Parar-BackendOrfao') < bloco.index(
        'Start-OmniMotor')
    # janela da pilha anterior fecha antes de abrir a da versao atual
    assert "FecharTodas('Omni Day Trade')" in bloco
    assert bloco.index('FecharTodas') < bloco.index('Start-OmniMotor')
    # identificacao estreita: mesma sessao, pasta da instalacao, papel
    j = TRAY.index('function Get-BackendOrfao')
    f = TRAY[j:TRAY.index('function Parar-BackendOrfao', j)]
    assert '$pr.SessionId -ne $sessao' in f
    assert "relay_demo_continuo.py" in f
    assert "iniciar-painel.ps1" in f
    assert "engine.api.painel_readonly_main" in f
    # motor/runner nunca sao mortos pela bandeja (lock proprio/settlement)
    assert 'launcher_demo_continuo' not in f
    assert 'aceite_1_live_demo' not in f
    # confirma a saida re-varrendo; se restar, avisa (nunca calado)
    k = TRAY.index('function Parar-BackendOrfao')
    g = TRAY[k:TRAY.index('# --- sobe os filhos ---', k)]
    assert g.count('Get-BackendOrfao') >= 2
    assert '$script:orfaoRestou=$true' in g
    assert 'orfaoRestou' in TRAY[TRAY.index('$icone.ContextMenuStrip'):]


def test_mutex_abandonado_nao_derruba_bandeja_nova():
    i = TRAY.index("Mutex($false,'OmniDayTradeTray')")
    bloco = TRAY[i:TRAY.index('$script:filhos', i)]
    assert 'AbandonedMutexException' in bloco
    assert '$mutexAdquirido=$true' in bloco
    # segunda execucao com bandeja viva segue so focando e saindo (#596)
    assert 'Focar-PainelExistente' in bloco
    assert 'exit 0' in bloco
    # Sair libera o mutex (proxima abertura nao nasce abandonada)
    assert '$mutex.ReleaseMutex()' in TRAY


def test_janela_unica_fecha_duplicadas():
    i = TRAY.index('public static bool Focar')
    bloco = TRAY[i:TRAY.index('public static int FecharTodas', i)]
    assert 'PostMessage(h, 0x0010' in bloco  # duplicada fecha (WM_CLOSE)
    assert 'SetForegroundWindow(h)' in bloco  # primeira foca


def test_bandeja_identificavel_nome_versao_modo():
    assert "Join-Path $InstallDir 'VERSION'" in TRAY
    assert "$script:rotuloBandeja=('Omni Day Trade v{0} (DEMO)'" in TRAY
    assert '$icone.Text=$script:rotuloBandeja' in TRAY
    assert '$icone.BalloonTipTitle=$script:rotuloBandeja' in TRAY
    assert '$miCabecalho=$menu.Items.Add($script:rotuloBandeja)' in TRAY
    assert '$miCabecalho.Enabled=$false' in TRAY
    # icone versionado preferido (cache por caminho, bug 4), omni.ico
    # segue como fallback
    assert "('omni-{0}.ico' -f $script:versaoOmni)" in TRAY
    assert "Join-Path $InstallDir 'omni.ico'" in TRAY
    # rotulo cabe no limite de 63 caracteres do NotifyIcon.Text
    assert len('Omni Day Trade v99.99.99 (DEMO)') <= 63
    # item de update nao depende mais de indice fixo do menu
    assert '$menu.Items.IndexOf($miSair)-1' in TRAY
    assert 'Insert(3,' not in TRAY


def test_parar_processos_revarre_ate_nao_restarem():
    assert 'for($tentativa=0;$tentativa -lt 10;$tentativa++)' in PARAR
    assert 'if($lista.Count -eq 0){break}' in PARAR
    # bandeja primeiro, para nao gerar filho novo durante a parada
    assert PARAR.index("'*omni-tray.ps1*'") < PARAR.index(
        'foreach($pr in $lista)')
    assert "$_.Name -notlike 'unins*'" in PARAR
    assert '$_.ProcessId -ne $PID' in PARAR


def test_iniciar_painel_nao_adota_painel_antigo():
    # prontidao exige o filho proprio vivo, nao so HTTP na porta
    assert INICIAR.count('porta ocupada por painel antigo') >= 2
    assert '$ra.StatusCode -eq 200 -and -not $api.HasExited' in INICIAR
    assert 'if($api.HasExited){' in INICIAR


def test_relay_duplicado_sai_sem_abrir_socket(tmp_path, monkeypatch,
                                              capsys):
    import scripts.relay_demo_continuo as relay
    from engine.ops.durable_json import OwnerLease
    lease = OwnerLease(tmp_path / 'relay-continuo').acquire()
    try:
        monkeypatch.setattr(
            relay, 'relay_configurado',
            lambda: {'url': 'https://exemplo.invalid', 'key': 'k',
                     'segredo': 's'})
        monkeypatch.setattr(
            relay, 'relay_loop',
            lambda *a, **k: (_ for _ in ()).throw(
                AssertionError('relay duplicado nao pode rodar')))
        assert relay.main(['--work-root', str(tmp_path)]) == 0
        assert 'duplicado' in capsys.readouterr().out
    finally:
        lease.release()


def test_painel_duplicado_sai_rc3_sem_subir_servidor(tmp_path,
                                                     monkeypatch):
    from engine.api import painel_readonly_main as prm
    from engine.ops.durable_json import OwnerLease
    lease = OwnerLease(tmp_path / 'painel-3100').acquire()
    try:
        monkeypatch.setenv('OMNIDAYT_FOREX_ROOT', str(tmp_path))
        monkeypatch.setattr(
            prm.uvicorn, 'run',
            lambda *a, **k: (_ for _ in ()).throw(
                AssertionError('painel duplicado nao pode subir')))
        assert prm.main(['--host', '127.0.0.1', '--port', '3100']) == 3
    finally:
        lease.release()
