# v22q (decisao registrada): registra o NewsRuntime 45min como tarefa
# agendada OCULTA no logon do usuario, apontando para o RuntimeRoot da
# producao. Idempotente: regravar atualiza a mesma tarefa. Nao sobe a
# tarefa na instalacao (so no proximo logon) a menos que -StartNow.
# Uso: powershell -File install_news_runtime_task.ps1 -RuntimeRoot <dir> -PythonExe <pythonw.exe>
# Painel 24/7 (o dono 28/11): para o news viver FORA do launcher/runner, use
# -RuntimeRoot <work_root>\news-runtime (o mesmo root do irmao: o launcher ve o
# lock/PID e nao sobe irmao), -NewsDb/-NewsStatus iguais aos do launcher e
# -FontesExtras (FXNewsBias + GDELT Doc, as mesmas fontes do irmao). Reinicia
# sozinho se cair. Nao instala nada sozinho: quem roda e o Driver.
[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$RuntimeRoot,
  [Parameter(Mandatory=$true)][string]$PythonExe,
  [string]$TaskName = 'OmniDayT-NewsRuntime',
  [string]$NewsDb = '',
  [string]$NewsStatus = '',
  [string]$StopFile = '',
  [string]$FfCachePath = '',
  [switch]$FontesExtras,
  [switch]$StartNow
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$service = Join-Path $repo 'scripts\news_runtime_service.py'
if (-not (Test-Path $service)) { throw "servico nao encontrado: $service" }
if (-not (Test-Path $PythonExe)) { throw "python nao encontrado: $PythonExe" }
$windowless = Join-Path (Split-Path -Parent $PythonExe) 'pythonw.exe'
if (-not (Test-Path $windowless)) { throw 'pythonw.exe necessario para tarefa sem console' }
$PythonExe = $windowless
New-Item -ItemType Directory -Force -Path (Join-Path $RuntimeRoot 'news') | Out-Null
$argLine = ('-I -B "{0}" --execute-approved-sources --root "{1}" --include-reviewed-batch-two --include-geopolitics' -f $service, $RuntimeRoot)
# Parada cooperativa: o servico so checa STOP quando recebe --stop-file. Padrao
# <RuntimeRoot>\news\STOP_NEWS (NAO e a sentinela STOP/STOP_DONO/HALT_SISTEMA
# do runner). Criar o arquivo = o servico encerra limpo na proxima fatia de 5 s;
# apagar o arquivo antes de subir de novo (arquivo presente = sai ao iniciar).
if ($StopFile -eq '') { $StopFile = Join-Path $RuntimeRoot 'news\STOP_NEWS' }
$argLine += (' --stop-file "{0}"' -f $StopFile)
if ($NewsDb -ne '') { $argLine += (' --db "{0}"' -f $NewsDb) }
if ($NewsStatus -ne '') { $argLine += (' --status "{0}"' -f $NewsStatus) }
if ($FontesExtras) { $argLine += ' --fontes-extras' }
# Cobertura AUD (opt-in): cache local do ff_calendar (<work-root>\ff-calendar-cache.json).
if ($FfCachePath -ne '') { $argLine += (' --ff-cache-path "{0}"' -f $FfCachePath) }
# Pacote 4 (o dono 28/11): o Agendador nao tem env por task; o wrapper versionado liga
# ODT_TRADING_TIMES_CHECK=1 so neste processo e chama o pythonw:
#   cmd.exe /c ""<wrapper>" "<pythonw>" <args>"
# noticias_final.cmd liga ODT_MACRO_OFICIAL_FETCH e encadeia noticias_trading_times.cmd (pacote 4).
$wrapper = Join-Path $repo 'scripts\boot\noticias_final.cmd'
if (-not (Test-Path $wrapper)) { $wrapper = Join-Path $repo 'scripts\boot\noticias_trading_times.cmd' }
if (-not (Test-Path $wrapper)) { throw "wrapper nao encontrado: $wrapper" }
$argWrapper = ('/c ""{0}" "{1}" {2}"' -f $wrapper, $PythonExe, $argLine)
$action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument $argWrapper `
  -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries -StartWhenAvailable `
  -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
  -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
  -Settings $settings -Description 'Coletor RSS 45min do Omni Day Trade (instancia unica, baixa prioridade).' -Force | Out-Null
if ($StartNow) { Start-ScheduledTask -TaskName $TaskName }
Write-Output ("registrada tarefa oculta " + $TaskName + " (logon; MultipleInstances=IgnoreNew)")
