# v22x37zz28s (decisao registrada): SO SCRIPT, nao executado por agente.
# Cria a tarefa agendada que sobe o launcher continuo DEMO apos queda/reinicio.
# NAO contem PIN: o launcher le o blob DPAPI (CurrentUser) do usuario da tarefa.
# Falha ao ler o blob = o launcher nao sobe (revisao manual), sem outro caminho.
# Nao reinicia em falha (queda repetida nao vira laco). Uma instancia so.
# O gate DEMO-only do launcher continua obrigatorio; REAL segue exigindo clique.
param(
  [Parameter(Mandatory=$true)][string]$Python,
  [Parameter(Mandatory=$true)][string]$LauncherRoot,
  [Parameter(Mandatory=$true)][string]$RunnerRoot,
  [Parameter(Mandatory=$true)][string]$RunnerCommit,
  [Parameter(Mandatory=$true)][string]$WorkRoot,
  [Parameter(Mandatory=$true)][string]$DbPath,
  [Parameter(Mandatory=$true)][string]$Evidence,
  [Parameter(Mandatory=$true)][string]$BlobPin,
  [string]$ArgsExtra = '',   # so nao secretos (--service, --username, --llm-service, --llm-username)
  [string]$NomeTarefa = 'OmniDemoContinuo',
  [ValidateSet('Logon','Boot')][string]$Gatilho = 'Logon',
  [int]$AtrasoSegundos = 60
)
$ErrorActionPreference = 'Stop'
$args_launcher = "-I -B scripts\launcher_demo_continuo.py --runner-root `"$RunnerRoot`" --runner-commit $RunnerCommit --work-root `"$WorkRoot`" --db-path `"$DbPath`" --evidence `"$Evidence`" --pin-dpapi `"$BlobPin`" $ArgsExtra"
$acao = New-ScheduledTaskAction -Execute $Python -Argument $args_launcher -WorkingDirectory $LauncherRoot
if ($Gatilho -eq 'Boot') { $gat = New-ScheduledTaskTrigger -AtStartup } else { $gat = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME }
$gat.Delay = "PT$($AtrasoSegundos)S"
$cfg = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -RestartCount 0 -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero)
# Principal = usuario atual, sem elevacao: DPAPI CurrentUser precisa do mesmo perfil que criou o blob.
$princ = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $NomeTarefa -Action $acao -Trigger $gat -Settings $cfg -Principal $princ | Out-Null
Write-Output "tarefa $NomeTarefa criada (gatilho $Gatilho)"
