# omni-backup-task.ps1 (v22x37u): registra a tarefa agendada DIARIA do
# backup do Omni (12:30, prioridade baixa, roda assim que possivel se o
# horario for perdido). Sem admin: tarefa do usuario atual.
param(
 [Parameter(Mandatory=$true)][string]$InstallDir,
 [string]$DriveDir = '',
 [string]$Hora = '12:30',
 [switch]$Horario,
 [switch]$Rotacao24h7d,
 [int]$TetoMb = 0,
 [int]$MargemMb = 0,
 [switch]$Remover
)
$ErrorActionPreference='Stop'
# pacote 7 (ordem do usuario 30/11): tarefa em pasta PROPRIA do Agendador
# (\OmniDayTrade\) e nome unico desta instalacao (hash curto da pasta de
# instalacao), para nunca colidir com tarefas antigas de outra pasta. A lista
# do que ESTE instalador criou fica em work\tarefas-instaladas.json; o
# desinstalador (-Remover) tira SO o que esta na lista, nunca por nome generico.
$pasta='\OmniDayTrade\'
$sha=[System.Security.Cryptography.SHA1]::Create()
$bytes=[System.Text.Encoding]::UTF8.GetBytes($InstallDir.TrimEnd('\').ToLowerInvariant())
$idInst=(($sha.ComputeHash($bytes) | ForEach-Object { $_.ToString('x2') }) -join '').Substring(0,8)
$base='BackupDiario'
# o horario e uma tarefa SEPARADA (nao sobrescreve a diaria).
if($Horario){$base='BackupHorario'}
$nome=('{0}-{1}' -f $base,$idInst)
$lista=Join-Path (Join-Path $InstallDir 'work') 'tarefas-instaladas.json'
if($Remover){
 if(Test-Path -LiteralPath $lista){
  # PS 5.1 entrega o array do ConvertFrom-Json como UM objeto: achata (2 niveis)
  $bruto=Get-Content -Raw -LiteralPath $lista | ConvertFrom-Json
  $itens=@(); foreach($g in @($bruto)){ foreach($x in @($g)){ $itens+=$x } }
  foreach($t in $itens){
   if($t.path -and $t.name){
    Unregister-ScheduledTask -TaskPath $t.path -TaskName $t.name -Confirm:$false -ErrorAction SilentlyContinue
   }
  }
  [System.IO.File]::Delete($lista)
 }
 # rede de seguranca: so tarefas da pasta propria COM o hash desta instalacao
 Get-ScheduledTask -TaskPath $pasta -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -like ('*-' + $idInst) } | ForEach-Object {
  Unregister-ScheduledTask -TaskPath $_.TaskPath -TaskName $_.TaskName -Confirm:$false -ErrorAction SilentlyContinue
 }
 return
}
$work=Join-Path $InstallDir 'work'
# bug 11: destino padrao FORA do work (irma da pasta work). Dentro do work o
# runner recusa (apagar/corromper o work levaria o backup junto) e o backup
# nunca roda nem registra estado.
if(-not $DriveDir){$DriveDir=Join-Path $InstallDir 'backup-drive'}
# v22x37x: a pasta de destino precisa existir (run_backup recusa inexistente)
if(-not (Test-Path -LiteralPath $DriveDir)){New-Item -ItemType Directory -Force -Path $DriveDir | Out-Null}
$py=Join-Path $InstallDir 'python\python.exe'
# o dono: backup HORARIO so com -Horario (marca propria por hora UTC).
# Padrao = diario (retencao so em relatorio: horario acumularia arquivos).
$extra=''
if($Horario){$extra=' --horario'}
# teto de armazenamento e margem de disco: so SUSPENDEM novos backups
# (backup_espaco), nunca apagam nada.
if($TetoMb -gt 0){$extra+=(' --teto-mb {0}' -f $TetoMb)}
if($MargemMb -gt 0){$extra+=(' --margem-mb {0}' -f $MargemMb)}
# rotacao 24 horarias + 7 diarias (ODT_ROTACAO_24H_7D via argumento da linha da task)
if($Rotacao24h7d){$extra+=' --rotacao-24h7d'}
$args=('scripts\run_backup_daily.py --root "{0}" --drive-dir "{1}" --work-root "{2}" --once{3}' -f $work,$DriveDir,$work,$extra)
$acao=New-ScheduledTaskAction -Execute $py -Argument $args -WorkingDirectory (Join-Path $InstallDir 'app')
if(-not $Horario){$gatilho=New-ScheduledTaskTrigger -Daily -At $Hora}
else{$gatilho=New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 3650)}
$cfg=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
 -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 2) -Priority 7
# bug 11: poda de orfas da MESMA pasta. Instalacao apagada sem
# desinstalar deixa a tarefa dela disparando para sempre contra um
# executavel que nao existe (falha horaria eterna, sem backup).
# So sai tarefa BackupDiario-*/BackupHorario-* da pasta propria, que
# nao seja a desta instalacao e cujas acoes apontem todas para
# caminho absoluto local inexistente. Executavel presente, caminho
# relativo ou tarefa de outra pasta: nao toca.
Get-ScheduledTask -TaskPath $pasta -ErrorAction SilentlyContinue |
 Where-Object { $_.TaskName -match '^Backup(Diario|Horario)-' -and $_.TaskName -ne $nome } |
 ForEach-Object {
  $acoes=@($_.Actions)
  $orfa=$acoes.Count -gt 0
  foreach($a in $acoes){
   $exe=[string]$a.Execute
   # unidade ausente (removivel desplugada) nao prova orfa: mantem
   if($exe -notmatch '^[A-Za-z]:\\' -or -not (Test-Path -LiteralPath ([IO.Path]::GetPathRoot($exe))) -or (Test-Path -LiteralPath $exe)){$orfa=$false}
  }
  if($orfa){
   Unregister-ScheduledTask -TaskPath $_.TaskPath -TaskName $_.TaskName -Confirm:$false -ErrorAction SilentlyContinue
  }
 }
Register-ScheduledTask -TaskPath $pasta -TaskName $nome -Action $acao -Trigger $gatilho -Settings $cfg `
 -Description $(if($Horario){'Backup horario cifrado do Omni (teto de espaco, rotacao 24 horarias + 7 diarias)'}else{'Backup diario cifrado do Omni (rotacao 7 diarios + 4 semanais)'}) -Force | Out-Null
# grava (sem duplicar) o que foi criado, para o desinstalador
$atual=@()
if(Test-Path -LiteralPath $lista){foreach($g in @(Get-Content -Raw -LiteralPath $lista | ConvertFrom-Json)){foreach($t in @($g)){$atual+=$t}}}
if(-not ($atual | Where-Object { $_.path -eq $pasta -and $_.name -eq $nome })){
 $atual+=[pscustomobject]@{path=$pasta;name=$nome}
}
New-Item -ItemType Directory -Force -Path (Split-Path $lista) | Out-Null
ConvertTo-Json -InputObject @($atual) | Set-Content -LiteralPath $lista -Encoding UTF8
