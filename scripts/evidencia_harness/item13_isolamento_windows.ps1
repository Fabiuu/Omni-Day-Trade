# Preparação de isolamento, NÃO é sonda de latência ou aceite no PC.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][string]$Resultado,
    [Parameter(Mandatory)][ValidatePattern('^omni-item13-precheck-[0-9]+-[0-9]+$')][string]$RuleName
)
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or $env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'Executar apenas no runner Windows hospedado do Actions.'
}
$pythonExe = (Get-Item -LiteralPath $Python).FullName
$root = Join-Path $env:RUNNER_TEMP ('item13-precheck-' + [guid]::NewGuid())
$rule = $RuleName
$null = New-Item -ItemType Directory -Path $root
$source = Join-Path $root 'fixture.txt'
$outside = Join-Path $env:RUNNER_TEMP ('item13-outside-' + [guid]::NewGuid())
$probe = Join-Path $root 'probe.py'
$ruleCreated = $false
try {
    Set-Content -LiteralPath $source -Value 'fixture sintetica' -Encoding utf8NoBOM
    Set-Content -LiteralPath $outside -Value 'sentinela sintetica' -Encoding utf8NoBOM
    (Get-Item -LiteralPath $source).IsReadOnly = $true
    $ip = [Net.Dns]::GetHostAddresses('api.github.com') |
        Where-Object AddressFamily -eq InterNetwork | Select-Object -First 1
    if (!$ip) { throw 'Controle TCP: IPv4 indisponivel.' }
    @'
import json, os, pathlib, platform, socket, subprocess, sys


def can_connect():
    try:
        with socket.create_connection((sys.argv[2], 443), timeout=3):
            return True
    except OSError:
        return False


if sys.argv[1] == 'tcp':
    print(json.dumps({'tcp': can_connect()}))
else:
    child = subprocess.run([sys.executable, '-I', '-B', __file__, 'tcp', sys.argv[2]],
                           check=True, capture_output=True, text=True, timeout=10)
    pwsh, other_script = sys.argv[6:8]
    other = subprocess.run([pwsh, '-NoProfile', '-NonInteractive', '-File', other_script, sys.argv[2]],
                           capture_output=True, timeout=10)
    source = pathlib.Path(sys.argv[3])
    try:
        with source.open('a') as stream:
            stream.write('falha da trava')
    except PermissionError:
        readonly = True
    else:
        readonly = False
    # Demonstra a lacuna da técnica: leitura além do diretório mapeado.
    external_read = bool(pathlib.Path(sys.argv[4]).read_text(encoding='utf-8').strip())
    pathlib.Path(sys.argv[5]).write_text('ok', encoding='utf-8')
    allowed = {'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'PATH', '__COMPAT_LAYER'}
    keys = set(os.environ)
    print(json.dumps({'tcp': can_connect(), 'child_same_python_tcp': json.loads(child.stdout)['tcp'],
                      'env_allowlist': keys <= allowed, 'fixture_readonly': readonly,
                      'output_writable': True, 'external_read_allowed': external_read,
                      'child_other_image_tcp_allowed': other.returncode == 0,
                      'os_family': platform.system(), 'kernel_release': platform.release(),
                      'python_version': platform.python_version()}))
'@ | Set-Content -LiteralPath $probe -Encoding utf8NoBOM

    # Controle negativo de escopo: filho com outra imagem executável.
    $otherExe = Join-Path $PSHOME 'pwsh.exe'
    $otherProbe = Join-Path $root 'child-probe.ps1'
    @'
param([string]$Address)
$client = [Net.Sockets.TcpClient]::new()
try {
    if (!$client.ConnectAsync($Address,443).Wait(3000)) { exit 2 }
    exit 0
} catch { exit 1 } finally { $client.Dispose() }
'@ | Set-Content -LiteralPath $otherProbe -Encoding utf8NoBOM

    function Invoke-InertPython([string]$Mode) {
        $start = [Diagnostics.ProcessStartInfo]::new($pythonExe)
        $start.UseShellExecute = $false
        $start.RedirectStandardOutput = $true
        $start.RedirectStandardError = $true
        $start.WorkingDirectory = $root
        $start.Environment.Clear()
        $start.Environment['SystemRoot'] = $env:SystemRoot
        $start.Environment['WINDIR'] = $env:WINDIR
        $start.Environment['PATH'] = "$env:SystemRoot\System32"
        $start.Environment['TEMP'] = $root
        $start.Environment['TMP'] = $root
        foreach ($arg in @('-I','-B',$probe,$Mode,$ip.IPAddressToString,$source,$outside,(Join-Path $root 'saida.txt'),$otherExe,$otherProbe)) {
            $start.ArgumentList.Add($arg)
        }
        $proc = [Diagnostics.Process]::Start($start)
        try {
            if (!$proc.WaitForExit(30000)) { $proc.Kill($true); throw 'Preflight Python expirou.' }
            if ($proc.ExitCode -ne 0) { throw "Preflight Python falhou (exit=$($proc.ExitCode))." }
            return ($proc.StandardOutput.ReadToEnd() | ConvertFrom-Json)
        } finally { $proc.Dispose() }
    }

    if (!(Invoke-InertPython 'tcp').tcp) { throw 'Controle TCP inicial falhou; bloqueio seria inconclusivo.' }
    $ruleCreated = $true
    $null = New-NetFirewallRule -Name $rule -DisplayName $rule -Direction Outbound -Program $pythonExe -Action Block -Profile Any -Enabled True
    try {
        $result = Invoke-InertPython 'validate'
        if ($result.tcp -or $result.child_same_python_tcp -or !$result.env_allowlist -or !$result.fixture_readonly -or !$result.output_writable) {
            throw 'Uma ou mais propriedades pontuais nao foram comprovadas.'
        }
    } finally {
        Remove-NetFirewallRule -Name $rule -ErrorAction Stop
        $ruleCreated = $false
    }
    if (!(Invoke-InertPython 'tcp').tcp) { throw 'Controle TCP apos remover a regra falhou.' }
    $result | Add-Member NoteProperty restored_tcp $true
    $result | Add-Member NoteProperty equivalencia_bubblewrap $false
    $result | Add-Member NoteProperty prova_item13 $false
    $result | ConvertTo-Json -Compress | Set-Content -LiteralPath $Resultado -Encoding utf8NoBOM
} finally {
    if ($ruleCreated -and (Get-NetFirewallRule -Name $rule -ErrorAction SilentlyContinue)) {
        Remove-NetFirewallRule -Name $rule -ErrorAction Stop
    }
    if (Test-Path -LiteralPath $source) { (Get-Item -LiteralPath $source).IsReadOnly = $false }
    Remove-Item -LiteralPath $outside,$root -Force -Recurse -ErrorAction SilentlyContinue
}
