# v22n f9m (review do Driver sobre o f9l): smoke de 30s ANTES do
# disparo de 2h do ensaio 5. Lanca a MESMA linha de comando do
# disparo real (wrapper canonico + runner + argv completo, token
# incluso) com work-root/db em diretorio de smoke descartavel.
# Contrato fechado:
#   1) MARCADOR: exige um runner-privilege-*.json NOVO no RPC dir
#      (glob por novidade, nunca por PID: no host o venv cria um
#      CPython FILHO e o wrapper grava os.getpid() do filho - visto
#      14024->10088 no aborto 06:39:48);
#   2) LOG: 'Traceback' reprova;
#   3) 30s COMPLETOS: saida antecipada do runner ou do painel reprova
#      (mesmo com rc 0);
#   4) PAINEL REAL: -PainelExe/-PainelArgs lanca o launcher CANONICO
#      (ex: powershell -File ops\painel\iniciar-painel.ps1, que sobe
#      API + Node + Edge - NAO e script Python); ou -PainelPid para a
#      raiz de um painel real JA lancado. Os dois precisam estar
#      vivos o tempo todo;
#   5) AMOSTRA CONJUNTA: smoke-cpu-amostra.json com o CPU das duas
#      arvores no inicio e no fim da janela;
#   6) IDENTIDADE: (PID, CreationDate) de cada processo da arvore e
#      vinculada NA LARGADA e no teardown, e conferida ANTES DE
#      QUALQUER Stop-Process (gracioso ou -Force) - pid reciclado
#      nunca e morto por engano;
#   7) TEARDOWN: terminate gracioso em filhos+raiz, espera 5s, kill
#      (-Force) so no sobrevivente com identidade confirmada, e
#      ausencia final confirmada - nenhum filho vivo antes das 2h.
# Aprovado: SMOKE_OK e exit 0. Uso: SmokeDir FRESCO por tentativa; o
# controlador do ensaio 5 so prossegue para as 2h se sair 0.
[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$BuildDir,
  [Parameter(Mandatory=$true)][string]$PythonExe,
  [Parameter(Mandatory=$true)][string]$RunnerPath,
  [Parameter(Mandatory=$true)][string]$SmokeDir,
  [int]$DuracaoS = 30,
  [string]$PainelExe = '',
  [string[]]$PainelArgs = @(),
  [int]$PainelPid = 0,
  [Parameter(ValueFromRemainingArguments=$true)][string[]]$RunnerArgs
)
$ErrorActionPreference = 'Stop'
$wrapper = Join-Path $BuildDir 'ops\host\runner-wrapper-nonadmin.py'
$rpcDir = Join-Path $BuildDir 'ops\host\firewall-rpc'
New-Item -ItemType Directory -Force $SmokeDir | Out-Null
$log = Join-Path $SmokeDir 'smoke-wrapper.log'
if (Test-Path $log) { Remove-Item $log -Force }
$stdoutF = Join-Path $SmokeDir 'smoke-stdout.txt'
$stderrF = Join-Path $SmokeDir 'smoke-stderr.txt'
$marcadoresAntes = @()
if (Test-Path $rpcDir) {
  $marcadoresAntes = @(Get-ChildItem $rpcDir -Filter 'runner-privilege-*.json' -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
}
function Arvore-Pids([int]$raiz) {
  $todos = @($raiz)
  $fila = @($raiz)
  while ($fila.Count -gt 0) {
    $atual = $fila[0]
    if ($fila.Count -gt 1) { $fila = @($fila[1..($fila.Count - 1)]) } else { $fila = @() }
    if ($IsWindows -ne $false) {
      $filhos = @(Get-CimInstance Win32_Process -Filter ("ParentProcessId=" + $atual) -ErrorAction SilentlyContinue | ForEach-Object { $_.ProcessId })
    } else {
      # pwsh fora do Windows nao tem Get-CimInstance: /proc via ps
      $filhos = @(ps -eo pid=,ppid= | ForEach-Object { ($_ -replace '^\s+','') -split '\s+' } | Where-Object { $_.Count -ge 2 -and $_[1] -eq ([string]$atual) } | ForEach-Object { [int]$_[0] })
    }
    foreach ($f in $filhos) {
      if ($todos -notcontains $f) { $todos += $f; $fila += $f }
    }
  }
  return $todos
}
function Criacao-De([int]$pidX) {
  if ($IsWindows -ne $false) {
    $cimX = @(Get-CimInstance Win32_Process -Filter ("ProcessId=" + $pidX) -ErrorAction SilentlyContinue)
    if ($cimX.Count -ne 1) { return $null }
    return $cimX[0].CreationDate
  }
  $pX = Get-Process -Id $pidX -ErrorAction SilentlyContinue
  if ($null -eq $pX) { return $null }
  return $pX.StartTime
}
$identidade = @{}
function Vincula-Identidade([int]$pidX) {
  $c = Criacao-De $pidX
  if ($null -ne $c) { $identidade[[string]$pidX] = $c }
}
function Mesmo-Processo([int]$pidX) {
  # confere ANTES de qualquer stop: o pid existe E tem a MESMA
  # CreationDate vinculada na largada/teardown
  if (-not $identidade.ContainsKey([string]$pidX)) { return $false }
  $c = Criacao-De $pidX
  if ($null -eq $c) { return $false }
  return ($c -eq $identidade[[string]$pidX])
}
function Amostra-Cpu([int[]]$pids) {
  $amostra = @{}
  foreach ($pidAm in $pids) {
    $p = Get-Process -Id $pidAm -ErrorAction SilentlyContinue
    if ($p) { $amostra[[string]$pidAm] = $p.CPU }
  }
  return $amostra
}
$argList = @($wrapper, '--log', $log, '--', $RunnerPath)
if ($RunnerArgs) { $argList = $argList + $RunnerArgs }
$proc = Start-Process -FilePath $PythonExe -ArgumentList $argList -PassThru -NoNewWindow -RedirectStandardOutput $stdoutF -RedirectStandardError $stderrF
$procPainel = $null
if ($PainelPid -gt 0) {
  # raiz do painel REAL ja lancado (ex: pelo operador)
  $procPainel = Get-Process -Id $PainelPid -ErrorAction Stop
} elseif ($PainelExe -ne '') {
  # launcher CANONICO do painel: ex. powershell -File
  # ops\painel\iniciar-painel.ps1 (API + Node + Edge)
  $pOut = Join-Path $SmokeDir 'smoke-painel-stdout.txt'
  $pErr = Join-Path $SmokeDir 'smoke-painel-stderr.txt'
  $procPainel = Start-Process -FilePath $PainelExe -ArgumentList $PainelArgs -PassThru -NoNewWindow -RedirectStandardOutput $pOut -RedirectStandardError $pErr
}
$raizes = @($proc.Id)
if ($procPainel) { $raizes += $procPainel.Id }
# identidade vinculada NA LARGADA (raiz + arvore inicial)
foreach ($r in $raizes) {
  foreach ($pidT in (Arvore-Pids $r)) { Vincula-Identidade $pidT }
}
Start-Sleep -Seconds 2
$cpuInicio = Amostra-Cpu (Arvore-Pids $proc.Id)
$cpuInicioPainel = @{}
if ($procPainel) { $cpuInicioPainel = Amostra-Cpu (Arvore-Pids $procPainel.Id) }
$falha = $null
$morreuCedo = $false
$t0 = Get-Date
while (((Get-Date) - $t0).TotalSeconds -lt $DuracaoS) {
  $proc.Refresh()
  if ($proc.HasExited) { $morreuCedo = $true; break }
  if ($procPainel) {
    $procPainel.Refresh()
    if ($procPainel.HasExited) { $morreuCedo = $true; break }
  }
  Start-Sleep -Seconds 1
}
$cpuFim = Amostra-Cpu (Arvore-Pids $proc.Id)
$cpuFimPainel = @{}
if ($procPainel) { $cpuFimPainel = Amostra-Cpu (Arvore-Pids $procPainel.Id) }
$amostraPath = Join-Path $SmokeDir 'smoke-cpu-amostra.json'
@{ inicio = @{ engine = $cpuInicio; painel = $cpuInicioPainel }
   fim = @{ engine = $cpuFim; painel = $cpuFimPainel }
   duracao_s = $DuracaoS } | ConvertTo-Json -Depth 5 | Set-Content $amostraPath -Encoding UTF8
# teardown: vincula a arvore observada AGORA (filhos novos tambem) e
# confere identidade ANTES DE CADA stop (gracioso e -Force)
foreach ($r in $raizes) {
  foreach ($pidT in (Arvore-Pids $r)) { Vincula-Identidade $pidT }
}
foreach ($r in $raizes) {
  $arvore = Arvore-Pids $r
  [array]::Reverse($arvore)
  foreach ($pidT in $arvore) {
    if (Mesmo-Processo $pidT) {
      Stop-Process -Id $pidT -ErrorAction SilentlyContinue
    }
  }
}
Start-Sleep -Seconds 5
foreach ($pidT in $identidade.Keys) {
  if (Mesmo-Processo ([int]$pidT)) {
    Stop-Process -Id ([int]$pidT) -Force -ErrorAction SilentlyContinue
  }
}
$aindaVivos = @()
$limite = (Get-Date).AddSeconds(10)
foreach ($pidT in $identidade.Keys) {
  while ((Get-Date) -lt $limite) {
    if (-not (Mesmo-Processo ([int]$pidT))) { break }
    Start-Sleep -Milliseconds 500
  }
  if (Mesmo-Processo ([int]$pidT)) { $aindaVivos += $pidT }
}
# checks
if ($morreuCedo) { $falha = 'runner ou painel saiu antes de ' + $DuracaoS + 's (disparo de 2h precisa estar vivo aos 30s)' }
if ($null -eq $falha) {
  $novos = @(Get-ChildItem $rpcDir -Filter 'runner-privilege-*.json' -ErrorAction SilentlyContinue | Where-Object { $marcadoresAntes -notcontains $_.FullName })
  if ($novos.Count -eq 0) { $falha = 'nenhum marcador runner-privilege NOVO em ' + $rpcDir }
}
if ($null -eq $falha -and -not (Test-Path $log)) { $falha = 'log do smoke ausente: ' + $log }
if ($null -eq $falha) {
  $conteudoLog = Get-Content $log -Raw -ErrorAction SilentlyContinue
  if ($conteudoLog -and $conteudoLog.Contains('Traceback')) { $falha = 'traceback no log do smoke' }
}
if ($null -eq $falha -and $aindaVivos.Count -gt 0) {
  $falha = 'processos ainda vivos apos teardown: ' + ($aindaVivos -join ',')
}
if ($null -ne $falha) {
  Write-Output ('SMOKE_FAIL:' + $falha)
  exit 1
}
Write-Output 'SMOKE_OK'
exit 0
