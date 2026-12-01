# AVISO: estes checks usam processos, runner e relogio FAKES (teste de unidade
# da logica do gate). Os 17 checks NAO substituem a prova com processo real e
# env do controller (controlador-ensaio1-live-demo.ps1 -Etapa Dry
# -MaxMinutes 2, WorkRoot isolado, sem ordens, DEMO), que so o Driver roda no
# PC. Os cenarios assinam como liberado_por=Driver(teste), motivo citando a
# decisao registrada.
# Harness Windows/pwsh CURTO do gate manual de nova tentativa (pacote 6).
# Roda os cenarios A-D contra ops/host/supervisor_producao.ps1 REAL
# (blocos extraidos por marcador, como test_supervisor_producao_v15.ps1), com
# runner/processos/sleep FAKES: sem rede, sem DEMO, sem matar processo real.
# Cada cenario usa um WorkRoot ISOLADO em .test-gate/<caso> (so ele e limpo;
# os logs ficam). MaxMinutes=2 vai no cfg. Nada toca o news-runtime nem as
# sentinelas de producao. Uso: pwsh -NoProfile -File harness-gate-nova-tentativa.ps1
# A sem gate: nao relanca; B gate valido: relanca 1x e consome (renomeia);
# C gate vencido: nao consome, log 'expirado' + idade; D JSON invalido/sem
# liberado_por: recusa. Exit 0 = todos PASS.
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
  $script:CaseDir = Join-Path $PSScriptRoot ('.test-gate/' + $name)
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
     Service = 'svc'; Username = 'usr'; PinPlain = $null;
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

# O supervisor tambem sobe o stop server do painel pelo MESMO Start-RunnerProc;
# aqui ele vira um fake vivo que NAO consome spec nem conta como lancamento.
Copy-Item function:Start-RunnerProc function:Start-RunnerProcSpec
function Start-RunnerProc([string]$FilePath, [string]$ArgLine,
                          [string]$WorkDir, [string]$ErrPath) {
  if ($ArgLine -match 'stop_server') {
    return [pscustomobject]@{ Id = 4999; HasExited = $false; ExitCode = $null }
  }
  return Start-RunnerProcSpec $FilePath $ArgLine $WorkDir $ErrPath
}
function Get-WorkRootFromLog() {
  foreach ($ln in $script:LogLines) { if ($ln -match 'work=(\S+)') { return $Matches[1] } }
  return $null
}
function New-GateCfg($gateJson) {
  $c = New-SupCfg
  # Fakes portateis: o boot REAL-desligado chama `& $Cfg.Pythonw -m ...`; aqui
  # e um scriptblock que so devolve rc 0 (nada de processo real). RepoDir e o
  # proprio WorkRoot de teste (Push-Location precisa de pasta existente).
  $c.Pythonw = { $global:LASTEXITCODE = 0 }
  $c.PythonExe = { $global:LASTEXITCODE = 0 }
  $c.RepoDir = $script:CaseDir
  $c.MaxMinutes = 2
  $c.CleanPauseSeconds = 0
  $c.ExigirGateNovaTentativa = $true
  $script:GateJson = $gateJson
  $c.OnAttemptEnd = {
    param($ctx)
    # grava o gate na 1a tentativa, antes da checagem do supervisor
    if ($ctx.Attempt -eq 1 -and $null -ne $script:GateJson) {
      $wr = Get-WorkRootFromLog
      if ($null -ne $wr) {
        New-Item -ItemType Directory -Force -Path $wr | Out-Null
        [IO.File]::WriteAllText((Join-Path $wr 'GATE_NOVA_TENTATIVA.json'), $script:GateJson)
      }
    }
  }
  return $c
}
function Gate-Json([string]$por, [string]$motivo, $ts) {
  $o = [ordered]@{}
  if ($por -ne $null) { $o.liberado_por = $por }
  $o.motivo = $motivo; $o.ts_epoch = $ts
  return ($o | ConvertTo-Json -Compress)
}
function Gate-Files() {
  $wr = Get-WorkRootFromLog
  if ($null -eq $wr -or -not (Test-Path $wr)) { return @() }
  @(Get-ChildItem $wr -Filter 'GATE_NOVA_TENTATIVA*' | ForEach-Object { $_.Name })
}

# ===== A: sem gate -> nao relanca =====
Reset-Case 'A'
$script:RunnerScripts = @( (Spec-LimpoDrain $false), (Spec-LimpoDrain $false) )
$rc = Invoke-SupervisorProducao (New-GateCfg $null)
Check ($rc -eq 0) 'A: fim limpo (rc 0)'
Check ($script:RunnerLaunches.Count -eq 1) 'A: NAO relancou (1 lancamento)'
Check (($script:LogLines | Where-Object { $_ -match 'recusado: ausente' }).Count -eq 1) 'A: log diz recusado ausente'

# ===== B: gate valido -> relanca 1x e consome =====
Reset-Case 'B'
$script:RunnerScripts = @( (Spec-LimpoDrain $false), (Spec-LimpoDrain $false), (Spec-LimpoDrain $false) )
$tsB = $script:NowLast - 10
$rc = Invoke-SupervisorProducao (New-GateCfg (Gate-Json 'Driver(teste)' 'decisao registrada
Check ($script:RunnerLaunches.Count -eq 2) 'B: relancou UMA vez (2 lancamentos)'
Check (($script:LogLines | Where-Object { $_ -match 'gate nova tentativa liberado por Driver\(teste\)' }).Count -eq 1) 'B: log traz quem liberou'
$fB = Gate-Files
Check (@($fB | Where-Object { $_ -eq 'GATE_NOVA_TENTATIVA.json' }).Count -eq 0) 'B: gate original consumido'
Check (@($fB | Where-Object { $_ -like 'GATE_NOVA_TENTATIVA.usado-*' }).Count -eq 1) 'B: renomeado para .usado-<epoch>'
Check ($rc -eq 0) 'B: 2a saida limpa sem novo gate para (rc 0)'

# ===== C: gate vencido -> nao consome, log expirado + idade =====
Reset-Case 'C'
$script:RunnerScripts = @( (Spec-LimpoDrain $false), (Spec-LimpoDrain $false) )
$tsC = $script:NowLast - 1200
$rc = Invoke-SupervisorProducao (New-GateCfg (Gate-Json 'Driver(teste)' 'decisao registrada
Check ($rc -eq 0 -and $script:RunnerLaunches.Count -eq 1) 'C: nao relancou'
Check (($script:LogLines | Where-Object { $_ -match 'recusado: expirado idade=\d+s' }).Count -eq 1) 'C: log diz expirado com a idade'
$fC = Gate-Files
Check (@($fC | Where-Object { $_ -eq 'GATE_NOVA_TENTATIVA.json' }).Count -eq 1) 'C: gate vencido PRESERVADO (nao renomeado)'
Check (@($fC | Where-Object { $_ -like 'GATE_NOVA_TENTATIVA.usado-*' }).Count -eq 0) 'C: nada consumido'

# ===== D: JSON invalido ou sem liberado_por -> recusa =====
Reset-Case 'D1'
$script:RunnerScripts = @( (Spec-LimpoDrain $false), (Spec-LimpoDrain $false) )
$rc = Invoke-SupervisorProducao (New-GateCfg '{lixo')
Check ($rc -eq 0 -and $script:RunnerLaunches.Count -eq 1) 'D1: JSON invalido nao relanca'
Check (($script:LogLines | Where-Object { $_ -match 'recusado: json_invalido' }).Count -eq 1) 'D1: log json_invalido'
Check (@(Gate-Files | Where-Object { $_ -eq 'GATE_NOVA_TENTATIVA.json' }).Count -eq 1) 'D1: arquivo preservado'
Reset-Case 'D2'
$script:RunnerScripts = @( (Spec-LimpoDrain $false), (Spec-LimpoDrain $false) )
$rc = Invoke-SupervisorProducao (New-GateCfg (Gate-Json $null 'sem autor' ($script:NowLast - 5)))
Check ($rc -eq 0 -and $script:RunnerLaunches.Count -eq 1) 'D2: sem liberado_por nao relanca'
Check (($script:LogLines | Where-Object { $_ -match 'recusado: sem_liberado_por' }).Count -eq 1) 'D2: log sem_liberado_por'

if ($env:HARNESS_DEBUG) { $script:LogLines | Select-Object -Last 14 | ForEach-Object { Write-Output "  LOG $_" } }
Write-Output ("RESULTADO: {0}" -f $(if ($script:fail -eq 0) { 'TODOS PASS' } else { "$($script:fail) FALHA(S)" }))
exit $script:fail
