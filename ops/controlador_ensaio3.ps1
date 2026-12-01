# PROPOSTA PARA REVISAO DO DRIVER — NAO EXECUTAR SEM ACEITE.
# controlador_ensaio3.ps1 v3 (registro:37, 2 achados no v12 +
# complementos 03:20:56, 3 achados + decisão registrada FEED_TICK):
# controlador do ENSAIO 3 (queda de internet e reconexao, so do runner,
# R_100 DEMO) como camada fina sobre o supervisor de PRODUCAO
# (supervisor_producao.ps1 v3) — o controlador do ensaio E o supervisor
# de producao, nao um script so do ensaio.
#
# DECLARACAO ENSAIO vs PRODUCAO (o que difere, e so isto):
#   PRODUCAO: MaxAttempts=3 consecutivos, escada 5s/15s/60s, limite por
#     JANELA 3/600s, sem limite global, SEM falha induzida, sessao ate
#     STOP, RunnerExtraArgs=@() (build aprovado intacto).
#   ENSAIO 3: 1 falha + 1 relancamento e PARA (MaxAttempts=1 +
#     MaxRelaunchesGlobal=1 — o limite TOTAL do ensaio PREVALECE sobre a
#     janela, que fica DESLIGADA no ensaio, decisão registrada); UMA falha
#     induzida por firewall; RunnerExtraArgs=@('--feed-tick-log') (liga a
#     EMENDA emenda-runner-feed-tick-v14.diff — runner NAO aplicado ao
#     build aprovado in loco; Driver aplica e revisa ANTES do uso);
#     STOP escrito na RECONEXAO CONFIRMADA (parada apos o resultado).
#     TODO o resto e identico (mesmo codigo por extracao com marcadores).
# v4 (registro:59 bloqueio launcher/filho 9200/1904 + Driver 03:36 4
# complementos + decisão registrada run_id + decisão registrada): pid do
# FEED_TICK NA ARVORE VIVA validada (o pythonw do venv e LAUNCHER); cache
# de arvore por tentativa revalidado so quando o feed-ticks.jsonl cresce;
# run_id por tentativa (env ODT_RUN_ID) obrigatorio no gatilho;
# t_relancamento = ctx.LaunchedAt (filho confirmado vivo no supervisor);
# t_primeiro_tick_pos = MENOR tick_epoch > relancamento (ticks <=
# relancamento descartados) + emitted_epoch no resultado; gate de
# OUTSIDERS (processo fora da arvore com programa da regra aborta);
# catch do hook confere Stop-Tree (falha = INTERVENCAO MANUAL); finally
# com cleanup NAO comprovado PROPAGA com o erro original.
#
# Achados incorporados:
#  registro:37 #1 (gatilho): a 1a linha do cycle-log NAO prova tick
#    (startup_drain/startup_drain_projection/blocked/gates vao para o
#    MESMO arquivo). O gatilho le SOMENTE linhas type=='FEED_TICK' de
#    work\feed-ticks.jsonl (emenda do runner, decisão registrada): parse JSON
#    por linha (linha malformada ignorada), symbol==R_100, pid==PID da
#    TENTATIVA (correlacao), tick_epoch dentro de -FeedTickMaxAgeS do
#    relogio local (frescor; cobre o slew ~1s do PC). Sem FEED_TICK
#    valido, NADA e cortado (queda nunca por tempo nem por linha vazia).
#  registro:37 #2 (reconexao confirmada): o MESMO gate FEED_TICK
#    vale para a tentativa 2 (pid do processo 2): ao confirmar, loga
#    t_primeiro_tick_pos, calcula recuperacao_s = t_tick_pos - t_queda e
#    grava resultado_ensaio3.json na sessao (t_queda, t_relancamento,
#    t_primeiro_tick_pos, recuperacao_s). Sem FEED_TICK da tentativa 2 =
#    INCIDENTE (reconexao NAO confirmada), nunca "OK por omissao".
#  registro:56 c1 (arvore viva): o ctx do hook traz a IDENTIDADE da
#    tentativa (ProcessId/ProcessCreated/ProcessPath). Antes de criar a
#    regra: raiz viva com PID+CreationDate+Path EXATOS (PID reusado =
#    divergencia = INCIDENTE) e TODA a arvore viva (filhos) com paths
#    DENTRO da lista de programas da regra (prova de que o bloqueio pega
#    so o runner — no host o venv/base sao exclusivos da arvore).
#  registro:56 c2 (gates cobrem saida limpa): supervisor v3 — ver o
#    header dele; ensaio protegido pelo STOP do hook 2 de qualquer forma.
#  registro:56 c3 (nome unico + colisao + remocao ao vivo): a regra
#    leva o ID UNICO da sessao (ODT_R100_BLOCK-<trial_id>); antes de
#    QUALQUER add, gate de AUSENCIA PREVIA (inclusive residuo de sessao
#    anterior com o prefixo base, checado na partida); TODA remocao e
#    conferida AO VIVO (show rule) — hook E finally.
#  Mantidos do v12 (aceitos pelo ): limite GLOBAL 1 + STOP apos a
#    tentativa 2 (parada apos o resultado); regra program-scoped nos 3
#    programas REAIS (python.exe + pythonw.exe venv + pythonw.exe BASE do
#    pyvenv.cfg); drain comprovado por JSON (startup_drain obrigatorio);
#    canario REAL ws.derivws.com:443 por OUTRO processo (baseline/DURANTE/
#    pos; VPN/CRD so com peer comprovado, senao aviso claro);
#    timestamps de corte e remocao no log; NUNCA reset/perfil.
param(
  [string]$Pythonw      = 'C:\odt-aceite\venv\Scripts\pythonw.exe',
  [string]$PythonExe    = 'C:\odt-aceite\venv\Scripts\python.exe',
  [string]$RepoDir      = 'C:\odt-aceite\build',
  [string]$StreamWrapper = 'C:\odt-aceite\build\runner_stream_wrapper.py',
  [string]$OutDir       = 'C:\odt-aceite\ensaios\e3',
  [int]$MaxMinutes      = 10,
  [string]$CodeHash     = '381fa7a1ef45182eb4d1442eb349b583deeefce1',
  [Parameter(Mandatory=$true)][string]$Service,
  [Parameter(Mandatory=$true)][string]$Username,
  [Parameter(Mandatory=$true)][string]$LlmService,
  [Parameter(Mandatory=$true)][string]$LlmUsername,
  [Parameter(Mandatory=$true)][System.Security.SecureString]$Pin,
  [string]$RuleName     = 'ODT_R100_BLOCK',   # BASE; sufixo = id da sessao
  [string]$FeedSymbol   = 'R_100',
  [int]$FeedTickMaxAgeS = 180,
  [string]$SupervisorScript = (Join-Path $PSScriptRoot 'supervisor_producao.ps1'),
  [string]$SupervisaoScript = (Join-Path $PSScriptRoot 'supvervisao_ensaio5.ps1'),
  [scriptblock]$NetCanary = $null,    # default: Test-NetConnection na Deriv
  [bool]$NetCanaryEnabled = $true,
  [scriptblock]$InfraCanary = $null   # peer comprovado VPN/CRD; opcional
)
$ErrorActionPreference = 'Stop'

# === CONTROLADOR-FUNCOES-BEGIN ===
# Involucros injetaveis em teste. Contrato: devolve @{ Rc; Out } (Out =
# linhas de saida do netsh; necessario para o gate de ausencia previa e a
# conferencia AO VIVO da remocao — registro:56 c3).
function Invoke-Netsh([string[]]$NetshArgs) {
  $out = & netsh @NetshArgs 2>&1 | Out-String -Stream
  return @{ Rc = $LASTEXITCODE; Out = $out }
}
# Canario REAL por OUTRO processo (pwsh nao e coberto pela regra
# program-scoped): TCP 443 no endpoint WebSocket da Deriv.
function Invoke-NetCanaryDeriv() {
  $r = Test-NetConnection -ComputerName 'ws.derivws.com' -Port 443 -WarningAction SilentlyContinue
  return ($null -ne $r -and $r.TcpTestSucceeded)
}
# Nomes de regras de firewall que contem o prefixo (insensivel a locale:
# casa o NOME, nao o rotulo 'Rule Name'/'Nome da regra').
function Get-BlockRuleNames([string]$Prefix) {
  $r = Invoke-Netsh @('advfirewall', 'firewall', 'show', 'rule', 'name=all')
  if ($r.Rc -ne 0) { throw "netsh show rule falhou (rc=$($r.Rc))" }
  $esc = [regex]::Escape($Prefix)
  return @($r.Out | Where-Object { $_ -match $esc } |
    ForEach-Object { ($_ -split ':', 2)[1] } |
    Where-Object { $null -ne $_ } |
    ForEach-Object { $_.Trim() } |
    Where-Object { $_.StartsWith($Prefix) } | Select-Object -Unique)
}
# Regra SEMPRE program-scoped e SEMPRE com o nome UNICO da sessao.
function Add-BlockRule([string]$Rule, [string[]]$Programs) {
  foreach ($prog in $Programs) {
    $r = Invoke-Netsh @('advfirewall', 'firewall', 'add', 'rule',
      "name=$Rule", 'dir=out', 'action=block', "program=$prog")
    if ($r.Rc -ne 0) { throw "netsh add rule $Rule program=$prog falhou (rc=$($r.Rc))" }
  }
}
# Remocao conferida AO VIVO (registro:56 c3): a regra precisa SUMIR.
function Remove-BlockRule([string]$Rule) {
  Invoke-Netsh @('advfirewall', 'firewall', 'delete', 'rule', "name=$Rule") | Out-Null
  if (@(Get-BlockRuleNames $Rule).Count -gt 0) {
    throw "remocao NAO confirmada: regra $Rule ainda presente apos delete"
  }
}
# Arvore viva do processo (raiz + descendentes), para a prova de
# identidade/exclusividade ANTES do firewall (registro:56 c1).
function Get-RunnerTreeProcesses([int]$RootPid) {
  $all = @(Get-CimInstance Win32_Process)
  $byParent = @{}
  foreach ($p in $all) {
    $k = [int]$p.ParentProcessId
    if (-not $byParent.ContainsKey($k)) { $byParent[$k] = @() }
    $byParent[$k] += $p
  }
  $tree = @()
  $queue = @($RootPid)
  while ($queue.Count -gt 0) {
    $cur = $queue[0]; $queue = @($queue | Select-Object -Skip 1)
    $node = @($all | Where-Object { [int]$_.ProcessId -eq $cur })
    if ($node.Count -eq 1) { $tree += $node[0] }
    if ($byParent.ContainsKey($cur)) {
      foreach ($child in $byParent[$cur]) { $queue += [int]$child.ProcessId }
    }
  }
  return $tree
}
# Programas REAIS da arvore (Driver 03:11, achado 2): python.exe +
# pythonw.exe do venv + pythonw.exe BASE (home do pyvenv.cfg).
# Fail-closed: pyvenv.cfg ilegivel = erro ANTES de tocar o firewall.
# .NET direto (NAO Test-Path/Get-Content: caminho WINDOWS precisa ser
# tratado como literal quando este arquivo e exercitado em teste fora do
# Windows).
function Resolve-BlockPrograms([string]$Pythonw, [string]$PythonExe) {
  $venv = ($Pythonw -replace '[\\/]Scripts[\\/][^\\/]+$', '')
  $cfgFile = $venv.TrimEnd('\') + '\pyvenv.cfg'
  if (-not [IO.File]::Exists($cfgFile)) { throw "pyvenv.cfg ausente: $cfgFile" }
  $homeLine = [IO.File]::ReadAllLines($cfgFile) | Where-Object { $_ -match '^\s*home\s*=' } | Select-Object -First 1
  if ($null -eq $homeLine) { throw "pyvenv.cfg sem linha home: $cfgFile" }
  $baseHome = ($homeLine -replace '^\s*home\s*=\s*', '').Trim()
  if ($baseHome -eq '') { throw "pyvenv.cfg home vazio: $cfgFile" }
  $basePythonw = $baseHome.TrimEnd('\') + '\pythonw.exe'
  return @($PythonExe, $Pythonw, $basePythonw)
}
# Arvore viva validada da tentativa (registro:56 c1 + decisão registrada):
# raiz com PID+CreationDate+path EXATOS — CreationDate SOMENTE CIM (Driver
# 04:14: StartTime 100ns diverge do CIM truncado em us; o ctx.ProcessCreated
# do supervisor ja vem do CIM); com CheckPaths, o path da raiz precisa ser
# o pythonw configurado e TODO path da arvore precisa estar nos programas
# da regra. Devolve os pids da arvore ou lanca (fail-closed).
function Get-ValidatedAttemptTree($Ctx, [string]$HookPythonw,
                                  [string[]]$HookPrograms, [bool]$CheckPaths) {
  $tree = @(Get-RunnerTreeProcesses ([int]$Ctx.ProcessId))
  $root = @($tree | Where-Object { [int]$_.ProcessId -eq ([int]$Ctx.ProcessId) })
  if ($root.Count -ne 1) {
    throw ("arvore viva sem a raiz da tentativa {0} (pid {1})" -f $Ctx.Attempt, $Ctx.ProcessId)
  }
  if (-not (Same-Instant $root[0].CreationDate $Ctx.ProcessCreated) -or
      $root[0].ExecutablePath -ne $Ctx.ProcessPath) {
    throw ("identidade da tentativa {0} divergiu (PID reusado?)" -f $Ctx.Attempt)
  }
  if ($CheckPaths) {
    if ($Ctx.ProcessPath -ne $HookPythonw) {
      throw 'path da tentativa difere do pythonw configurado'
    }
    $treePaths = @($tree | ForEach-Object { $_.ExecutablePath } |
                   Where-Object { $_ } | Select-Object -Unique)
    $fora = @($treePaths | Where-Object { $HookPrograms -notcontains $_ })
    if ($fora.Count -gt 0) {
      throw ("arvore viva tem programa FORA da regra ({0}): bloqueio nao prova exclusividade" -f ($fora -join ' | '))
    }
  }
  return , @($tree | ForEach-Object { [int]$_.ProcessId })
}
# Gate FEED_TICK (registro:37 #1 + decisão registrada + Driver 03:35 +
# decisão registrada): le SOMENTE linhas type=='FEED_TICK' do feed-ticks.jsonl da
# sessao; symbol; run_id da TENTATIVA (quando exigido); pid NA ARVORE VIVA
# validada (o pythonw do venv e LAUNCHER: quem emite e o filho);
# tick_epoch FRESCO (|agora - epoch| <= MaxAgeS, rejeita futuro alem da
# folga). Linha malformada NAO conta. Com MinTickEpochExclusive > 0
# (reconexao): descarta ticks com epoch <= relancamento e devolve o MENOR
# epoch restante (PRIMEIRO tick novo apos o relaunch — decisão registrada #3).
# Sem ele: a ultima linha valida vence (mais recente).
function Select-FeedTick([string]$FeedFile, [string]$Symbol, [int[]]$TreePids,
                         [string]$RunId, [int]$MaxAgeS,
                         [double]$MinTickEpochExclusive) {
  if (-not [IO.File]::Exists($FeedFile)) { return $null }
  $nowS = Now-Seconds
  $best = $null
  # Leitura COMPARTILHADA (Driver 04:14, 2o bloqueio real v14): o emissor
  # mantem o arquivo ABERTO em append; FileShare.ReadWrite + ultima linha
  # sem terminador descartada (entra no proximo poll).
  foreach ($line in (Read-SharedLines $FeedFile -Live)) {
    if ($line.Trim() -eq '') { continue }
    try { $j = $line | ConvertFrom-Json } catch { continue }
    if ($null -eq $j -or $j.type -ne 'FEED_TICK') { continue }
    if ($j.symbol -ne $Symbol) { continue }
    if ($RunId -ne '' -and "$($j.run_id)" -ne $RunId) { continue }
    $pidJ = 0
    if (-not [int]::TryParse("$($j.pid)", [ref]$pidJ)) { continue }
    if ($TreePids -notcontains $pidJ) { continue }   # pid NA ARVORE VIVA validada
    $epoch = 0.0
    if (-not [double]::TryParse("$($j.tick_epoch)", [ref]$epoch)) { continue }
    if ([math]::Abs($nowS - $epoch) -gt $MaxAgeS) { continue }
    if ($MinTickEpochExclusive -gt 0) {
      if ($epoch -le $MinTickEpochExclusive) { continue }
      if ($null -ne $best -and $epoch -ge [double]$best.tick_epoch) { continue }
      $best = $j   # menor epoch pos-relancamento (primeiro tick novo)
    } else {
      $best = $j   # ultima linha valida vence (mais recente)
    }
  }
  return $best
}
# A tentativa 1 (com a regra ativa) precisa provar que a falha pegou:
# exit 6 + feed_pump_failed no log. Diag SANITIZADO: nenhuma linha do log
# pode conter ws://, wss:// ou token.
function Assert-FalhaInduzidaPegou([int]$ExitCode, [string]$LogPath) {
  if ($ExitCode -ne 6) {
    throw "falha induzida NAO pegou: exit=$ExitCode (esperado 6)"
  }
  if (-not (Test-Path $LogPath)) { throw "log da tentativa 1 ausente: $LogPath" }
  $txt = Read-SharedText $LogPath   # compartilhada (Driver 04:14)
  if ($txt -notmatch 'feed_pump_failed') {
    throw "falha induzida NAO pegou: feed_pump_failed ausente no log"
  }
  if ($txt -match '(?i)wss?://' -or $txt -match '(?i)\btoken\b\s*[:=]') {
    throw "diag NAO sanitizado: URL/token presente no log da tentativa 1"
  }
}
# Fluxo do ensaio 3 sobre o supervisor de producao. Devolve o exit code.
function Invoke-ControladorEnsaio3([hashtable]$Cfg) {
  $ruleBase = $Cfg.RuleName
  # Programas REAIS da arvore (fail-closed antes de qualquer firewall).
  $programs = @(Resolve-BlockPrograms $Cfg.Pythonw $Cfg.PythonExe)
  Log ("ensaio3: programas cobertos pela regra (base {0}): {1}" -f $ruleBase, ($programs -join ' | '))
  # Gate de AUSENCIA PREVIA (registro:56 c3): residuo de sessao
  # anterior com o prefixo base = cleanup anterior falhou; aborta ANTES
  # de lancar qualquer coisa.
  $stale = @(Get-BlockRuleNames $ruleBase)
  if ($stale.Count -gt 0) {
    throw ("regras residuais de sessao anterior ({0}): ensaio abortado ANTES de lancar; limpar manualmente" -f ($stale -join ', '))
  }
  # Canarios: aviso CLARO quando desativados (nunca aborta por omissao).
  if (-not $Cfg.NetCanaryEnabled -or $null -eq $Cfg.NetCanary) {
    Log 'AVISO: canario de rede (endpoint Deriv) DESATIVADO — bloqueio so-runner NAO sera comprovado por processo externo'
  }
  if ($null -eq $Cfg.InfraCanary) {
    Log 'AVISO: sem peer comprovado — checagem VPN/Chrome Remote Desktop DESATIVADA'
  }
  # Baseline ANTES de tocar no firewall: se a rede ja esta ruim, NADA
  # e tocado.
  if ($Cfg.NetCanaryEnabled -and $null -ne $Cfg.NetCanary) {
    if (-not (& $Cfg.NetCanary)) {
      throw 'canario Deriv (baseline) falhou ANTES da regra: ensaio abortado, firewall intacto'
    }
  }
  if ($null -ne $Cfg.InfraCanary -and -not (& $Cfg.InfraCanary)) {
    throw 'canario de infra (VPN/CRD) falhou ANTES da regra: ensaio abortado, firewall intacto'
  }
  $script:Ensaio3Injected = $false
  $script:ReconConfirmed = $false
  $script:Ensaio3RuleName = $null
  $script:TQueda = $null
  $script:TRelancamento = $null
  $script:TreeCacheAttempt = $null
  $script:TreeCachePids = $null
  $script:TreeCacheLen = -1
  # Hooks NUNCA referenciam $Cfg do caller (escopo dinamico): capturam
  # variaveis proprias.
  $hookPrograms = $programs
  $hookPythonw = $Cfg.Pythonw
  $hookRuleBase = $ruleBase
  $hookSymbol = $Cfg.FeedSymbol
  $hookTickMaxAge = $Cfg.FeedTickMaxAgeS
  $hookNetCanary = $Cfg.NetCanary
  $hookNetCanaryEnabled = $Cfg.NetCanaryEnabled
  $hookInfraCanary = $Cfg.InfraCanary
  $primaryError = $null
  try {
  try {
    $onRunning = {
      param($ctx)
      $feedFile = Join-Path $ctx.WorkRoot 'feed-ticks.jsonl'
      # Arvore viva validada POR TENTATIVA, revalidada so quando o arquivo
      # de ticks cresce (decisão registrada: sem polling pesado). O pid do
      # FEED_TICK precisa estar NA ARVORE validada, NAO ser o pid raiz: o
      # pythonw do venv e so LAUNCHER e quem emite e o filho base
      # (Driver 03:35, probe 9200/1904).
      $len = -1
      if ([IO.File]::Exists($feedFile)) { $len = ([IO.FileInfo]$feedFile).Length }
      if ($script:TreeCacheAttempt -ne $ctx.Attempt -or
          $script:TreeCacheLen -ne $len -or $null -eq $script:TreeCachePids) {
        $script:TreeCachePids = Get-ValidatedAttemptTree $ctx $hookPythonw $hookPrograms ($ctx.Attempt -eq 1)
        $script:TreeCacheAttempt = $ctx.Attempt
        $script:TreeCacheLen = $len
      }
      $treePids = $script:TreeCachePids
      if ($ctx.Attempt -eq 1 -and -not $script:Ensaio3Injected) {
        # Escopo do bloqueio (Driver 03:36 #4): nenhum processo FORA da
        # arvore pode usar os programas da regra — senao a regra atingiria
        # outro ensaio/processo paralelo com o mesmo base pythonw.
        $outsiders = @(@(Get-CimInstance Win32_Process) | Where-Object {
          $_.ExecutablePath -and ($hookPrograms -contains $_.ExecutablePath) -and
          ($treePids -notcontains [int]$_.ProcessId) })
        if ($outsiders.Count -gt 0) {
          throw ("processo(s) FORA da arvore usando programa(s) da regra ({0}): regra NAO criada" -f
                 (($outsiders | ForEach-Object { "$($_.ProcessId):$($_.ExecutablePath)" }) -join ' | '))
        }
        # Gatilho SOMENTE por FEED_TICK valido (symbol + run_id da
        # tentativa + pid NA ARVORE + epoch fresco). cycle-log NAO serve:
        # startup_drain/gates vao para o mesmo arquivo sem provar tick
        # (registro:37 #1).
        $tick = Select-FeedTick $feedFile $hookSymbol $treePids "$($ctx.RunId)" $hookTickMaxAge 0
        if ($null -eq $tick) { return }
        # Nome UNICO da sessao + gate de ausencia previa (c3).
        $script:Ensaio3RuleName = $hookRuleBase + '-' + (Split-Path $ctx.TrialDir -Leaf)
        if (@(Get-BlockRuleNames $script:Ensaio3RuleName).Count -gt 0) {
          throw "colisao: regra $($script:Ensaio3RuleName) ja existe ANTES do add"
        }
        Add-BlockRule $script:Ensaio3RuleName $hookPrograms
        $script:Ensaio3Injected = $true
        $script:TQueda = Get-Date
        Log ("ensaio3: QUEDA INDUZIDA t_queda={0:o} (FEED_TICK tick_epoch={1} pid={2} na arvore; regra {3} program-scoped na arvore conferida)" -f
             $script:TQueda, $tick.tick_epoch, $tick.pid, $script:Ensaio3RuleName)
        # Canario DURANTE o bloqueio: outro processo (pwsh) segue
        # alcancando a Deriv = so o runner esta bloqueado, nao DNS/geral.
        if ($hookNetCanaryEnabled -and $null -ne $hookNetCanary) {
          if (-not (& $hookNetCanary)) {
            throw 'canario Deriv falhou DURANTE o bloqueio: o bloqueio vazou para fora do runner (ou a rede geral caiu)'
          }
        }
        if ($null -ne $hookInfraCanary -and -not (& $hookInfraCanary)) {
          throw 'canario de infra (VPN/CRD) falhou DURANTE o bloqueio'
        }
      }
      if ($ctx.Attempt -ge 2 -and -not $script:ReconConfirmed) {
        # RECONEXAO CONFIRMADA (registro:37 #2 + decisão registrada #3):
        # PRIMEIRO tick NOVO apos o relancamento (epoch > t_relancamento,
        # menor epoch), com run_id da tentativa e pid na arvore validada.
        # t_relancamento = hora em que o processo (e o filho, quando o
        # pythonw do venv e launcher) confirmou start VIVO (supervisor,
        # pos-Start-RunnerProc; Driver 03:35 #2 + decisão registrada).
        $script:TRelancamento = $ctx.LaunchedAt
        $minEpoch = [math]::Floor(([DateTimeOffset]$ctx.LaunchedAt).ToUnixTimeMilliseconds() / 1000.0)
        $tick = Select-FeedTick $feedFile $hookSymbol $treePids "$($ctx.RunId)" $hookTickMaxAge $minEpoch
        if ($null -eq $tick) { return }
        $script:ReconConfirmed = $true
        $tTickPos = Get-Date
        $recS = ($tTickPos - $script:TQueda).TotalSeconds
        Log ("ensaio3: RECONEXAO CONFIRMADA t_relancamento={0:o} t_primeiro_tick_pos={1:o} (deteccao; emitted_epoch={2} tick_epoch={3} pid={4} na arvore run_id={5}); recuperacao={6:N1}s" -f
             $script:TRelancamento, $tTickPos, $tick.emitted_epoch, $tick.tick_epoch, $tick.pid, $ctx.RunId, $recS)
        # Resultado estruturado (decisão registrada + Driver 03:35): t_queda,
        # t_relancamento (lancamento real), t_primeiro_tick_pos (deteccao)
        # E emitted_epoch do primeiro tick + tempo de recuperacao.
        $res = [ordered]@{
          ensaio = 'e3-queda-reconexao'
          t_queda = $script:TQueda.ToString('o')
          t_relancamento = $script:TRelancamento.ToString('o')
          t_primeiro_tick_pos = $tTickPos.ToString('o')
          emitted_epoch_primeiro_tick = [double]$tick.emitted_epoch
          recuperacao_s = [math]::Round($recS, 3)
          regra = $script:Ensaio3RuleName }
        ($res | ConvertTo-Json) | Set-Content (Join-Path $ctx.TrialDir 'resultado_ensaio3.json')
        # Parada apos o resultado: reconexao provada, encerra limpo.
        New-Item -ItemType File -Force -Path (Join-Path $ctx.WorkRoot 'STOP') | Out-Null
        Log 'ensaio3: STOP escrito na reconexao confirmada (fim do ensaio)'
      }
    }
    $onBefore = {
      param($ctx2)
      # Remocao da regra ANTES do relancamento; t_relancamento oficial e a
      # hora do lancamento efetivo (ctx.LaunchedAt no hook de reconexao).
      $tRemocao = Get-Date
      if ($null -ne $script:Ensaio3RuleName) {
        Remove-BlockRule $script:Ensaio3RuleName   # conferido AO VIVO
        Log ("ensaio3: regra {0} REMOVIDA (conferida ao vivo) t_remocao={1:o} (hook antes da tentativa {2})" -f
             $script:Ensaio3RuleName, $tRemocao, $ctx2.ProximaTentativa)
      } else {
        Log ("ensaio3: hook pre-relancamento {0:o} (sem regra ativa para remover)" -f $tRemocao)
      }
    }
    $onEnd = {
      param($info)
      if ($info.Attempt -eq 1) {
        if (-not $script:Ensaio3Injected) {
          throw 'queda NAO induzida: a tentativa 1 terminou sem FEED_TICK valido (feed nunca pronto)'
        }
        Assert-FalhaInduzidaPegou $info.ExitCode $info.Log
      }
      if ($info.Attempt -ge 2) {
        if (-not $script:ReconConfirmed) {
          throw 'reconexao NAO confirmada: nenhum FEED_TICK valido da tentativa 2 (pid/epoch/symbol)'
        }
        # Backstop: garante o fim mesmo se o STOP do hook nao foi lido.
        New-Item -ItemType File -Force -Path (Join-Path (Join-Path $info.TrialDir 'work') 'STOP') | Out-Null
        Log ("ensaio3: resultado obtido na tentativa {0}; STOP (backstop) escrito" -f $info.Attempt)
      }
    }
    $supCfg = @{
      Pythonw = $Cfg.Pythonw; PythonExe = $Cfg.PythonExe;
      RepoDir = $Cfg.RepoDir; StreamWrapper = $Cfg.StreamWrapper;
      OutDir = $Cfg.OutDir; MaxMinutes = $Cfg.MaxMinutes;
      CleanPauseSeconds = 0;
      BackoffSeconds = @(5);            # escada do ensaio: UM salto de 5s
      MaxAttempts = 1;                  # 1 falha consecutiva
      MaxRelaunchesGlobal = 1;          # ...e 1 relancamento TOTAL (prevalece)
      MaxRelaunchesPerWindow = 0;       # janela DESLIGADA no ensaio (decisão registrada)
      # v22n (decisão registrada): sync de relogio ON no perfil do ensaio
      # de domingo (OFF no legado). --clock-sync vem DEPOIS do emenda
      # v14; o build aprovado segue intacto sem o perfil.
      RunnerExtraArgs = @('--feed-tick-log','--clock-sync');   # EMENDA v14 (Driver aplica)
      CodeHash = $Cfg.CodeHash; Service = $Cfg.Service;
      Username = $Cfg.Username; PinPlain = $Cfg.PinPlain;
      LlmService = $Cfg.LlmService; LlmUsername = $Cfg.LlmUsername;
      StopGraceSeconds = $Cfg.StopGraceSeconds;
      OnAttemptRunning = $onRunning;
      OnBeforeRelaunch = $onBefore; OnAttemptEnd = $onEnd }
    $rc = Invoke-SupervisorProducao $supCfg
    # Canario DEPOIS do ensaio (rede geral intacta).
    if ($Cfg.NetCanaryEnabled -and $null -ne $Cfg.NetCanary) {
      if (-not (& $Cfg.NetCanary)) {
        Log 'INCIDENTE: canario Deriv falhou DEPOIS do ensaio'
        return 3
      }
    }
    if ($null -ne $Cfg.InfraCanary -and -not (& $Cfg.InfraCanary)) {
      Log 'INCIDENTE: canario de infra (VPN/CRD) falhou DEPOIS do ensaio'
      return 3
    }
    return $rc
  } catch {
    $primaryError = $_
    throw
  }
  } finally {
    # Cleanup SEMPRE (mesmo com erro): remove SOMENTE a regra da SESSAO,
    # conferindo ao vivo. Cleanup NAO comprovado vira INCIDENTE que
    # PROPAGA (Driver 03:36 #2: nunca rc0 com a regra possivelmente
    # ativa), mantendo o erro original no texto e no log.
    if ($null -ne $script:Ensaio3RuleName) {
      try {
        Remove-BlockRule $script:Ensaio3RuleName
        Log ("ensaio3: cleanup finally: regra {0} removida e conferida ao vivo" -f $script:Ensaio3RuleName)
      } catch {
        $cleanupErr = "$_"
        Log ("INCIDENTE: cleanup finally NAO confirmou a remocao de {0}: {1}" -f $script:Ensaio3RuleName, $cleanupErr)
        if ($null -ne $primaryError) {
          Log ("INCIDENTE: erro original preservado: {0}" -f (Protect-Diag "$primaryError"))
        }
        throw ("cleanup NAO comprovado: regra {0} pode estar ATIVA ({1}){2}" -f
               $script:Ensaio3RuleName, $cleanupErr,
               $(if ($null -ne $primaryError) { "; erro original: $primaryError" } else { '' }))
      }
    }
  }
}
# === CONTROLADOR-FUNCOES-END ===

# Reuso em processo: funcoes de arvore/estado do supvervisao_ensaio5.ps1
# v11 + funcoes do supervisor_producao.ps1 (Invoke-SupervisorProducao),
# ambos por extracao com marcadores — o ensaio roda o MESMO codigo da
# producao, sem copia divergente.
function Import-MarkedBlock([string]$Path, [string]$BeginMark, [string]$EndMark) {
  $src = Get-Content -Raw $Path
  $s = $src.IndexOf($BeginMark)
  $e = $src.IndexOf($EndMark)
  if ($s -lt 0 -or $e -lt 0 -or $e -le $s) {
    throw "bloco nao encontrado em ${Path}: '$BeginMark' .. '$EndMark'"
  }
  return $src.Substring($s, $e - $s)  # EndMark NAO entra no bloco
}
$SupLog = Join-Path $OutDir 'controlador_ensaio3.log'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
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
# Invoke-Expression NO NIVEL DO SCRIPT: dentro de funcao as definicoes
# importadas morreriam ao retornar.
Invoke-Expression (Import-MarkedBlock $SupervisaoScript '$script:KnownTree = @{}' '$CleanStatus =')
Invoke-Expression (Import-MarkedBlock $SupervisorScript '# === SUPERVISOR-FUNCOES-BEGIN ===' '# === SUPERVISOR-FUNCOES-END ===')

if ($MyInvocation.InvocationName -ne '.') {
  if ($null -eq $NetCanary) { $NetCanary = { Invoke-NetCanaryDeriv } }
  $pinPlain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(
    [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Pin))
  $cfg = @{
    Pythonw = $Pythonw; PythonExe = $PythonExe; RepoDir = $RepoDir;
    StreamWrapper = $StreamWrapper; OutDir = $OutDir;
    MaxMinutes = $MaxMinutes; CodeHash = $CodeHash;
    Service = $Service; Username = $Username; PinPlain = $pinPlain;
    LlmService = $LlmService; LlmUsername = $LlmUsername;
    StopGraceSeconds = 120; RuleName = $RuleName;
    FeedSymbol = $FeedSymbol; FeedTickMaxAgeS = $FeedTickMaxAgeS;
    NetCanary = $NetCanary; NetCanaryEnabled = $NetCanaryEnabled;
    InfraCanary = $InfraCanary }
  $rc = Invoke-ControladorEnsaio3 $cfg
  $pinPlain = $null
  exit $rc
}
