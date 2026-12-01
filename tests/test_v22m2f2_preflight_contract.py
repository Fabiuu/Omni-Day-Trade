"""v22m2f2: contrato estatico do preflight (decisão registrada +
contrato do Driver). Sem PowerShell na caixa de CI: testes ESTATICOS
sobre os ps1 versionados em ops/host/."""
from pathlib import Path

HOST = Path(__file__).resolve().parent.parent / 'ops' / 'host'
CONTROLADOR = (HOST / 'controlador-queda-v22m.ps1').read_text(
    encoding='utf-8-sig')
SUPERVISOR = (HOST / 'supervisor_producao.ps1').read_text(
    encoding='utf-8-sig')
PREFLIGHT = (HOST / 'preflight_ensaio.ps1').read_text(
    encoding='utf-8-sig')


def test_preflight_script_valida_manifest_completo():
    # 40 hex minusculas no parametro e no manifest, igualdade, presenca
    # e sha256 dos arquivos; falha sem fallback.
    assert "[string]$man.commit -notmatch '^[0-9a-f]{40}$'" in PREFLIGHT
    assert "$CodeHash -notmatch '^[0-9a-f]{40}$'" in PREFLIGHT
    assert 'CodeHashDivergeManifest' in PREFLIGHT
    assert 'CONFIG_INVALID:MANIFEST.missing' in PREFLIGHT
    assert 'CONFIG_INVALID:MANIFEST.hash' in PREFLIGHT
    assert 'Get-FileHash -Algorithm SHA256' in PREFLIGHT


def test_preflight_script_tem_guard_de_caminho_do_zip():
    # Mesmo guard do empacotamento: sem raiz, sem drive, sem '..',
    # sem backslash.
    assert ".StartsWith('/')" in PREFLIGHT
    assert "$rel -match '^[A-Za-z]:'" in PREFLIGHT
    assert "-contains '..'" in PREFLIGHT
    assert 'CONFIG_INVALID:MANIFEST.path' in PREFLIGHT


def test_controlador_guarda_codehash_40_hex():
    assert "if($CodeHash -notmatch '^[0-9a-f]{40}$'){throw 'CONFIG_INVALID:CodeHash'}" in CONTROLADOR


def test_controlador_preflight_antes_do_supervisor():
    i_guard = CONTROLADOR.index('PREFLIGHT_CONFIG_INVALID')
    i_sup = CONTROLADOR.index('Invoke-SupervisorProducao $cfg')
    assert i_guard < i_sup


def test_argv_do_preflight_igual_ao_da_execucao_exceto_a_flag():
    # Os DOIS argv saem do MESMO Build-RunnerArgv com a MESMA $cfg; o
    # preflight so acrescenta a flag.
    assert 'Build-RunnerArgv $cfg $preRunner $preTrial $preAtt 1' in CONTROLADOR
    assert "+@('--validate-config-only')" in CONTROLADOR
    assert 'Build-RunnerArgv $Cfg $runner $trial $att $attempt' in SUPERVISOR


def test_preflight_mascarado_e_timeout_15s():
    # Log so com status/fields (nomes), nunca argv/valores; 15s de teto.
    assert 'WaitForExit(15000)' in CONTROLADOR
    assert 'PREFLIGHT_TIMEOUT' in CONTROLADOR
    assert "Log (\"preflight: rc={0} status={1} fields={2}\"" in CONTROLADOR
    assert 'Log $preArgv' not in CONTROLADOR


def test_supervisor_chave_feed_reconnect_aditiva_e_validada():
    # Ausente = byte-identico (guard $null); int OU float > 0; erro
    # nomeia o campo; formatacao invariante.
    assert 'if ($null -ne $Cfg.FeedReconnectMaxTotalS) {' in SUPERVISOR
    assert '$fr -isnot [int] -and $fr -isnot [double]' in SUPERVISOR
    assert "throw 'CONFIG_INVALID:FeedReconnectMaxTotalS'" in SUPERVISOR
    assert 'InvariantCulture' in SUPERVISOR
    assert "'--feed-reconnect-max-total-s'" in SUPERVISOR


def test_sem_segredo_nos_ps1_novos():
    for nome, txt in (('controlador', CONTROLADOR), ('supervisor', SUPERVISOR),
                      ('preflight', PREFLIGHT)):
        assert 'ODT_CFG_PIN' not in txt or nome == 'controlador', nome
    # O preflight standalone nao toca em credencial nenhuma.
    assert 'Pin' not in PREFLIGHT
    assert 'ODT_CFG_' not in PREFLIGHT
