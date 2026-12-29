# omni-reabrir-pos-instalacao.ps1: o setup para a pilha antiga para
# trocar o payload; sem relancar no fim, update bem-sucedido deixava o
# painel fora do ar ate alguem abrir o app na mao.
#
# Relancamento pela tarefa oficial OmniAppStart (bug do relaunch
# direto): instancia subida direto pelo instalador ficava sem dado e
# morria em silencio, enquanto a mesma pilha subida pela tarefa
# oficial operava em segundos. Entao a ordem e:
#   1. tarefa OmniAppStart existe -> schtasks /Run nela (nunca direto);
#   2. tarefa ausente (instalacao nova/CI) ou /Run recusado ->
#      fallback direto na bandeja instalada, sempre com log;
#   3. tarefa disparada mas painel sem /health 200 no limite -> erro
#      (fail-closed), SEM subir segunda instancia por fora da tarefa.
# So retorna sucesso quando o painel local responde /health 200.
# Timeout ou bandeja ausente = exit nonzero, e o instalador falha.
param(
 [Parameter(Mandatory=$true)][string]$InstallDir,
 [int]$TimeoutSec=60,
 [int]$ApiPorta=3100,
 [string]$TarefaApp='OmniAppStart'
)
$ErrorActionPreference='Stop'
if($TimeoutSec -le 0){throw 'TimeoutSec deve ser positivo'}
if($TarefaApp -notmatch '^[A-Za-z0-9_.-]+$'){throw 'TarefaApp invalida'}
$tray=Join-Path $InstallDir 'app\ops\painel\omni-tray.ps1'
if(-not (Test-Path -LiteralPath $tray)){throw "bandeja instalada ausente: $tray"}

$inicio=Get-Date
$work=Join-Path $InstallDir 'work'
New-Item -ItemType Directory -Force $work | Out-Null
$logRelancamento=Join-Path $work 'reabrir-pos-instalacao.log'
function Log-Relancamento([string]$Mensagem){
 $linha=('{0} {1}' -f (Get-Date -Format 'yyyy-MM-ddTHH:mm:ss'),$Mensagem)
 Add-Content -LiteralPath $logRelancamento -Value $linha -Encoding ASCII
 Write-Output $linha
}
function Invoke-Schtasks([string[]]$Argumentos){
 # Start-Process com redirect: rc limpo sem NativeCommandError do
 # stderr localizado do schtasks e sem herdar handles do setup.
 $out=Join-Path $work 'reabrir-schtasks.out.log'
 $err=Join-Path $work 'reabrir-schtasks.err.log'
 $p=Start-Process -FilePath 'schtasks.exe' -ArgumentList $Argumentos `
   -WindowStyle Hidden -Wait -PassThru `
   -RedirectStandardOutput $out -RedirectStandardError $err
 return $p.ExitCode
}

$via=''
$rcQuery=Invoke-Schtasks @('/Query','/TN',$TarefaApp)
if($rcQuery -eq 0){
 $rcRun=Invoke-Schtasks @('/Run','/TN',$TarefaApp)
 if($rcRun -eq 0){
  $via='tarefa'
  Log-Relancamento ("RELAUNCH_VIA_TAREFA: schtasks /Run /TN {0} aceito" -f $TarefaApp)
 }else{
  Log-Relancamento ("RELAUNCH_FALLBACK_DIRETO: schtasks /Run /TN {0} rc={1}" -f $TarefaApp,$rcRun)
 }
}else{
 Log-Relancamento ("RELAUNCH_FALLBACK_DIRETO: tarefa {0} ausente (query rc={1})" -f $TarefaApp,$rcQuery)
}

if($via -ne 'tarefa'){
 $via='direto'
 $argumentos=('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}" -InstallDir "{1}" -ApiPorta {2}' -f $tray,$InstallDir,$ApiPorta)
 # Destacado de verdade: sem redirecionar, a bandeja (processo de vida
 # longa) herda os handles de stdout/stderr do setup/CI e o step fica
 # preso esperando o EOF do pipe mesmo com setup e helper encerrados
 # (windows dry travou ~28min no step de install). Redirect para arquivo
 # em work/ corta a heranca; o helper segue limitado pelo TimeoutSec.
 $saida=Join-Path $work 'reabrir-tray.out.log'
 $erro=Join-Path $work 'reabrir-tray.err.log'
 Start-Process -FilePath 'powershell.exe' -ArgumentList $argumentos -WindowStyle Hidden -RedirectStandardOutput $saida -RedirectStandardError $erro | Out-Null
}

$limite=$inicio.AddSeconds($TimeoutSec)
$url=('http://127.0.0.1:{0}/health' -f $ApiPorta)
while((Get-Date) -lt $limite){
 try{
  $resp=Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2
  if($resp.StatusCode -eq 200){
   $decorrido=[Math]::Round(((Get-Date)-$inicio).TotalSeconds,1)
   Log-Relancamento ("RELAUNCH_OK via={0}: painel respondeu /health 200 em {1}s" -f $via,$decorrido)
   exit 0
  }
 }catch{
  # painel ainda subindo; tenta ate o limite
 }
 Start-Sleep -Seconds 1
}
Log-Relancamento ("RELAUNCH_FALHA via={0}: painel nao respondeu /health 200 em {1}s" -f $via,$TimeoutSec)
throw ("painel nao respondeu /health 200 em {0}s apos a instalacao (via={1})" -f $TimeoutSec,$via)
