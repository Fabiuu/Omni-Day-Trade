# f9d/painel-t5b (decisão registrada): o launcher do painel do ensaio 5 e
# o MESMO que o app final usa (ops/painel/iniciar-painel.ps1).
# Validacao estatica (sem pwsh no CI) das travas do contrato.
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = (REPO / 'ops' / 'painel' / 'iniciar-painel.ps1').read_text(
    encoding='utf-8-sig')


def test_launcher_sobe_node_standalone_como_filho():
    assert "Start-Process -FilePath 'node'" in SRC
    assert '-PassThru' in SRC
    assert 'server.js' in SRC


def test_launcher_api_url_por_env_sem_toque_em_producao():
    # OMNIDAYT_API_URL vem de parametro.
    assert '$env:OMNIDAYT_API_URL=$ApiUrl' in SRC
    # v22x4 (decisão registrada - SUBSTITUI o pin "NUNCA define" do f9):
    # o botao PARAR TUDO funciona em producao: bridge + URL do stop
    # server (8137) SO no ramo -ModoCompleto; readonly NUNCA controla
    # (as envs sao REMOVIDAS explicitamente no ramo readonly).
    assert "if($ModoCompleto){" in SRC
    assert "$env:OMNIDAYT_DEMO_STOP_BRIDGE='1'" in SRC
    assert "$env:OMNIDAYT_DEMO_STOP_URL='http://127.0.0.1:8137'" in SRC
    assert 'Remove-Item Env:OMNIDAYT_DEMO_STOP_BRIDGE' in SRC
    assert 'Remove-Item Env:OMNIDAYT_DEMO_STOP_URL' in SRC


def test_launcher_espera_http_pronto_antes_do_navegador():
    assert 'Invoke-WebRequest' in SRC
    assert 'painel nao respondeu em 60s' in SRC


def test_launcher_identidade_json_com_tres_pids():
    for chave in ('launcher_pid', 'node_pid', 'navegador_pid',
                  'porta', 'url', 'api_url'):
        assert chave in SRC
    assert 'ConvertTo-Json' in SRC
    assert 'UTF8Encoding($false)' in SRC  # PidFile sem BOM


def test_launcher_fica_vivo_e_para_so_o_proprio_node():
    # f9s: a espera passa por $esperaId (node; no modo -EstaticoDir,
    # a API) - o criterio (vivo ate o filho sair, para so o proprio
    # node) se mantem
    assert 'Wait-Process -Id $esperaId' in SRC
    assert 'if($null -ne $node){$esperaId=[int]$node.Id}' in SRC
    assert 'Stop-Process -Id $node.Id' in SRC
    # nunca mata por nome (nao toca em outros processos)
    assert 'Stop-Process -Name' not in SRC


def test_launcher_sem_variaveis_automaticas_como_parametro():
    for proibido in ('[int]$Pid', '[string]$Host', '$Error=',
                     '$Args=', '$Input=', '$Home=', '$Matches='):
        assert proibido not in SRC


def test_launcher_ascii_only():
    # PS 5.1: conteudo ASCII-only alem do BOM (arquivo TEM BOM).
    SRC.encode('ascii')  # levanta se houver caractere nao-ASCII
    bruto = (REPO / 'ops' / 'painel' / 'iniciar-painel.ps1').read_bytes()
    assert bruto[:3] == b'\xef\xbb\xbf'  # BOM obrigatorio p/ PS 5.1


def test_launcher_sonda_navegador_dedicado_com_perfil():
    # decisão registrada: janela/perfil dedicado so ao painel; PID do
    # navegador capturado para entrar na arvore do -PainelPid.
    assert 'chrome.exe' in SRC
    assert 'msedge.exe' in SRC
    assert '--new-window' in SRC
    assert '--user-data-dir=$PerfilDir' in SRC
    assert "Start-Process -FilePath $exe -ArgumentList $navArgs -PassThru" in SRC


def test_launcher_fallback_navegador_padrao_visivel_no_json():
    # Sem exe conhecido: abre pelo shell; navegador_pid pode ficar 0
    # e isso fica VISIVEL no JSON (nunca finge cobertura).
    assert "Start-Process -FilePath $url -PassThru" in SRC
    assert 'navegador_pid=$navPid' in SRC
