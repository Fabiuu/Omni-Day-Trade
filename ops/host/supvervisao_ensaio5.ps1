# PROPOSTA PARA REVISAO DO DRIVER - NAO EXECUTAR SEM ACEITE.
# v9 (Driver 02:34 + dicas decisão registrada):
#  - Update-Tree com RootId ORIGINAL e identidade IMUTAVEL por (PID,Created):
#    PID reutilizado nao re-ancora, nao sobrescreve registro nem agrega
#    filhos de outra raiz (estranho e logado e ignorado);
#  - Close-ExecTree: gate de ARVORE VAZIA no fim NORMAL/saida espontanea
#    antes de novo ciclo (filho vivo recebe kill conferido; persistindo,
#    INCIDENTE - nunca runner em paralelo);
#  - arvore separada POR EXECUCAO: historico em TreeHistory[i], escopo
#    limpo a cada ciclo (PID reutilizado nao mistura execucoes);
#  - DICAS DO DONO AVALIADAS: identidade PID+CreationDate ADOTADA (ja era o
#    criterio); Job Object do Windows FORA (P/Invoke novo no supervisor =
#    risco maior que o ganho no ensaio); taskkill /T /F FORA (nao confere
#    CreationDate por processo - a identidade por no e a garantia exigida);
#    estado por execucao PARCIAL (TreeHistory + logs exec_NNN; pasta por
#    run_id fica para evolucao futura). Testes: test_supervisao_v9.ps1
#    (18 provas funcionais pwsh reais, tabela de processos simulada).
# v10 (decisão registrada): estado por run_id POR CICLO - SUPERSEDED: semantica
# errada (Driver 02:41). DB/work NOVOS a cada ciclo RESETAM risco/streak/
# ops a cada trade e NAO provam 2h da MESMA sessao.
# v11 (correcao de semantica, Driver 02:41): ESTADO POR SESSAO (trial_id).
# UMA pasta <OutDir>\trial_<timestamp>\ criada UMA VEZ por sessao, com
# run.sqlite e work\ (sentinela STOP) COMPARTILHADOS por TODAS as
# execucoes/tentativas da sessao (risco/streak/ops NAO resetam entre
# ciclos; a janela de 2h e UMA sessao). Subpastas attempt_<NNN>\ SO para
# logs (exec.log/err) e identidades de cada tentativa. Matar/reabrir
# reutiliza EXATAMENTE os mesmos paths - arquivos novos vazios NAO provam
# persistencia. supervisor.log e INCIDENT.txt vivem na pasta da sessao.
# O MESMO modelo vale para o supervisor de producao do ensaio 3
# (supervisor_producao.ps1, PROPOSTA neste pacote).
# Supervisor do ENSAIO 5 (R_100, DEMO) v5: janela de 2h em RELOGIO
# MONOTONICO (Stopwatch, nao parede); sucesso SOMENTE com a janela inteira
# coberta. Cada execucao: processo NOVO pythonw -I -B runner_stream_wrapper.py
# (4 objetos de stream com flush+fsync), cwd EXPLICITO, Quote-Arg. Entre
# execucoes, gates FAIL-CLOSED: exit code 0 EXIGIDO; status JSON so
# settled/no_signal_documented; orders_unknown AUSENTE = incidente; gate
# INDEPENDENTE de pendencias no DB (pendencias_db.py, read-only) = 0.
# Encerramento forca a ARVORE (raiz+descendentes), cada processo conferido
# por PID+CreationDate+path na hora do kill; STOP+grace = INCOMPLETA.
param(
  [string]$Pythonw      = 'C:\odt-aceite\venv\Scripts\pythonw.exe',
  [string]$PythonExe    = 'C:\odt-aceite\venv\Scripts\python.exe',
  [string]$RepoDir      = 'C:\odt-aceite\build',
  [string]$StreamWrapper = 'C:\odt-aceite\build\runner_stream_wrapper.py',
  [string]$PendenciasScript = 'C:\odt-aceite\build\pendencias_db.py',
  [string]$DbPath       = 'C:\odt-aceite\ensaios\e5',   # BASE (v10)
  [string]$WorkRoot     = 'C:\odt-aceite\ensaios\e5',   # BASE (v10)
  [string]$OutDir       = 'C:\odt-aceite\ensaios\e5\execucoes',
  [int]$MaxMinutes      = 60,
  [int]$WindowMinutes   = 120,
  [int]$PauseSeconds    = 60,
  [string]$CodeHash     = '381fa7a1ef45182eb4d1442eb349b583deeefce1',
  [Parameter(Mandatory=$true)][string]$Service,
  [Parameter(Mandatory=$true)][string]$Username,
  [Parameter(Mandatory=$true)][string]$LlmService,
  [Parameter(Mandatory=$true)][string]$LlmUsername,
  [Parameter(Mandatory=$true)][System.Security.SecureString]$Pin,
  [int]$StopGraceSeconds = 120
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
# $SupLog e definido apos New-TrialDir (supervisor.log vive na sessao, v11).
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
# Rastreamento da ARVORE do ensaio ENQUANTO VIVA: o supervisor mantem as
# identidades (PID+CreationDate+path+parent) de TODOS os processos do
# ensaio, atualizadas a cada poll - se a raiz morrer sozinha, os filhos
# conhecidos NAO ficam orfaos invisiveis.
# v22x4 hotfix 9b (decisão registrada): marcador de versao - o launcher
# (supervisor_producao.ps1) so extrai as funcoes com ele presente.
$SupervisaoVersao = 'v22x4-9b'
$script:KnownTree = @{}   # pid -> @{Created=datetime; Path=string; Parent=int}
$script:TreeHistory = @{} # exec N -> arvore arquivada (historico por execucao)
$script:PidsFile = $null  # v22x4 9b (decisão registrada): jsonl do exec com TODOS os PIDs que o supervisor criou/registrou
function Register-ExecPid([int]$Pid_, [datetime]$Created, [string]$Path, [int]$ParentPid, [string]$Origem) {
  # v22x4 hotfix 9b (decisão registrada): todo PID rastreado vai para o
  # arquivo do exec (append) - o arquivo e a prova duravel do escopo
  # de kill ("so PID/arvore que ele mesmo criou"). Falha de escrita
  # NUNCA derruba o supervisor.
  if ($null -eq $script:PidsFile) { return }
  try {
    $linha = (@{ pid = $Pid_; criado = $Created.ToString('o');
                 path = $Path; pai = $ParentPid; origem = $Origem } |
              ConvertTo-Json -Compress)
    [IO.File]::AppendAllText($script:PidsFile, $linha + "`n")
  } catch {
    Log ("registro de pid falhou ({0}); seguindo" -f $_.Exception.Message)
  }
}
function Test-PidRegistrado([int]$Pid_) {
  # v22x4 hotfix 9b (decisão registrada): kill SOMENTE de PID gravado no
  # arquivo do exec corrente. Arquivo ausente/ilegivel = NAO mata
  # (fail-closed); PID de exec antigo ou alheio NUNCA entra.
  if ($null -eq $script:PidsFile -or -not (Test-Path $script:PidsFile)) { return $false }
  try {
    foreach ($l in [IO.File]::ReadAllLines($script:PidsFile)) {
      if ($l -match ('"pid":' + $Pid_ + '[^0-9]')) { return $true }
    }
  } catch { return $false }
  return $false
}
# FONTE UNICA DE IDENTIDADE = CIM/WMI (Driver 04:14, bloqueio real v14):
# Get-Process.StartTime tem precisao de 100ns; Win32_Process.CreationDate
# e TRUNCADO em microssegundo - comparar as DUAS fontes diverge sempre
# (repro Driver pid 3724: ...294856 vs ...294850, 600ns, TimeEqual=false).
# Toda identidade (lancamento, arvore, kill, sobreviventes, gate do
# controlador) e capturada e revalidada SOMENTE por CIM. SEM tolerancia:
# CreationDate CIM diferente = PID reutilizado = estranho.
function Get-ProcIdentity([int]$TargetPid) {
  $row = @(Get-CimInstance Win32_Process) |
         Where-Object { $_.ProcessId -eq $TargetPid } | Select-Object -First 1
  if ($null -eq $row) { return $null }
  return @{ Pid = [int]$row.ProcessId; Created = $row.CreationDate;
            Path = $row.ExecutablePath }
}
# Comparacao de identidade normalizada a MICROSEGUNDO dos dois lados
# (decisão registrada, somando o reforco de ms das 04:17): trunca ticks a 10
# (1 us) antes de comparar. Mata a divergencia 100ns-vs-us (real: 600ns,
# Driver 04:14) e continua REJEITANDO PID reutilizado (nunca cai no mesmo
# us, muito menos no mesmo ms). SEM tolerancia larga.
function Same-Instant([datetime]$A, [datetime]$B) {
  return (($A.Ticks - ($A.Ticks % 10)) -eq ($B.Ticks - ($B.Ticks % 10)))
}
# Leitura COMPARTILHADA de arquivo de log VIVO (Driver 04:14, 2o bloqueio
# real v14): o emissor mantem feed-ticks.jsonl ABERTO em append;
# File.ReadAllLines/Get-Content quebram com IOException de
# compartilhamento no Windows. Abre com FileShare.ReadWrite. Com
# -Live (arquivo de escrita viva), uma ULTIMA linha sem terminador e
# descartada (pode estar no meio da escrita - entra no proximo poll);
# sem -Live (log de processo ja encerrado) a ultima linha vale mesmo sem
# terminador. Arquivo ausente = @().
function Read-SharedLines([string]$Path, [switch]$Live) {
  if (-not [IO.File]::Exists($Path)) { return @() }
  $fs = $null
  try {
    # FileShare.ReadWrite|Delete (decisão registrada): le com o emissor
    # mantendo o arquivo aberto e tolera rename/delete do arquivo vivo.
    $fs = [IO.FileStream]::new($Path, [IO.FileMode]::Open,
          [IO.FileAccess]::Read,
          ([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
    $ms = [IO.MemoryStream]::new()
    $fs.CopyTo($ms)
    $bytes = $ms.ToArray()
  } finally {
    if ($null -ne $fs) { $fs.Dispose() }
  }
  if ($bytes.Count -eq 0) { return @() }
  $txt = [Text.Encoding]::UTF8.GetString($bytes)
  $lines = $txt.Split("`n")   # .NET Split: preserva TODOS os segmentos
  if ($Live -and -not $txt.EndsWith("`n")) {
    if ($lines.Count -le 1) { return @() }
    $lines = $lines[0..($lines.Count - 2)]
  }
  return @($lines | ForEach-Object { $_.TrimEnd("`r") } |
           Where-Object { $_ -ne '' })
}
# Mesma leitura compartilhada, texto integral (para -Raw de logs).
function Read-SharedText([string]$Path) {
  return ((Read-SharedLines $Path) -join "`n")
}
# Update-Tree com identidade IMUTAVEL (Driver 02:34, ponto 1):
#  - a raiz so ancora a varredura se o PID vivo tiver o MESMO CreationDate do
#    lancamento; PID reutilizado = raiz morta/estranha, NADA e re-ancorado;
#  - um PID ja registrado NUNCA e sobrescrito: mesmo CreationDate = mantido;
#    CreationDate DIFERENTE = estranho (PID reutilizado por outro processo),
#    registrado em log e ignorado - filhos de estranho NAO entram na arvore;
#  - filhos so entram com pai JA registrado nesta execucao (sem agregar
#    filhos de outra raiz).
# Metricas RAM/CPU SEMPRE em arquivo (decisão registrada): CSV incremental
# supervisor-metrics.csv no OutDir da sessao - nunca so em memoria/tela
# (a corrida 04:31 perdeu as metricas por ficarem so em memoria; o
# Driver nao inventa dados). Falha de escrita = loga e segue (auxiliar).
function Get-TreePids([int[]]$RootPids) {
  # v22q2 (gate Driver 21:58): enumeracao RECURSIVA de descendentes por
  # Win32_Process/ParentProcessId, com identidade PID + CreationDate: um
  # filho mais VELHO que o pai e PID reutilizado e NAO entra. Sem isso o
  # CSV somava so o wrapper e ignorava o python filho.
  $all = Get-CimInstance Win32_Process
  $found = @{}
  $queue = New-Object System.Collections.Queue
  foreach ($rp in @($RootPids)) {
    $ri = $all | Where-Object { $_.ProcessId -eq $rp } | Select-Object -First 1
    if ($null -eq $ri) { continue }
    $found[[int]$rp] = $ri.CreationDate
    $queue.Enqueue([int]$rp)
  }
  while ($queue.Count -gt 0) {
    $parent = $queue.Dequeue()
    $parentCreated = $found[$parent]
    foreach ($child in @($all | Where-Object { $_.ParentProcessId -eq $parent })) {
      $cp = [int]$child.ProcessId
      if ($found.ContainsKey($cp)) { continue }
      if ($null -ne $parentCreated -and $child.CreationDate -lt $parentCreated) { continue }
      $found[$cp] = $child.CreationDate
      $queue.Enqueue($cp)
    }
  }
  return [int[]]($found.Keys)
}
function Write-SupMetrics([string]$OutDir, [string]$Tag, [int[]]$Pids) {
  try {
    $path = Join-Path $OutDir 'supervisor-metrics.csv'
    if (-not (Test-Path $path)) {
      [IO.File]::WriteAllText($path, "ts_epoch,tag,pid,ws_mb,cpu_s`n")
    }
    $ts = [int][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $lines = @()
    # decisão registrada: SEMPRE InvariantCulture (ponto decimal) + separador
    # fixo ','; cultura pt-BR quebrava colunas (achado registro:31).
    $inv = [CultureInfo]::InvariantCulture
    # v22q (decisão registrada): alem das linhas por PID, uma linha tree_total
    # SOMANDO ws/cpu de toda a arvore do runner (o python filho e seus
    # descendentes) - medir so o processo-pai incompleta a performance.
    $sumWs = 0.0; $sumCpu = 0.0; $nRunner = 0
    foreach ($mp in (@($PID) + @(Get-TreePids $Pids))) {
      $pr = Get-Process -Id $mp -ErrorAction SilentlyContinue
      if ($null -eq $pr) { continue }
      $ws = ''; $cpu = ''
      if ($null -ne $pr.WorkingSet64) { $ws = ([math]::Round($pr.WorkingSet64 / 1MB, 1)).ToString('0.0', $inv) }
      if ($null -ne $pr.CPU) { $cpu = ([math]::Round($pr.CPU, 2)).ToString('0.00', $inv) }
      $role = 'runner'; if ($mp -eq $PID) { $role = 'supervisor' }
      if ($role -eq 'runner') {
        $nRunner += 1
        if ($null -ne $pr.WorkingSet64) { $sumWs += $pr.WorkingSet64 / 1MB }
        if ($null -ne $pr.CPU) { $sumCpu += $pr.CPU }
      }
      $lines += ("{0},{1}/{2},{3},{4},{5}" -f $ts, $Tag, $role, $mp, $ws, $cpu)
    }
    if ($nRunner -gt 0) {
      $lines += ("{0},{1}/tree_total,tree,{2},{3}" -f $ts, $Tag, ([math]::Round($sumWs, 1)).ToString('0.0', $inv), ([math]::Round($sumCpu, 2)).ToString('0.00', $inv))
    }
    if ($lines.Count -gt 0) {
      [IO.File]::AppendAllText($path, ($lines -join "`n") + "`n")
    }
  } catch {
    Log ("metricas: falha ao gravar CSV ({0}); seguindo" -f $_.Exception.Message)
  }
}
function Update-Tree([int]$RootPid, [datetime]$RootCreated) {
  $rootNow = Get-ProcIdentity $RootPid
  if ($null -eq $rootNow -or -not (Same-Instant $rootNow.Created $RootCreated)) {
    return  # raiz morta ou PID reutilizado: nao re-ancora; registros ficam
  }
  $all = Get-CimInstance Win32_Process
  $queue = New-Object System.Collections.Queue
  if (-not $script:KnownTree.ContainsKey($RootPid)) {
    $ri = $all | Where-Object { $_.ProcessId -eq $RootPid } | Select-Object -First 1
    if ($null -eq $ri -or -not (Same-Instant $ri.CreationDate $RootCreated)) { return }
    $script:KnownTree[$RootPid] = @{
      Created = $ri.CreationDate; Path = $ri.ExecutablePath;
      Parent = $ri.ParentProcessId }
    Register-ExecPid $RootPid $ri.CreationDate $ri.ExecutablePath $ri.ParentProcessId 'raiz'
  }
  $queue.Enqueue($RootPid)
  $seen = @{}
  while ($queue.Count -gt 0) {
    $parentId = $queue.Dequeue()
    foreach ($pr in $all) {
      if ($pr.ParentProcessId -ne $parentId) { continue }
      if ($seen.ContainsKey($pr.ProcessId)) { continue }
      $seen[$pr.ProcessId] = $true
      if ($script:KnownTree.ContainsKey($pr.ProcessId)) {
        $rec = $script:KnownTree[$pr.ProcessId]
        if (-not (Same-Instant $rec.Created $pr.CreationDate)) {
          Log ("PID reutilizado ignorado na arvore: pid={0} criado_reg={1:o} criado_atual={2:o}" -f
               $pr.ProcessId, $rec.Created, $pr.CreationDate)
          continue  # NUNCA sobrescreve; filhos do estranho nao entram
        }
        $queue.Enqueue($pr.ProcessId)
        continue
      }
      # v22x4 hotfix 9b (decisão registrada; incidente Driver 03:18):
      # filho MAIS VELHO que o pai registrado = estranho sob PID
      # reutilizado - NUNCA entra na arvore nem vira alvo de kill
      # (mesmo criterio do Get-TreePids, linha ~153).
      $parentRec = $script:KnownTree[$parentId]
      if ($null -ne $parentRec -and $pr.CreationDate -lt $parentRec.Created) {
        Log ("adocao recusada: pid={0} mais velho que o pai {1} (reuso?)" -f
             $pr.ProcessId, $parentId)
        continue
      }
      $script:KnownTree[$pr.ProcessId] = @{
        Created = $pr.CreationDate; Path = $pr.ExecutablePath;
        Parent = $pr.ParentProcessId }
      Register-ExecPid $pr.ProcessId $pr.CreationDate $pr.ExecutablePath $pr.ParentProcessId 'adotado'
      $queue.Enqueue($pr.ProcessId)
    }
  }
}
# Confirma a AUSENCIA de todos os processos rastreados do ensaio: um PID
# vivo com CreationDate DIFERENTE do rastreado e um estranho (PID
# reutilizado) = ausente para nos; um PID vivo com o MESMO CreationDate
# (CIM, fonte unica) e sobrevivente.
function Get-Survivors() {
  $alive = @()
  foreach ($pid_ in @($script:KnownTree.Keys)) {
    $rec = $script:KnownTree[$pid_]
    $now = Get-ProcIdentity $pid_
    if ($null -ne $now -and (Same-Instant $now.Created $rec.Created)) { $alive += $pid_ }
  }
  return $alive
}
# Fecha a ARVORE (raiz+descendentes) SEM force kill (ordem 21:32):
# NENHUM processo e morto em nenhum caminho. Ordem e escopo:
#  1) RAIZ VIVA: a identidade ORIGINAL do lancamento (PID+CreationDate+path)
#     e conferida ANTES de expandir; PID reutilizado -> divergencia ->
#     retorna $false e NADA acontece. Arvore atualizada na hora
#     (Update-Tree) e aguardado o HALT natural (janela de graca).
#  2) RAIZ JA MORTA: NAO basta dar True - os filhos rastreados EM VIDA
#     (Update-Tree a cada poll) sao conferidos um a um; sobrevivente
#     NUNCA e morto: alerta no log e INCIDENTE.
#  3) FIM, NOS DOIS CASOS: ausencia de TODOS os processos rastreados do
#     ensaio confirmada (Get-Survivors vazio) - nunca so a da raiz.
function Stop-Tree([int]$RootPid, [string]$RootPath, [datetime]$RootCreated) {
  $rootNow = Get-ProcIdentity $RootPid
  $rootAlive = ($null -ne $rootNow -and (Same-Instant $rootNow.Created $RootCreated) -and
                $rootNow.Path -eq $RootPath)
  if ($null -ne $rootNow -and -not $rootAlive) {
    return $false  # PID reutilizado: NUNCA expande nem mata
  }
  if ($rootAlive) { Update-Tree $RootPid $RootCreated }
  # SEM force kill (ordem 21:32): nunca mata. Registra alerta e AGUARDA
  # o HALT natural (janela de graca de 30s).
  if (@(Get-Survivors).Count -eq 0) { return $true }
  Log ("force kill PROIBIDO (ordem 21:32): aguardando HALT natural da arvore do pid $RootPid")
  $graceEnd = (Get-Date).AddSeconds(30)
  while ((Get-Date) -lt $graceEnd -and @(Get-Survivors).Count -gt 0) {
    Start-Sleep -Seconds 2
  }
  # Ausencia de TODOS os processos do ensaio, nao so da raiz.
  $survivors = @(Get-Survivors)
  if ($survivors.Count -gt 0) {
    Log ("INCIDENTE: sobreviventes do ensaio SEM kill (ordem 21:32): " + ($survivors -join ','))
    return $false
  }
  return $true
}
# Gate de fim de execucao (Driver 02:34, pontos 2 e 3): ARVORE VAZIA antes
# do proximo ciclo (fim NORMAL ou saida espontanea - raiz fora com filho
# vivo NUNCA abre runner em paralelo) + arvore separada por execucao
# (historico preservado em TreeHistory; escopo limpo, PID reutilizado nao
# mistura). Devolve $null se a arvore fechou limpa, senao o INCIDENTE.
function Close-ExecTree([int]$ExecNum) {
  $survivors = @(Get-Survivors)
  if ($survivors.Count -gt 0) {
    # SEM force kill (ordem 21:32): alerta + espera do HALT natural
    # (janela de graca de 30s); sobrevivente = INCIDENTE, NADA morto.
    Log ("exec {0}: raiz fora com {1} filho(s) vivo(s): SEM kill (ordem 21:32), aguardando HALT natural" -f
         $ExecNum, $survivors.Count)
    $graceEnd = (Get-Date).AddSeconds(30)
    while ((Get-Date) -lt $graceEnd -and @(Get-Survivors).Count -gt 0) {
      Start-Sleep -Seconds 2
    }
    $survivors = @(Get-Survivors)
    if ($survivors.Count -gt 0) {
      $inc = ("exec {0}: filhos sobreviveram a raiz (SEM kill, ordem 21:32): {1}") -f $ExecNum, ($survivors -join ',')
      Log "INCIDENTE: $inc"
      $script:TreeHistory[$ExecNum] = $script:KnownTree
      $script:KnownTree = @{}
      return $inc
    }
  }
  $script:TreeHistory[$ExecNum] = $script:KnownTree
  $script:KnownTree = @{}
  return $null
}
# Estado POR SESSAO (v11, Driver 02:41): UMA pasta trial_<timestamp> por
# sessao, com run.sqlite + work\ COMPARTILHADOS por todas as tentativas;
# sufixo numerico se o timestamp colidir (duas sessoes no mesmo segundo
# NUNCA dividem pasta). New-TrialDir e chamado UMA VEZ por sessao.
function New-TrialDir([string]$Base) {
  $ts = Get-Date -Format 'yyyyMMdd-HHmmss'
  $trialId = "trial_$ts"; $n = 1
  while (Test-Path (Join-Path $Base $trialId)) { $n++; $trialId = "trial_${ts}_$n" }
  $TrialDir = Join-Path $Base $trialId
  New-Item -ItemType Directory -Force -Path $TrialDir | Out-Null
  $work = Join-Path $TrialDir 'work'
  New-Item -ItemType Directory -Force -Path $work | Out-Null
  return @{ TrialId = $trialId; TrialDir = $TrialDir; WorkRoot = $work;
            DbPath = (Join-Path $TrialDir 'run.sqlite') }
}
# Subpasta attempt_<NNN>\ SO para logs/identidades da tentativa N; o estado
# (run.sqlite, work\) NUNCA entra aqui - fica na sessao.
function New-AttemptDir([hashtable]$Trial, [int]$AttemptNum) {
  $dir = Join-Path $Trial.TrialDir ("attempt_{0:d3}" -f $AttemptNum)
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  return @{ AttemptDir = $dir; Log = (Join-Path $dir 'exec.log');
            Err = (Join-Path $dir 'exec.err') }
}
$CleanStatus = @('settled', 'no_signal_documented')
# SESSAO UNICA (v11): trial criado UMA vez; TODAS as execucoes da janela
# usam o MESMO run.sqlite e o MESMO work\ (sentinela STOP da sessao).
$trial = New-TrialDir $OutDir
$TrialDir = $trial.TrialDir
$SupLog = Join-Path $TrialDir 'supervisor.log'
$sw = [System.Diagnostics.Stopwatch]::StartNew()  # MONOTONICO
$windowS = $WindowMinutes * 60.0
$pinPlain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(
  [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Pin))
$i = 0; $incident = $null
Log ("supervisor inicio; sessao {0} dir={1} db={2} work={3}; janela " +
     "${WindowMinutes}min (relogio monotonico)") -f
    $trial.TrialId, $TrialDir, $trial.DbPath, $trial.WorkRoot
while ($sw.Elapsed.TotalSeconds -lt $windowS) {
  $i++
  $restS = $windowS - $sw.Elapsed.TotalSeconds
  $remaining = [int][math]::Floor($restS / 60)
  if ($remaining -lt 1) {
    # Sem tempo para outra execucao: COBRE a janela inteira antes de sair.
    Log ("faltam {0:N0}s para 2h; aguardando para cobrir a janela" -f $restS)
    if ($restS -gt 0) { Start-Sleep -Seconds ([int][math]::Ceiling($restS)) }
    $i--
    break
  }
  $mm = [math]::Min($MaxMinutes, $remaining)
  # Estado POR SESSAO (v11): db/work SEMPRE os da sessao; a tentativa so
  # ganha a subpasta attempt_<NNN>\ para os logs.
  $att = New-AttemptDir $trial $i
  $WorkRootExec = $trial.WorkRoot
  $DbPathExec = $trial.DbPath
  $log = $att.Log; $err = $att.Err
  Log ("exec {0} sessao={1} attempt_dir={2} (db/work da sessao)" -f
       $i, $trial.TrialId, $att.AttemptDir)
  $runner = Join-Path $RepoDir 'scripts\aceite_1_live_demo.py'
  # EMENDA dev 19:22 (mesmo padrao apontado pelo Driver no supervisor):
  # -X utf8 antes de -I -B; senao o filho grava o log em cp1252.
  $argLine = (@(
    '-X', 'utf8', '-I', '-B', $StreamWrapper, '--log', $log, '--',
    $runner,
    '--aceite1-live-demo', '--synthetic-r100', '--code-hash', $CodeHash,
    '--feed-reconnect', 'on', '--feed-tick-watchdog-s', '10',
    '--max-minutes', "$mm", '--db-path', $DbPathExec,
    '--work-root', $WorkRootExec,
    '--service', $Service, '--username', $Username, '--pin', $pinPlain,
    '--llm-service', $LlmService, '--llm-username', $LlmUsername
  ) | ForEach-Object { Quote-Arg $_ }) -join ' '
  # v22x4 hotfix 9b (decisão registrada): escopo de kill DESTE exec
  # gravado em arquivo (jsonl) antes do arranque - o supervisor so
  # mata PID que ele mesmo criou/registrou aqui; NUNCA por nome nem
  # por arvore de outro exec (NewsRuntime 8740/paineis ficam fora).
  $script:PidsFile = Join-Path $att.AttemptDir ("supervisor-pids-exec{0}.jsonl" -f $i)
  $p = Start-Process -FilePath $Pythonw -ArgumentList $argLine `
       -WorkingDirectory $RepoDir -WindowStyle Hidden `
       -RedirectStandardError $err -PassThru
  # registro: com redirect, ExitCode/HasExited/WaitForExit ficam
  # NULL ate o Handle ser lido UMA vez - reter SEMPRE.
  $h = $p.Handle
  # Identidade SOMENTE por CIM (registro: StartTime 100ns diverge do
  # CIM truncado em us); bounded para a linha CIM aparecer.
  $childId = $null
  for ($ci = 0; $ci -lt 15 -and $null -eq $childId; $ci++) {
    $childId = Get-ProcIdentity $p.Id
    if ($null -eq $childId) { Start-Sleep -Seconds 1 }
  }
  if ($null -eq $childId) {
    Log ("exec {0}: pid {1} SEM identidade CIM no arranque (morreu no fork?)" -f $i, $p.Id)
    $childId = @{ Pid = $p.Id; Created = [datetime]::MinValue; Path = '' }
  }
  Log ("exec {0} iniciada: pid={1} criado={2:o} path={3} max_minutes={4}" -f
       $i, $childId.Pid, $childId.Created, $childId.Path, $mm)
  # rastreia a arvore ENQUANTO viva, com a identidade ORIGINAL do lancamento
  Update-Tree $childId.Pid $childId.Created
  $usedStop = $false
  # v22u (assistente item 3): Update-Tree/Write-SupMetrics por iteracao
  # (2s) rodava Get-CimInstance por amostra e acumulava RAM no supervisor
  # ate o GC (csv registro: 454->103MB). Cadencia de metricas/tree
  # passa a 60s; o loop segue 2s apenas p/ detectar saida do runner. A
  # medicao continua coberta pelo medidor in-process do proprio runner
  # (runner-ram-metrics.csv, 60s, sem spawn).
  $lastMetrics = [DateTime]::MinValue
  while (-not $p.HasExited) {
    if (([DateTime]::UtcNow - $lastMetrics).TotalSeconds -ge 60) {
      Update-Tree $childId.Pid $childId.Created
      Write-SupMetrics $OutDir ("exec{0}" -f $i) @($childId.Pid)
      $lastMetrics = [DateTime]::UtcNow
    }
    if ($sw.Elapsed.TotalSeconds -ge $windowS) {
      $usedStop = $true
      Log "janela esgotada com runner vivo: sentinela STOP"
      New-Item -ItemType File -Force -Path (Join-Path $WorkRootExec 'STOP') |
        Out-Null
      $graceS = $sw.Elapsed.TotalSeconds + $StopGraceSeconds
      while (-not $p.HasExited -and $sw.Elapsed.TotalSeconds -lt $graceS) {
        Start-Sleep -Seconds 2; $p.Refresh()
      }
      if (-not $p.HasExited) {
        if (Stop-Tree $childId.Pid $childId.Path $childId.Created) {
          Log "arvore do runner encerrada (identidades conferidas)"
        } else {
          $incident = "arvore do pid $($childId.Pid) divergiu; NADA morto"
          Log "INCIDENTE: $incident"
        }
      }
      break
    }
    Start-Sleep -Seconds 2; $p.Refresh()
  }
  $p.Refresh()
  Log ("exec {0} terminada: exit={1}" -f $i, $p.ExitCode)
  # Gate 0 (Driver 02:34, pontos 2 e 3): arvore VAZIA no fim NORMAL ou
  # saida espontanea antes de novo ciclo + arvore por execucao.
  $treeIncident = Close-ExecTree $i
  if ($null -ne $treeIncident) { $incident = $treeIncident }
  if ($null -ne $incident) { break }
  if ($usedStop) {
    $incident = ("exec {0}: encerrada por STOP no fim da janela; " +
                 "settlement pendente; janela INCOMPLETA") -f $i
    break
  }
  # Gate 1: exit code ZERO exigido antes de qualquer outro ciclo.
  if ($null -eq $p.ExitCode -or $p.ExitCode -ne 0) {
    $incident = "exec ${i}: exit=$($p.ExitCode) (zero exigido)"; break
  }
  # Gate 2: status JSON limpo + orders_unknown PRESENTE e zero.
  $status = $null; $ordersUnknown = $null
  try {
    $lastLine = Read-SharedLines $log |
                Select-Object -Last 1
    $json = $lastLine | ConvertFrom-Json
    $status = $json.status
    if ($json.PSObject.Properties.Name -contains 'orders_unknown') {
      $ordersUnknown = [int]$json.orders_unknown }
  } catch { $status = $null }
  if ($null -eq $status) {
    $incident = "exec ${i}: saida JSON ilegivel (ver $log/$err)"; break
  }
  if ($CleanStatus -notcontains $status) {
    $incident = "exec ${i}: status=$status"; break
  }
  if ($null -eq $ordersUnknown) {
    $incident = "exec ${i}: orders_unknown AUSENTE na saida JSON"; break
  }
  if ($ordersUnknown -gt 0) {
    $incident = "exec ${i}: orders_unknown=$ordersUnknown"; break
  }
  # Gate 3 (INDEPENDENTE do JSON): pendencias direto no DB, read-only.
  $pendRaw = & $PythonExe -I -B $PendenciasScript $DbPathExec 2>&1
  if ($LASTEXITCODE -ne 0) {
    $incident = "exec ${i}: gate de pendencias ilegivel (pendencias_db.py)"; break
  }
  $pend = -1
  if (-not [int]::TryParse(($pendRaw | Out-String).Trim(), [ref]$pend)) {
    $incident = "exec ${i}: gate de pendencias retornou '$pendRaw'"; break
  }
  if ($pend -ne 0) {
    $incident = "exec ${i}: pendencias_no_db=$pend (intents nao terminais)"; break
  }
  if ($sw.Elapsed.TotalSeconds -ge $windowS) { break }
  Start-Sleep -Seconds $PauseSeconds
}
$pinPlain = $null
if ($null -ne $incident) {
  Log "SUPERVISOR_INCIDENT: $incident"
  "SUPERVISOR_INCIDENT: $incident" |
    Set-Content (Join-Path $TrialDir 'INCIDENT.txt')
  exit 3
}
if ($sw.Elapsed.TotalSeconds -lt $windowS) {
  # Paranoia fail-closed: NUNCA declarar sucesso sem a janela inteira.
  Log "SUPERVISOR_INCIDENT: janela nao coberta (relogio monotonico)"
  "SUPERVISOR_INCIDENT: janela nao coberta" |
    Set-Content (Join-Path $TrialDir 'INCIDENT.txt')
  exit 3
}
Log ("supervisor fim de janela {0:N0}s sem incidentes; execucoes={1}" -f
     $sw.Elapsed.TotalSeconds, $i)
exit 0
