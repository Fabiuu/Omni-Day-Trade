# Testes funcionais pwsh REAIS do supervisor v9+v11 (Driver 02:34/02:41). Sem Windows:
# Get-CimInstance/Get-Process/Stop-Process sao substituidos por fakes sobre
# uma tabela de processos simulada (cobre reutilizacao de PID). O bloco de
# funcoes e EXTRAIDO do ps1 real por marcadores - nada e reescrito aqui.
$ErrorActionPreference = 'Stop'
$script:FakeProc = @()   # @{Pid;Created;Path;Parent;Immortal}
$script:KillLog = @()
$script:LogLines = @()
function Get-CimInstance([string]$ClassName) {
  $script:FakeProc | ForEach-Object {
    [pscustomobject]@{ ProcessId = $_.Pid; ParentProcessId = $_.Parent;
                       CreationDate = $_.Created; ExecutablePath = $_.Path } }
}
function Get-Process { param([int]$Id, $ErrorAction = $null)
  $r = $script:FakeProc | Where-Object { $_.Pid -eq $Id } | Select-Object -First 1
  if ($null -eq $r) { return $null }
  [pscustomobject]@{ Id = $r.Pid; StartTime = $r.Created; Path = $r.Path }
}
function Stop-Process { param([int]$Id, [switch]$Force, $ErrorAction = $null)
  $script:KillLog += $Id
  $r = $script:FakeProc | Where-Object { $_.Pid -eq $Id } | Select-Object -First 1
  if ($null -ne $r -and $r.Immortal) { return }  # kill sem efeito
  $script:FakeProc = @($script:FakeProc | Where-Object { $_.Pid -ne $Id })
}
function Log([string]$m) { $script:LogLines += $m }

$src = Get-Content -Raw (Join-Path $PSScriptRoot 'supvervisao_ensaio5.ps1')
$start = $src.IndexOf('$script:KnownTree = @{}')
$end = $src.IndexOf('$CleanStatus =')
if ($start -lt 0 -or $end -lt 0 -or $end -le $start) { throw 'bloco de funcoes nao encontrado' }
Invoke-Expression $src.Substring($start, $end - $start)

$T1 = [datetime]'2026-11-21T10:00:00'; $T2 = $T1.AddSeconds(1); $T9 = $T1.AddHours(1)
$fail = 0
function Check([bool]$cond, [string]$name) {
  if ($cond) { Write-Output "PASS $name" } else { Write-Output "FAIL $name"; $script:fail++ }
}

# --- Caso 1: PID reutilizado com outro Created (raiz E filho) ---
$script:FakeProc = @(
  @{Pid=1000;Created=$T1;Path='C:\venv\pythonw.exe';Parent=900},
  @{Pid=1001;Created=$T2;Path='C:\venv\pythonw.exe';Parent=1000})
Update-Tree 1000 $T1
Check ($script:KnownTree.Count -eq 2) 'c1: arvore rastreada (raiz+filho)'
$script:FakeProc = @(
  @{Pid=1000;Created=$T9;Path='C:\other\evil.exe';Parent=900},
  @{Pid=1002;Created=$T9;Path='C:\other\evil2.exe';Parent=1000})
Update-Tree 1000 $T1
Check (-not $script:KnownTree.ContainsKey(1002)) 'c1: filho do PID reutilizado NAO entra'
Check ($script:KnownTree[1000].Created -eq $T1) 'c1: registro da raiz NAO sobrescrito'
$script:FakeProc = @(
  @{Pid=1000;Created=$T1;Path='C:\venv\pythonw.exe';Parent=900},
  @{Pid=1001;Created=$T9;Path='C:\other\evil.exe';Parent=1000},
  @{Pid=1003;Created=$T9;Path='C:\other\evil3.exe';Parent=1001})
Update-Tree 1000 $T1
Check ($script:KnownTree[1001].Created -eq $T2) 'c1: registro do filho NAO sobrescrito'
Check (-not $script:KnownTree.ContainsKey(1003)) 'c1: filho do filho-estranho NAO entra'

# --- Caso 2: raiz sai com filho vivo no fim NORMAL ---
$script:KnownTree = @{}
$script:KillLog = @()
$script:FakeProc = @( @{Pid=2001;Created=$T2;Path='C:\venv\pythonw.exe';Parent=2000} )
$script:KnownTree[2000] = @{Created=$T1;Path='C:\venv\pythonw.exe';Parent=900}
$script:KnownTree[2001] = @{Created=$T2;Path='C:\venv\pythonw.exe';Parent=2000}
$inc = Close-ExecTree 1
Check ($null -eq $inc) 'c2: gate fecha o resto sem incidente'
Check ($script:KillLog -contains 2001) 'c2: filho morto com identidade conferida'
Check ((Get-Survivors).Count -eq 0) 'c2: arvore vazia antes do proximo ciclo'
Check ($script:TreeHistory.ContainsKey(1)) 'c2: arvore arquivada por execucao'
Check ($script:KnownTree.Count -eq 0) 'c2: escopo limpo para a proxima execucao'
# 2b: filho que sobrevive ao kill = INCIDENTE (nunca runner em paralelo)
$script:KnownTree = @{}
$script:KillLog = @()
$script:FakeProc = @( @{Pid=2001;Created=$T2;Path='C:\venv\pythonw.exe';Parent=2000;Immortal=$true} )
$script:KnownTree[2000] = @{Created=$T1;Path='C:\venv\pythonw.exe';Parent=900}
$script:KnownTree[2001] = @{Created=$T2;Path='C:\venv\pythonw.exe';Parent=2000}
$inc = Close-ExecTree 2
Check ($null -ne $inc -and $inc -match 'sobreviveram') 'c2b: filho imortal = INCIDENTE'
Check ($script:TreeHistory.ContainsKey(2) -and $script:KnownTree.Count -eq 0) 'c2b: historico fechado mesmo no incidente'

# --- Caso 3: segunda execucao com PID reutilizado ---
$script:FakeProc = @(
  @{Pid=3000;Created=$T9;Path='C:\venv\pythonw.exe';Parent=900},
  @{Pid=2001;Created=$T9;Path='C:\venv\pythonw.exe';Parent=3000})
Update-Tree 3000 $T9
Check ($script:KnownTree.ContainsKey(3000)) 'c3: nova raiz rastreada'
Check ($script:KnownTree[2001].Created -eq $T9) 'c3: PID reutilizado registrado com identidade NOVA'
Check ($script:TreeHistory[1][2001].Created -eq $T2) 'c3: historico da exec 1 intacto'

# --- Regressao: Stop-Tree mantido (raiz viva, raiz morta+filho, estranho) ---
$script:KnownTree = @{}
$script:KillLog = @()
$script:FakeProc = @(
  @{Pid=4000;Created=$T1;Path='C:\venv\pythonw.exe';Parent=900},
  @{Pid=4001;Created=$T2;Path='C:\venv\pythonw.exe';Parent=4000})
$r = Stop-Tree 4000 'C:\venv\pythonw.exe' $T1
Check ($r -eq $true -and $script:FakeProc.Count -eq 0) 'reg: raiz viva, arvore morta, True'
$script:KnownTree = @{}
$script:KillLog = @()
$script:FakeProc = @( @{Pid=4001;Created=$T2;Path='C:\venv\pythonw.exe';Parent=4000} )
$script:KnownTree[4000] = @{Created=$T1;Path='C:\venv\pythonw.exe';Parent=900}
$script:KnownTree[4001] = @{Created=$T2;Path='C:\venv\pythonw.exe';Parent=4000}
$r = Stop-Tree 4000 'C:\venv\pythonw.exe' $T1
Check ($r -eq $true -and (Get-Survivors).Count -eq 0) 'reg: raiz morta, filho morto, True'
$script:KnownTree = @{}
$script:KillLog = @()
$script:FakeProc = @( @{Pid=4000;Created=$T9;Path='C:\other\evil.exe';Parent=900} )
$r = Stop-Tree 4000 'C:\venv\pythonw.exe' $T1
Check ($r -eq $false -and $script:FakeProc.Count -eq 1 -and $script:KillLog.Count -eq 0) 'reg: PID reutilizado, estranho intacto, False'

# --- Caso 4 (v11, Driver 02:41): estado por SESSAO (trial_id) -
# db/work COMPARTILHADOS entre tentativas da mesma sessao; attempt_<N>
# so para logs; duas sessoes NUNCA dividem pasta nem estado. ---
$base = Join-Path $PSScriptRoot '.test-trialdirs'
$t1 = New-TrialDir $base
$a1 = New-AttemptDir $t1 1
$a2 = New-AttemptDir $t1 2
Check ($t1.TrialId -match '^trial_\d{8}-\d{6}(_\d+)?$') 'c4: trial_id com timestamp'
Check ((Test-Path $t1.TrialDir) -and (Test-Path $t1.WorkRoot)) 'c4: pasta da sessao + work criadas UMA vez'
Check ($t1.DbPath -eq (Join-Path $t1.TrialDir 'run.sqlite')) 'c4: run.sqlite na RAIZ da sessao (compartilhado)'
Check ($a1.Log -like '*attempt_001*' -and $a2.Log -like '*attempt_002*') 'c4: logs em attempt_<N> por tentativa'
Check ($a1.AttemptDir.StartsWith($t1.TrialDir) -and -not $a1.Log.Equals($t1.DbPath)) 'c4: attempt vive DENTRO da sessao, sem db proprio'
Check (-not (Test-Path (Join-Path $a1.AttemptDir 'run.sqlite'))) 'c4: tentativa NAO ganha run.sqlite (estado e da sessao)'
$t2 = New-TrialDir $base
Check ($t2.TrialDir -ne $t1.TrialDir) 'c4: duas sessoes = pastas DISTINTAS (mesmo segundo, sem vazamento)'
Check ($t2.DbPath -ne $t1.DbPath -and $t2.WorkRoot -ne $t1.WorkRoot) 'c4: db/work nao vazam entre sessoes'
Remove-Item -Recurse -Force $base -ErrorAction SilentlyContinue

Write-Output ("RESULTADO: " + $(if ($fail -eq 0) { 'TODOS VERDES' } else { "$fail FALHAS" }))
exit $(if ($fail -eq 0) { 0 } else { 1 })
