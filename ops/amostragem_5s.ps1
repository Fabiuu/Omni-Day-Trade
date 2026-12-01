# PROPOSTA PARA REVISAO DO DRIVER - NAO EXECUTAR SEM ACEITE.
# Amostragem do ENSAIO 5 a cada 5 SEGUNDOS: ARVORE do processo do ensaio -
# raiz = python.exe/pythonw.exe do venv (path EXATO) e TODOS os descendentes
# (o venv pode spawnar cpython313\python[w].exe como filho; filhos de
# qualquer nome entram, processos alheios NUNCA). Identidade por
# PID+CreationDate REVALIDADA A CADA AMOSTRA: o StartTime do Get-Process da
# amostra ATUAL precisa bater com o CreationDate CIM do MESMO instante
# (PID reutilizado vira identidade nova; divergencia = amostra ignorada).
# Agregacao por INSTANTE (soma da arvore viva naquele instante); linha de
# zeros de RAM quando nao ha processo (deliberado); CPU de um instante so e
# valida quando TODA a arvore tem baseline (primeira amostra de cada
# identidade registra baseline SEM cpu, excluida das medias, nunca contada
# como 0). Metricas de CPU SEM amostra valida sao N/A (null), NUNCA 0.
# Janela em relogio MONOTONICO (Stopwatch, nao parede).
param(
  [string]$VenvPython  = 'C:\odt-aceite\venv\Scripts\python.exe',
  [string]$VenvPythonw = 'C:\odt-aceite\venv\Scripts\pythonw.exe',
  [int]$WindowMinutes = 120,
  [int]$IntervalSeconds = 5,
  [string]$CsvPath = 'C:\odt-aceite\ensaios\e5\amostras.csv',
  [string]$JsonPath = 'C:\odt-aceite\ensaios\e5\resumo.json'
)
$ErrorActionPreference = 'Stop'
'timestamp,processos,ram_mb_total,cpu_pct_total,cpu_valido,cpu_cobertura' |
  Set-Content $CsvPath
$sw = [System.Diagnostics.Stopwatch]::StartNew()  # MONOTONICO
$windowS = $WindowMinutes * 60.0
$prevCpu = @{}; $prevTime = @{}
$instants = @()
while ($sw.Elapsed.TotalSeconds -lt $windowS) {
  $now = Get-Date
  $all = Get-CimInstance Win32_Process
  # Raizes: path EXATO do venv; nunca -like/prefixo.
  $roots = @($all | Where-Object {
    $_.ExecutablePath -eq $VenvPython -or
    $_.ExecutablePath -eq $VenvPythonw })
  # Arvore: raizes + descendentes por ParentProcessId (fecho transitivo).
  $tree = @{}
  $queue = New-Object System.Collections.Queue
  foreach ($r in $roots) {
    $tree[$r.ProcessId] = $r; $queue.Enqueue($r.ProcessId) }
  while ($queue.Count -gt 0) {
    $parentId = $queue.Dequeue()
    foreach ($pr in $all) {
      # f9x (decisao registrada): filho so entra com CreationDate MAIOR que
      # o do pai (PID reutilizado nao arrasta processo alheio).
      if ($pr.ParentProcessId -eq $parentId -and
          -not $tree.ContainsKey($pr.ProcessId) -and
          $pr.CreationDate -gt $tree[$parentId].CreationDate) {
        $tree[$pr.ProcessId] = $pr; $queue.Enqueue($pr.ProcessId)
      }
    }
  }
  $ramSum = 0.0; $cpuSum = 0.0; $valid = 0; $total = 0
  foreach ($pr in $tree.Values) {
    $p = Get-Process -Id $pr.ProcessId -ErrorAction SilentlyContinue
    if ($null -eq $p) { continue }
    # REVALIDA identidade NA HORA: StartTime atual == CreationDate CIM.
    # PID reutilizado diverge -> amostra descartada, baseline NAO misturado.
    if ($p.StartTime.ToFileTimeUtc() -ne $pr.CreationDate.ToFileTimeUtc()) {
      continue
    }
    $total++
    $ramSum += $p.WorkingSet64 / 1MB
    $key = '{0}:{1}' -f $pr.ProcessId, $pr.CreationDate.ToFileTimeUtc()
    if ($prevCpu.ContainsKey($key)) {
      $dt = ($now - $prevTime[$key]).TotalSeconds
      if ($dt -gt 0) {
        $cpuSum += ($p.CPU - $prevCpu[$key]) / $dt /
                   [Environment]::ProcessorCount * 100
        $valid++
      }
    }
    # Primeira amostra da identidade: so baseline, SEM cpu.
    $prevCpu[$key] = $p.CPU; $prevTime[$key] = $now
  }
  # CPU do instante so e valida com baseline de TODA a arvore viva.
  $cpuValid = ($total -gt 0 -and $valid -eq $total)
  $cpuOut = if ($cpuValid) { [math]::Round($cpuSum, 2) } else { '' }
  $cobertura = '{0}/{1}' -f $valid, $total
  $instants += [pscustomobject]@{
    ts = $now; n = $total
    ram = [math]::Round($ramSum, 1)
    cpu = if ($cpuValid) { [math]::Round($cpuSum, 2) } else { $null } }
  ('{0},{1},{2},{3},{4},{5}' -f $now.ToString('o'), $total,
   [math]::Round($ramSum, 1), $cpuOut, $cpuValid, $cobertura) |
    Add-Content $CsvPath
  Start-Sleep -Seconds $IntervalSeconds
}
function P95($vals) {
  if (-not $vals -or $vals.Count -eq 0) { return $null }
  $s = $vals | Sort-Object
  return $s[[math]::Min($s.Count - 1, [math]::Floor($s.Count * 0.95))]
}
$ramAll = @($instants | ForEach-Object { $_.ram })              # por INSTANTE
$cpuAll = @($instants | Where-Object { $null -ne $_.cpu } |
            ForEach-Object { $_.cpu })                         # so validas
$n = $instants.Count
# Sem amostra valida -> N/A (null), NUNCA 0 (0 finge consumo medido).
$ramAvg = if ($n) { [math]::Round(($ramAll | Measure-Object -Average).Average, 1) } else { $null }
$ramMax = if ($n) { ($ramAll | Measure-Object -Maximum).Maximum } else { $null }
$cpuAvg = if ($cpuAll.Count) { [math]::Round(($cpuAll | Measure-Object -Average).Average, 2) } else { $null }
$cpuMax = if ($cpuAll.Count) { ($cpuAll | Measure-Object -Maximum).Maximum } else { $null }
$t5  = if ($cpuAll.Count) { [math]::Round(100 * (@($cpuAll | Where-Object { $_ -gt 5 }).Count / $cpuAll.Count), 1) } else { $null }
$t10 = if ($cpuAll.Count) { [math]::Round(100 * (@($cpuAll | Where-Object { $_ -gt 10 }).Count / $cpuAll.Count), 1) } else { $null }
$t25 = if ($cpuAll.Count) { [math]::Round(100 * (@($cpuAll | Where-Object { $_ -gt 25 }).Count / $cpuAll.Count), 1) } else { $null }
$resumo = [pscustomobject]@{
  instantes = $n
  instantes_sem_processo = @($instants | Where-Object { $_.n -eq 0 }).Count
  cpu_instantes_validos = $cpuAll.Count
  ram_mb_media = $ramAvg
  ram_mb_pico = $ramMax
  ram_mb_p95 = P95 $ramAll
  cpu_pct_media = $cpuAvg
  cpu_pct_pico = $cpuMax
  cpu_pct_p95 = P95 $cpuAll
  tempo_acima_5pct = $t5
  tempo_acima_10pct = $t10
  tempo_acima_25pct = $t25
  nota = 'CPU/RAM null = sem amostra valida (N/A), nunca 0 medido.'
}
$resumo | ConvertTo-Json | Set-Content $JsonPath
