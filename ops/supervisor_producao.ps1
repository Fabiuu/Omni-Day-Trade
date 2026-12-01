# PROPOSTA PARA REVISAO DO DRIVER - NAO EXECUTAR SEM ACEITE.
# supervisor_producao.ps1 v1 (Driver 02:40 + decisao registrada): supervisor de
# PRODUCAO (DEMO-only, REAL nunca) para o runner aceite_1_live_demo.py.
# NAO e um script de ensaio: e o supervisor que a operacao usaria; o
# controlador do ENSAIO 3 (controlador_ensaio3.ps1) roda ESTE MESMO
# supervisor com uma falha induzida limitada a 1 e MaxAttempts=1.
#
# Comportamento:
#  - UMA sessao = UMA pasta trial_<timestamp> (New-TrialDir, UMA vez):
#    run.sqlite + work\ COMPARTILHADOS por TODAS as tentativas (estado de
#    risco/streak/ops NAO reseta entre relancamentos - mesma semantica do
#    supvervisao_ensaio5.ps1 v11, Driver 02:41); attempt_<NNN>\ so logs.
#  - Falha fatal (exit != 0): relancamento automatico com espera crescente
#    -BackoffSeconds @(5,15,60); esgotado -MaxAttempts (padrao 3
#    RELANCAMENTOS consecutivos), PARA e ALERTA (ALERT.txt na sessao +
#    exit 3). Saida limpa (exit 0) zera o contador de CONSECUTIVAS e
#    relanca sem backoff (sessao continua; runner e one-shot por
#    construcao) - MAS o relancamento apos saida limpa CONTA no limite
#    GLOBAL e na JANELA como qualquer outro (registro:56, compl. 2):
#    'saidas limpas nao zeram' vale para o total/janela, NAO para as
#    consecutivas (essas zeram).
#  - Antes de CADA relancamento: a arvore da tentativa anterior precisa
#    estar AUSENTE (Close-ExecTree/Get-Survivors; sobrevivente recebe kill
#    conferido por PID+CreationDate; persistindo = INCIDENTE - NUNCA
#    runner em paralelo).
#  - Toda tentativa que e RELANCAMENTO tem o drain comprovado por JSON
#    (Test-DrainSemBuy v2): o JSON final de status PRECISA ter
#    startup_drain com tudo settled; ausencia/vazio/nao-settled =
#    INCIDENTE (para tudo, ALERT.txt + exit 3), nunca OK por omissao.
#  - Sentinela STOP (work\ da sessao) honrada SEMPRE: antes de lancar,
#    entre tentativas e durante o backoff - para limpo (exit 0) SEM
#    retentar.
#  - Hooks opcionais: -OnBeforeRelaunch (roda depois do gate de arvore
#    ausente, antes do backoff; usado pelo ensaio 3 para remover a regra
#    de firewall) e -OnAttemptEnd (observa cada tentativa; excecao no
#    hook = INCIDENTE, nao relanca). Falha de hook = ALERTA, nao retry.
#  - Diag de falha logado SANITIZADO (Protect-Diag: URLs ws(s):// e
#    tokens redigidos).
#  - Funcoes de arvore/estado REUSADAS do supvervisao_ensaio5.ps1 v11 por
#    extracao com marcadores (mesma tecnica do test_supervisao_v9.ps1) -
#    uma unica fonte de verdade para Update-Tree/Stop-Tree/Close-ExecTree/
#    Get-Survivors/New-TrialDir/New-AttemptDir.
# DIFERENCA declarada vs supervisor do ensaio 5: ensaio 5 prova UMA janela
# de 2h em relogio monotonico com 4 gates por execucao e PARA em qualquer
# desvio; producao mantem a sessao viva ate STOP, relancando em falha
# fatal com a escada, sem janela fixa e sem os gates de aceite (status
# JSON/pendencias ficam a cargo dos ensaios e da operacao assistida).
# v2 (Driver 03:11 + decisao registrada): limite GLOBAL de relancamentos por
# sessao (-MaxRelaunchesGlobal; saidas limpas NAO o zeram) + limite por
# JANELA deslizante (-MaxRelaunchesPerWindow/-RelaunchWindowSeconds,
# padrao 3 em 600s - vale para a PRODUCAO; no ensaio 3 o limite total 1+1
# prevalece e a janela fica desligada); hook -OnAttemptRunning a cada poll
# (ctx com Log/WorkRoot: usado pelo ensaio 3 para induzir a queda DEPOIS
# do primeiro ciclo com tick, nunca antes do feed vivo); gate de drain
# reescrita para JSON: startup_drain OBRIGATORIO no JSON final de toda
# tentativa relancada (log ausente/vazio/sem startup_drain/resultado
# nao-settled = INCIDENTE, nunca OK por omissao).
# v3 (registro:37 + complementos 03:20:56): ctx do OnAttemptRunning
# ganha a IDENTIDADE da tentativa (ProcessId/ProcessCreated/ProcessPath)
# para o ensaio conferir a arvore viva ANTES do firewall; relancamento
# apos SAIDA LIMPA tambem conta no GLOBAL e na JANELA (antes o exit 0
# dava continue antes dos gates - compl. 2); -RunnerExtraArgs opt-in
# (padrao @() = linha de comando do build aprovado INTACTA; o ensaio 3
# usa para ligar --feed-tick-log da emenda v13).
# v4 (registro:59 + Driver 03:36 #1/#3 + decisao registrada): run_id POR
# TENTATIVA via env ODT_RUN_ID (o runner grava na linha FEED_TICK e o
# gatilho filtra por ele; env removida apos o lancamento);
# Confirm-RunnerAlive BOUNDED (raiz com identidade + filho presente)
# alimenta ctx.LaunchedAt/ctx.RunId do OnAttemptRunning; wasRelaunch =
# attempt>1 (drain validado em TODO relancamento, inclusive pos-limpa);
# catch do OnAttemptRunning confere o retorno de Stop-Tree (falha =
# alerta INTERVENCAO MANUAL, nunca 'encerramento limpo' nao comprovado).
param(
  [string]$Pythonw      = 'C:\odt-aceite\venv\Scripts\pythonw.exe',
  [string]$PythonExe    = 'C:\odt-aceite\venv\Scripts\python.exe',
  [string]$RepoDir      = 'C:\odt-aceite\build',
  [string]$StreamWrapper = 'C:\odt-aceite\build\runner_stream_wrapper.py',
  [string]$OutDir       = 'C:\odt-aceite\producao',
  [int]$MaxMinutes      = 60,
  [int]$CleanPauseSeconds = 60,
  [int[]]$BackoffSeconds = @(5, 15, 60),
  [int]$MaxAttempts     = 3,          # maximo de RELANCAMENTOS
  [string]$CodeHash     = '381fa7a1ef45182eb4d1442eb349b583deeefce1',
  [Parameter(Mandatory=$true)][string]$Service,
  [Parameter(Mandatory=$true)][string]$Username,
  [Parameter(Mandatory=$true)][string]$LlmService,
  [Parameter(Mandatory=$true)][string]$LlmUsername,
  [Parameter(Mandatory=$true)][System.Security.SecureString]$Pin,
  [int]$StopGraceSeconds = 120,
  [scriptblock]$OnBeforeRelaunch = $null,
  [scriptblock]$OnAttemptEnd = $null,
  [scriptblock]$OnAttemptRunning = $null,
  [int]$MaxRelaunchesGlobal = 0,      # 0 = sem limite global (producao); ensaio 3 usa 1
  [int]$MaxRelaunchesPerWindow = 3,   # 0 = janela desligada; producao: 3 por janela
  [int]$RelaunchWindowSeconds = 600,
  [string[]]$RunnerExtraArgs = @(),   # opt-in; padrao = build aprovado intacto
  [string]$SupervisaoScript = (Join-Path $PSScriptRoot 'supvervisao_ensaio5.ps1')
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$SupLog = Join-Path $OutDir 'supervisor_producao.log'
function Log([string]$m) {
  $line = '{0} {1}' -f (Get-Date -Format 'o'), $m
  Add-Content -Path $SupLog -Value $line
}
function Quote-Arg([string]$a) {
  if ($a -match '[\s"]') {
    return '"' + ($a -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
  }
  return $a
}
# Reuso das funcoes de arvore/estado do supvervisao_ensaio5.ps1 v11 por
# extracao com marcadores (Update-Tree, Get-Survivors, Stop-Tree,
# Close-ExecTree, New-TrialDir, New-AttemptDir): UMA fonte de verdade.
$_src = Get-Content -Raw $SupervisaoScript
$_s = $_src.IndexOf('$script:KnownTree = @{}')
$_e = $_src.IndexOf('$CleanStatus =')
if ($_s -lt 0 -or $_e -lt 0 -or $_e -le $_s) {
  throw "bloco de funcoes nao encontrado em $SupervisaoScript"
}
Invoke-Expression $_src.Substring($_s, $_e - $_s)
$CleanStatus = @('settled', 'no_signal_documented')  # referencia; gates de aceite ficam no ensaio 5

# === SUPERVISOR-FUNCOES-BEGIN ===
# Involucros injetaveis em teste (redefinidos pelos arquivos de teste):
function Wait-Sleep([int]$Seconds) { Start-Sleep -Seconds $Seconds }
# Relogio injetavel (segundos unix) para a janela deslizante de
# relancamentos.
function Now-Seconds() { return [int][DateTimeOffset]::UtcNow.ToUnixTimeSeconds() }
function Start-RunnerProc([string]$FilePath, [string]$ArgLine,
                          [string]$WorkDir, [string]$ErrPath) {
  $win = @{}
  if ($env:OS -eq 'Windows_NT') { $win['WindowStyle'] = 'Hidden' }
  $p = Start-Process -FilePath $FilePath -ArgumentList $ArgLine `
       -WorkingDirectory $WorkDir -RedirectStandardError $ErrPath `
       @win -PassThru
  # registro:54 (matriz no Windows): com RedirectStandardError,
  # ExitCode/WaitForExit/HasExited ficam NULL ate o Handle ser lido UMA
  # vez; sem redirect, o exit aparece mesmo sem Handle. Reter AQUI.
  $h = $p.Handle
  return $p
}
# Drain comprovado por JSON (Driver 03:11, achado 4 + decisao registrada):
# TODA linha JSON final de status do runner carrega a chave
# startup_drain (lista de {contract_id, result}; vazia = sem contratos
# abertos). A tentativa relancada precisa provar o drain: log ausente,
# log VAZIO, sem JSON final de status, JSON sem startup_drain ou
# qualquer resultado != 'settled' = FALHA (INCIDENTE), nunca OK por
# omissao. Sem retry incerto: o proprio build do runner bloqueia ordens
# ate o drain settle (startup_drain_blocked), entao BUY durante drain e
# estruturalmente impossivel; o gate VALIDA a evidencia.
function Test-DrainSemBuy([string]$LogPath) {
  if (-not (Test-Path $LogPath)) {
    return @{ Ok = $false; Reason = "log ausente: $LogPath" }
  }
  # Leitura compartilhada (Driver 04:14): FileShare.ReadWrite; o log e de
  # processo ja encerrado, entao a ultima linha vale MESMO sem \n final.
  $lines = @(Read-SharedLines $LogPath)
  if ($lines.Count -eq 0) {
    return @{ Ok = $false; Reason = 'log vazio: drain NAO comprovado' }
  }
  $final = $null
  foreach ($line in $lines) {
    try { $j = $line | ConvertFrom-Json } catch { continue }
    if ($null -ne $j -and $null -ne $j.status) { $final = $j }
  }
  if ($null -eq $final) {
    return @{ Ok = $false; Reason = 'sem JSON final de status: drain NAO comprovado' }
  }
  if (-not ($final.PSObject.Properties.Name -contains 'startup_drain')) {
    return @{ Ok = $false; Reason = 'JSON final sem startup_drain: drain NAO comprovado' }
  }
  $drain = @($final.startup_drain)
  foreach ($e in $drain) {
    if ($null -eq $e.result -or $e.result -ne 'settled') {
      return @{ Ok = $false; Reason = ("startup_drain nao-settled (contract_id={0}, result={1})" -f $e.contract_id, $e.result) }
    }
  }
  return @{ Ok = $true; Reason = ("drain comprovado por JSON (startup_drain com {0} contrato(s), tudo settled)" -f $drain.Count) }
}
# Diag sanitizado: URLs ws(s):// e pares token=/app_id=/api_token= redigidos
# antes de ir ao log (nunca URL/token em evidencia).
function Protect-Diag([string]$s) {
  if ($null -eq $s) { return '' }
  $s = $s -replace '(?i)wss?://\S+', '<url-redigida>'
  $s = $s -replace '(?i)\b(api_token|app_id|token)\s*[:=]\s*\S+', '$1=<redigido>'
  return $s
}
function Write-SupervisorAlert([hashtable]$Trial, [string]$Msg) {
  Log "SUPERVISOR_ALERTA: $Msg"
  "SUPERVISOR_ALERTA: $Msg" | Set-Content (Join-Path $Trial.TrialDir 'ALERT.txt')
}
# Confirmacao BOUNDED de arranque (Driver 03:35 #2 + decisao registrada):
# Start-Process devolve no fork do LAUNCHER - o pythonw do venv e so
# launcher e quem roda/emite e o FILHO base (probe Driver 9200/1904).
# Espera ate ChildConfirmSeconds (padrao 15) passos de 1s: devolve a hora
# (Get-Date) assim que a raiz esta viva com identidade EXATA (PID +
# CreationDate + path) E ha filho presente (launcher confirmado). Raiz
# morta ou identidade divergente no arranque: devolve ja e LOGA (o loop
# principal trata o exit; a trava de arvore pega a divergencia). Sem
# filho apos o teto: devolve com log explicito (pythonw direto, sem
# launcher) - a prova dura de vida continua sendo o FEED_TICK com run_id
# + pid na arvore viva validada pelo controlador, NUNCA o tempo.
function Confirm-RunnerAlive([hashtable]$ChildId, [hashtable]$Cfg) {
  $maxSteps = 15
  if ($null -ne $Cfg.ChildConfirmSeconds -and [int]$Cfg.ChildConfirmSeconds -gt 0) {
    $maxSteps = [int]$Cfg.ChildConfirmSeconds
  }
  for ($i = 0; $i -le $maxSteps; $i++) {
    $p = Get-ProcIdentity $ChildId.Pid
    if ($null -eq $p) {
      Log ("arranque: raiz pid {0} MORTA logo apos o lancamento" -f $ChildId.Pid)
      return (Get-Date)
    }
    if (-not (Same-Instant $p.Created $ChildId.Created) -or $p.Path -ne $ChildId.Path) {
      Log ("arranque: identidade da raiz pid {0} DIVERGIU logo apos o lancamento" -f $ChildId.Pid)
      return (Get-Date)
    }
    $kids = @(Get-CimInstance Win32_Process |
              Where-Object { [int]$_.ParentProcessId -eq $ChildId.Pid })
    if ($kids.Count -gt 0) { return (Get-Date) }   # launcher + filho vivos
    if ($i -lt $maxSteps) { Wait-Sleep 1 }
  }
  Log ("arranque: raiz pid {0} viva SEM filho apos {1}s (pythonw direto, sem launcher)" -f
       $ChildId.Pid, $maxSteps)
  return (Get-Date)
}
# Loop principal. Devolve o exit code do supervisor:
#   0 = fim limpo por STOP; 3 = incidente/alerta (tudo parado).
function Invoke-SupervisorProducao([hashtable]$Cfg) {
  $trial = New-TrialDir $Cfg.OutDir
  $stopPath = Join-Path $trial.WorkRoot 'STOP'
  Log ("sessao {0} dir={1} db={2} work={3} max_relancamentos={4} escada={5}" -f
       $trial.TrialId, $trial.TrialDir, $trial.DbPath, $trial.WorkRoot,
       $Cfg.MaxAttempts, ($Cfg.BackoffSeconds -join '/'))
  # Concatenacao de string (NAO Join-Path: o caminho e WINDOWS mesmo
  # quando este arquivo e exercitado em teste fora do Windows).
  $runner = $Cfg.RepoDir.TrimEnd('\') + '\scripts\aceite_1_live_demo.py'
  $fails = 0        # falhas fatais CONSECUTIVAS (saida limpa zera)
  $attempt = 0
  $totalRelaunches = 0   # relancamentos TOTAIS da sessao (limpa NAO zera)
  $relaunchTimes = @()   # epoch (Now-Seconds) de cada relancamento (janela)
  while ($true) {
    if (Test-Path $stopPath) {
      Log 'STOP presente antes de lancar: fim limpo SEM retentar'
      return 0
    }
    $attempt++
    # Driver 03:36 #3: TODA tentativa relancada valida drain, inclusive
    # apos SAIDA LIMPA (antes: fails>0 pulava o gate depois de exit 0).
    $wasRelaunch = ($attempt -gt 1)
    $att = New-AttemptDir $trial $attempt
    $argv = @(
      '-I', '-B', $Cfg.StreamWrapper, '--log', $att.Log, '--',
      $runner,
      '--aceite1-live-demo', '--synthetic-r100', '--code-hash', $Cfg.CodeHash,
      '--max-minutes', "$($Cfg.MaxMinutes)", '--db-path', $trial.DbPath,
      '--work-root', $trial.WorkRoot,
      '--service', $Cfg.Service, '--username', $Cfg.Username,
      '--pin', $Cfg.PinPlain,
      '--llm-service', $Cfg.LlmService, '--llm-username', $Cfg.LlmUsername
    )
    # Args extras opt-in do runner (ex.: '--feed-tick-log' da emenda v14;
    # padrao @() = build aprovado 381fa7a SEM nenhuma mudanca de linha).
    if ($null -ne $Cfg.RunnerExtraArgs) { $argv += @($Cfg.RunnerExtraArgs) }
    $argLine = ($argv | ForEach-Object { Quote-Arg $_ }) -join ' '
    # run_id por TENTATIVA via variavel de ambiente (decisao registrada): o
    # runner grava na linha FEED_TICK e o gatilho filtra por ele - funciona
    # com launcher, filho ou relancamento.
    $runId = ("{0}-a{1:000}" -f $trial.TrialId, $attempt)
    $env:ODT_RUN_ID = $runId
    try {
      $p = Start-RunnerProc $Cfg.Pythonw $argLine $Cfg.RepoDir $att.Err
    } finally {
      Remove-Item Env:ODT_RUN_ID -ErrorAction SilentlyContinue
    }
    # Identidade SOMENTE por CIM (Driver 04:14, bloqueio real v14:
    # Get-Process.StartTime 100ns diverge do Win32_Process.CreationDate
    # truncado em us - repro pid 3724, 600ns). Bounded: a linha CIM pode
    # demorar instantes apos o fork.
    $childId = $null
    for ($ci = 0; $ci -lt 15 -and $null -eq $childId; $ci++) {
      $childId = Get-ProcIdentity $p.Id
      if ($null -eq $childId) { Wait-Sleep 1 }
    }
    if ($null -eq $childId) {
      Log ("arranque: pid {0} SEM identidade CIM (morreu no fork?)" -f $p.Id)
      $childId = @{ Pid = $p.Id; Created = [datetime]::MinValue; Path = '' }
    }
    # t_relancamento/lancamento: DEPOIS do processo (e do filho, quando o
    # pythonw do venv e so launcher) confirmado VIVO (decisao registrada).
    $launchedAt = Confirm-RunnerAlive $childId $Cfg
    Log ("tentativa {0} iniciada: pid={1} criado={2:o} path={3} relancamento={4} run_id={5} vivo_confirmado={6:o}" -f
         $attempt, $childId.Pid, $childId.Created, $childId.Path, $wasRelaunch, $runId, $launchedAt)
    Update-Tree $childId.Pid $childId.Created
    $usedStop = $false
    while (-not $p.HasExited) {
      Update-Tree $childId.Pid $childId.Created
      Write-SupMetrics $Cfg.OutDir ("{0}-a{1:d3}" -f $trial.TrialId, $attempt) @($childId.Pid)
      if ($null -ne $Cfg.OnAttemptRunning) {
        try {
          & $Cfg.OnAttemptRunning @{ Attempt = $attempt; Log = $att.Log;
                                     WorkRoot = $trial.WorkRoot;
                                     TrialDir = $trial.TrialDir;
                                     ProcessId = $childId.Pid;
                                     ProcessCreated = $childId.Created;
                                     ProcessPath = $childId.Path;
                                     LaunchedAt = $launchedAt;
                                     RunId = $runId }
        } catch {
          # Driver 03:36 #1: o retorno de Stop-Tree NAO pode ser ignorado:
          # se a arvore divergiu ou ha sobreviventes, NADA mais e encerrado
          # (nunca um 'encerramento limpo' nao comprovado).
          $hookErr = Protect-Diag "$_"
          $killed = Stop-Tree $childId.Pid $childId.Path $childId.Created
          if ($killed) {
            Write-SupervisorAlert $trial ("hook OnAttemptRunning falhou na tentativa ${attempt}: " + $hookErr)
          } else {
            Write-SupervisorAlert $trial ("hook OnAttemptRunning falhou na tentativa ${attempt}: " + $hookErr +
              "; Stop-Tree NAO conferiu o encerramento (identidade divergiu ou ha sobreviventes); INTERVENCAO MANUAL")
          }
          return 3
        }
      }
      if (Test-Path $stopPath) {
        $usedStop = $true
        Log 'STOP com runner vivo: aguardando encerramento gracioso'
        $graceEnd = $Cfg.StopGraceSeconds
        $g = 0
        while (-not $p.HasExited -and $g -lt $graceEnd) {
          Wait-Sleep 2; $g += 2; $p.Refresh()
        }
        if (-not $p.HasExited) {
          if (Stop-Tree $childId.Pid $childId.Path $childId.Created) {
            Log 'arvore do runner encerrada (identidades conferidas)'
          } else {
            Write-SupervisorAlert $trial ("arvore do pid $($childId.Pid) divergiu; NADA morto")
            return 3
          }
        }
        break
      }
      Wait-Sleep 2; $p.Refresh()
    }
    $p.Refresh()
    Log ("tentativa {0} terminada: exit={1}" -f $attempt, $p.ExitCode)
    # Gate: arvore AUSENTE antes de qualquer relancamento (nunca runner
    # em paralelo). Close-ExecTree mata o resto com identidade conferida;
    # sobrevivente = INCIDENTE.
    $treeIncident = Close-ExecTree $attempt
    if ($null -ne $treeIncident) {
      Write-SupervisorAlert $trial $treeIncident
      return 3
    }
    if ($null -ne $Cfg.OnAttemptEnd) {
      try {
        & $Cfg.OnAttemptEnd @{ Attempt = $attempt; ExitCode = $p.ExitCode;
                               Log = $att.Log; Err = $att.Err;
                               TrialDir = $trial.TrialDir;
                               WasRelaunch = $wasRelaunch }
      } catch {
        Write-SupervisorAlert $trial ("hook OnAttemptEnd falhou na tentativa ${attempt}: " +
          (Protect-Diag "$_"))
        return 3
      }
    }
    if ($wasRelaunch) {
      # Toda tentativa relancada que ESCREVEU log precisa provar o
      # drain por JSON (startup_drain settled). Relancamento que falhou
      # antes de escrever log (ex.: rede ainda cortada) nao tem drain a
      # verificar; saida LIMPA sem log e incidente (drain nao
      # comprovado).
      if (Test-Path $att.Log) {
        $dr = Test-DrainSemBuy $att.Log
        Log ("drain tentativa {0}: {1}" -f $attempt, $dr.Reason)
        if (-not $dr.Ok) {
          Write-SupervisorAlert $trial ("tentativa ${attempt}: $($dr.Reason)")
          return 3
        }
      } elseif ($null -ne $p.ExitCode -and $p.ExitCode -eq 0) {
        Write-SupervisorAlert $trial ("tentativa ${attempt}: saida limpa sem log; drain NAO comprovado")
        return 3
      } else {
        Log ("tentativa {0}: sem log (falhou antes de escrever); drain nao verificavel" -f $attempt)
      }
    }
    # STOP honrado DEPOIS do gate de drain (v3): tentativa relancada com
    # STOP tambem prova o drain antes de encerrar (ensaio 3: a parada apos
    # o resultado vem COM a reconciliacao validada).
    if ($usedStop) {
      Log 'STOP honrado: fim limpo SEM retentar'
      return 0
    }
    $cleanExit = ($null -ne $p.ExitCode -and $p.ExitCode -eq 0)
    if ($cleanExit) {
      $fails = 0   # saida limpa zera APENAS as consecutivas (ver gates)
    } else {
      $fails++
      Log ("falha fatal tentativa {0} (consecutivas={1}): exit={2}" -f
           $attempt, $fails, $p.ExitCode)
      if ($fails -gt $Cfg.MaxAttempts) {
        Write-SupervisorAlert $trial ("limite de relancamentos consecutivos ($($Cfg.MaxAttempts)) esgotado; " +
          "ultima falha exit=$($p.ExitCode); INTERVENCAO MANUAL necessaria")
        return 3
      }
    }
    if (Test-Path $stopPath) {
      Log 'STOP entre tentativas: fim limpo SEM retentar'
      return 0
    }
    # Gates GLOBAL e JANELA valem para TODO relancamento, inclusive apos
    # SAIDA LIMPA (registro:56, complemento 2: antes o exit 0 dava
    # 'continue' antes dos gates - saida limpa contornava ambos; agora
    # conta). 'Saidas limpas nao zeram' vale para total/janela; as
    # CONSECUTIVAS zeram (acima). No ensaio 3 o STOP do hook antecede os
    # gates: 1 falha + 1 relancamento e PARA.
    if ($Cfg.MaxRelaunchesGlobal -gt 0 -and $totalRelaunches -ge $Cfg.MaxRelaunchesGlobal) {
      Write-SupervisorAlert $trial ("limite GLOBAL de relancamentos da sessao ($($Cfg.MaxRelaunchesGlobal)) atingido; " +
        "INTERVENCAO MANUAL necessaria")
      return 3
    }
    if ($Cfg.MaxRelaunchesPerWindow -gt 0) {
      $nowW = Now-Seconds
      $relaunchTimes = @($relaunchTimes | Where-Object { ($nowW - $_) -lt $Cfg.RelaunchWindowSeconds })
      if ($relaunchTimes.Count -ge $Cfg.MaxRelaunchesPerWindow) {
        Write-SupervisorAlert $trial ("limite de relancamentos por JANELA ($($Cfg.MaxRelaunchesPerWindow) em $($Cfg.RelaunchWindowSeconds)s) atingido; " +
          "INTERVENCAO MANUAL necessaria")
        return 3
      }
    }
    if ($null -ne $Cfg.OnBeforeRelaunch) {
      try {
        & $Cfg.OnBeforeRelaunch @{ ProximaTentativa = ($attempt + 1);
                                   TrialDir = $trial.TrialDir }
      } catch {
        Write-SupervisorAlert $trial ("hook OnBeforeRelaunch falhou antes da tentativa " +
          ($attempt + 1) + ': ' + (Protect-Diag "$_"))
        return 3
      }
    }
    if ($cleanExit) {
      Wait-Sleep $Cfg.CleanPauseSeconds
    } else {
      $wi = [math]::Min($fails - 1, $Cfg.BackoffSeconds.Count - 1)
      $wait = $Cfg.BackoffSeconds[$wi]
      Log ("aguardando {0}s antes do relancamento {1}" -f $wait, ($attempt + 1))
      Wait-Sleep $wait
    }
    $totalRelaunches++
    $relaunchTimes += Now-Seconds
    if (Test-Path $stopPath) {
      Log 'STOP durante pausa/backoff: fim limpo SEM retentar'
      return 0
    }
  }
}
# === SUPERVISOR-FUNCOES-END ===

if ($MyInvocation.InvocationName -ne '.') {
  $pinPlain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(
    [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Pin))
  $cfg = @{
    Pythonw = $Pythonw; PythonExe = $PythonExe; RepoDir = $RepoDir;
    StreamWrapper = $StreamWrapper; OutDir = $OutDir;
    MaxMinutes = $MaxMinutes; CleanPauseSeconds = $CleanPauseSeconds;
    BackoffSeconds = $BackoffSeconds; MaxAttempts = $MaxAttempts;
    CodeHash = $CodeHash; Service = $Service; Username = $Username;
    PinPlain = $pinPlain; LlmService = $LlmService; LlmUsername = $LlmUsername;
    StopGraceSeconds = $StopGraceSeconds;
    OnBeforeRelaunch = $OnBeforeRelaunch; OnAttemptEnd = $OnAttemptEnd;
    OnAttemptRunning = $OnAttemptRunning;
    MaxRelaunchesGlobal = $MaxRelaunchesGlobal;
    MaxRelaunchesPerWindow = $MaxRelaunchesPerWindow;
    RelaunchWindowSeconds = $RelaunchWindowSeconds;
    RunnerExtraArgs = $RunnerExtraArgs }
  $rc = Invoke-SupervisorProducao $cfg
  $pinPlain = $null
  exit $rc
}
