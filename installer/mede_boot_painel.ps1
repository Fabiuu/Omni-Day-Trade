# mede_boot_painel.ps1 - mede RAM/CPU do boot do painel ate ele responder.
#
# Referencia de desempenho do aceite 5 (ordem 02:51): sobe o painel
# read-only da instalacao (mesma construcao do job dry-windows:
# python embed + engine.api.painel_readonly_main), amostra RAM e CPU do
# processo a cada -IntervalSec ate o painel responder 200 ou estourar o
# -TimeoutSec, grava um JSON com as amostras e o resumo e imprime linhas
# BOOT_METRICA no stdout (vao para o log do job quando o wiring no
# dry-windows.yml for feito - workflows sao frente da Muse).
#
# Read-only sobre o app: so observa o processo que ele mesmo iniciou e
# o encerra ao final. Sem rede externa: so 127.0.0.1.
#
# Uso:
#   powershell -NoProfile -ExecutionPolicy Bypass -File installer\mede_boot_painel.ps1 `
#     -InstallDir 'C:\Omni Day Trade' -OutFile 'C:\Omni Day Trade\work\evidence\boot-metricas.json'

param(
  [string]$InstallDir = 'C:\Omni Day Trade',
  [int]$Port = 3100,
  [int]$TimeoutSec = 600,
  [int]$IntervalSec = 2,
  [string]$OutFile = ''
)

$ErrorActionPreference = 'Stop'

if ($OutFile -eq '') {
  $OutFile = Join-Path $InstallDir 'work\evidence\boot-metricas.json'
}

$py = Join-Path $InstallDir 'python\python.exe'
if (-not (Test-Path $py)) { throw "python embed nao encontrado: $py" }

$pOut = Join-Path $env:TEMP 'mede-boot-out.log'
$pErr = Join-Path $env:TEMP 'mede-boot-err.log'
$p = Start-Process -FilePath $py `
  -ArgumentList @('-m','engine.api.painel_readonly_main','--host','127.0.0.1','--port',"$Port") `
  -WorkingDirectory (Join-Path $InstallDir 'app') `
  -PassThru -WindowStyle Hidden `
  -RedirectStandardOutput $pOut -RedirectStandardError $pErr

$inicio = Get-Date
$fim = $inicio.AddSeconds($TimeoutSec)
$amostras = @()
$ok = $false
$cpuAntes = 0.0
$tAntes = $inicio

try {
  while ((Get-Date) -lt $fim -and -not $ok) {
    Start-Sleep -Seconds $IntervalSec
    $agora = Get-Date
    try {
      $proc = Get-Process -Id $p.Id -ErrorAction Stop
      $cpuDelta = $proc.CPU - $cpuAntes
      $cpuAntes = $proc.CPU
      $segDelta = ($agora - $tAntes).TotalSeconds
      $tAntes = $agora
      $cpuPct = 0.0
      if ($segDelta -gt 0) { $cpuPct = [math]::Round(100.0 * $cpuDelta / $segDelta / [Environment]::ProcessorCount, 1) }
      $amostras += [ordered]@{
        t_s     = [math]::Round(($agora - $inicio).TotalSeconds, 1)
        ram_mb  = [math]::Round($proc.WorkingSet64 / 1MB, 1)
        cpu_pct = $cpuPct
      }
    } catch {
      # processo morreu antes de responder
      break
    }
    foreach ($alvo in @("http://127.0.0.1:$Port/saude", "http://127.0.0.1:$Port/health")) {
      try {
        $resp = Invoke-WebRequest -Uri $alvo -UseBasicParsing -TimeoutSec 5
        if ($resp.StatusCode -eq 200) { $ok = $true; break }
      } catch { }
    }
  }
} finally {
  try { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } catch { }
}

$segAte = [math]::Round(((Get-Date) - $inicio).TotalSeconds, 1)
$ramPico = 0.0; $cpuPico = 0.0; $cpuSoma = 0.0
foreach ($a in $amostras) {
  if ($a.ram_mb -gt $ramPico) { $ramPico = $a.ram_mb }
  if ($a.cpu_pct -gt $cpuPico) { $cpuPico = $a.cpu_pct }
  $cpuSoma += $a.cpu_pct
}
$cpuMedio = 0.0
if ($amostras.Count -gt 0) { $cpuMedio = [math]::Round($cpuSoma / $amostras.Count, 1) }

$resultado = [ordered]@{
  porta                = $Port
  painel_respondeu     = $ok
  segundos_ate_painel  = $(if ($ok) { $segAte } else { $null })
  timeout_s            = $TimeoutSec
  intervalo_amostra_s  = $IntervalSec
  resumo = [ordered]@{
    ram_pico_mb  = $ramPico
    cpu_medio_pct = $cpuMedio
    cpu_pico_pct  = $cpuPico
    amostras      = $amostras.Count
  }
  amostras = $amostras
}

$dir = Split-Path $OutFile -Parent
if ($dir -and -not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
$resultado | ConvertTo-Json -Depth 5 | Set-Content $OutFile -Encoding UTF8

if ($ok) {
  Write-Output ("BOOT_METRICA painel_ok=1 segundos_ate_painel=" + $segAte +
    " ram_pico_mb=" + $ramPico + " cpu_medio_pct=" + $cpuMedio +
    " cpu_pico_pct=" + $cpuPico + " amostras=" + $amostras.Count +
    " json=" + $OutFile)
} else {
  Write-Output ("BOOT_METRICA painel_ok=0 timeout_s=" + $TimeoutSec +
    " amostras=" + $amostras.Count + " json=" + $OutFile)
  exit 1
}
