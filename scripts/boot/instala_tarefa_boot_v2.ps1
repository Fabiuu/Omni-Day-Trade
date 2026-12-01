# v22x37zz28z (decisao registrada): tarefa de LOGON, sem admin e sem senha (opcao 1).
# SO SCRIPT. Nao executado por agente. Quem roda: dono, local, no HOST-LOCAL,
# na propria conta (nao pede elevacao: tarefa do proprio usuario, Limited).
# - UM gatilho: AtLogOn do usuario (com atraso). Sem AtStartup.
# - Principal = o mesmo usuario do blob DPAPI (CurrentUser), LogonType
#   Interactive, RunLevel Limited. Nenhuma senha, nenhuma credencial.
# - MultipleInstances IgnoreNew (uma instancia so), RestartCount 0 (sem laco),
#   sem limite de tempo.
# - PIN so pelo blob (--pin-dpapi). Blob ausente/ilegivel = o launcher nao
#   sobe (fail-closed, revisao manual). DEMO-only do launcher inalterado;
#   REAL so por clique.
# - O script RECUSA se Winlogon tiver AutoAdminLogon=1 ou DefaultPassword
#   (nao liga nem convive com autologon configurado) e nunca grava isso.
# - Use -Simula antes: valida e imprime o plano, sem registrar.
# Rollback: Unregister-ScheduledTask -TaskName <nome> -Confirm:$false
param(
  [Parameter(Mandatory=$true)][string]$Python,
  [Parameter(Mandatory=$true)][string]$LauncherRoot,
  [Parameter(Mandatory=$true)][string]$RunnerRoot,
  [Parameter(Mandatory=$true)][string]$RunnerCommit,
  [Parameter(Mandatory=$true)][string]$WorkRoot,
  [Parameter(Mandatory=$true)][string]$DbPath,
  [string]$Evidence = '',
  [Parameter(Mandatory=$true)][string]$BlobPin,
  [string]$Usuario = ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name),
  [string]$ArgsExtra = '',   # so nao secretos (--service, --username, --llm-service, --llm-username)
  [string]$NomeTarefa = 'OmniDemoContinuo',
  [int]$AtrasoSegundos = 60,
  [switch]$Substituir,
  [switch]$Simula
)
$ErrorActionPreference = 'Stop'

# Guardas fail-closed
if ($ArgsExtra -match '(?i)(--pin(\s|=)|pin=|password|senha|token|apikey|api-key)') {
  throw 'ArgsExtra nao pode carregar segredo (pin/senha/token/chave)'
}
foreach ($p in @($Python, $LauncherRoot, $RunnerRoot, $WorkRoot)) {
  if (-not (Test-Path -LiteralPath $p)) { throw "caminho ausente: $p" }
}
if (-not (Test-Path -LiteralPath $BlobPin -PathType Leaf)) { throw 'blob DPAPI ausente (nada a subir sem o blob)' }
if ((Get-Item -LiteralPath $BlobPin).Length -le 0) { throw 'blob DPAPI vazio' }
if ($RunnerCommit -notmatch '^[0-9a-f]{40}$') { throw 'RunnerCommit precisa ter 40 hex' }
# Autologon: so EXISTENCIA/flag; o valor de DefaultPassword NUNCA e lido nem impresso.
$wk = Get-Item 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon' -ErrorAction SilentlyContinue
if ($wk) {
  $nomes = $wk.GetValueNames()
  if (($nomes -contains 'DefaultPassword') -or ($wk.GetValue('AutoAdminLogon') -eq '1')) {
    throw 'autologon detectado no Winlogon: recusado (esta tarefa nao liga nem convive com autologon)'
  }
}
$existente = Get-ScheduledTask -TaskName $NomeTarefa -ErrorAction SilentlyContinue

# o dono 28/11: sem -Evidence o launcher calcula o caminho (caminho_evidencia).
$evArg = ''
if ($Evidence -ne '') { $evArg = ('--evidence "{0}"' -f $Evidence) }
$args_launcher = "-I -B scripts\launcher_demo_continuo.py --runner-root `"$RunnerRoot`" --runner-commit $RunnerCommit --work-root `"$WorkRoot`" --db-path `"$DbPath`" $evArg --pin-dpapi `"$BlobPin`" $ArgsExtra"
# Pacote 4 (o dono 28/11): o Agendador nao tem env por task, entao a acao chama o wrapper
# versionado, que liga ODT_ANTI_OVERFIT=1 so neste processo e chama o launcher:
#   cmd.exe /c ""<wrapper>" "<python>" <args do launcher>"
$wrapper = Join-Path $LauncherRoot 'scripts\boot\motor_anti_overfit.cmd'
if (-not (Test-Path -LiteralPath $wrapper -PathType Leaf)) { throw "wrapper ausente: $wrapper" }
$args_wrapper = ('/c ""{0}" "{1}" {2}"' -f $wrapper, $Python, $args_launcher)
$acao = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument $args_wrapper -WorkingDirectory $LauncherRoot
$gLogon = New-ScheduledTaskTrigger -AtLogOn -User $Usuario
$gLogon.Delay = "PT$($AtrasoSegundos)S"
$cfg = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -RestartCount 0 -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero)

Write-Output "plano: tarefa=$NomeTarefa usuario=$Usuario gatilho=AtLogOn atraso=${AtrasoSegundos}s RunLevel=Limited LogonType=Interactive (sem senha)"
Write-Output "launcher: $LauncherRoot (runner $RunnerCommit)"
if ($existente) { Write-Output "INFO tarefa $NomeTarefa ja existe (registrar exige -Substituir)" }
if ($Simula) { Write-Output 'SIMULA: nada registrado'; return }
if ($existente -and -not $Substituir) { throw "tarefa $NomeTarefa ja existe (use -Substituir)" }

if ($existente) { Unregister-ScheduledTask -TaskName $NomeTarefa -Confirm:$false }
$princ = New-ScheduledTaskPrincipal -UserId $Usuario -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $NomeTarefa -Action $acao -Trigger $gLogon -Settings $cfg -Principal $princ | Out-Null
Write-Output "tarefa $NomeTarefa criada (AtLogOn, Interactive, sem senha). Rode verifica_boot.ps1."
