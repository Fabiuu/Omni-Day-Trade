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
$ruleIn = "omni-item13-entrada-$RunKey"
$ownership = Join-Path $env:RUNNER_TEMP "omni-item13-$RunKey.created"

function Remove-Preflight {
    if (!(Test-Path -LiteralPath $ownership -PathType Leaf)) {
        Write-Host 'Preflight limpeza: sem marcador de recursos desta tentativa.'
        return
    }
    $failures = [Collections.Generic.List[string]]::new()
    try {
        # Enumerate with terminating errors; a failed query is not absence.
        foreach ($nomeRegra in @($rule, $ruleIn)) {
            $found = Get-NetFirewallRule -PolicyStore PersistentStore | Where-Object Name -CEQ $nomeRegra
            if ($found) { $found | Remove-NetFirewallRule }
            if ((Get-NetFirewallRule -PolicyStore PersistentStore | Where-Object Name -CEQ $nomeRegra) -or
                (Get-NetFirewallRule -PolicyStore ActiveStore | Where-Object Name -CEQ $nomeRegra)) {
                throw 'Regra ainda presente.'
            }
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
    (Get-NetFirewallRule -PolicyStore ActiveStore | Where-Object Name -CEQ $rule) -or
    (Get-NetFirewallRule -PolicyStore ActiveStore | Where-Object Name -CEQ $ruleIn)) {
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
$TETO_FILHO_MS = 20000  # teto total por filho (espera + dreno + diagnostico); nunca subir
$script:etapas = [ordered]@{}
$script:veredito = $null
$script:falha = $null

# Captura de saida em .NET puro: handlers de evento NAO podem ser scriptblock
# (thread sem runspace derruba o processo); a fila e os EOFs vivem aqui.
Add-Type -TypeDefinition @'
using System;
using System.Collections.Concurrent;
using System.Diagnostics;
public sealed class Item13Captura {
    public readonly ConcurrentQueue<string> Out = new ConcurrentQueue<string>();
    public readonly ConcurrentQueue<string> Err = new ConcurrentQueue<string>();
    public volatile bool OutEof;
    public volatile bool ErrEof;
    public void Liga(Process p) {
        p.OutputDataReceived += (s, e) => { if (e.Data == null) OutEof = true; else if (Out.Count < 200) Out.Enqueue(e.Data); };
        p.ErrorDataReceived += (s, e) => { if (e.Data == null) ErrEof = true; else if (Err.Count < 200) Err.Enqueue(e.Data); };
    }
}
'@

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

function Registra-Etapa([string]$Stage, [string]$Estado) {
    $script:etapas[$Stage] = $Estado
}

function ConvertTo-LinhaPublica([string]$Texto) {
    # Projecao de campos/valores fixos: NUNCA devolve a linha de entrada. So
    # sai o marcador fixo ou 'sonda matches_sid=<bool> tcp=<estado>' montado de
    # valores da allowlist; qualquer chave/valor inesperado vira alias.
    $t = $Texto.Trim()
    if ($t -ceq 'ITEM13_IDENTITY_MISMATCH') { return 'ITEM13_IDENTITY_MISMATCH' }
    if ($t.Length -gt 4096) { return '[linha-fora-da-allowlist]' }
    $conhecidas = @('matches_sid', 'tcp', 'env_allowlist', 'fixture_read',
                    'fixture_write_denied', 'outside_read_denied',
                    'aggregator_inside_ok', 'aggregator_outside_denied', 'output_writable')
    $formato = '^\{("[a-z_]+":\s*(true|false|"[a-z]+"|\d+)(,\s*)?)+\}$'
    $m = [regex]::Match($t, '^\{"matches_sid":\s*(true|false),\s*"tcp":\s*"(allowed|denied|inconclusive)"')
    if ($m.Success -and $t -match $formato) {
        $ok = $true
        foreach ($par in [regex]::Matches($t, '"([a-z_]+)":')) {
            if ($conhecidas -notcontains $par.Groups[1].Value) { $ok = $false; break }
        }
        if ($ok) { return ('sonda matches_sid=' + $m.Groups[1].Value + ' tcp=' + $m.Groups[2].Value) }
    }
    return '[linha-fora-da-allowlist]'
}

function Get-DiagnosticoFilho($Proc, $Out, $Err, [string]$Arvore) {
    # Aliases fixos, contagens, PID e arvore; linhas so via allowlist estrita.
    $fmt = {
        param($fila)
        $linhas = @($fila | Select-Object -Last 6)
        if (!$linhas.Count) { return 'vazio' }
        return (($linhas | ForEach-Object { ConvertTo-LinhaPublica $_ }) -join ' | ')
    }
    return ("pid=$($Proc.Id) arvore=$Arvore stdout-linhas=$($Out.Count) stderr-linhas=$($Err.Count)" +
            " stdout-parcial='" + (& $fmt $Out) + "' stderr-parcial='" + (& $fmt $Err) + "'")
}

function Invoke-Filho([Diagnostics.ProcessStartInfo]$StartInfo, [string]$Stage, [string]$ImageAlias, [string]$IdentityAlias, [string]$ExpectedAlias) {
    # Deadline ABSOLUTO de $TETO_FILHO_MS desde o spawn: setup, espera, dreno e
    # Kill dentro da mesma janela; NENHUM Write-Host no caminho de vida do
    # filho (logging so depois do Kill). Prazo esgotado = inconclusivo mesmo
    # com exit 0 e EOF pronto. O mapa de processos registra SEMPRE
    # omitida_por_teto: coleta pos-Kill limitada nao existe em PowerShell sem
    # furar o teto (Start-ThreadJob e sincrono no caller) e no timeout cheio a
    # sobra e ~0 — desfecho pre-aprovado pelo dono. A arvore so seria util com
    # orcamento real fora do caminho de timeout (depuracao manual no runner);
    # na automacao fica documentada como limitacao.
    Registra-Etapa $Stage 'executando'
    Write-Host "Preflight etapa=$Stage imagem=$ImageAlias identidade=$IdentityAlias esperada=$ExpectedAlias estado=lancando"
    try { $proc = [Diagnostics.Process]::Start($StartInfo) }
    catch {
        $cause = $_.Exception.GetBaseException()
        $code = if ($cause -is [ComponentModel.Win32Exception]) { $cause.NativeErrorCode } else { 'indisponivel' }
        Registra-Etapa $Stage 'falha'
        throw "Preflight etapa=$Stage estado=lancamento-falhou codigo-nativo=$code."
    }
    if ($null -eq $proc) { Registra-Etapa $Stage 'falha'; throw "Preflight etapa=$Stage estado=processo-ausente." }
    $relogio = [Diagnostics.Stopwatch]::StartNew()  # deadline absoluto comeca no spawn
    $matarPendente = $true
    try {
        $proc.StandardInput.Close()  # stdin fechado na hora: nenhum filho espera entrada
        $captura = [Item13Captura]::new()
        $captura.Liga($proc)
        $proc.BeginOutputReadLine()
        $proc.BeginErrorReadLine()
        $restante = [Math]::Max(0, $TETO_FILHO_MS - $relogio.ElapsedMilliseconds)
        if (!$proc.WaitForExit([int]$restante)) {
            try { $proc.Kill($true); $matarPendente = $false } catch { Write-Host "Preflight etapa=$Stage estado=kill-falhou" }
            $diag = Get-DiagnosticoFilho $proc $captura.Out $captura.Err 'omitida_por_teto'
            Write-Host "Preflight etapa=$Stage estado=timeout-inconclusivo $diag"
            Registra-Etapa $Stage 'inconclusivo'
            $script:veredito = 'inconclusivo'
            throw "INCONCLUSIVO etapa=$Stage filho=$ImageAlias-$IdentityAlias motivo=timeout-${TETO_FILHO_MS}ms."
        }
        if ($relogio.ElapsedMilliseconds -gt $TETO_FILHO_MS) {
            # Prazo esgotado mesmo com saida propria e exit 0: NUNCA verde.
            try { $proc.Kill($true) } catch {}
            $diag = Get-DiagnosticoFilho $proc $captura.Out $captura.Err 'omitida_por_teto'
            Write-Host "Preflight etapa=$Stage estado=prazo-esgotado-apos-saida $diag"
            Registra-Etapa $Stage 'inconclusivo'
            $script:veredito = 'inconclusivo'
            throw "INCONCLUSIVO etapa=$Stage filho=$ImageAlias-$IdentityAlias motivo=prazo-esgotado-apos-saida."
        }
        $matarPendente = $false
        # Dreno limitado: espera o EOF dos dois streams so com o prazo residual.
        while ((!$captura.OutEof -or !$captura.ErrEof) -and
               ($restante = $TETO_FILHO_MS - $relogio.ElapsedMilliseconds) -gt 0) {
            Start-Sleep -Milliseconds ([Math]::Min(25, [int]$restante))
        }
        if (!$captura.OutEof -or !$captura.ErrEof) {
            try { $proc.Kill($true) } catch { Write-Host "Preflight etapa=$Stage estado=kill-falhou" }
            $diag = Get-DiagnosticoFilho $proc $captura.Out $captura.Err 'omitida_por_teto'
            Write-Host "Preflight etapa=$Stage estado=dreno-inconclusivo $diag descendentes=nao-comprovados"
            Registra-Etapa $Stage 'inconclusivo'
            $script:veredito = 'inconclusivo'
            throw "INCONCLUSIVO etapa=$Stage filho=$ImageAlias-$IdentityAlias motivo=eof-retido-apos-saida."
        }
        if ($relogio.ElapsedMilliseconds -ge $TETO_FILHO_MS) {
            # Aceitacao final: prazo no limite ou esgotado NUNCA e verde, mesmo
            # com exit 0 e EOFs prontos.
            try { $proc.Kill($true) } catch {}
            $diag = Get-DiagnosticoFilho $proc $captura.Out $captura.Err 'omitida_por_teto'
            Write-Host "Preflight etapa=$Stage estado=prazo-esgotado-apos-dreno $diag"
            Registra-Etapa $Stage 'inconclusivo'
            $script:veredito = 'inconclusivo'
            throw "INCONCLUSIVO etapa=$Stage filho=$ImageAlias-$IdentityAlias motivo=prazo-esgotado-apos-dreno."
        }
        Write-Host "Preflight etapa=$Stage estado=processo-concluiu"
        return @{ExitCode = $proc.ExitCode; Out = @($captura.Out); Err = @($captura.Err)}
    } finally {
        if ($matarPendente) {
            try { if (!$proc.HasExited) { $proc.Kill($true) } } catch {}
        }
        $proc.Dispose()
    }
}

function Invoke-FilhoDireto([string[]]$Items, [string]$Stage, [string]$MensagemFalha) {
    # Filho direto (fixture/agregador) sob o MESMO teto dos probes: timeout
    # nomeia o filho e sai inconclusivo; saida != 0 e falha clara.
    $start = [Diagnostics.ProcessStartInfo]::new($pythonExe)
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardInput = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.WorkingDirectory = $instance
    foreach ($arg in $Items) { $start.ArgumentList.Add($arg) }
    $r = Invoke-Filho $start $Stage 'python' 'referencia' 'referencia'
    if ($r.ExitCode -ne 0) {
        Registra-Etapa $Stage 'falha'
        throw $MensagemFalha
    }
    Registra-Etapa $Stage 'ok'
}

function Write-Evidencia([bool]$LimpezaOk, $Sucesso) {
    # SEMPRE grava evidencia: veredito ternario ok|falha|inconclusivo em JSON e
    # JUnit das etapas (falha = failure; inconclusivo = skipped, nunca verde).
    $vereditoFinal = if ($script:veredito) { $script:veredito } else { 'falha' }
    $doc = [ordered]@{
        schema = 'item13-windows-identity-preflight-v1'
        os_family = 'Windows'
        veredito = $vereditoFinal
        etapas = $script:etapas
        cleanup_verified = $LimpezaOk
        egress_externo_comprovado = $false
        bloqueio_leitura_host_inteiro_comprovado = $false
        equivalencia_bubblewrap = $false
        prova_item13 = $false
    }
    if ($Sucesso) { foreach ($chave in $Sucesso.Keys) { $doc[$chave] = $Sucesso[$chave] } }
    ($doc | ConvertTo-Json -Depth 4 -Compress) | Set-Content -LiteralPath $Resultado -Encoding utf8BOM
    $xml = [xml]::new()
    $null = $xml.AppendChild($xml.CreateXmlDeclaration('1.0', 'utf-8', $null))
    $suite = $xml.AppendChild($xml.CreateElement('testsuite'))
    $suite.SetAttribute('name', 'item13-preflight-etapas')
    $falhas = 0; $pulados = 0; $total = 0
    foreach ($nome in @($script:etapas.Keys)) {
        $caso = $suite.AppendChild($xml.CreateElement('testcase'))
        $caso.SetAttribute('classname', 'item13-preflight')
        $caso.SetAttribute('name', "etapa-$nome")
        $estado = $script:etapas[$nome]
        if ($estado -ceq 'falha') {
            $no = $caso.AppendChild($xml.CreateElement('failure'))
            $no.SetAttribute('message', "etapa ${nome}: falha")
            $falhas++
        } elseif ($estado -cne 'ok') {
            $no = $caso.AppendChild($xml.CreateElement('skipped'))
            $no.SetAttribute('message', "etapa ${nome}: $estado")
            $pulados++
        }
        $total++
    }
    $geral = $suite.AppendChild($xml.CreateElement('testcase'))
    $geral.SetAttribute('classname', 'item13-preflight')
    $geral.SetAttribute('name', 'preflight-veredito')
    if ($vereditoFinal -ceq 'falha') {
        $no = $geral.AppendChild($xml.CreateElement('failure'))
        $no.SetAttribute('message', 'veredito: falha')
        $falhas++
    } elseif ($vereditoFinal -cne 'ok') {
        $no = $geral.AppendChild($xml.CreateElement('skipped'))
        $no.SetAttribute('message', "veredito: $vereditoFinal")
        $pulados++
    }
    $total++
    $suite.SetAttribute('tests', "$total")
    $suite.SetAttribute('failures', "$falhas")
    $suite.SetAttribute('errors', '0')
    $suite.SetAttribute('skipped', "$pulados")
    $junitPath = Join-Path (Split-Path -Parent $Resultado) 'item13-preflight-etapas.xml'
    $xml.Save($junitPath)
}

function Invoke-Probe([string]$Exe, [string[]]$Items, [string]$Stage, [switch]$AsController, [switch]$ExpectIdentityMismatch) {
    if ($AsController -and $ExpectIdentityMismatch) { throw 'Controle negativo exige a identidade descartavel.' }
    $start = [Diagnostics.ProcessStartInfo]::new($Exe)
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardInput = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.WorkingDirectory = $instance
    $start.Environment.Clear()
    $start.Environment['SystemRoot'] = $env:SystemRoot
    $start.Environment['WINDIR'] = $env:WINDIR
    $start.Environment['PATH'] = "$env:SystemRoot\System32"
    $start.Environment['TEMP'] = $output
    $start.Environment['TMP'] = $output
    $start.Environment['USERPROFILE'] = $output
    $start.Environment['APPDATA'] = $output
    $start.Environment['LOCALAPPDATA'] = $output
    $start.Environment['PSModulePath'] = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\Modules"
    if (!$AsController) {
        $start.UserName = $RunKey
        $start.Domain = '.'
        $start.Password = $pw
        $start.LoadUserProfile = $true
    }
    foreach ($arg in $Items) { $start.ArgumentList.Add($arg) }
    $principalAlias = if ($AsController) { 'referencia' } else { 'descartavel' }
    $expectedAlias = if ($AsController -or $ExpectIdentityMismatch) { 'referencia' } else { 'descartavel' }
    $imageAlias = if ($Exe -ceq $pythonExe) { 'python' } else { 'powershell' }
    $r = Invoke-Filho $start $Stage $imageAlias $principalAlias $expectedAlias
    if ($ExpectIdentityMismatch) {
        $stderrTexto = ($r.Err -join "`n")
        if ($r.ExitCode -ne 23 -or $r.Out.Count -ne 0 -or $stderrTexto -cne 'ITEM13_IDENTITY_MISMATCH') {
            Registra-Etapa $Stage 'falha'
            throw 'Controle negativo da identidade nao produziu a recusa esperada e stdout vazio.'
        }
        Write-Host "Preflight etapa=$Stage estado=identidade-incorreta-recusada-sem-stdout"
        Registra-Etapa $Stage 'ok'
        return $true
    }
    if ($r.ExitCode -ne 0) {
        Registra-Etapa $Stage 'falha'
        throw ("Preflight etapa=$Stage estado=processo-falhou exit=" + $r.ExitCode + " stderr=" + (($r.Err | Select-Object -Last 6) -join " | "))
    }
    Registra-Etapa $Stage 'ok'
    return (($r.Out -join "`n") | ConvertFrom-Json -AsHashtable)
}

function Assert-Result($Value, [string]$Expected, [string]$Stage) {
    if ($Value.matches_sid -cne $true -or $Value.tcp -cne $Expected) {
        throw "Controle $Stage inconclusivo ou falhou: TCP=$($Value.tcp)."
    }
}

$sucesso = $null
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
    Set-Content -LiteralPath (Join-Path $instance 'marker.txt') -Value 'fixture sintetica' -Encoding utf8BOM -NoNewline
    Set-Content -LiteralPath (Join-Path $outside 'marker.txt') -Value 'sentinela sintetica' -Encoding utf8BOM -NoNewline
    foreach ($path in @($instance, $outside)) {
        if ($path -ceq $instance) { $stageFixture = 'fixture-stage-permitida' } else { $stageFixture = 'fixture-stage-proibida' }
        Invoke-FilhoDireto @('-E', '-s', '-S', '-B', $worker, 'stage', (Join-Path $path 'series')) $stageFixture 'Fixture sintetica nao criada.'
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
    if ($connect.AsyncWaitHandle.WaitOne(10000)) { $client.EndConnect($connect); $state = 'allowed' }
} catch {
    $why = $_.Exception.GetBaseException()
    if ($why -is [Net.Sockets.SocketException] -and $why.NativeErrorCode -eq 10013) { $state = 'denied' }
} finally { $client.Dispose() }
# Sem cmdlet no filho descartavel: ConvertTo-Json dispara autoload de modulo
# assinado (descoberta + cache frio no LOCALAPPDATA novo + CRL) e estoura o teto.
[Console]::WriteLine('{"matches_sid":' + $match.ToString().ToLowerInvariant() + ',"tcp":"' + $state + '"}')
'@ | Set-Content -LiteralPath $psProbe -Encoding utf8BOM

    # Listener owned by the disposable runner, no external service or payload.
    # A same-host endpoint does not prove denial of arbitrary external egress.
    $target = Get-NetIPAddress -AddressFamily IPv4 |
        Where-Object { $_.AddressState -eq 'Preferred' -and $_.IPAddress -notmatch '^(127\.|169\.254\.)' } |
        Select-Object -First 1
    if (!$target) { throw 'Runner sem endereco IPv4 local para o controle sintetico.' }
    if ((Get-Content -LiteralPath (Join-Path $outside 'marker.txt') -Raw) -cne 'sentinela sintetica') {
        throw 'Controle positivo da sentinela externa falhou.'
    }
    Invoke-FilhoDireto @('-E', '-s', '-S', '-B', (Join-Path $instance 'sonda_item13_v1.py'), (Join-Path $outside 'series')) 'agregador-sentinela' 'Controle positivo do agregador na sentinela externa falhou.'
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Parse($target.IPAddress), 0)
    $listener.Start(64)
    $port = $listener.LocalEndpoint.Port
    $probeArgs = @('-E', '-s', '-S', '-B', $worker, 'probe', $sid.Value, $target.IPAddress, $port)
    $otherArgs = @('-NoLogo', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', $psProbe, $sid.Value, $target.IPAddress, $port)
    $controlArgs = @('-E', '-s', '-S', '-B', $worker, 'probe', $controller.User.Value, $target.IPAddress, $port)
    # Regra ativa no ActiveStore nao bloqueia nada com os perfis do firewall
    # desligados (estado possivel do runner): sem enforcement, o controle
    # durante sai allowed mesmo com a regra correta. Liga os perfis nesta VM
    # descartavel, comprova no ActiveStore e libera so a porta do listener
    # na entrada; quem discrimina as identidades segue sendo o bloqueio de
    # saida por SID criado abaixo.
    $perfisAntes = (Get-NetFirewallProfile -PolicyStore ActiveStore |
        ForEach-Object { "$($_.Name):$($_.Enabled)" }) -join ','
    Write-Host "Preflight firewall perfis_antes=$perfisAntes"
    Set-NetFirewallProfile -All -Enabled True
    if (Get-NetFirewallProfile -PolicyStore ActiveStore | Where-Object { $_.Enabled -ne $true }) {
        throw 'Perfis do firewall nao ativados no ActiveStore.'
    }
    $null = New-NetFirewallRule -Name $ruleIn -DisplayName $ruleIn -Direction Inbound -Action Allow `
        -Protocol TCP -LocalPort $port -Profile Any -Enabled True
    $null = Invoke-Probe $otherExe @('-NoLogo','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-Command','[Console]::WriteLine(''{"matches_sid":true,"tcp":"allowed"}'')') -Stage aquecimento-powershell
    Assert-Result (Invoke-Probe $pythonExe $probeArgs -Stage antes-python) 'allowed' 'antes/python'
    Assert-Result (Invoke-Probe $otherExe $otherArgs -Stage antes-powershell) 'allowed' 'antes/powershell'
    # Diagnostico discriminante (so log, veredito inalterado): destino
    # externo anycast separa isencao de loopback (destino local nao
    # filtrado) de LocalUser que nao casa. Antes/durante/referencia.
    $diagArgs = @('-E', '-s', '-S', '-B', $worker, 'probe', $sid.Value, '1.1.1.1', '443')
    $diagRefArgs = @('-E', '-s', '-S', '-B', $worker, 'probe', $controller.User.Value, '1.1.1.1', '443')
    $diagAntes = Invoke-Probe $pythonExe $diagArgs -Stage antes-externo-diag
    Write-Host "Preflight diag externo antes tcp=$($diagAntes.tcp)"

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
    Start-Sleep -Seconds 2
    $wrongIdentityRejected = Invoke-Probe $pythonExe $controlArgs -Stage durante-identidade-incorreta -ExpectIdentityMismatch
    Assert-Result (Invoke-Probe $pythonExe $controlArgs -Stage durante-python-referencia -AsController) 'allowed' 'durante/outra-identidade'
    $diagDurante = Invoke-Probe $pythonExe $diagArgs -Stage durante-externo-diag
    Write-Host "Preflight diag externo durante tcp=$($diagDurante.tcp)"
    $diagRef = Invoke-Probe $pythonExe $diagRefArgs -Stage durante-externo-referencia-diag -AsController
    Write-Host "Preflight diag externo referencia tcp=$($diagRef.tcp)"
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
    # Only success after the cleanup and all positive/negative controls passed.
    $sucesso = [ordered]@{
        network_scope = 'synthetic-same-runner-ipv4-tcp-only'
        read_scope = 'synthetic-ntfs-sentinels-only'
        identity_and_active_rule_ok = $true
        same_identity_tcp_before = @{python = 'allowed'; powershell = 'allowed'}
        same_identity_tcp_during = @{python = 'denied'; powershell = 'denied'}
        same_identity_tcp_after = @{python = 'allowed'; powershell = 'allowed'}
        other_identity_tcp_during = 'allowed'
        least_privilege_fixture_checks = $observed
        wrong_expected_identity_rejected_without_success = $wrongIdentityRejected
    }
    $script:veredito = 'ok'
} catch {
    $script:falha = $_
    if ($_.Exception.Message -clike 'INCONCLUSIVO*' -or $script:veredito -ceq 'inconclusivo') {
        $script:veredito = 'inconclusivo'
    } else {
        $script:veredito = 'falha'
    }
} finally {
    if ($null -ne $listener) { $listener.Stop() }
    $pw.Dispose()
    $limpezaOk = $false
    try { Remove-Preflight; $limpezaOk = $true }
    catch {
        if ($null -eq $script:falha) { $script:falha = $_ }
        $script:veredito = 'falha'  # limpeza nao comprovada derruba o veredito
    }
    Write-Evidencia $limpezaOk $sucesso
}
if ($null -ne $script:falha) { throw $script:falha }
