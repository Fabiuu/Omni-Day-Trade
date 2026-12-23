# omni-reabrir-pos-instalacao.ps1: o setup para a pilha antiga para
# trocar o payload; sem relancar no fim, update bem-sucedido deixava o
# painel fora do ar ate alguem abrir o app na mao. Este helper sobe a
# bandeja instalada (instancia unica no proprio tray) e so retorna
# sucesso quando o painel local responde /health 200. Timeout ou tray
# ausente = exit nonzero, e o instalador falha (fail-closed).
param(
 [Parameter(Mandatory=$true)][string]$InstallDir,
 [int]$TimeoutSec=60,
 [int]$ApiPorta=3100
)
$ErrorActionPreference='Stop'
if($TimeoutSec -le 0){throw 'TimeoutSec deve ser positivo'}
$tray=Join-Path $InstallDir 'app\ops\painel\omni-tray.ps1'
if(-not (Test-Path -LiteralPath $tray)){throw "bandeja instalada ausente: $tray"}

$inicio=Get-Date
$argumentos=('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}" -InstallDir "{1}" -ApiPorta {2}' -f $tray,$InstallDir,$ApiPorta)
Start-Process -FilePath 'powershell.exe' -ArgumentList $argumentos -WindowStyle Hidden | Out-Null

$limite=$inicio.AddSeconds($TimeoutSec)
$url=('http://127.0.0.1:{0}/health' -f $ApiPorta)
while((Get-Date) -lt $limite){
 try{
  $resp=Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2
  if($resp.StatusCode -eq 200){
   $decorrido=[Math]::Round(((Get-Date)-$inicio).TotalSeconds,1)
   Write-Output ("RELAUNCH_OK: painel respondeu /health 200 em {0}s" -f $decorrido)
   exit 0
  }
 }catch{
  # painel ainda subindo; tenta ate o limite
 }
 Start-Sleep -Seconds 1
}
throw ("painel nao respondeu /health 200 em {0}s apos a instalacao" -f $TimeoutSec)
