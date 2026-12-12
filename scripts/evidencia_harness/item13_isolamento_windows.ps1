# Preflight sintetico, somente em VM Windows descartavel do GitHub Actions.
[CmdletBinding(DefaultParameterSetName='Probe')]
param(
    [Parameter(Mandatory, ParameterSetName='Probe')][string]$Python,
    [Parameter(Mandatory, ParameterSetName='Probe')][string]$Resultado,
    [Parameter(Mandatory, ParameterSetName='Cleanup')][switch]$Cleanup,
    [Parameter(Mandatory)][ValidatePattern('^i13-[0-9]{1,12}-[0-9]{1,3}$')][string]$RunKey
)
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or $env:GITHUB_ACTIONS -cne 'true' -or $env:RUNNER_ENVIRONMENT -cne 'github-hosted' -or
    $RunKey -cne "i13-$env:GITHUB_RUN_ID-$env:GITHUB_RUN_ATTEMPT" -or !$env:RUNNER_TEMP) {
    throw 'Somente no runner Windows hospedado do Actions e na tentativa atual.'
}

$controller = [Security.Principal.WindowsIdentity]::GetCurrent()
$admin = [Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')
if (!([Security.Principal.WindowsPrincipal]::new($controller)).IsInRole($admin)) {
    throw 'Setup exige administrador no runner descartavel.'
}
$system = [Security.Principal.SecurityIdentifier]::new('S-1-5-18')
$root = Join-Path $env:RUNNER_TEMP "omni-item13-$RunKey"
$rule = "omni-item13-sid-$RunKey"
$ownership = Join-Path $env:RUNNER_TEMP "omni-item13-$RunKey.created"

function Remove-Preflight {
    if (!(Test-Path -LiteralPath $ownership -PathType Leaf)) {
        Write-Host 'Preflight limpeza: sem marcador de recursos desta tentativa.'
        return
    }
    $failures = [Collections.Generic.List[string]]::new()
    try {
        # Enumerate with terminating errors; a failed query is not absence.
        $found = Get-NetFirewallRule -PolicyStore PersistentStore | Where-Object Name -CEQ $rule
        if ($found) { $found | Remove-NetFirewallRule }
        if ((Get-NetFirewallRule -PolicyStore PersistentStore | Where-Object Name -CEQ $rule) -or
            (Get-NetFirewallRule -PolicyStore ActiveStore | Where-Object Name -CEQ $rule)) {
            throw 'Regra ainda presente.'
        }
    } catch { $failures.Add('firewall') }
    try {
        $found = Get-LocalUser | Where-Object Name -CEQ $RunKey
        if ($found) { $found | Remove-LocalUser }
        if (Get-LocalUser | Where-Object Name -CEQ $RunKey) { throw 'Conta ainda presente.' }
    } catch { $failures.Add('identidade') }
    try {
        if (Test-Path -LiteralPath $root) { Remove-Item -LiteralPath $root -Recurse -Force }
        if (Test-Path -LiteralPath $root) { throw 'Fixture ainda presente.' }
    } catch { $failures.Add('fixture') }
    if ($failures.Count) { throw ('Limpeza nao comprovada: ' + ($failures -join ', ')) }
    Remove-Item -LiteralPath $ownership -Force
    Write-Host 'Preflight limpeza: regra, conta descartavel e fixture removidas e verificadas.'
}

if ($Cleanup) { Remove-Preflight; return }
if ((Test-Path -LiteralPath $ownership) -or (Test-Path -LiteralPath $root) -or (Get-LocalUser | Where-Object Name -CEQ $RunKey) -or
    (Get-NetFirewallRule -PolicyStore ActiveStore | Where-Object Name -CEQ $rule)) {
    throw 'Colisao de recursos; preflight nao iniciado.'
}

$instance = Join-Path $root 'fixture permitida'
$outside = Join-Path $root 'sentinela proibida'
$output = Join-Path $root 'saida permitida'
$worker = Join-Path $instance 'item13_identidade_fixture.py'
$psProbe = Join-Path $instance 'rede.ps1'
$pythonExe = (Get-Item -LiteralPath $Python).FullName
$otherExe = Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
$pw = [Security.SecureString]::new()
# Credential unique to this throwaway VM, never exported or passed in argv/env.
foreach ($ch in ('Aa1!' + [Guid]::NewGuid().ToString('N')).ToCharArray()) { $pw.AppendChar($ch) }
$pw.MakeReadOnly()
$listener = $null

function Protect-Directory($Path, $UserRights, $AccessType) {
    $acl = [Security.AccessControl.DirectorySecurity]::new()
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($id in @($system, $admin, $controller.User) | Select-Object -Unique) {
        $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
            $id, 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow'))
    }
    $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
        $sid, $UserRights, 'ContainerInherit, ObjectInherit', 'None', $AccessType))
    Set-Acl -LiteralPath $Path -AclObject $acl
}

function Invoke-Probe([string]$Exe, [string[]]$Items, [string]$Stage, [switch]$AsController, [switch]$ExpectIdentityMismatch) {
    if ($AsController -and $ExpectIdentityMismatch) { throw 'Controle negativo exige a identidade descartavel.' }
    $start = [Diagnostics.ProcessStartInfo]::new($Exe)
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.WorkingDirectory = $instance
    $start.Environment.Clear()
    $start.Environment['SystemRoot'] = $env:SystemRoot
    $start.Environment['WINDIR'] = $env:WINDIR
    $start.Environment['PATH'] = "$env:SystemRoot\System32"
    $start.Environment['TEMP'] = $output
    $start.Environment['TMP'] = $output
    if (!$AsController) {
        $start.UserName = $RunKey
        $start.Domain = '.'
        $start.Password = $pw
        $start.LoadUserProfile = $false
    }
    foreach ($arg in $Items) { $start.ArgumentList.Add($arg) }
    $principalAlias = if ($AsController) { 'referencia' } else { 'descartavel' }
    $expectedAlias = if ($AsController -or $ExpectIdentityMismatch) { 'referencia' } else { 'descartavel' }
    $imageAlias = if ($Exe -ceq $pythonExe) { 'python' } else { 'powershell' }
    Write-Host "Preflight etapa=$Stage imagem=$imageAlias identidade=$principalAlias esperada=$expectedAlias estado=lancando"
    try { $proc = [Diagnostics.Process]::Start($start) }
    catch {
        $cause = $_.Exception.GetBaseException()
        $code = if ($cause -is [ComponentModel.Win32Exception]) { $cause.NativeErrorCode } else { 'indisponivel' }
        throw "Preflight etapa=$Stage estado=lancamento-falhou codigo-nativo=$code."
    }
    if ($null -eq $proc) { throw "Preflight etapa=$Stage estado=processo-ausente." }
    Write-Host "Preflight etapa=$Stage estado=iniciado"
    try {
        $stdout = $proc.StandardOutput.ReadToEndAsync()
        $stderr = $proc.StandardError.ReadToEndAsync()
        if (!$proc.WaitForExit(20000)) {
            Write-Host "Preflight etapa=$Stage estado=timeout-inconclusivo"
            $proc.Kill($true)
            throw "Preflight etapa=${Stage}: processo sintetico expirou; controle inconclusivo."
        }
        if (!$stdout.Wait(3000) -or !$stderr.Wait(3000)) { throw "Preflight etapa=$Stage estado=captura-expirou." }
        if ($ExpectIdentityMismatch) {
            if ($proc.ExitCode -ne 23 -or $stdout.Result.Length -ne 0 -or
                $stderr.Result.TrimEnd([char]13, [char]10) -cne 'ITEM13_IDENTITY_MISMATCH') {
                throw 'Controle negativo da identidade nao produziu a recusa esperada e stdout vazio.'
            }
            Write-Host "Preflight etapa=$Stage estado=identidade-incorreta-recusada-sem-stdout"
            return $true
        }
        if ($proc.ExitCode -ne 0) {
            throw ("Preflight etapa=$Stage estado=processo-falhou exit=" + $proc.ExitCode)
        }
        Write-Host "Preflight etapa=$Stage estado=processo-concluiu"
        return ($stdout.Result | ConvertFrom-Json -AsHashtable)
    } finally { $proc.Dispose() }
}

function Assert-Result($Value, [string]$Expected, [string]$Stage) {
    if ($Value.matches_sid -cne $true -or $Value.tcp -cne $Expected) {
        throw "Controle $Stage inconclusivo ou falhou: TCP=$($Value.tcp)."
    }
}

try {
    $null = New-Item -ItemType File -Path $ownership
    # Not an administrator; this account is never used on a real execution host.
    $account = New-LocalUser -Name $RunKey -Password $pw -Description 'Omni item13 synthetic GitHub Actions only'
    $sid = $account.SID
    $users = [Security.Principal.SecurityIdentifier]::new('S-1-5-32-545')
    if (!(Get-LocalGroupMember -SID $users | Where-Object SID -EQ $sid)) {
        Add-LocalGroupMember -SID $users -Member $account
    }
    if (Get-LocalGroupMember -SID $admin | Where-Object SID -EQ $sid) {
        throw 'Identidade isolada consta no grupo Administradores.'
    }
    $null = New-Item -ItemType Directory -Path $root
    Protect-Directory $root 'ReadAndExecute' 'Allow'
    $null = New-Item -ItemType Directory -Path $instance,$outside,$output
    Protect-Directory $instance 'ReadAndExecute' 'Allow'
    Protect-Directory $outside 'ReadAndExecute' 'Deny'
    Protect-Directory $output 'Modify' 'Allow'
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'item13_identidade_fixture.py') -Destination $worker
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot '../sonda_item13_v1.py') -Destination $instance
    Set-Content -LiteralPath (Join-Path $instance 'marker.txt') -Value 'fixture sintetica' -Encoding utf8NoBOM -NoNewline
    Set-Content -LiteralPath (Join-Path $outside 'marker.txt') -Value 'sentinela sintetica' -Encoding utf8NoBOM -NoNewline
    foreach ($path in @($instance, $outside)) {
        & $pythonExe -E -s -S -B $worker stage (Join-Path $path 'series')
        if ($LASTEXITCODE -ne 0) { throw 'Fixture sintetica nao criada.' }
    }
    @'
param([string]$Sid,[string]$Address,[int]$Port)
$ErrorActionPreference = 'Stop'
$token = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($token)
$match = $token.User.Value -ceq $Sid -and !$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (!$match) { throw 'Token inesperado.' }
$client = [Net.Sockets.TcpClient]::new()
$state = 'inconclusive'
try {
    $connect = $client.BeginConnect($Address, $Port, $null, $null)
    if ($connect.AsyncWaitHandle.WaitOne(3000)) { $client.EndConnect($connect); $state = 'allowed' }
} catch {
    $why = $_.Exception.GetBaseException()
    if ($why -is [Net.Sockets.SocketException] -and $why.NativeErrorCode -eq 10013) { $state = 'denied' }
} finally { $client.Dispose() }
@{matches_sid = $match; tcp = $state} | ConvertTo-Json -Compress
'@ | Set-Content -LiteralPath $psProbe -Encoding utf8NoBOM

    # Listener owned by the disposable runner, no external service or payload.
    # A same-host endpoint does not prove denial of arbitrary external egress.
    $target = Get-NetIPAddress -AddressFamily IPv4 |
        Where-Object { $_.AddressState -eq 'Preferred' -and $_.IPAddress -notmatch '^(127\.|169\.254\.)' } |
        Select-Object -First 1
    if (!$target) { throw 'Runner sem endereco IPv4 local para o controle sintetico.' }
    if ((Get-Content -LiteralPath (Join-Path $outside 'marker.txt') -Raw) -cne 'sentinela sintetica') {
        throw 'Controle positivo da sentinela externa falhou.'
    }
    & $pythonExe -E -s -S -B (Join-Path $instance 'sonda_item13_v1.py') (Join-Path $outside 'series') | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Controle positivo do agregador na sentinela externa falhou.' }
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Parse($target.IPAddress), 0)
    $listener.Start(64)
    $port = $listener.LocalEndpoint.Port
    $probeArgs = @('-E', '-s', '-S', '-B', $worker, 'probe', $sid.Value, $target.IPAddress, $port)
    $otherArgs = @('-NoLogo', '-NoProfile', '-NonInteractive', '-File', $psProbe, $sid.Value, $target.IPAddress, $port)
    $controlArgs = @('-E', '-s', '-S', '-B', $worker, 'probe', $controller.User.Value, $target.IPAddress, $port)
    Assert-Result (Invoke-Probe $pythonExe $probeArgs -Stage antes-python) 'allowed' 'antes/python'
    Assert-Result (Invoke-Probe $otherExe $otherArgs -Stage antes-powershell) 'allowed' 'antes/powershell'

    $sddl = "D:(A;;CC;;;$($sid.Value))"
    $null = New-NetFirewallRule -Name $rule -DisplayName $rule -Direction Outbound -Action Block `
        -Protocol TCP -Profile Any -Enabled True -LocalUser $sddl
    $active = Get-NetFirewallRule -Name $rule -PolicyStore ActiveStore
    $auth = $active | Get-NetFirewallSecurityFilter
    $app = $active | Get-NetFirewallApplicationFilter
    $portFilter = $active | Get-NetFirewallPortFilter
    if ($active.Direction -ne 'Outbound' -or $active.Action -ne 'Block' -or $active.Enabled -ne 'True' -or
        $auth.LocalUser -cne $sddl -or $app.Program -ne 'Any' -or $portFilter.Protocol -ne 'TCP') {
        throw 'Regra ativa nao corresponde a bloqueio de TCP por SID, sem filtro por imagem.'
    }
    # Negative: disposable account as usual, but deliberately expect the other SID.
    # Separate from the reference identity's positive TCP check below.
    $wrongIdentityRejected = Invoke-Probe $pythonExe $controlArgs -Stage durante-identidade-incorreta -ExpectIdentityMismatch
    Assert-Result (Invoke-Probe $pythonExe $controlArgs -Stage durante-python-referencia -AsController) 'allowed' 'durante/outra-identidade'
    $observed = Invoke-Probe $pythonExe ($probeArgs + @('--fixture', $instance, '--outside', $outside,
        '--output', (Join-Path $output 'marker.txt'))) -Stage durante-python-fixture
    Assert-Result $observed 'denied' 'durante/python'
    Assert-Result (Invoke-Probe $otherExe $otherArgs -Stage durante-powershell) 'denied' 'durante/powershell'
    foreach ($key in @('env_allowlist','fixture_read','fixture_write_denied','outside_read_denied',
        'aggregator_inside_ok','aggregator_outside_denied','output_writable')) {
        if ($observed[$key] -cne $true) { throw "Controle de fixture falhou: $key." }
    }
    Get-NetFirewallRule -Name $rule -PolicyStore PersistentStore | Remove-NetFirewallRule
    if (Get-NetFirewallRule -PolicyStore ActiveStore | Where-Object Name -CEQ $rule) {
        throw 'Regra ainda ativa antes do controle final.'
    }
    Assert-Result (Invoke-Probe $pythonExe $probeArgs -Stage depois-python) 'allowed' 'depois/python'
    Assert-Result (Invoke-Probe $otherExe $otherArgs -Stage depois-powershell) 'allowed' 'depois/powershell'
} finally {
    if ($null -ne $listener) { $listener.Stop() }
    $pw.Dispose()
    Remove-Preflight
}

# Only write success after the cleanup and all positive/negative controls passed.
@{
    schema = 'item13-windows-identity-preflight-v1'
    os_family = 'Windows'
    network_scope = 'synthetic-same-runner-ipv4-tcp-only'
    read_scope = 'synthetic-ntfs-sentinels-only'
    identity_and_active_rule_ok = $true
    same_identity_tcp_before = @{python = 'allowed'; powershell = 'allowed'}
    same_identity_tcp_during = @{python = 'denied'; powershell = 'denied'}
    same_identity_tcp_after = @{python = 'allowed'; powershell = 'allowed'}
    other_identity_tcp_during = 'allowed'
    least_privilege_fixture_checks = $observed
    wrong_expected_identity_rejected_without_success = $wrongIdentityRejected
    cleanup_verified = $true
    egress_externo_comprovado = $false
    bloqueio_leitura_host_inteiro_comprovado = $false
    equivalencia_bubblewrap = $false
    prova_item13 = $false
} | ConvertTo-Json -Depth 4 -Compress | Set-Content -LiteralPath $Resultado -Encoding utf8NoBOM
