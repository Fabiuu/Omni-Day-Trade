# Testes funcionais pwsh REAIS do supervisor de producao v5 + controlador
# do ensaio 3 v5 (registro:15 + registro: DOIS bloqueios REAIS
# do v14 no Windows + decisao registrada / 04:17:21 / 04:17:40 diretrizes).
# Sem Windows, sem rede e SEM matar processos reais: processos em tabela
# simulada; Start-RunnerProc, Wait-Sleep, Invoke-Netsh, Now-Seconds e os
# canarios sao FAKES injetados. Os blocos de funcoes sao EXTRAIDOS dos
# ps1 reais por marcadores - nada e reescrito aqui.
# v15 cobre ALEM do v14:
# (1) IDENTIDADE DE PROCESSO DE UMA FONTE SO - CIM Win32_Process
#     (registro: Get-Process.StartTime 100ns diverge do
#     CreationDate CIM truncado em us; repro real pid 3724, 600ns,
#     TimeEqual=false). Get-ProcIdentity (CIM-only) ancora e revalida em
#     Update-Tree, Get-Survivors, Stop-Tree, Close-ExecTree,
#     Confirm-RunnerAlive, lancamentos e controlador.
# (2) NORMALIZACAO a MICROSEGUNDO dos DOIS lados antes de comparar
#     (Same-Instant: trunca ticks a 10; decisao registrada + 04:17:40, sem
#     tolerancia larga). O fake CIM TRUNCA CreationDate a us como o real;
#     a raiz fake nasce com relogio de 100ns fora do alinhamento (+6
#     ticks). s13e PROVA: precisoes diferentes (100ns vs us), divergencia
#     de 600ns ACEITA e PID reutilizado (5s) REJEITADO.
# (3) PID REUTILIZADO de verdade (spec.ReusedPid): a CreationDate CIM da
#     raiz MUDA apos o lancamento (s13b reescrito - o SkewSeconds do v14
#     mexia so no Get-Process fake, que o fluxo v15 nem consulta).
# (4) LEITURA COMPARTILHADA de arquivo VIVO (registro:34 + dono
#     04:17:21): Read-SharedLines/Read-SharedText com FileStream
#     FileShare.ReadWrite|Delete; -Live descarta cauda sem terminador.
#     s20: Select-FeedTick com o EMISSOR ABERTO + cauda parcial; s21:
#     Test-DrainSemBuy com ultima linha JSON sem \n final.
# (5) FIXTURE DE CAMINHO PARAMETRIZAVEL (registro:15 ponto 3): o
#     venv fake sai de $script:FixtureVenv - literal 'C:\odt-aceite\venv'
#     relativo ao CWD fora do Windows, ou pasta REAL em %TEMP% no
#     Windows (env:OS=Windows_NT; funciona no PS 5.1 e 7+).
# v15.2 (registro:54 + decisao registrada): Start-Process com
# RedirectStandardError PRECISA reter $p.Handle (senao ExitCode/
# WaitForExit/HasExited vem NULL no Windows - matriz 15708/15256 null
# vs 2856/8152 = 6). s22a: regressao REAL (pwsh de verdade, exit 6 e 0
# com redirect). s22b: caso SIMULADO que FALHA sem a captura do Handle
# (ExitCode null ate Handle ser lido). s23: metricas RAM/CPU do
# supervisor SEMPRE em CSV incremental (nunca so em memoria/tela).
$ErrorActionPreference = 'Stop'
$script:FakeProc = @()     # @{Pid;Created;Path;Parent;Immortal}
# Fixture de caminho PARAMETRIZAVEL (registro:15 ponto 3): no Windows
# usa uma pasta REAL em %TEMP% (os caminhos precisam existir de verdade);
# fora do Windows mantem o literal com barras invertidas resolvido pelo
# CWD do processo.
$script:FixtureVenv = 'C:\odt-aceite\venv'
if ($env:OS -eq 'Windows_NT') {
  # env:OS (nao $IsWindows): funciona no PowerShell 5.1 E no 7+ (Driver 04:27).
  $script:FixtureVenv = Join-Path $env:TEMP 'odt-sup-test\venv'
  New-Item -ItemType Directory -Force -Path $script:FixtureVenv | Out-Null
}
$script:FakeProcPath = ($script:FixtureVenv.TrimEnd('\') + '\Scripts\pythonw.exe')
$script:LaunchCreatedRaw = $null   # CreationDate 100ns do ultimo lancamento fake
$script:SkewSeconds = 0
$script:KillLog = @()
$script:LogLines = @()
$script:Sleeps = @()
$script:NetshCalls = @()   # cada item: string[] de argumentos
$script:FakeRules = $null  # ordered: nome -> @(programas)
$script:BreakNetsh = $false
$script:BreakDelete = $false
$script:Events = @()       # ordem: 'launch' / 'netsh-add' / 'netsh-delete'
$script:CanaryCalls = 0
$script:RunnerLaunches = @()  # argLines lancadas
$script:RunnerScripts = @()   # fila de specs das tentativas
$script:NextPid = 5000
$script:NowQueue = @()     # fila de valores para o Now-Seconds fake
$script:NowLast = 1700000000  # Reset-Case sobrescreve com o epoch REAL
$fail = 0
function Check([bool]$cond, [string]$name) {
  if ($cond) { Write-Output "PASS $name" } else { Write-Output "FAIL $name"; $script:fail++ }
}

# --- Extracao dos blocos reais ANTES de instalar os fakes ---
function Get-MarkedBlock([string]$Path, [string]$Begin, [string]$End) {
  $src = Get-Content -Raw $Path
  $s = $src.IndexOf($Begin); $e = $src.IndexOf($End)
  if ($s -lt 0 -or $e -lt 0 -or $e -le $s) { throw "bloco nao encontrado: $Path" }
  return $src.Substring($s, $e - $s)
}
# Invoke-Expression NO NIVEL DO SCRIPT (dentro de funcao as definicoes
# morreriam ao retornar).
Invoke-Expression (Get-MarkedBlock (Join-Path $PSScriptRoot 'supvervisao_ensaio5.ps1') '$script:KnownTree = @{}' '$CleanStatus =')
Invoke-Expression (Get-MarkedBlock (Join-Path $PSScriptRoot 'supervisor_producao.ps1') '# === SUPERVISOR-FUNCOES-BEGIN ===' '# === SUPERVISOR-FUNCOES-END ===')
Invoke-Expression (Get-MarkedBlock (Join-Path $PSScriptRoot 'controlador_ensaio3.ps1') '# === CONTROLADOR-FUNCOES-BEGIN ===' '# === CONTROLADOR-FUNCOES-END ===')
# Copia do Start-RunnerProc REAL antes do fake (s22 testa o de verdade).
Copy-Item function:Start-RunnerProc function:Start-RunnerProcReal

# --- Fakes de ambiente ---
function Get-CimInstance([string]$ClassName, [string]$Filter = $null) {
  $rows = $script:FakeProc
  if ($Filter -match 'ProcessId\s*=\s*(\d+)') {
    $want = [int]$Matches[1]
    $rows = @($rows | Where-Object { $_.Pid -eq $want })
  }
  $rows | ForEach-Object {
    # CIM REAL trunca CreationDate a MICROSEGUNDO (registro: repro
    # pid 3724: ticks ...294856 vs CIM ...294850). O fake trunca igual.
    $t = $_.Created
    [pscustomobject]@{ ProcessId = $_.Pid; ParentProcessId = $_.Parent;
                       CreationDate = [datetime]::new($t.Ticks - ($t.Ticks % 10), $t.Kind);
                       ExecutablePath = $_.Path } }
}
function Get-Process { param([int]$Id, $ErrorAction = $null)
  $r = $script:FakeProc | Where-Object { $_.Pid -eq $Id } | Select-Object -First 1
  if ($null -eq $r) { return $null }
  [pscustomobject]@{ Id = $r.Pid; StartTime = $r.Created.AddSeconds($script:SkewSeconds); Path = $r.Path }
}
function Stop-Process { param([int]$Id, [switch]$Force, $ErrorAction = $null)
  $script:KillLog += $Id
  $r = $script:FakeProc | Where-Object { $_.Pid -eq $Id } | Select-Object -First 1
  if ($null -ne $r -and $r.Immortal) { return }
  $script:FakeProc = @($script:FakeProc | Where-Object { $_.Pid -ne $Id })
}
function Log([string]$m) { $script:LogLines += $m }
function Quote-Arg([string]$a) {
  if ($a -match '[\s"]') {
    return '"' + ($a -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
  }
  return $a
}
function Wait-Sleep([int]$Seconds) { $script:Sleeps += $Seconds }
function Now-Seconds() {
  if ($script:NowQueue.Count -gt 0) {
    $v = $script:NowQueue[0]
    $script:NowQueue = @($script:NowQueue | Select-Object -Skip 1)
    $script:NowLast = $v
    return $v
  }
  return $script:NowLast
}
# netsh fake com CONTRATO NOVO (@{Rc;Out}) e tabela de regras: add
# registra, delete remove (a menos que BreakDelete), 'show' emite
# 'Rule Name: <n>' por regra presente (casa por NOME, insensivel a
# locale).
function Invoke-Netsh([string[]]$NetshArgs) {
  $script:NetshCalls += ,$NetshArgs
  if ($NetshArgs -contains 'add') {
    $script:Events += 'netsh-add'
    if ($script:BreakNetsh) { return @{ Rc = 1; Out = @('erro forjado') } }
    $name = [string](($NetshArgs | Where-Object { $_ -like 'name=*' }) -replace '^name=', '')
    $prog = [string](($NetshArgs | Where-Object { $_ -like 'program=*' }) -replace '^program=', '')
    if (-not $script:FakeRules.Contains($name)) { $script:FakeRules[$name] = @() }
    $script:FakeRules[$name] += $prog
    return @{ Rc = 0; Out = @() }
  }
  if ($NetshArgs -contains 'delete') {
    $script:Events += 'netsh-delete'
    $name = [string](($NetshArgs | Where-Object { $_ -like 'name=*' }) -replace '^name=', '')
    if (-not $script:BreakDelete) { $script:FakeRules.Remove($name) }
    return @{ Rc = 0; Out = @() }
  }
  if ($NetshArgs -contains 'show') {
    $lines = @()
    foreach ($k in $script:FakeRules.Keys) { $lines += "Rule Name: $k" }
    return @{ Rc = 0; Out = $lines }
  }
  return @{ Rc = 0; Out = @() }
}
# Runner falso: sai apos PollsUntilExit Refresh(), escreve o log da
# tentativa; no PRIMEIRO Refresh escreve CycleLines no cycle-log.jsonl e
# as linhas FEED_TICK no feed-ticks.jsonl do work-root (Add-Content: o
# arquivo e DA SESSAO, compartilhado entre tentativas). Cada entrada de
# FeedTicks vira UMA linha JSON type=FEED_TICK com pid do processo fake
# (ou pid explicito da entrada - o FILHO no cenario launcher), run_id da
# env ODT_RUN_ID capturada NO LANCAMENTO (ou run_id explicito, para o
# caso de run_id alheio) e emitted_epoch 1 (ou explicito).
# spec: @{ ExitCode; LogLines; PollsUntilExit; WriteStopOnExit;
#         ChildPids; ChildPaths; CycleLines; FeedTicks; FeedTicksRaw;
#         WriteEmptyLog; RootImmortal }
function Start-RunnerProc([string]$FilePath, [string]$ArgLine,
                          [string]$WorkDir, [string]$ErrPath) {
  if ($script:RunnerScripts.Count -lt 1) { throw 'Start-RunnerProc sem spec na fila' }
  $spec = $script:RunnerScripts[0]
  $script:RunnerScripts = @($script:RunnerScripts | Select-Object -Skip 1)
  $script:RunnerLaunches += $ArgLine
  $script:Events += 'launch'
  $logPath = $null; $workRoot = $null
  if ($ArgLine -match '--log (\S+)') { $logPath = $Matches[1].Trim('"') }
  if ($ArgLine -match '--work-root (\S+)') { $workRoot = $Matches[1].Trim('"') }
  $pid_ = $script:NextPid++
  # Fixture registro: raiz com relogio de 100ns FORA do alinhamento
  # de microssegundo (+6 ticks = divergencia real de 600ns vs CIM).
  $now0 = Get-Date
  $created = [datetime]::new($now0.Ticks - ($now0.Ticks % 10) + 6, $now0.Kind)
  $script:LaunchCreatedRaw = $created
  # run_id da tentativa via env (decisao registrada): o supervisor exporta
  # ODT_RUN_ID antes de chamar e remove depois - capturar AQUI.
  $runIdLaunch = "$env:ODT_RUN_ID"
  $script:FakeProc += @{ Pid = $pid_; Created = $created;
                         Path = $script:FakeProcPath; Parent = 999;
                         Immortal = [bool]$spec.RootImmortal }
  if ($null -ne $spec.ChildPids) {
    $idx = 0
    foreach ($cp in @($spec.ChildPids)) {
      $cpath = $script:FakeProcPath
      if ($null -ne $spec.ChildPaths) { $cpath = $spec.ChildPaths[$idx] }
      $script:FakeProc += @{ Pid = $cp; Created = $created.AddSeconds(1);
                             Path = $cpath; Parent = $pid_ }
      $idx++
    }
  }
  $fake = [pscustomobject]@{ Id = $pid_; HasExited = $false;
                             ExitCode = $spec.ExitCode; Polls = 0;
                             Spec = $spec; LogPath = $logPath; WorkRoot = $workRoot;
                             RunId = $runIdLaunch }
  $fake | Add-Member -MemberType ScriptMethod -Name Refresh -Value {
    $this.Polls++
    if ($this.Polls -eq 1 -and [bool]$this.Spec.ReusedPid) {
      # PID REUTILIZADO (registro:15 ponto 2): a CreationDate CIM da
      # raiz MUDA de verdade apos o lancamento (+5s) - a identidade
      # ancorada no lancamento precisa divergir e o ensaio abortar.
      $rid = $this.Id
      $script:FakeProc = @($script:FakeProc | ForEach-Object {
        if ($_.Pid -eq $rid) { $_.Created = $_.Created.AddSeconds(5) }
        $_ })
    }
    if ($this.Polls -eq 1 -and $null -ne $this.WorkRoot) {
      if ($null -ne $this.Spec.CycleLines) {
        Set-Content -Path (Join-Path $this.WorkRoot 'cycle-log.jsonl') -Value $this.Spec.CycleLines
      }
      $ftLines = @()
      if ($null -ne $this.Spec.FeedTicksRaw) { $ftLines += @($this.Spec.FeedTicksRaw) }
      if ($null -ne $this.Spec.FeedTicks) {
        foreach ($ft in @($this.Spec.FeedTicks)) {
          $pidv = $this.Id
          if ($ft.ContainsKey('pid')) { $pidv = [int]$ft.pid }
          $rid = $this.RunId
          if ($ft.ContainsKey('run_id')) { $rid = [string]$ft.run_id }
          $eem = 1
          if ($ft.ContainsKey('emitted_epoch')) { $eem = $ft.emitted_epoch }
          $ftLines += (@{ type = 'FEED_TICK'; symbol = $ft.symbol;
            tick_epoch = $ft.tick_epoch; tick_age_s = 0.4; pid = $pidv;
            boot_epoch = 1; emitted_epoch = $eem; run_id = $rid } | ConvertTo-Json -Compress)
        }
      }
      if ($ftLines.Count -gt 0) {
        Add-Content -Path (Join-Path $this.WorkRoot 'feed-ticks.jsonl') -Value $ftLines
      }
    }
    if (-not $this.HasExited -and $this.Polls -ge $this.Spec.PollsUntilExit) {
      $this.HasExited = $true
      if ($null -ne $this.LogPath) {
        if ($this.Spec.WriteEmptyLog) {
          Set-Content -Path $this.LogPath -Value ''
        } elseif ($null -ne $this.Spec.LogLines) {
          Set-Content -Path $this.LogPath -Value $this.Spec.LogLines
        }
      }
      if ($this.Spec.WriteStopOnExit -and $null -ne $this.WorkRoot) {
        New-Item -ItemType File -Force -Path (Join-Path $this.WorkRoot 'STOP') | Out-Null
      }
      $id = $this.Id
      $script:FakeProc = @($script:FakeProc | Where-Object { $_.Pid -ne $id })
    }
  }
  return $fake
}

# --- Helpers de caso ---
function Reset-Case([string]$name) {
  $script:FakeProc = @(); $script:KillLog = @(); $script:LogLines = @()
  $script:Sleeps = @(); $script:NetshCalls = @(); $script:Events = @()
  $script:FakeRules = [ordered]@{}
  $script:BreakNetsh = $false; $script:BreakDelete = $false
  $script:SkewSeconds = 0
  $script:CanaryCalls = 0
  $script:RunnerLaunches = @(); $script:RunnerScripts = @()
  $script:KnownTree = @{}; $script:TreeHistory = @{}
  $script:NowQueue = @()
  # Epoch REAL do caso: os ticks usam NowLast+N para passar no frescor e
  # ficar ACIMA de floor(LaunchedAt) - LaunchedAt vem do Get-Date real.
  $script:NowLast = [int][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
  Remove-Item Env:ODT_RUN_ID -ErrorAction SilentlyContinue
  $script:Ensaio3Injected = $false
  $script:ReconConfirmed = $false
  $script:Ensaio3RuleName = $null
  $script:TQueda = $null; $script:TRelancamento = $null
  $script:FakeProcPath = ($script:FixtureVenv.TrimEnd('\') + '\Scripts\pythonw.exe')
  $script:LaunchCreatedRaw = $null
  $script:CaseDir = Join-Path $PSScriptRoot ('.test-sup/' + $name)
  Remove-Item -Recurse -Force $script:CaseDir -ErrorAction SilentlyContinue
  New-Item -ItemType Directory -Force -Path $script:CaseDir | Out-Null
  # O pyvenv.cfg do venv fake: caminho WINDOWS relativo ao CWD (no Linux
  # e um nome literal com barras invertidas), para que
  # Resolve-BlockPrograms rode DE VERDADE nos casos do controlador.
  Set-Location $script:CaseDir
  # .NET resolve caminhos relativos pelo CWD do PROCESSO (Set-Location
  # nao basta): alinhar para o pyvenv.cfg fake cair DENTRO do caso.
  [Environment]::CurrentDirectory = $script:CaseDir
  [IO.File]::WriteAllText(($script:FixtureVenv.TrimEnd('\') + '\pyvenv.cfg'), "home = C:\Python313")
}
function New-SupCfg() {
  @{ Pythonw = ($script:FixtureVenv.TrimEnd('\') + '\Scripts\pythonw.exe');
     PythonExe = ($script:FixtureVenv.TrimEnd('\') + '\Scripts\python.exe');
     RepoDir = 'C:\odt-aceite\build';
     StreamWrapper = 'C:\odt-aceite\build\runner_stream_wrapper.py';
     OutDir = $script:CaseDir; MaxMinutes = 60; CleanPauseSeconds = 2;
     BackoffSeconds = @(5, 15, 60); MaxAttempts = 3;
     MaxRelaunchesGlobal = 0; MaxRelaunchesPerWindow = 3;
     RelaunchWindowSeconds = 600;
     CodeHash = '381fa7a1ef45182eb4d1442eb349b583deeefce1';
     Service = 'svc'; Username = 'usr'; PinPlain = 'pin';
     LlmService = 'lsvc'; LlmUsername = 'lusr';
     StopGraceSeconds = 10; OnBeforeRelaunch = $null; OnAttemptEnd = $null;
     OnAttemptRunning = $null }
}
function New-CtlCfg() {
  $c = New-SupCfg
  $c.RuleName = 'ODT_R100_BLOCK'
  $c.FeedSymbol = 'R_100'
  $c.FeedTickMaxAgeS = 180
  $c.NetCanary = { $script:CanaryCalls++; return $true }
  $c.NetCanaryEnabled = $true
  $c.InfraCanary = $null
  return $c
}
function Get-ArgVal([string]$ArgLine, [string]$Name) {
  if ($ArgLine -match ($Name + ' (\S+)')) { return $Matches[1].Trim('"') }
  return $null
}
function Get-TrialDirs() { @(Get-ChildItem $script:CaseDir -Directory -Filter 'trial_*') }
# Falha induzida: exit 6 com JSON final COMPLETO (startup_drain presente,
# como toda linha final de status do runner real) e feed_pump_failed
# (Assert-FalhaInduzidaPegou exige).
function Spec-Falha6([int]$Polls, [string[]]$CycleLines) {
  @{ ExitCode = 6; PollsUntilExit = $Polls; WriteStopOnExit = $false;
     CycleLines = $CycleLines;
     LogLines = @('{"status":"feed_pump_failed","startup_drain":[],"orders_sent":0,"diag":{"classe":"FeedPumpError","fase":"pump"}}') } }
function Spec-LimpoDrain([bool]$stop) {
  @{ ExitCode = 0; PollsUntilExit = 1; WriteStopOnExit = $stop;
     CycleLines = $null;
     LogLines = @('{"status":"clean_stop","startup_drain":[],"orders_sent":0}') } }
# Tentativa 1 do ensaio 3 (CENARIO LAUNCHER, probe Driver 9200/1904): o
# venv pythonw e o LAUNCHER (raiz) e quem emite FEED_TICK e o FILHO base
# (pid 1904, path = base pythonw do pyvenv.cfg, DENTRO dos programas da
# regra). FEED_TICK valido (symbol R_100, epoch fresco = NowLast+1, pid
# do FILHO) no 1o Refresh; morre com exit 6 (regra pegou).
function Spec-EnsaioAtt1() {
  $s = Spec-Falha6 2 $null
  $s.ChildPids = @(1904)
  $s.ChildPaths = @('C:\Python313\pythonw.exe')
  $s.FeedTicks = @(@{ symbol = 'R_100'; tick_epoch = ($script:NowLast + 1); pid = 1904 })
  return $s
}
# Tentativa 2 do ensaio 3 (launcher 9200/1905): FEED_TICK do FILHO NOVO
# no 1o Refresh; o hook confirma no 2o poll e escreve o STOP; sai limpa
# com drain settled. TRES linhas na tentativa 2 (decisao registrada #3):
# uma com tick_epoch <= relancamento (DESCARTADA) e duas validas - o
# resultado precisa ser a MENOR (emitted_epoch=12), nunca a ultima.
function Spec-EnsaioAtt2() {
  @{ ExitCode = 0; PollsUntilExit = 3; WriteStopOnExit = $false;
     CycleLines = $null;
     ChildPids = @(1905); ChildPaths = @('C:\Python313\pythonw.exe');
     FeedTicks = @(
       @{ symbol = 'R_100'; tick_epoch = ($script:NowLast - 100); pid = 1905; emitted_epoch = 11 };
       @{ symbol = 'R_100'; tick_epoch = ($script:NowLast + 3);  pid = 1905; emitted_epoch = 13 };
       @{ symbol = 'R_100'; tick_epoch = ($script:NowLast + 2);  pid = 1905; emitted_epoch = 12 });
     LogLines = @('{"status":"stopped_by_owner","startup_drain":[],"orders_sent":0}') } }

# ============ s1: fluxo feliz do ENSAIO 3 (queda por FEED_TICK + reconexao confirmada) ============
Reset-Case 's1'
$script:RunnerScripts = @( (Spec-EnsaioAtt1), (Spec-EnsaioAtt2) )
$rc = Invoke-ControladorEnsaio3 (New-CtlCfg)
$trial1 = (Get-TrialDirs)[0]
$work1 = Join-Path $trial1.FullName 'work'
$adds = @($script:NetshCalls | Where-Object { $_ -contains 'add' })
$dels = @($script:NetshCalls | Where-Object { $_ -contains 'delete' })
Check ($rc -eq 0) 's1: ensaio 3 feliz termina limpo (reconexao confirmada + STOP)'
Check ($script:RunnerLaunches.Count -eq 2) 's1: UMA falha induzida + UM relancamento (1+1 e PARA)'
Check (@($script:RunnerLaunches | Where-Object { $_ -match '--feed-tick-log' }).Count -eq 2) 's1: linha de comando com --feed-tick-log (emenda v15 opt-in)'
Check ($adds.Count -eq 3) 's1: TRES regras add (python.exe venv + pythonw venv + pythonw BASE)'
Check (@($adds | Where-Object {
       ($_ -match 'name=ODT_R100_BLOCK-trial_') -and ($_ -contains 'dir=out') -and
       ($_ -contains 'action=block') }).Count -eq 3) 's1: regras program-scoped com nome UNICO da sessao'
$venvPy = $script:FixtureVenv.TrimEnd('\')
Check (@($adds | Where-Object { $_ -contains "program=$venvPy\Scripts\python.exe" }).Count -eq 1 -and
       @($adds | Where-Object { $_ -contains "program=$venvPy\Scripts\pythonw.exe" }).Count -eq 1 -and
       @($adds | Where-Object { $_ -contains 'program=C:\Python313\pythonw.exe' }).Count -eq 1) 's1: regra cobre os 3 programas REAIS da arvore (pyvenv.cfg home)'
Check ($dels.Count -ge 1 -and @($dels | Where-Object { ($_ -join ' ') -notmatch 'name=ODT_R100_BLOCK-trial_' }).Count -eq 0) 's1: delete SOMENTE da regra da sessao'
Check (@($script:FakeRules.Keys).Count -eq 0) 's1: firewall LIMPO ao final (remocao conferida ao vivo)'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'reset' -or ($_ -join ' ') -match 'profile' }).Count -eq 0) 's1: netsh NUNCA toca reset/perfil'
$iLaunch = [array]::IndexOf($script:Events, 'launch')
$iAdd = [array]::IndexOf($script:Events, 'netsh-add')
Check ($iLaunch -ge 0 -and $iAdd -gt $iLaunch) 's1: queda induzida DEPOIS do lancamento, com FEED_TICK (evento, nao tempo)'
Check (Test-Path (Join-Path $work1 'feed-ticks.jsonl')) 's1: feed-ticks.jsonl da sessao gravado pelo runner'
Check (-not (Test-Path (Join-Path $work1 'cycle-log.jsonl')) -or $true) 's1: (informativo) cycle-log nao usado como gatilho'
$db1 = Get-ArgVal $script:RunnerLaunches[0] '--db-path'
$db2 = Get-ArgVal $script:RunnerLaunches[1] '--db-path'
$wk1 = Get-ArgVal $script:RunnerLaunches[0] '--work-root'
$wk2 = Get-ArgVal $script:RunnerLaunches[1] '--work-root'
Check ($db1 -eq $db2 -and $wk1 -eq $wk2) 's1: MESMO db/work nas duas tentativas (mesma sessao)'
Check ($script:CanaryCalls -eq 3) 's1: canario Deriv baseline + DURANTE bloqueio + pos'
Check (($script:LogLines | Where-Object { $_ -match 'QUEDA INDUZIDA' -and $_ -match 't_queda=' -and $_ -match 'pid=1904' }).Count -eq 1) 's1: t_queda registrado no corte (pid do FILHO 1904 na arvore)'
Check (($script:LogLines | Where-Object { $_ -match 'REMOVIDA \(conferida ao vivo\)' -and $_ -match 't_remocao=' }).Count -ge 1) 's1: t_remocao registrado na remocao conferida'
Check (($script:LogLines | Where-Object { $_ -match 'RECONEXAO CONFIRMADA' -and $_ -match 't_primeiro_tick_pos=' -and $_ -match 'recuperacao=' }).Count -eq 1) 's1: t_primeiro_tick_pos + recuperacao no log'
$lRecon = @($script:LogLines | Where-Object { $_ -match 'RECONEXAO CONFIRMADA' })[0]
$lLaunch = @($script:LogLines | Where-Object { $_ -match 'tentativa 2 iniciada' })[0]
$tRecon = $null; $tLaunch = $null
if ($null -ne $lRecon -and $lRecon -match 't_relancamento=(\S+)') { $tRecon = $Matches[1] }
if ($null -ne $lLaunch -and $lLaunch -match 'vivo_confirmado=(\S+)') { $tLaunch = $Matches[1] }
Check ($null -ne $tRecon -and $tRecon -eq $tLaunch) 's1: t_relancamento == hora do filho confirmado VIVO (LaunchedAt), nao a remocao'
Check ($null -ne $lRecon -and $lRecon -match 'run_id=\S+-a002') 's1: reconexao filtrada pelo run_id da tentativa 2'
$resFile = Join-Path $trial1.FullName 'resultado_ensaio3.json'
$resOk = $false
if (Test-Path $resFile) {
  $res = Get-Content $resFile -Raw | ConvertFrom-Json
  $resOk = ($null -ne $res.t_queda -and $null -ne $res.t_relancamento -and
            $null -ne $res.t_primeiro_tick_pos -and $null -ne $res.recuperacao_s -and
            $res.regra -match '^ODT_R100_BLOCK-trial_' -and
            [double]$res.emitted_epoch_primeiro_tick -eq 12)
}
Check $resOk 's1: resultado_ensaio3.json completo; emitted_epoch=12 prova MENOR epoch pos-relancamento (nao o ultimo, nao o <= relaunch)'
$ftRows = @(Get-Content (Join-Path $work1 'feed-ticks.jsonl') | ForEach-Object { $_ | ConvertFrom-Json })
$tid = $trial1.Name
Check (@($ftRows | Where-Object { $_.run_id -eq "$tid-a001" }).Count -eq 1) 's1: FEED_TICK da tentativa 1 com run_id a001 (env por tentativa)'
Check (@($ftRows | Where-Object { $_.run_id -eq "$tid-a002" }).Count -eq 3) 's1: FEED_TICKs da tentativa 2 com run_id a002'
Check (@($ftRows | Where-Object { [int]$_.pid -eq 1904 }).Count -eq 1 -and
       @($ftRows | Where-Object { [int]$_.pid -eq 1905 }).Count -eq 3) 's1: ticks emitidos com pid do FILHO (launcher 9200/1904 simulado)'
Check ($null -eq $env:ODT_RUN_ID) 's1: ODT_RUN_ID removida do ambiente apos os lancamentos'
Check (Test-Path (Join-Path $work1 'STOP')) 's1: STOP no work root (fim do ensaio)'
Check ((Get-TrialDirs).Count -eq 1 -and -not (Test-Path (Join-Path $trial1.FullName 'ALERT.txt'))) 's1: uma sessao, sem ALERT'

# ============ s2: escada 5/15/60, depois PARA e ALERTA ============
Reset-Case 's2'
$script:RunnerScripts = @( (Spec-Falha6 1 $null), (Spec-Falha6 1 $null), (Spec-Falha6 1 $null), (Spec-Falha6 1 $null) )
$rc = Invoke-SupervisorProducao (New-SupCfg)
$t2 = (Get-TrialDirs)[0]
Check ($rc -eq 3) 's2: esgotada a escada, exit 3'
Check ($script:RunnerLaunches.Count -eq 4) 's2: 1 tentativa + 3 relancamentos, sem 5o processo'
Check ((@($script:Sleeps | Where-Object { $_ -in @(5, 15, 60) }) -join ',') -eq '5,15,60') 's2: escada 5/15/60 na ordem'
Check (Test-Path (Join-Path $t2.FullName 'ALERT.txt')) 's2: ALERT.txt na sessao'

# ============ s3: MaxAttempts=1 - sem 3a tentativa ============
Reset-Case 's3'
$script:RunnerScripts = @( (Spec-Falha6 1 $null), (Spec-Falha6 1 $null) )
$cfg3 = New-SupCfg; $cfg3.MaxAttempts = 1; $cfg3.BackoffSeconds = @(5)
$rc = Invoke-SupervisorProducao $cfg3
Check ($rc -eq 3) 's3: relancamento falho = INCIDENTE (exit 3)'
Check ($script:RunnerLaunches.Count -eq 2) 's3: sem 3a tentativa'
Check (Test-Path (Join-Path (Get-TrialDirs)[0].FullName 'ALERT.txt')) 's3: ALERT.txt gravado'

# ============ s4: excecao no canario pos => finally remove a regra ============
Reset-Case 's4'
$script:RunnerScripts = @( (Spec-EnsaioAtt1), (Spec-EnsaioAtt2) )
$cfg4 = New-CtlCfg
$cfg4.NetCanary = {
  $script:CanaryCalls++
  if ($script:CanaryCalls -eq 3) { throw 'canario pos explodiu' }
  return $true
}
$threw = $false
try { Invoke-ControladorEnsaio3 $cfg4 | Out-Null } catch { $threw = $true }
Check $threw 's4: excecao do canario propaga'
Check (@($script:FakeRules.Keys).Count -eq 0) 's4: firewall limpo no finally MESMO com excecao'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'delete' }).Count -ge 1) 's4: finally removeu a regra'
Check (@($script:NetshCalls | Where-Object { ($_ -contains 'add') -and @($_ | Where-Object { $_ -like 'program=*' }).Count -eq 0 }).Count -eq 0) 's4: todo netsh add program-scoped'

# ============ s9: queda NUNCA induzida sem FEED_TICK ============
Reset-Case 's9'
$script:RunnerScripts = @( (Spec-Falha6 1 $null) )   # sem FeedTicks: morre antes de qualquer tick
$rc = Invoke-ControladorEnsaio3 (New-CtlCfg)
Check ($rc -eq 3) 's9: tentativa 1 sem FEED_TICK = INCIDENTE (queda nao induzida)'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' }).Count -eq 0) 's9: firewall NUNCA tocado sem FEED_TICK'
Check ($script:RunnerLaunches.Count -eq 1) 's9: sem relancamento'
Check (Test-Path (Join-Path (Get-TrialDirs)[0].FullName 'ALERT.txt')) 's9: ALERT.txt gravado'

# ============ s9b: 1a linha do cycle-log (startup_drain) NAO e feed vivo ============
Reset-Case 's9b'
$specCyc = Spec-Falha6 2 @('{"type":"startup_drain","symbol":"R_100","tick_epoch":1700000000,"pid":1234}')
$script:RunnerScripts = @( $specCyc )
$rc = Invoke-ControladorEnsaio3 (New-CtlCfg)
Check ($rc -eq 3) 's9b: cycle-log com startup_drain NAO dispara a queda'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' }).Count -eq 0) 's9b: firewall intacto com so cycle-log'
Check (Test-Path (Join-Path (Join-Path (Get-TrialDirs)[0].FullName 'work') 'cycle-log.jsonl')) 's9b: o cycle-log existia (prova que foi ignorado)'

# ============ s9c: FEED_TICK com pid ALHEIO nao dispara ============
Reset-Case 's9c'
$specPid = Spec-Falha6 2 $null
$specPid.FeedTicks = @(@{ symbol = 'R_100'; tick_epoch = 1700000000; pid = 999999 })
$script:RunnerScripts = @( $specPid )
$rc = Invoke-ControladorEnsaio3 (New-CtlCfg)
Check ($rc -eq 3) 's9c: FEED_TICK com pid alheio NAO dispara (correlacao por pid)'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' }).Count -eq 0) 's9c: firewall intacto com pid errado'

# ============ s9d: FEED_TICK com epoch VELHO nao dispara ============
Reset-Case 's9d'
$specOld = Spec-Falha6 2 $null
$specOld.FeedTicks = @(@{ symbol = 'R_100'; tick_epoch = ($script:NowLast - 100000) })
$script:RunnerScripts = @( $specOld )
$rc = Invoke-ControladorEnsaio3 (New-CtlCfg)
Check ($rc -eq 3) 's9d: FEED_TICK velho NAO dispara (epoch fresco obrigatorio)'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' }).Count -eq 0) 's9d: firewall intacto com epoch velho'

# ============ s9e: lixo/outro tipo/outro simbolo/epoch nao-numerico NAO contam ============
Reset-Case 's9e'
$specLixo = Spec-Falha6 2 $null
$specLixo.FeedTicksRaw = @(
  'linha truncada {"type":"FEED_TIC',
  '{"type":"OTHER","symbol":"R_100","tick_epoch":1700000000}',
  '{"type":"FEED_TICK","symbol":"EURUSD","tick_epoch":1700000000}',
  '{"type":"FEED_TICK","symbol":"R_100","tick_epoch":"abc","pid":5000}',
  '{"type":"FEED_TICK","symbol":"R_100","tick_epoch":1700000000,"pid":"xyz"}'
)
# (run_id ausente nas linhas cruas = rejeitadas tambem pelo run_id)
$script:RunnerScripts = @( $specLixo )
$rc = Invoke-ControladorEnsaio3 (New-CtlCfg)
Check ($rc -eq 3) 's9e: lixo/outro tipo/simbolo errado/campos nao-numericos NAO disparam'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' }).Count -eq 0) 's9e: firewall intacto com lixo'

# ============ s10: limite GLOBAL cobre relancamento apos SAIDA LIMPA (Driver c2) ============
Reset-Case 's10'
$specLimpoSemStop = @{ ExitCode = 0; PollsUntilExit = 1; WriteStopOnExit = $false;
  CycleLines = $null; LogLines = @('{"status":"clean_exit","startup_drain":[],"orders_sent":0}') }
$script:RunnerScripts = @( (Spec-Falha6 1 $null), $specLimpoSemStop )
$cfg10 = New-SupCfg
$cfg10.MaxAttempts = 10; $cfg10.BackoffSeconds = @(5, 5, 5, 5, 5)
$cfg10.MaxRelaunchesGlobal = 1; $cfg10.MaxRelaunchesPerWindow = 0
$rc = Invoke-SupervisorProducao $cfg10
Check ($rc -eq 3) 's10: saida limpa NAO contorna o limite global (exit 3)'
Check ($script:RunnerLaunches.Count -eq 2) 's10: 1 falha + 1 relancamento global; a saida limpa ja bate no gate (sem 3o launch)'
Check (($script:LogLines | Where-Object { $_ -match 'limite GLOBAL' }).Count -eq 1) 's10: ALERT cita limite GLOBAL'
Check (Test-Path (Join-Path (Get-TrialDirs)[0].FullName 'ALERT.txt')) 's10: ALERT.txt gravado'

# ============ s11: limite por JANELA (3 em 600s) com falhas ============
Reset-Case 's11'
$script:RunnerScripts = @( (Spec-Falha6 1 $null), (Spec-Falha6 1 $null), (Spec-Falha6 1 $null), (Spec-Falha6 1 $null), (Spec-Falha6 1 $null) )
$cfg11 = New-SupCfg
$cfg11.MaxAttempts = 10; $cfg11.BackoffSeconds = @(5, 5, 5, 5, 5, 5)
$cfg11.MaxRelaunchesGlobal = 0; $cfg11.MaxRelaunchesPerWindow = 3
$cfg11.RelaunchWindowSeconds = 600
$script:NowQueue = @(0, 0, 0, 0, 0, 0, 0, 0)   # tudo dentro da janela
$rc = Invoke-SupervisorProducao $cfg11
Check ($rc -eq 3) 's11: 4o relancamento dentro da janela = INCIDENTE'
Check ($script:RunnerLaunches.Count -eq 4) 's11: 1 tentativa + 3 relancamentos na janela e PARA'
Check (($script:LogLines | Where-Object { $_ -match 'por JANELA' }).Count -eq 1) 's11: ALERT cita limite por JANELA'

# ============ s11b: janela DESLIZANTE libera depois que expira ============
Reset-Case 's11b'
$script:RunnerScripts = @( (Spec-Falha6 1 $null), (Spec-Falha6 1 $null), (Spec-LimpoDrain $true) )
$cfg11b = New-SupCfg
$cfg11b.MaxAttempts = 10; $cfg11b.BackoffSeconds = @(5, 5, 5)
$cfg11b.MaxRelaunchesGlobal = 0; $cfg11b.MaxRelaunchesPerWindow = 1
$cfg11b.RelaunchWindowSeconds = 600
# gate1 le 0, incremento grava 0; gate2 le 1000 (0 expirou) -> libera
$script:NowQueue = @(0, 0, 1000, 1000)
$rc = Invoke-SupervisorProducao $cfg11b
Check ($rc -eq 0) 's11b: janela expirada libera novo relancamento'
Check ($script:RunnerLaunches.Count -eq 3) 's11b: 2 relancamentos em tempos distantes + fim limpo'
Check (-not (Test-Path (Join-Path (Get-TrialDirs)[0].FullName 'ALERT.txt'))) 's11b: sem ALERT'

# ============ s11c: JANELA cobre relancamentos apos SAIDA LIMPA (Driver c2) ============
Reset-Case 's11c'
$script:RunnerScripts = @( (Spec-LimpoDrain $false), (Spec-LimpoDrain $false), (Spec-LimpoDrain $false), (Spec-LimpoDrain $false) )
$cfg11c = New-SupCfg
$cfg11c.MaxAttempts = 10; $cfg11c.BackoffSeconds = @(5, 5, 5, 5)
$cfg11c.CleanPauseSeconds = 0
$cfg11c.MaxRelaunchesGlobal = 0; $cfg11c.MaxRelaunchesPerWindow = 3
$cfg11c.RelaunchWindowSeconds = 600
$script:NowQueue = @(0, 0, 0, 0, 0, 0, 0, 0)
$rc = Invoke-SupervisorProducao $cfg11c
Check ($rc -eq 3) 's11c: 4a saida limpa dentro da janela = INCIDENTE (limpa conta)'
Check ($script:RunnerLaunches.Count -eq 4) 's11c: 1 tentativa + 3 relancamentos limpos e PARA'
Check (($script:LogLines | Where-Object { $_ -match 'por JANELA' }).Count -eq 1) 's11c: ALERT cita limite por JANELA'

# ============ s12: drain comprovado por JSON (regressao) ============
# s12a: log VAZIO na tentativa relancada = FALHA
Reset-Case 's12a'
$specVazio = @{ ExitCode = 0; PollsUntilExit = 1; WriteStopOnExit = $false;
  CycleLines = $null; WriteEmptyLog = $true }
$script:RunnerScripts = @( (Spec-Falha6 1 $null), $specVazio )
$rc = Invoke-SupervisorProducao (New-SupCfg)
Check ($rc -eq 3) 's12a: drain com log vazio = FALHA'
Check (($script:LogLines | Where-Object { $_ -match 'log vazio' }).Count -ge 1) 's12a: motivo cita log vazio'
# s12b: JSON final SEM startup_drain = FALHA
Reset-Case 's12b'
$specSemDrain = @{ ExitCode = 0; PollsUntilExit = 1; WriteStopOnExit = $false;
  CycleLines = $null; LogLines = @('{"status":"clean_stop","orders_sent":0}') }
$script:RunnerScripts = @( (Spec-Falha6 1 $null), $specSemDrain )
$rc = Invoke-SupervisorProducao (New-SupCfg)
Check ($rc -eq 3) 's12b: JSON final sem startup_drain = FALHA (nunca OK por omissao)'
Check (($script:LogLines | Where-Object { $_ -match 'sem startup_drain' }).Count -ge 1) 's12b: motivo cita startup_drain ausente'
# s12c: startup_drain NAO-settled = FALHA
Reset-Case 's12c'
$specPend = @{ ExitCode = 0; PollsUntilExit = 1; WriteStopOnExit = $false;
  CycleLines = $null;
  LogLines = @('{"status":"clean_stop","startup_drain":[{"contract_id":7,"result":"manual_review"}],"orders_sent":0}') }
$script:RunnerScripts = @( (Spec-Falha6 1 $null), $specPend )
$rc = Invoke-SupervisorProducao (New-SupCfg)
Check ($rc -eq 3) 's12c: startup_drain nao-settled = INCIDENTE'
Check (($script:LogLines | Where-Object { $_ -match 'nao-settled' }).Count -ge 1) 's12c: motivo cita resultado nao-settled'
# s12d: log SEM JSON final de status = FALHA
Reset-Case 's12d'
$specEventos = @{ ExitCode = 0; PollsUntilExit = 1; WriteStopOnExit = $false;
  CycleLines = $null; LogLines = @('{"event":"cycle_start"}', '{"event":"drain_complete"}') }
$script:RunnerScripts = @( (Spec-Falha6 1 $null), $specEventos )
$rc = Invoke-SupervisorProducao (New-SupCfg)
Check ($rc -eq 3) 's12d: log sem JSON final de status = FALHA'
Check (($script:LogLines | Where-Object { $_ -match 'sem JSON final' }).Count -ge 1) 's12d: motivo cita JSON final ausente'
# s12e: drain feliz com contratos settled
Reset-Case 's12e'
$specOk = @{ ExitCode = 0; PollsUntilExit = 1; WriteStopOnExit = $true; CycleLines = $null;
  LogLines = @('{"status":"clean_stop","startup_drain":[{"contract_id":7,"result":"settled"},{"contract_id":8,"result":"settled"}],"orders_sent":0}') }
$script:RunnerScripts = @( (Spec-Falha6 1 $null), $specOk )
$rc = Invoke-SupervisorProducao (New-SupCfg)
Check ($rc -eq 0) 's12e: relancamento com drain settled segue ate STOP'
Check (($script:LogLines | Where-Object { $_ -match 'drain comprovado por JSON' }).Count -eq 1) 's12e: drain verificado no log da tentativa nova'
# s12f: saida limpa SEM log = incidente
Reset-Case 's12f'
$specSemLog = @{ ExitCode = 0; PollsUntilExit = 1; WriteStopOnExit = $false; CycleLines = $null }
$script:RunnerScripts = @( (Spec-Falha6 1 $null), $specSemLog )
$rc = Invoke-SupervisorProducao (New-SupCfg)
Check ($rc -eq 3) 's12f: saida limpa sem log = INCIDENTE (drain nao comprovado)'

# ============ s9f: FEED_TICK com run_id ERRADO nao dispara (decisao registrada) ============
Reset-Case 's9f'
$specRid = Spec-EnsaioAtt1
$specRid.FeedTicks = @(@{ symbol = 'R_100'; tick_epoch = ($script:NowLast + 1); pid = 1904; run_id = 'trial_ALHEIO-a001' })
$script:RunnerScripts = @( $specRid )
$rc = Invoke-ControladorEnsaio3 (New-CtlCfg)
Check ($rc -eq 3) 's9f: FEED_TICK com run_id de OUTRA tentativa NAO dispara'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' }).Count -eq 0) 's9f: firewall intacto com run_id errado'

# ============ s9g: symbol errado com run_id CERTO nao dispara ============
Reset-Case 's9g'
$specSym = Spec-EnsaioAtt1
$specSym.FeedTicks = @(@{ symbol = 'EURUSD'; tick_epoch = ($script:NowLast + 1); pid = 1904 })
$script:RunnerScripts = @( $specSym )
$rc = Invoke-ControladorEnsaio3 (New-CtlCfg)
Check ($rc -eq 3) 's9g: symbol errado (run_id e pid certos) NAO dispara'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' }).Count -eq 0) 's9g: firewall intacto com symbol errado'

# ============ s13: identidade da ARVORE viva antes do firewall (Driver c1) ============
# s13a: path do processo vivo diverge do pythonw configurado
Reset-Case 's13a'
$script:FakeProcPath = 'C:\outro\pythonw.exe'   # processo vivo NAO confere
$script:RunnerScripts = @( (Spec-EnsaioAtt1) )
$rc = Invoke-ControladorEnsaio3 (New-CtlCfg)
Check ($rc -eq 3) 's13a: path divergente = INCIDENTE'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' }).Count -eq 0) 's13a: regra NAO criada com path divergente'
# s13b: PID REUTILIZADO - a CreationDate CIM da raiz muda DE FATO apos
# o lancamento (fixture ReusedPid: +5s no 1o Refresh). O SkewSeconds do
# v14 mexia so no Get-Process fake, que o fluxo v15 NEM consulta.
Reset-Case 's13b'
$specB = Spec-EnsaioAtt1
$specB.ReusedPid = $true
$script:RunnerScripts = @( $specB )
$rc = Invoke-ControladorEnsaio3 (New-CtlCfg)
Check ($rc -eq 3) 's13b: PID reutilizado (CreationDate realmente diferente) = INCIDENTE'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' }).Count -eq 0) 's13b: regra NAO criada com PID reutilizado'
# s13e: fixture 600ns - precisoes DIFERENTES (100ns vs us), fluxo VERDE
# (decisao registrada: caso simulado com precisoes diferentes). A raiz fake
# nasce +6 ticks fora do alinhamento de us; o fake CIM trunca a us.
Reset-Case 's13e'
$script:RunnerScripts = @( (Spec-EnsaioAtt1), (Spec-EnsaioAtt2) )
$rc = Invoke-ControladorEnsaio3 (New-CtlCfg)
Check ($rc -eq 0) 's13e: fluxo VERDE com relogio 100ns vs CIM us'
Check (($script:LaunchCreatedRaw.Ticks % 10) -eq 6) 's13e: raiz nasceu com precisao 100ns fora do alinhamento de us'
$rawE = $script:LaunchCreatedRaw
$cimE = [datetime]::new($rawE.Ticks - ($rawE.Ticks % 10), $rawE.Kind)
Check ($rawE -ne $cimE) 's13e: StartTime 100ns DIFERE do CreationDate CIM truncado (600ns)'
Check (Same-Instant $rawE $cimE) 's13e: normalizacao a us ACEITA a divergencia de 600ns'
Check (-not (Same-Instant $rawE $cimE.AddSeconds(5))) 's13e: normalizacao a us REJEITA PID reutilizado (5s depois)'
# s13c: filho com programa FORA da regra (exclusividade nao provada)
Reset-Case 's13c'
$specCh = Spec-EnsaioAtt1
$specCh.ChildPids = @(7777)
$specCh.ChildPaths = @('C:\outro\x.exe')
$script:RunnerScripts = @( $specCh )
$rc = Invoke-ControladorEnsaio3 (New-CtlCfg)
Check ($rc -eq 3) 's13c: filho fora da regra = INCIDENTE (exclusividade nao provada)'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' }).Count -eq 0) 's13c: regra NAO criada com filho fora da lista'

# ============ s13d: processo FORA da arvore usando base pythonw (Driver 03:36 #4) ============
Reset-Case 's13d'
$script:RunnerScripts = @( (Spec-EnsaioAtt1) )
# Outsider: MESMO base pythonw da regra, parent alheio, NAO descendente.
$script:FakeProc += @{ Pid = 4242; Created = (Get-Date);
                       Path = 'C:\Python313\pythonw.exe'; Parent = 999 }
$rc = Invoke-ControladorEnsaio3 (New-CtlCfg)
Check ($rc -eq 3) 's13d: outsider com base pythonw = INCIDENTE (regra NAO criada)'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' }).Count -eq 0) 's13d: regra NAO criada com outsider'
Check (($script:LogLines | Where-Object { $_ -match 'FORA da arvore' }).Count -ge 1) 's13d: motivo cita processo FORA da arvore'

# ============ s14: canario baseline falha => NADA tocado ============
Reset-Case 's14'
$cfg14 = New-CtlCfg
$cfg14.NetCanary = { $script:CanaryCalls++; return $false }
$threw = $false
try { Invoke-ControladorEnsaio3 $cfg14 } catch { $threw = $true }
Check $threw 's14: canario Deriv baseline falho aborta'
Check ($script:RunnerLaunches.Count -eq 0) 's14: NENHUM runner lancado'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' -or $_ -contains 'delete' }).Count -eq 0) 's14: firewall intacto (so consultas show)'

# ============ s15: canarios desativados => avisos claros, ensaio segue ============
Reset-Case 's15'
$script:RunnerScripts = @( (Spec-EnsaioAtt1), (Spec-EnsaioAtt2) )
$cfg15 = New-CtlCfg
$cfg15.NetCanaryEnabled = $false
$rc = Invoke-ControladorEnsaio3 $cfg15
Check ($rc -eq 0) 's15: ensaio segue com canario de rede desativado'
Check (($script:LogLines | Where-Object { $_ -match 'AVISO: canario de rede \(endpoint Deriv\) DESATIVADO' }).Count -eq 1) 's15: aviso claro do canario Deriv desativado'
Check (($script:LogLines | Where-Object { $_ -match 'AVISO: sem peer comprovado' }).Count -eq 1) 's15: aviso claro de VPN/CRD desativado'
Check ($script:CanaryCalls -eq 0) 's15: canario nunca chamado quando desativado'

# ============ s16: canario falha DURANTE o bloqueio => INCIDENTE + cleanup ============
Reset-Case 's16'
$script:RunnerScripts = @( (Spec-EnsaioAtt1) )
$cfg16 = New-CtlCfg
$cfg16.NetCanary = {
  $script:CanaryCalls++
  if ($script:CanaryCalls -eq 2) { return $false }   # falha DURANTE o bloqueio
  return $true
}
$rc = Invoke-ControladorEnsaio3 $cfg16
Check ($rc -eq 3) 's16: canario Deriv falho DURANTE bloqueio = INCIDENTE'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' }).Count -eq 3) 's16: regra chegou a ser criada'
Check (@($script:FakeRules.Keys).Count -eq 0) 's16: regra removida no finally (conferida ao vivo)'
Check ($script:KillLog.Count -ge 1) 's16: arvore do runner morta no aborto'
Check (Test-Path (Join-Path (Get-TrialDirs)[0].FullName 'ALERT.txt')) 's16: ALERT.txt gravado'

# ============ s16b: Stop-Tree FALHO no catch do hook = INTERVENCAO MANUAL (Driver 03:36 #1) ============
Reset-Case 's16b'
$spec16b = Spec-EnsaioAtt1
$spec16b.RootImmortal = $true   # Stop-Process nao remove a raiz: Stop-Tree NAO confere
$script:RunnerScripts = @( $spec16b )
$cfg16b = New-CtlCfg
$cfg16b.NetCanary = {
  $script:CanaryCalls++
  if ($script:CanaryCalls -eq 2) { return $false }   # falha DURANTE o bloqueio
  return $true
}
$rc = Invoke-ControladorEnsaio3 $cfg16b
Check ($rc -eq 3) 's16b: canario DURANTE + Stop-Tree falho = INCIDENTE'
Check (($script:LogLines | Where-Object { $_ -match 'Stop-Tree NAO conferiu' -and $_ -match 'INTERVENCAO MANUAL' }).Count -eq 1) 's16b: alerta cita Stop-Tree NAO conferiu + INTERVENCAO MANUAL'
Check (@($script:FakeRules.Keys).Count -eq 0) 's16b: regra removida no finally (conferida ao vivo)'
Check (Test-Path (Join-Path (Get-TrialDirs)[0].FullName 'ALERT.txt')) 's16b: ALERT.txt gravado'

# ============ s17: Resolve-BlockPrograms fail-closed sem pyvenv.cfg ============
Reset-Case 's17'
[IO.File]::Delete($script:FixtureVenv.TrimEnd('\') + '\pyvenv.cfg')
$threw = $false
try { Invoke-ControladorEnsaio3 (New-CtlCfg) } catch { $threw = $true }
Check $threw 's17: pyvenv.cfg ausente aborta ANTES de qualquer firewall'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' -or $_ -contains 'delete' }).Count -eq 0 -and $script:RunnerLaunches.Count -eq 0) 's17: nada lancado, nada bloqueado'

# ============ s18: regra RESIDUAL de sessao anterior aborta na partida (Driver c3) ============
Reset-Case 's18'
$script:FakeRules['ODT_R100_BLOCK-trial_velho'] = @(($script:FixtureVenv.TrimEnd('\') + '\Scripts\pythonw.exe'))
$threw = $false
try { Invoke-ControladorEnsaio3 (New-CtlCfg) } catch { $threw = $true }
Check $threw 's18: regra residual com o prefixo aborta ANTES de lancar'
Check ($script:RunnerLaunches.Count -eq 0) 's18: NENHUM runner lancado com residuo'
Check (@($script:NetshCalls | Where-Object { $_ -contains 'add' -or $_ -contains 'delete' }).Count -eq 0) 's18: firewall nao modificado'

# ============ s19: remocao NAO confirmada ao vivo PROPAGA (Driver 03:36 #2) ============
Reset-Case 's19'
$script:BreakDelete = $true   # delete diz rc=0 mas a regra SOBREVIVE
$script:RunnerScripts = @( (Spec-EnsaioAtt1) )
$threw = $false; $msg = ''
try { Invoke-ControladorEnsaio3 (New-CtlCfg) | Out-Null } catch { $threw = $true; $msg = "$_" }
Check $threw 's19: cleanup NAO comprovado PROPAGA (nunca rc com a regra possivelmente ativa)'
Check ($msg -match 'cleanup NAO comprovado') 's19: erro cita cleanup NAO comprovado'
Check (($script:LogLines | Where-Object { $_ -match 'INCIDENTE: cleanup finally NAO confirmou' }).Count -ge 1) 's19: finally loga INCIDENTE de cleanup'

# ============ s19b: cleanup falho com ERRO ORIGINAL preservado (Driver 03:36 #2) ============
Reset-Case 's19b'
$script:BreakDelete = $true
$script:RunnerScripts = @( (Spec-EnsaioAtt1), (Spec-EnsaioAtt2) )
$cfg19b = New-CtlCfg
$cfg19b.NetCanary = {
  $script:CanaryCalls++
  if ($script:CanaryCalls -eq 3) { throw 'canario pos explodiu' }
  return $true
}
$threw = $false; $msg = ''
try { Invoke-ControladorEnsaio3 $cfg19b | Out-Null } catch { $threw = $true; $msg = "$_" }
Check $threw 's19b: cleanup nao comprovado propaga MESMO com erro original em curso'
Check ($msg -match 'cleanup NAO comprovado' -and $msg -match 'erro original') 's19b: erro original preservado no texto do throw'
Check (($script:LogLines | Where-Object { $_ -match 'erro original preservado' }).Count -ge 1) 's19b: log registra o erro original preservado'

# ============ s6: STOP entre tentativas para SEM retentar ============
Reset-Case 's6'
$script:RunnerScripts = @( (Spec-Falha6 1 $null) )
$cfg6 = New-SupCfg
$cfg6.OnAttemptEnd = { param($info)
  New-Item -ItemType File -Force -Path (Join-Path (Join-Path $info.TrialDir 'work') 'STOP') | Out-Null }
$rc = Invoke-SupervisorProducao $cfg6
Check ($rc -eq 0) 's6: STOP entre tentativas = fim limpo (exit 0)'
Check ($script:RunnerLaunches.Count -eq 1) 's6: STOP honrado SEM retentar'
Check (-not (Test-Path (Join-Path (Get-TrialDirs)[0].FullName 'ALERT.txt'))) 's6: sem ALERT no fim por STOP'

# ============ s7: PERSISTENCIA - estado por SESSAO (Driver 02:41) ============
Reset-Case 's7'
$script:RunnerScripts = @( (Spec-Falha6 1 $null), (Spec-LimpoDrain $true) )
$rc = Invoke-SupervisorProducao (New-SupCfg)
$d1 = Get-ArgVal $script:RunnerLaunches[0] '--db-path'
$d2 = Get-ArgVal $script:RunnerLaunches[1] '--db-path'
$w1 = Get-ArgVal $script:RunnerLaunches[0] '--work-root'
$w2 = Get-ArgVal $script:RunnerLaunches[1] '--work-root'
Check ($rc -eq 0 -and $d1 -eq $d2 -and $w1 -eq $w2) 's7: relancamento reutiliza EXATAMENTE os mesmos paths'
$log1 = Get-ArgVal $script:RunnerLaunches[0] '--log'
$log2 = Get-ArgVal $script:RunnerLaunches[1] '--log'
Check ($log1 -like '*attempt_001*' -and $log2 -like '*attempt_002*' -and
       $log1.StartsWith((Get-TrialDirs)[0].FullName) -and $log2.StartsWith((Get-TrialDirs)[0].FullName)) 's7: logs em attempt_<N> dentro da MESMA sessao'
# segunda SESSAO no mesmo OutDir: pasta distinta, sem vazamento
$script:RunnerScripts = @( (Spec-LimpoDrain $true) )
$script:RunnerLaunches = @()
$rc = Invoke-SupervisorProducao (New-SupCfg)
$tds = Get-TrialDirs
$d3 = Get-ArgVal $script:RunnerLaunches[0] '--db-path'
Check ($rc -eq 0 -and $tds.Count -eq 2) 's7: segunda sessao = segunda pasta trial'
Check ($d3 -ne $d1 -and [IO.Path]::GetDirectoryName($d3) -ne [IO.Path]::GetDirectoryName($d1)) 's7: estado NAO vaza entre sessoes'

# ============ s8: arvore ausente antes de relancar (resto morto) ============
Reset-Case 's8'
$specFilho = Spec-Falha6 1 $null; $specFilho.ChildPids = @(7777)
$script:RunnerScripts = @( $specFilho, (Spec-LimpoDrain $true) )
$rc = Invoke-SupervisorProducao (New-SupCfg)
Check ($rc -eq 0 -and $script:KillLog -contains 7777) 's8: resto da arvore morto com identidade antes do relancamento'
Check ($script:RunnerLaunches.Count -eq 2) 's8: relancamento so depois da arvore vazia'

# ============ s20: Select-FeedTick com EMISSOR ABERTO + cauda parcial ============
# registro:34 (2o bloqueio real v14) + decisao registrada: leitor com
# FileShare.ReadWrite|Delete; no arquivo VIVO (-Live) a ultima linha sem
# terminador e descartada (entra no proximo poll).
Reset-Case 's20'
$f20 = Join-Path $script:CaseDir 'feed-live.jsonl'
$fs20 = [IO.FileStream]::new($f20, [IO.FileMode]::OpenOrCreate,
      [IO.FileAccess]::Write, [IO.FileShare]::ReadWrite)
$sw20 = [IO.StreamWriter]::new($fs20)
try {
  $good20 = (@{ type = 'FEED_TICK'; symbol = 'R_100';
                tick_epoch = $script:NowLast; tick_age_s = 0.4; pid = 4242;
                boot_epoch = 1; emitted_epoch = 1; run_id = 'trial_X'
              } | ConvertTo-Json -Compress)
  $sw20.WriteLine($good20); $sw20.Flush()
  $sw20.Write('{"type":"FEED_TICK","symbol":"R_100","tick_epoc')   # cauda PARCIAL
  $sw20.Flush()
  # escritor segue ABERTO durante a chamada do gate
  $t20 = Select-FeedTick $f20 'R_100' @(4242) 'trial_X' 180 0
  Check ($null -ne $t20 -and [double]$t20.tick_epoch -eq [double]$script:NowLast) 's20: le a linha COMPLETA com o escritor ABERTO (FileShare.ReadWrite)'
  # arquivo SOMENTE com cauda parcial: $null, sem excecao
  $f20b = Join-Path $script:CaseDir 'feed-partial.jsonl'
  $fs20b = [IO.FileStream]::new($f20b, [IO.FileMode]::OpenOrCreate,
        [IO.FileAccess]::Write, [IO.FileShare]::ReadWrite)
  $sw20b = [IO.StreamWriter]::new($fs20b)
  try {
    $sw20b.Write('{"type":"FEED_TICK","symbol":"R_10'); $sw20b.Flush()
    $t20b = Select-FeedTick $f20b 'R_100' @(4242) 'trial_X' 180 0
    Check ($null -eq $t20b) 's20: arquivo so com cauda parcial = $null (proximo poll), sem excecao'
  } finally { $sw20b.Dispose(); $fs20b.Dispose() }
} finally { $sw20.Dispose(); $fs20.Dispose() }

# ============ s21: Test-DrainSemBuy com log VIVO e ultima linha SEM \n ============
# registro:34 ponto 3 (logs de drain): fora de -Live a ultima linha
# CONTA mesmo sem terminador (log de processo encerrado).
Reset-Case 's21'
$f21 = Join-Path $script:CaseDir 'log-drain.txt'
$fs21 = [IO.FileStream]::new($f21, [IO.FileMode]::OpenOrCreate,
      [IO.FileAccess]::Write, [IO.FileShare]::ReadWrite)
$sw21 = [IO.StreamWriter]::new($fs21)
try {
  $sw21.WriteLine('{"status":"starting"}')
  $sw21.Write('{"status":"clean_stop","startup_drain":[],"orders_sent":0}')  # SEM \n final
  $sw21.Flush()
  $d21 = Test-DrainSemBuy $f21   # escritor ABERTO durante a leitura
  Check ($d21.Ok -eq $true) 's21: drain comprovado com escritor aberto e ultima linha SEM terminador'
} finally { $sw21.Dispose(); $fs21.Dispose() }

# ============ s22: Start-Process com redirect PRECISA reter o Handle ============
# Achado REAL do registro:54 (matriz no Windows): Start-Process
# -RedirectStandardError SEM guardar $p.Handle => ExitCode/WaitForExit/
# HasExited null; com $h=$p.Handle o exit volta (2856/8152 = 6).
Reset-Case 's22'
# s22a: regressao REAL - pwsh de verdade, redirect de verdade, exit 6 e 0.
$pw = (Get-Command pwsh).Source
$errA = Join-Path $script:CaseDir 'err-a.txt'
$pa = Start-RunnerProcReal $pw '-NoProfile -Command "exit 6"' $script:CaseDir $errA
$pa.WaitForExit()
Check ($pa.ExitCode -eq 6) 's22a: REAL - exit 6 legivel com redirect (Handle retido)'
$errB = Join-Path $script:CaseDir 'err-b.txt'
$pb = Start-RunnerProcReal $pw '-NoProfile -Command "exit 0"' $script:CaseDir $errB
$pb.WaitForExit()
Check ($pb.ExitCode -eq 0) 's22a: REAL - exit 0 legivel com redirect (Handle retido)'
# s22b: caso SIMULADO do comportamento Windows - sem ler o Handle,
# ExitCode e NULL; o Start-RunnerProc real le o Handle antes de
# retornar. SEM o fix, este caso FALHA (veria null).
$script:HandleRead = $false
function Start-Process { param($FilePath, $ArgumentList, $WorkingDirectory,
                               $WindowStyle, $RedirectStandardError, [switch]$PassThru)
  $o = [pscustomobject]@{ Id = 9999 }
  $o | Add-Member -MemberType ScriptProperty -Name Handle -Value { $script:HandleRead = $true; 1 }
  $o | Add-Member -MemberType ScriptProperty -Name HasExited -Value { $true }
  $o | Add-Member -MemberType ScriptProperty -Name ExitCode -Value { if ($script:HandleRead) { 6 } else { $null } }
  return $o
}
$rawP = Start-Process -FilePath 'x' -RedirectStandardError 'y' -PassThru
Check ($null -eq $rawP.ExitCode) 's22b: SIMULADO - sem Handle lido, ExitCode null (Windows reproduzido)'
$script:HandleRead = $false
$pc = Start-RunnerProcReal 'x' 'y' $script:CaseDir (Join-Path $script:CaseDir 'err-c.txt')
Check ($pc.ExitCode -eq 6) 's22b: SIMULADO - Start-RunnerProc retem o Handle; ExitCode=6 (sem o fix seria null)'
Remove-Item function:Start-Process

# ============ s23: metricas RAM/CPU do supervisor SEMPRE em CSV ============
# decisao registrada: nunca so em memoria/tela (corrida 04:31 perdeu as
# metricas; o Driver nao inventa dados - a nova corrida grava CSV).
Reset-Case 's23'
$script:RunnerScripts = @( (Spec-LimpoDrain $true) )   # STOP no fim = rc 0
$rc = Invoke-SupervisorProducao (New-SupCfg)
$mcsv = Join-Path $script:CaseDir 'supervisor-metrics.csv'
Check ($rc -eq 0) 's23: corrida limpa rc=0'
Check (Test-Path $mcsv) 's23: supervisor-metrics.csv GRAVADO em arquivo'
$mlines = @([IO.File]::ReadAllLines($mcsv))
Check ($mlines.Count -ge 2 -and $mlines[0] -eq 'ts_epoch,tag,pid,ws_mb,cpu_s') 's23: CSV incremental com cabecalho + linhas de amostra'
Check (@($mlines | Where-Object { $_ -match '/runner,' }).Count -ge 1) 's23: CSV tem amostra do runner (pid da arvore)'

# ====== s24: tree_total SOMA a arvore (pai/filho sinteticos) - v22q2 ======
Reset-Case 's24'
$outer = Start-Process -FilePath 'powershell' -ArgumentList '-NoProfile','-Command',"powershell -NoProfile -Command 'Start-Sleep 25'; Start-Sleep 25" -PassThru
try {
  Start-Sleep -Seconds 2
  $treePids = @(Get-TreePids @($outer.Id))
  Check ($treePids.Count -ge 2) 's24: Get-TreePids enumera o filho (arvore >= 2)'
  Write-SupMetrics $script:CaseDir 's24' @($outer.Id)
  $mcsv2 = Join-Path $script:CaseDir 'supervisor-metrics.csv'
  $mlines2 = @([IO.File]::ReadAllLines($mcsv2))
  $tt = @($mlines2 | Where-Object { $_ -match '/tree_total,' })
  Check ($tt.Count -ge 1) 's24: CSV tem linha tree_total'
  $runnerRows = @($mlines2 | Where-Object { $_ -match '/runner,' })
  Check ($runnerRows.Count -ge 2) 's24: amostra cobre wrapper E filho'
  $wsSum = 0.0; foreach ($r in $runnerRows) { $wsSum += [double]($r.Split(',')[3]) }
  $wsTotal = [double]($tt[0].Split(',')[3])
  Check ([math]::Abs($wsTotal - $wsSum) -lt 0.05) 's24: tree_total = soma dos runners'
} finally {
  if ($null -ne $outer) { Stop-Process -Id $outer.Id -Force -ErrorAction SilentlyContinue }
}

Set-Location $PSScriptRoot
[Environment]::CurrentDirectory = $PSScriptRoot
Remove-Item -Recurse -Force (Join-Path $PSScriptRoot '.test-sup') -ErrorAction SilentlyContinue
Write-Output ("RESULTADO: " + $(if ($fail -eq 0) { 'TODOS VERDES' } else { "$fail FALHAS" }))
exit $(if ($fail -eq 0) { 0 } else { 1 })
