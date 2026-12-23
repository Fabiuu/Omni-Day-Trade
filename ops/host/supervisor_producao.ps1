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
  # Pacote 6 (gate de nova tentativa): OFF = legado (saida limpa relanca
  # sozinha). ON = apos saida limpa (MaxMinutes) o supervisor PARA e so
  # relanca com GATE_NOVA_TENTATIVA.json valido (uso unico, loga quem liberou).
  # O controlador monta o proprio $cfg (sem esta chave): la o gate liga por env
  # ODT_EXIGIR_GATE_NOVA_TENTATIVA=1 no processo do controlador.
  [switch]$ExigirGateNovaTentativa,
  # v22x4 (decisao registrada): perfil DEMO 96 LIGADO por padrao na
  # producao (fail-closed: so age com conta DEMO provada em runtime;
  # em REAL ou sem prova a flag e ignorada). Ensaios passam o seu.
  [string[]]$RunnerExtraArgs = @('--perfil-demo-96'),
  [string]$SupervisaoScript = (Join-Path $PSScriptRoot 'supvervisao_ensaio5.ps1'),
  # pacote 5: work_root canonico (o MESMO --work-root do launcher) para o
  # desligamento do REAL no boot. Vazio = usa ODT_WORK_ROOT do ambiente; sem
  # nenhum dos dois o real_config recusa (RaizRealAusente) e o boot aborta.
  [string]$WorkRoot = '',
  # Item 267 (ordem do dono): porta do stop-server do painel. -1 (padrao)
  # = porta LIVRE escolhida em runtime (nunca 8137 fixa, que conflita
  # com a producao instalada); 0 = sem stop-server; >0 = porta fixa.
  [int]$StopServerPorta = -1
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
$_src = Get-Content -Encoding UTF8 -Raw $SupervisaoScript
# v22x4 hotfix 9b (decisao registrada): o launcher chama o supervisor
# NOVO por caminho ABSOLUTO (PSScriptRoot) e VERSIONADO - sem o
# marcador da versao revisada o arranque falha fechado (NUNCA extrai
# de copia velha/estranha).
if (-not $_src.Contains("`$SupervisaoVersao = 'v22x4-9b'")) {
  throw "supervisor sem marcador de versao v22x4-9b: $SupervisaoScript"
}
$_s = $_src.IndexOf('$script:KnownTree = @{}')
$_e = $_src.IndexOf('$CleanStatus =')
if ($_s -lt 0 -or $_e -lt 0 -or $_e -le $_s) {
  throw "bloco de funcoes nao encontrado em $SupervisaoScript"
}
Invoke-Expression $_src.Substring($_s, $_e - $_s)
# v22x4 hotfix 9b (decisao registrada): escopo de kill DESTE supervisor
# em arquivo proprio - Register-ExecPid/Test-PidRegistrado vem do
# bloco extraido e SEM PidsFile os kills ficam TODOS bloqueados
# (fail-closed por desenho).
$script:PidsFile = Join-Path $OutDir 'supervisor-producao-pids.jsonl'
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
function Read-GateNovaTentativa([string]$Path, [int]$MaxIdadeSeg = 900) {
  # Gate manual de nova tentativa: JSON {liberado_por, motivo, ts_epoch}.
  # Ausente = $null. Existente = hashtable @{Ok;Razao;Idade;Por;Motivo;Ts}:
  # Ok=$false com Razao (json_invalido, sem_liberado_por, liberado_por_longo,
  # motivo_longo, ts_invalido, futuro, expirado) e Idade (s) quando conhecida.
  # Nunca consome nem renomeia o arquivo aqui. Campos curtos e saneados.
  if (-not (Test-Path $Path)) { return $null }
  try {
    $g = Get-Content -Raw -Encoding UTF8 $Path | ConvertFrom-Json
  } catch { return @{ Ok = $false; Razao = 'json_invalido'; Idade = $null } }
  if ($null -eq $g -or $g -isnot [pscustomobject]) { return @{ Ok = $false; Razao = 'json_invalido'; Idade = $null } }
  $por = [string]$g.liberado_por
  $mot = [string]$g.motivo
  if ([string]::IsNullOrWhiteSpace($por)) { return @{ Ok = $false; Razao = 'sem_liberado_por'; Idade = $null } }
  if ($por.Length -gt 64) { return @{ Ok = $false; Razao = 'liberado_por_longo'; Idade = $null } }
  if ($mot.Length -gt 120) { return @{ Ok = $false; Razao = 'motivo_longo'; Idade = $null } }
  $ts = 0
  if (-not [int64]::TryParse([string]$g.ts_epoch, [ref]$ts)) { return @{ Ok = $false; Razao = 'ts_invalido'; Idade = $null } }
  $idade = (Now-Seconds) - $ts
  if ($idade -lt 0) { return @{ Ok = $false; Razao = 'futuro'; Idade = $idade } }
  if ($idade -gt $MaxIdadeSeg) { return @{ Ok = $false; Razao = 'expirado'; Idade = $idade } }
  return @{ Ok = $true; Razao = 'ok'; Idade = $idade; Por = (Protect-Diag $por); Motivo = (Protect-Diag $mot); Ts = $ts }
}
function Write-SupervisorAlert([hashtable]$Trial, [string]$Msg) {
  Log "SUPERVISOR_ALERTA: $Msg"
  "SUPERVISOR_ALERTA: $Msg" | Set-Content (Join-Path $Trial.TrialDir 'ALERT.txt')
  # v22x3 (decisao registrada): parada automatica do sistema = HALT_SISTEMA
  # com motivo (Driver pode limpar apos diagnosticar). NUNCA escreve a
  # sentinela sagrada STOP/STOP_DONO (so dono).
  $halt = Join-Path $Trial.WorkRoot 'HALT_SISTEMA'
  (@{ts=(Get-Date -Format o);motivo=$Msg;origem='supervisor_producao'} |
    ConvertTo-Json -Compress) | Set-Content -Encoding UTF8 $halt
}
function Test-ParadaSolicitada([string]$StopPath, [string]$StopDonoPath, [string]$HaltPath) {
  # Devolve o nome do sentinela presente ou $null. Ordem: sagrada primeiro.
  if (Test-Path $StopDonoPath) { return 'STOP_DONO' }
  if (Test-Path $StopPath) { return 'STOP' }
  if (Test-Path $HaltPath) { return 'HALT_SISTEMA' }
  return $null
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
function Build-RunnerArgv([hashtable]$Cfg, [string]$Runner, $Trial,
                          $Att, [int]$Attempt) {
  # Monta o argv do runner. Extraida em funcao propria na v22
  # (registro:25) para o teste exercitar os DOIS modos no codigo
  # real (extracao por marcadores, nada reescrito no teste).
  # EMENDA dev 19:22 (Driver apontou 19:21): -X utf8 antes de -I -B;
  # sem isso o filho grava o log em cp1252 (stdout redirecionado).
  $argv = @(
    '-X', 'utf8', '-I', '-B', $Cfg.StreamWrapper, '--log', $Att.Log, '--',
    $Runner,
    '--aceite1-live-demo', '--code-hash', $Cfg.CodeHash,
    '--max-minutes', "$($Cfg.MaxMinutes)", '--db-path', $Trial.DbPath,
    '--work-root', $Trial.WorkRoot,
    '--service', $Cfg.Service, '--username', $Cfg.Username,
    '--pin', $Cfg.PinPlain,
    '--llm-service', $Cfg.LlmService, '--llm-username', $Cfg.LlmUsername
  )
  # v22 (registro:25, ADITIVO): default SEM as chaves novas =
  # byte-identico (R_100 sintetico). SyntheticMode=`$false + Symbols
  # explicitos = aceite FOREX (controladores ensaio 3/4 parametrizados);
  # SyntheticMode=`$false sem Symbols = universo forex PAIRS original.
  $syntheticMode = $false
  if ($Cfg.ContainsKey('SyntheticMode')) { $syntheticMode = [bool]$Cfg.SyntheticMode }
  $symbols = @()
  if ($null -ne $Cfg.Symbols) { $symbols = @($Cfg.Symbols) }
  if ($symbols.Count -gt 0) {
    if ($syntheticMode) {
      throw 'Symbols exige SyntheticMode=$false (modos exclusivos)'
    }
    $argv += @('--symbols', ($symbols -join ','))
  } elseif ($syntheticMode) {
    throw 'sintetico proibido: universo somente forex'
  }
  # Args extras opt-in do runner (ex.: '--feed-tick-log' da emenda v14;
  # padrao @() = build aprovado 381fa7a SEM nenhuma mudanca de linha).
  $extraArgs = $Cfg.RunnerExtraArgs
  # v16 (ensaio 4, registro:33): args POR TENTATIVA - ex.:
  # '--e4-await-after-settle' SO na tentativa 1 (o reopen NAO aguarda
  # kill nem reenvia a op settled). ADITIVO: sem a chave nova,
  # comportamento identico.
  if ($null -ne $Cfg.RunnerExtraArgsByAttempt -and
      $Cfg.RunnerExtraArgsByAttempt.ContainsKey($Attempt)) {
    $extraArgs = $Cfg.RunnerExtraArgsByAttempt[$Attempt]
  }
  if ($null -ne $extraArgs) { $argv += @($extraArgs) }
  # v22m2f2 (decisao registrada item 2, ADITIVO): chave opcional
  # FeedReconnectMaxTotalS (int OU float, > 0). Ausente = argv
  # byte-identico (o default 120s fica no runner). Invalido = erro
  # nomeando o campo. Formatacao invariante (nunca vira '120,5').
  if ($null -ne $Cfg.FeedReconnectMaxTotalS) {
    $fr = $Cfg.FeedReconnectMaxTotalS
    if (($fr -isnot [int] -and $fr -isnot [double]) -or [double]$fr -le 0) {
      throw 'CONFIG_INVALID:FeedReconnectMaxTotalS'
    }
    $frStr = ([double]$fr).ToString([Globalization.CultureInfo]::InvariantCulture)
    $argv += @('--feed-reconnect-max-total-s', $frStr)
  }
  # v22n f9j (decisao registrada + 06:40:41): persistencia JSON dos ciclos
  # do painel LIGADA POR PADRAO no app final (requisito do teste 4 e da
  # memoria; escrita atomica tmp+rename + debounce no runner, leve de
  # CPU). PersistPanelJsonOff=$true desliga (testes que nao precisam).
  $persistJsonOff = $false
  if ($Cfg.ContainsKey('PersistPanelJsonOff')) { $persistJsonOff = [bool]$Cfg.PersistPanelJsonOff }
  if (-not $persistJsonOff) {
    $argv += @('--persist-panel-json',
               (Join-Path (Split-Path $Trial.DbPath) 'painel-ciclos.json'))
  }
  # v22w2 (Driver 00:06 item 1, ADITIVO): chave opcional WatchdogPath
  # troca o alvo do wrapper pelo watchdog versionado
  # (scripts/runner_watchdog.py), que lanca o runner como filho com
  # STOP sagrado antes de cada launch e apos cada backoff, allowlist
  # de rc recuperavel (denylist de seguranca escala rc 3 SEM
  # relancar) e gate de intents por leitura do DB da tentativa. O
  # stdout/stderr do filho volta para o MESMO log da tentativa
  # (--child-log $Att.Log) para os gates de drain seguirem lendo.
  # Ausente = argv byte-identico ao build aprovado.
  if ($Cfg.ContainsKey('WatchdogPath') -and $Cfg.WatchdogPath) {
    $iRunner = [Array]::IndexOf($argv, $Runner)
    if ($iRunner -lt 0) { throw 'CONFIG_INVALID:WatchdogPath' }
    $wdArgv = @($Cfg.WatchdogPath,
                '--log', (Join-Path $Trial.WorkRoot 'watchdog.jsonl'),
                '--cycle-log', (Join-Path $Trial.WorkRoot 'cycle-log.jsonl'),
                '--stop-file', (Join-Path $Trial.WorkRoot 'STOP'),
                # v22x4 (gate registrado): STOP_DONO
                # checado pelo watchdog antes de CADA launch/relaunch.
                '--stop-dono-file', (Join-Path $Trial.WorkRoot 'STOP_DONO'),
                # v22x3 (decisao registrada): HALT_SISTEMA tambem barra
                # launch/relaunch (parada automatica com motivo; o
                # Driver pode limpar apos diagnosticar).
                '--halt-file', (Join-Path $Trial.WorkRoot 'HALT_SISTEMA'),
                '--db-path', $Trial.DbPath,
                '--child-log', $Att.Log,
                '--', $Cfg.PythonExe)
    $argv = @($argv[0..($iRunner - 1)] + $wdArgv +
              $argv[$iRunner..($argv.Count - 1)])
  }
  return $argv
}

function Invoke-SupervisorProducao([hashtable]$Cfg) {
  # v22x36o (decisao registrada item 1): ao reiniciar o app/PC o REAL volta
  # DESLIGADO (a DEMO sobe sozinha; religar o REAL e so por clique do
  # o dono na tela local). Fail-closed: se o desligamento nao confirmar
  # (exit != 0), o boot aborta - nunca sobe com estado REAL duvidoso.
  Push-Location $Cfg.RepoDir
  try {
    $realRoot = [string]$Cfg.WorkRoot
    if ([string]::IsNullOrEmpty($realRoot)) { $realRoot = [string]$env:ODT_WORK_ROOT }
    if ([string]::IsNullOrEmpty($realRoot)) {
      & $Cfg.Pythonw '-m' 'engine.ops.real_config' 'desativar-ao-reiniciar'
    } else {
      & $Cfg.Pythonw '-m' 'engine.ops.real_config' 'desativar-ao-reiniciar' '--work-root' $realRoot
    }
    $realBootRc = $LASTEXITCODE
  } catch {
    $realBootRc = 1
  } finally {
    Pop-Location
  }
  if ($realBootRc -ne 0) {
    Log 'REAL boot: desativar_ao_reiniciar FALHOU - boot abortado (fail-closed)'
    return 1
  }
  Log 'REAL boot: desativar_ao_reiniciar ok (REAL inicia DESLIGADO)'
  # Item 267 (ordem do dono 00:04): o HALT_SISTEMA da falha fechada do
  # stop-server vai TAMBEM para o work root PERSISTENTE (o mesmo que o
  # painel le). Ele NAO barra o start e so se limpa no PROXIMO start com
  # porta confirmada (guarda no bind, abaixo): nunca some sozinho antes,
  # nunca fica travado para sempre.
  $haltPersistente = $null
  if (-not [string]::IsNullOrEmpty($realRoot)) {
    $haltPersistente = Join-Path $realRoot 'HALT_SISTEMA'
  }
  $trial = New-TrialDir $Cfg.OutDir
  # Semente OPCIONAL do cache do estudo base M15 (Cfg.SeedBaseStudyDir,
  # dry 3): copia para <work>\base-study ANTES de lancar o runner, sem
  # corrida e sem patch no host. Ausente = nada muda (byte-identico).
  # Fail-closed: semente pedida e invalida/velha aborta a sessao.
  if (-not [string]::IsNullOrEmpty([string]$Cfg.SeedBaseStudyDir)) {
    $seedPy = $Cfg.RepoDir.TrimEnd('\') + '\scripts\seed_base_study.py'
    $seedOut = (& $Cfg.PythonExe -X utf8 $seedPy --src ([string]$Cfg.SeedBaseStudyDir) --dst $trial.WorkRoot --exige-hoje 2>&1)
    $seedRc = $LASTEXITCODE
    Log ("semente base-study rc={0} {1}" -f $seedRc, ($seedOut -join ' '))
    if ($seedRc -ne 0) {
      Log 'semente base-study FALHOU - sessao abortada antes do runner (fail-closed)'
      return 1
    }
  }
  # v22x3 (decisao registrada): STOP/STOP_DONO = sentinela sagrada do
  # PARAR TUDO (so o dono cria/remove); HALT_SISTEMA = parada
  # automatica do sistema com motivo (o Driver pode limpar apos
  # diagnosticar). Os tres barram launch/relaunch.
  $stopPath = Join-Path $trial.WorkRoot 'STOP'
  $stopDonoPath = Join-Path $trial.WorkRoot 'STOP_DONO'
  $haltPath = Join-Path $trial.WorkRoot 'HALT_SISTEMA'
  Log ("sessao {0} dir={1} db={2} work={3} max_relancamentos={4} escada={5}" -f
       $trial.TrialId, $trial.TrialDir, $trial.DbPath, $trial.WorkRoot,
       $Cfg.MaxAttempts, ($Cfg.BackoffSeconds -join '/'))
  # Concatenacao de string (NAO Join-Path: o caminho e WINDOWS mesmo
  # quando este arquivo e exercitado em teste fora do Windows).
  $runner = $Cfg.RepoDir.TrimEnd('\') + '\scripts\aceite_1_live_demo.py'
  $fails = 0        # falhas fatais CONSECUTIVAS (saida limpa zera)
  $janelasLimpas = 0  # bug 37: saidas limpas (0/8) da sessao
  $attempt = 0
  $totalRelaunches = 0   # relancamentos TOTAIS da sessao (limpa NAO zera)
  $relaunchTimes = @()   # epoch (Now-Seconds) de cada relancamento (janela)
  # v22x4 (decisao registrada): pool LLM free multi-provedor por padrao -
  # um provedor fora/429 nunca mais derruba a coleta (failover no
  # _FailoverLlmClient). So define o que AINDA nao estiver no ambiente
  # (Driver pode sobrepor). Chaves: Credential Manager, servico
  # ODT_CFG_LLM_SERVICE, uma entrada por username. IDs de modelo: tier
  # free confirmado por provedor (agente de browser confere se girou).
  # Pool verificado (agente de browser + smoke Windows 01:51):
  # groq-1 200 ok; openrouter-1 401 (chave nova a caminho - rota sem
  # chave valida e PULADA, nao derruba); gemini-1 503 transitorio.
  # groq por ULTIMO na cadeia (item 418 revogado): fallback free de
  # alocacao pequena; sem rota viva, sem voto/falha fechada.
  if (-not $env:AI_PROVIDERS_CHAIN) { $env:AI_PROVIDERS_CHAIN = 'nvidia,gemini,openrouter,groq' }
  if (-not $env:AI_LLM_USERNAMES_GEMINI) { $env:AI_LLM_USERNAMES_GEMINI = 'gemini-1,gemini-2' }  # 2 chaves Omni (pool 02:01)
  if (-not $env:AI_MODELS_GEMINI) { $env:AI_MODELS_GEMINI = 'gemini-3.1-flash-lite,gemini-3.5-flash-lite' }
  if (-not $env:AI_LLM_USERNAMES_OPENROUTER) { $env:AI_LLM_USERNAMES_OPENROUTER = 'openrouter-1' }
  if (-not $env:AI_MODELS_OPENROUTER) { $env:AI_MODELS_OPENROUTER = 'nvidia/nemotron-3.5-lightning:free,nvidia/nemotron-3-ultra-550b-a55b:free' }  # lightning 1o (ultra >100s, baixa prioridade)
  if (-not $env:AI_LLM_USERNAMES_GROQ) { $env:AI_LLM_USERNAMES_GROQ = 'groq-1' }
  if (-not $env:AI_MODELS_GROQ) { $env:AI_MODELS_GROQ = 'openai/gpt-oss-20b,openai/gpt-oss-120b,qwen/qwen3.8-27b' }
  # v22x4 commit 9: botao PARAR TUDO do painel local precisa do servidor
  # de stop dedicado (modo ARQUIVO, sem bridge): o botao grava STOP_DONO
  # persistente no work_root do trial e o loop abaixo o honra. Processo
  # pythonw filho nosso - encerrado no finally desta funcao (so o PID
  # que este supervisor abriu; nunca mata processo alheio).
  $stopSrvProc = $null
  # Item 267 (ordem do dono): porta NUNCA fixa por padrao. Parametro
  # StopServerPorta no cfg manda; ausente = porta LIVRE escolhida em
  # runtime (registrada no diag); 0 = sem stop-server (a parada do
  # ensaio ja e por arquivo HALT_SISTEMA). CORRIDA coberta: porta livre
  # escolhida e ocupada antes do bind = NOVA tentativa com outra porta
  # (ate 3, registrada no diag), NUNCA caindo em 8137; esgotadas, FALHA
  # FECHADA: erro claro no diag e no painel (SUPERVISOR_ALERTA + HALT
  # persistente), o ensaio NUNCA sobe sem stop-server, SEM filho vivo e
  # SEM ordem enviada (return antes do loop do runner). 0 = sem
  # stop-server por escolha EXPRESSA do operador, com AVISO no diag.
  $portaFixa = ($null -ne $Cfg.StopServerPorta)
  $stopSrvPort = 0
  if ($portaFixa) { $stopSrvPort = [int]$Cfg.StopServerPorta }
  $tentativaPorta = 0
  while ($true) {
    if (-not $portaFixa) {
      $tentativaPorta += 1
      if ($tentativaPorta -gt 3) {
        Write-SupervisorAlert $trial ('stop server do painel: 3 tentativas de porta livre sem bind confirmado; FALHA FECHADA - o ensaio NUNCA sobe sem stop-server (item 267, ordem do dono)')
        if ($haltPersistente) {
          (@{ts=(Get-Date -Format o);motivo='stop_server_sem_porta';origem='supervisor_producao';codigo='stop_server_sem_porta'} | ConvertTo-Json -Compress) | Set-Content -Encoding UTF8 $haltPersistente
        }
        return 1
      }
      $ouvinteLivre = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
      $ouvinteLivre.Start()
      $stopSrvPort = $ouvinteLivre.LocalEndpoint.Port
      $ouvinteLivre.Stop()
      Log ("stop server do painel: porta LIVRE escolhida em runtime: {0} (tentativa {1})" -f $stopSrvPort, $tentativaPorta)
    }
    if ($stopSrvPort -le 0) {
      Log 'stop server do painel: AVISO - StopServerPorta=0 (escolha EXPRESSA do operador): o ensaio sobe SEM stop-server; a parada fica so por STOP/STOP_DONO/HALT_SISTEMA (item 267)'
      break
    }
    $stopSrvArgv = @('-m', 'engine.application.forex_demo_stop_server',
                     '--work-root', $trial.WorkRoot,
                     '--port', [string]$stopSrvPort)
    $stopSrvErr = Join-Path $trial.TrialDir 'stop-server.err.log'
    $stopSrvProc = Start-RunnerProc $Cfg.Pythonw (($stopSrvArgv | ForEach-Object { Quote-Arg $_ }) -join ' ') $Cfg.RepoDir $stopSrvErr
    Log ("stop server do painel: pid {0} porta {1} work_root={2}" -f $stopSrvProc.Id, $stopSrvPort, $trial.WorkRoot)
    # confirma o bind: o DONO da escuta tem que ser o nosso pid
    Start-Sleep -Milliseconds 800
    $donoBind = $null
    try {
      $donoBind = (Get-NetTCPConnection -LocalPort $stopSrvPort -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1).OwningProcess
    } catch { $donoBind = $null }
    if (-not $stopSrvProc.HasExited -and [string]$donoBind -eq [string]$stopSrvProc.Id) {
      # bind confirmado no nosso pid: so AGORA (proximo start com porta
      # confirmada) o HALT persistente da falha fechada anterior sai -
      # e so o NOSSO (origem+codigo), nunca o de outro incidente.
      if ($haltPersistente -and (Test-Path $haltPersistente)) {
        try { $haltAntigo = Get-Content -Raw -Encoding UTF8 $haltPersistente | ConvertFrom-Json } catch { $haltAntigo = $null }
        if ($null -ne $haltAntigo -and $haltAntigo.origem -eq 'supervisor_producao' -and $haltAntigo.codigo -eq 'stop_server_sem_porta') {
          Remove-Item $haltPersistente -Force
          Log ("stop server do painel: HALT_SISTEMA persistente (stop_server_sem_porta) LIMPO no start com porta confirmada {0}" -f $stopSrvPort)
        }
      }
      break
    }
    Log ("stop server do painel: bind NAO confirmado na porta {0} (dono={1}, nosso pid vivo={2}); tentativa descartada" -f $stopSrvPort, $donoBind, (-not $stopSrvProc.HasExited))
    if (-not $stopSrvProc.HasExited) {
      # filho NOSSO que nao confirmou bind: encerrado pelo PROPRIO pid
      # (nunca processo alheio) - a falha fechada sai SEM filho vivo
      Stop-Process -Id $stopSrvProc.Id -Force -ErrorAction SilentlyContinue
      Log ("stop server do painel: filho sem bind (pid {0}) encerrado pelo proprio pid" -f $stopSrvProc.Id)
      # ordem do dono 00:13: espera o PID SUMIR de fato (timeout curto)
      # antes de tentar outra porta - sem briga por porta, sem zumbi.
      # Nao sumiu: aborta com diag, SEM spawnar outro filho.
      Wait-Process -Id $stopSrvProc.Id -Timeout 5 -ErrorAction SilentlyContinue
      if (Get-Process -Id $stopSrvProc.Id -ErrorAction SilentlyContinue) {
        Write-SupervisorAlert $trial ('stop server do painel: filho (pid ' + $stopSrvProc.Id + ', porta ' + $stopSrvPort + ') NAO sumiu em 5s apos o kill (esperou 5s); FALHA FECHADA - abortado SEM spawnar outro filho (item 267, ordem do dono)')
        if ($haltPersistente) {
          (@{ts=(Get-Date -Format o);motivo='stop_server_sem_porta';origem='supervisor_producao';codigo='stop_server_sem_porta'} | ConvertTo-Json -Compress) | Set-Content -Encoding UTF8 $haltPersistente
        }
        return 1
      }
      Log ("stop server do painel: pid {0} confirmado morto; proxima tentativa de porta liberada" -f $stopSrvProc.Id)
    }
    $stopSrvProc = $null
    if ($portaFixa) {
      Write-SupervisorAlert $trial ('stop server do painel: porta fixa do operador (' + $stopSrvPort + ') indisponivel; FALHA FECHADA - o ensaio NUNCA sobe sem stop-server (item 267, ordem do dono)')
      if ($haltPersistente) {
        (@{ts=(Get-Date -Format o);motivo='stop_server_sem_porta';origem='supervisor_producao';codigo='stop_server_sem_porta'} | ConvertTo-Json -Compress) | Set-Content -Encoding UTF8 $haltPersistente
      }
      return 1
    }
  }
  try {
  while ($true) {
    $parada = Test-ParadaSolicitada $stopPath $stopDonoPath $haltPath
    if ($parada) {
      Log ($parada + ' presente antes de lancar: fim limpo SEM retentar')
      return 0
    }
    $attempt++
    # Driver 03:36 #3: TODA tentativa relancada valida drain, inclusive
    # apos SAIDA LIMPA (antes: fails>0 pulava o gate depois de exit 0).
    $wasRelaunch = ($attempt -gt 1)
    $att = New-AttemptDir $trial $attempt
    $argv = Build-RunnerArgv $Cfg $runner $trial $att $attempt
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
    # v22u (assistente item 3): metricas/tree a cada 60s (antes: por
    # iteracao de 2s, com Get-CimInstance por amostra acumulando RAM no
    # supervisor ate o GC). Loop segue 2s so p/ detectar saida; medicao
    # continua coberta pelo medidor in-process do runner (60s, sem spawn).
    $lastMetrics = [DateTime]::MinValue
    while (-not $p.HasExited) {
      if (([DateTime]::UtcNow - $lastMetrics).TotalSeconds -ge 60) {
        Update-Tree $childId.Pid $childId.Created
        Write-SupMetrics $Cfg.OutDir ("{0}-a{1:d3}" -f $trial.TrialId, $attempt) @($childId.Pid)
        $lastMetrics = [DateTime]::UtcNow
      }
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
      if (Test-ParadaSolicitada $stopPath $stopDonoPath $haltPath) {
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
    # em paralelo). Close-ExecTree aguarda o HALT natural do resto SEM
    # force kill (ordem 21:32); sobrevivente = INCIDENTE.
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
      } elseif ($null -ne $p.ExitCode -and ($p.ExitCode -eq 0 -or $p.ExitCode -eq 8)) {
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
    # v22x3 (decisao registrada): rc 8 = no_signal_documented, fim de janela
    # AUDITADO sem sinal: benigno, conta como saida limpa e o loop abre
    # nova janela (gates de relancamento seguem valendo).
    $cleanExit = ($null -ne $p.ExitCode -and ($p.ExitCode -eq 0 -or $p.ExitCode -eq 8))
    if ($cleanExit) {
      $fails = 0   # saida limpa zera APENAS as consecutivas (ver gates)
      $janelasLimpas++
      # Bug 37: migracao de evidencia pede UMA janela: rc 8
      # (no_signal_documentado) e desfecho terminal auditado, nao
      # convite para abrir outra janela ate o deadline de 7200s.
      # MaxJanelasLimpas ausente/0 = legado sem teto (producao).
      if ($null -ne $Cfg.MaxJanelasLimpas -and
          [int]$Cfg.MaxJanelasLimpas -gt 0 -and
          $janelasLimpas -ge [int]$Cfg.MaxJanelasLimpas) {
        Log ("teto de janelas limpas ({0}) atingido (exit={1}): fim limpo SEM retentar" -f $Cfg.MaxJanelasLimpas, $p.ExitCode)
        return 0
      }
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
    $parada = Test-ParadaSolicitada $stopPath $stopDonoPath $haltPath
    if ($parada) {
      Log ($parada + ' entre tentativas: fim limpo SEM retentar')
      return 0
    }
    # Gates GLOBAL e JANELA valem para TODO relancamento, inclusive apos
    # SAIDA LIMPA (registro:56, complemento 2: antes o exit 0 dava
    # 'continue' antes dos gates - saida limpa contornava ambos; agora
    # conta). 'Saidas limpas nao zeram' vale para total/janela; as
    # CONSECUTIVAS zeram (acima). No ensaio 3 o STOP do hook antecede os
    # gates: 1 falha + 1 relancamento e PARA.
    if ($cleanExit -and ($Cfg.ExigirGateNovaTentativa -or $env:ODT_EXIGIR_GATE_NOVA_TENTATIVA -eq '1')) {
      $gatePath = Join-Path $trial.WorkRoot 'GATE_NOVA_TENTATIVA.json'
      $gate = Read-GateNovaTentativa $gatePath
      if ($null -eq $gate -or -not $gate.Ok) {
        $razao = 'ausente'; $idadeTxt = ''
        if ($null -ne $gate) {
          $razao = [string]$gate.Razao
          if ($null -ne $gate.Idade) { $idadeTxt = (' idade={0}s limite=900s' -f $gate.Idade) }
        }
        Write-SupervisorAlert $trial ("fim de janela MaxMinutes (exit=$($p.ExitCode)); gate GATE_NOVA_TENTATIVA.json " +
          "recusado: ${razao}${idadeTxt}; arquivo preservado, nao consumido; fim limpo SEM retentar")
        return 0
      }
      Log ("gate nova tentativa liberado por {0} motivo={1} ts_epoch={2}" -f $gate.Por, $gate.Motivo, $gate.Ts)
      $usado = Join-Path $trial.WorkRoot ('GATE_NOVA_TENTATIVA.usado-{0}.json' -f (Now-Seconds))
      Move-Item -LiteralPath $gatePath -Destination $usado
    }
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
    $parada = Test-ParadaSolicitada $stopPath $stopDonoPath $haltPath
    if ($parada) {
      Log ($parada + ' durante pausa/backoff: fim limpo SEM retentar')
      return 0
    }
  }
  } finally {
    if ($null -ne $stopSrvProc) {
      # v22x36m (ordem 21:54): encerramento REAL por endpoint versionado
      # (SEM Stop-Process em nenhuma forma, ordem 21:32): o servidor
      # derruba o proprio serve_forever e o processo sai. Falha do
      # endpoint ou timeout => alerta e deixa VIVO (nunca mata).
      # Item 267 (ordem do dono): shutdown SO se o servidor for o NOSSO
      # pid, vivo, e o dono da escuta na porta — nunca derrubar processo
      # alheio (ex.: a producao instalada na mesma maquina).
      $donoPorta = $null
      try {
        $donoPorta = (Get-NetTCPConnection -LocalPort $stopSrvPort -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1).OwningProcess
      } catch { $donoPorta = $null }
      if ($stopSrvProc.HasExited) {
        Log ('stop server: pid ' + $stopSrvProc.Id + ' ja encerrado; NENHUM shutdown enviado (item 267)')
      } elseif ([string]$donoPorta -ne [string]$stopSrvProc.Id) {
        Log ('stop server: porta ' + $stopSrvPort + ' em escuta por pid ' + $donoPorta + ' (nao e o nosso pid ' + $stopSrvProc.Id + '); NENHUM shutdown enviado (item 267, ordem do dono)')
      } else {
      try {
        Invoke-RestMethod -Method Post -Uri ('http://127.0.0.1:' + $stopSrvPort + '/forex/demo/shutdown') -TimeoutSec 5 | Out-Null
        if ($stopSrvProc.WaitForExit(10000)) {
          Log ('stop server do painel encerrado via endpoint de shutdown (pid ' + $stopSrvProc.Id + ')')
        } else {
          Log ('stop server: pid ' + $stopSrvProc.Id + ' nao encerrou em 10s apos o shutdown; deixado VIVO (sem Stop-Process, ordem 21:32)')
        }
      } catch {
        Log ('stop server: endpoint de shutdown falhou (' + $_.Exception.Message + '); processo ' + $stopSrvProc.Id + ' deixado VIVO (sem Stop-Process, ordem 21:32)')
      }
      }
    }
  }
}
# === SUPERVISOR-FUNCOES-END ===

if ($MyInvocation.InvocationName -ne '.') {
  $pinPlain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(
    [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Pin))
  $cfg = @{
    Pythonw = $Pythonw; PythonExe = $PythonExe; RepoDir = $RepoDir; WorkRoot = $WorkRoot;
    StreamWrapper = $StreamWrapper; OutDir = $OutDir;
    MaxMinutes = $MaxMinutes; CleanPauseSeconds = $CleanPauseSeconds;
    BackoffSeconds = $BackoffSeconds; MaxAttempts = $MaxAttempts;
    ExigirGateNovaTentativa = [bool]$ExigirGateNovaTentativa;
    CodeHash = $CodeHash; Service = $Service; Username = $Username;
    PinPlain = $pinPlain; LlmService = $LlmService; LlmUsername = $LlmUsername;
    StopGraceSeconds = $StopGraceSeconds;
    OnBeforeRelaunch = $OnBeforeRelaunch; OnAttemptEnd = $OnAttemptEnd;
    OnAttemptRunning = $OnAttemptRunning;
    MaxRelaunchesGlobal = $MaxRelaunchesGlobal;
    MaxRelaunchesPerWindow = $MaxRelaunchesPerWindow;
    RelaunchWindowSeconds = $RelaunchWindowSeconds;
    RunnerExtraArgs = $RunnerExtraArgs }
  # Item 267 (ordem do dono): porta so quando informada (-1 = porta livre em runtime)
  if ($StopServerPorta -ge 0) { $cfg['StopServerPorta'] = $StopServerPorta }
  $rc = Invoke-SupervisorProducao $cfg
  $pinPlain = $null
  exit $rc
}
