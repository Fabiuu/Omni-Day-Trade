# Painel de saude 24/7 (o dono 28/11): registra a API SOMENTE-LEITURA do painel
# (engine.api.painel_readonly_main, serve o painel estatico + /saude) como
# tarefa agendada OCULTA no logon, independente do launcher/runner. Assim a
# saude continua de pe com o mercado fechado e mostra fonte caindo.
# Nao abre porta nova por conta propria: -Porta e OBRIGATORIA (o Driver escolhe
# a que ja esta liberada); bind sempre 127.0.0.1 (o app recusa outro host).
# Nao instala sozinho: quem roda e o Driver, depois do DRY. Idempotente.
# Somente leitura: sem OMNIDAYT_DEMO_STOP_BRIDGE, sem rotas de controle.
# Uso: powershell -File instala_tarefa_painel.ps1 -RepoDir <dir> -PythonExe <python.exe>
#        -WorkRoot <work_root> -Db <sqlite> -Porta <n> [-EstaticoDir <dir>]
#        [-WatchdogJson <arquivo>] [-StartNow]
[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$RepoDir,
  [Parameter(Mandatory=$true)][string]$PythonExe,
  [Parameter(Mandatory=$true)][string]$WorkRoot,
  [Parameter(Mandatory=$true)][string]$Db,
  [Parameter(Mandatory=$true)][int]$Porta,
  [string]$EstaticoDir = '',
  [string]$WatchdogJson = '',
  [string]$TaskName = 'OmniDayT-PainelSaude',
  [switch]$StartNow
)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path (Join-Path $RepoDir 'engine\api\painel_readonly_main.py'))) { throw "RepoDir sem painel_readonly_main: $RepoDir" }
if (-not (Test-Path $PythonExe)) { throw "python nao encontrado: $PythonExe" }
$windowless = Join-Path (Split-Path -Parent $PythonExe) 'pythonw.exe'
if (-not (Test-Path $windowless)) { throw 'pythonw.exe necessario para tarefa sem console' }
if ($Porta -lt 1024 -or $Porta -gt 65535) { throw 'Porta fora de 1024-65535' }
New-Item -ItemType Directory -Force -Path $WorkRoot | Out-Null
# Variaveis de ambiente via .cmd dentro do work_root (a tarefa nao as define).
$cmdPath = Join-Path $WorkRoot 'painel-saude-24x7.cmd'
$linhas = @('@echo off',
  ('set "OMNIDAYT_DB={0}"' -f $Db),
  ('set "OMNIDAYT_FOREX_ROOT={0}"' -f $WorkRoot))
if ($EstaticoDir -ne '') { $linhas += ('set "OMNIDAYT_PAINEL_ESTATICO_DIR={0}"' -f $EstaticoDir) }
if ($WatchdogJson -ne '') { $linhas += ('set "ODT_NETWORK_WATCHDOG_JSON={0}"' -f $WatchdogJson) }
# assistente 30/11: linhas de saude proprias por fonte (somente leitura).
$linhas += 'set "ODT_SAUDE_LINHAS=1"'
$linhas += ('cd /d "{0}"' -f $RepoDir)
$linhas += ('"{0}" -B -m engine.api.painel_readonly_main --host 127.0.0.1 --port {1}' -f $windowless, $Porta)
Set-Content -Path $cmdPath -Value $linhas -Encoding ASCII
$action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument ('/c "{0}"' -f $cmdPath) -WorkingDirectory $RepoDir
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries -StartWhenAvailable `
  -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
  -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
  -Settings $settings -Description 'Painel de saude do Omni Day Trade 24/7 (somente leitura, 127.0.0.1).' -Force | Out-Null
if ($StartNow) { Start-ScheduledTask -TaskName $TaskName }
Write-Output ("registrada tarefa oculta " + $TaskName + " (logon; porta " + $Porta + "; somente leitura)")
