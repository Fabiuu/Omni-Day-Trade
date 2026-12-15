# sonda_medidor_aceite.ps1 - aceite da issue 347 no Windows dry da CI.
#
# Sobe a API do pacote INSTALADO pelo LAUNCHER REAL, do mesmo jeito que
# o tray chama (ops/painel/iniciar-painel.ps1 com -EstaticoDir,
# -ApiPorta 3100, -ApiLeituraDb, -ApiLeituraRoot, -ApiRepoDir,
# -PythonExe pythonw, -SemNavegador), espera a porta 3100 responder e
# exige GET /continuo/medidor-acerto = HTTP 200 com JSON (nunca o 404
# HTML do painel). Fixture trial propria em %TEMP% (DDL vivo do
# omni.db + tabela do medidor), NADA no layout instalado alem de
# processos. Read-only sobre o app: so 127.0.0.1, sem rede externa.
# Encerra somente os PIDs que ele mesmo abriu (o launcher encerra os
# filhos dele ao sair) e confere a porta 3100 livre antes e depois.
#
# Uso (step do dry-windows.yml, apos a sonda do painel):
#   powershell -NoProfile -ExecutionPolicy Bypass -File installer\sonda_medidor_aceite.ps1 -InstallDir 'C:\Omni Day Trade' -RepoDir . -TimeoutSec 30
# Em qualquer desfecho copia sonda347-*.log para o RepoDir (o step de
# upload do dry anexa como artefato).

param(
  [string]$InstallDir = 'C:\Omni Day Trade',
  [string]$RepoDir = '.',
  [int]$Port = 3100,
  # Budget TOTAL da espera da porta (curto por desenho: o dry ja abriu a
  # API uma vez na sonda do painel, entao first-run/Defender ja passou).
  [int]$TimeoutSec = 30
)

$ErrorActionPreference = 'Stop'

# RepoDir chega relativo do dry ('.'): resolve pra absoluto ANTES de qualquer
# Push-Location, senao caminhos derivados (DDL vivo, destino dos logs) quebram
# quando o cwd muda (FileNotFoundError tests\fixtures\omni_live_schema.sql).
$RepoDir = (Resolve-Path -LiteralPath $RepoDir).Path

function ConvertTo-SondaArgLine([string[]]$Itens) {
  # Start-Process -ArgumentList JUNTA string[] com espacos: cada item
  # com espaco precisa de aspas (mesmo motivo do ConvertTo-OmniArgLine
  # do tray; caminho do dry tem espacos e acentos).
  ($Itens | ForEach-Object {
    if ($_ -match '\s') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
  }) -join ' '
}

function Test-PortaLivre([int]$P) {
  $escuta = Get-NetTCPConnection -LocalPort $P -State Listen -ErrorAction SilentlyContinue
  return ($null -eq $escuta)
}

if (-not (Test-PortaLivre $Port)) {
  $dono = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
    Select-Object -First 1
  throw "porta $Port ocupada antes da sonda (OwningProcess=$($dono.OwningProcess)); a sonda nao toca em processo alheio"
}

$app = Join-Path $InstallDir 'app'
$py = Join-Path $InstallDir 'python\python.exe'
$pyw = Join-Path $InstallDir 'python\pythonw.exe'
$launcher = Join-Path $app 'ops\painel\iniciar-painel.ps1'
$estatico = Join-Path $InstallDir 'painel'
foreach ($f in @($py, $pyw, $launcher, $estatico)) {
  if (-not (Test-Path $f)) { throw "pacote instalado incompleto: $f ausente" }
}

# Prova de execucao real no log do dry: versao do Python do PACOTE e o
# caminho do runner (nunca variaveis de ambiente ou credenciais).
$pyVer = (& $py --version 2>&1 | Out-String).Trim()
Write-Output ("SONDA_AMBIENTE: python_instalado=" + $py + " versao='" + $pyVer + "'")
Write-Output ("SONDA_AMBIENTE: runner_workspace=" + $env:GITHUB_WORKSPACE + " install_dir=" + $InstallDir)

# Fixture trial em %TEMP%: DB com o DDL VIVO do omni.db (fixture do
# repo, guardada pelo teste de drift) + tabela do medidor; work\ vazio
# (recebe o painel-api.log). O DDL vem do checkout (tests/ nao vai no
# pacote instalado; migracoes sozinhas nao bastam: o app cria as
# tabelas-base em runtime fora delas).
$trial = Join-Path $env:TEMP ('sonda347-' + [guid]::NewGuid().ToString('N'))
$work = Join-Path $trial 'work'
$db = Join-Path $trial 'omni.db'
New-Item -ItemType Directory -Path $work -Force | Out-Null

$criaDb = Join-Path $trial 'cria_db.py'
$ddlVivo = Join-Path $RepoDir 'tests\fixtures\omni_live_schema.sql'
if (-not (Test-Path $ddlVivo)) { throw "DDL vivo ausente no checkout: $ddlVivo" }
$ddlVivo = (Resolve-Path -LiteralPath $ddlVivo).Path
@'
import sqlite3
import sys
from pathlib import Path
from engine.storage.medidor_acerto import MEDIDOR_ACERTOS_DDL
db, ddl = sys.argv[1], sys.argv[2]
conn = sqlite3.connect(db)
conn.executescript(Path(ddl).read_text(encoding='utf-8'))
conn.execute(MEDIDOR_ACERTOS_DDL)
conn.commit()
conn.close()
print('fixture pronta:', db)
'@ | Set-Content $criaDb -Encoding UTF8

# o python embed importa engine.* do app instalado: roda com cwd la
Push-Location $app
try {
  & $py $criaDb $db $ddlVivo
  if ($LASTEXITCODE -ne 0) { throw "fixture trial falhou rc=$LASTEXITCODE" }
} finally {
  Pop-Location
}

$pidFile = Join-Path $trial 'pids.json'
$launcherArgs = ConvertTo-SondaArgLine @(
  '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $launcher,
  '-StandaloneDir', $app,
  '-EstaticoDir', $estatico,
  '-ApiPorta', [string]$Port,
  '-ApiLeituraDb', $db,
  '-ApiLeituraRoot', $work,
  '-ApiRepoDir', $app,
  '-PythonExe', $pyw,
  '-SemNavegador',
  # o launcher vive o budget da espera + margem para o GET e o cleanup
  '-DuracaoSegundos', [string]($TimeoutSec + 60),
  '-PidFile', $pidFile
)
$launchOut = Join-Path $trial 'launcher-out.log'
$launchErr = Join-Path $trial 'launcher-err.log'
$proc = Start-Process -FilePath 'powershell.exe' -ArgumentList $launcherArgs -PassThru -WindowStyle Hidden -RedirectStandardOutput $launchOut -RedirectStandardError $launchErr

$ok = $false
try {
  $fim = (Get-Date).AddSeconds($TimeoutSec)
  $base = "http://127.0.0.1:$Port"
  # Retry com backoff curto (2,4,8,16,30,...) limitado pelo tempo
  # restante do budget TOTAL da espera ($TimeoutSec).
  $espera = 2
  while ((Get-Date) -lt $fim -and -not $ok) {
    if ($proc.HasExited) { throw "launcher saiu rc=$($proc.ExitCode) antes de responder (log em $work\painel-api.log)" }
    $restante = ($fim - (Get-Date)).TotalSeconds
    if ($restante -le 0) { break }
    Start-Sleep -Seconds ([Math]::Min($espera, $restante))
    # /health pode responder antes de o launcher escrever a identidade.
    # Nao conclui a sonda sem conseguir provar de quem e a porta.
    if (Test-Path -LiteralPath $pidFile) {
      try {
        $ident = Get-Content -LiteralPath $pidFile -Raw | ConvertFrom-Json
        $escuta = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
        if ([int]$ident.launcher_pid -eq $proc.Id -and [int]$ident.api_pid -gt 0 -and
            $escuta.Count -gt 0 -and
            @($escuta | Where-Object { $_.OwningProcess -ne [int]$ident.api_pid }).Count -eq 0) {
          $resp = Invoke-WebRequest -Uri "$base/health" -UseBasicParsing -TimeoutSec 5
          if ($resp.StatusCode -eq 200) { $ok = $true }
        }
      } catch { }
    }
    $espera = [Math]::Min($espera * 2, 30)
  }
  if (-not $ok) { throw "API da sonda sem identidade confirmada e /health 200 em $TimeoutSec s pela porta $Port" }

  $r = Invoke-WebRequest -Uri "$base/continuo/medidor-acerto" -UseBasicParsing -TimeoutSec 15
  if ($r.StatusCode -ne 200) { throw "medidor-acerto status=$($r.StatusCode)" }
  $ctype = [string]$r.Headers['Content-Type']
  if ($ctype -notmatch 'application/json') { throw "medidor-acerto Content-Type inesperado (exigido application/json): $ctype" }
  $json = $r.Content | ConvertFrom-Json
  if ($null -eq $json.recortes) { throw "medidor-acerto sem a chave 'recortes': $($r.Content.Substring(0, [Math]::Min(200, $r.Content.Length)))" }
} finally {
  # Se a identidade ainda nao foi escrita, busca somente filhas diretas
  # do launcher que iniciamos e confirma o exe instalado. Nao usa a porta
  # como autorizacao para matar processo, nem encerra por nome.
  try {
    if (-not $proc.HasExited) {
      $filhas = @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $($proc.Id)" -ErrorAction Stop |
        Where-Object { $_.ExecutablePath -eq $pyw })
      foreach ($filha in $filhas) {
        Stop-Process -Id ([int]$filha.ProcessId) -Force -ErrorAction SilentlyContinue
      }
    }
  } finally {
    if (-not $proc.HasExited) { $proc.Kill() }
    Start-Sleep -Seconds 3
  }
  # Logs da sonda para o artefato do dry (upload usa sonda347-*.log).
  $logPainelSrc = Join-Path $work 'painel-api.log'
  foreach ($par in @(@($launchOut, 'sonda347-launcher-out.log'),
                     @($launchErr, 'sonda347-launcher-err.log'),
                     @($logPainelSrc, 'sonda347-painel.log'))) {
    if (Test-Path $par[0]) {
      Copy-Item $par[0] (Join-Path $RepoDir $par[1]) -Force -ErrorAction SilentlyContinue
    }
  }
  if (-not (Test-PortaLivre $Port)) {
    $resto = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
      Select-Object -First 1
    throw "porta $Port segue ocupada apos a sonda (OwningProcess=$($resto.OwningProcess)); nenhum processo alheio foi encerrado"
  }
  if (-not $ok) {
    $logPainel = Join-Path $work 'painel-api.log'
    if (Test-Path $logPainel) { Write-Output '--- painel-api.log (ultimas 60 linhas) ---'; Get-Content $logPainel -Tail 60 }
  }
}

Write-Output ("MEDIDOR_ACEITE_OK: GET /continuo/medidor-acerto -> 200 JSON via launcher do instalador (porta $Port, " + $ctype + ')')
