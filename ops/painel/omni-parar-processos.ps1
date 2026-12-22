# omni-parar-processos.ps1 (pacote 7): antes da desinstalacao, encerra SO os
# processos presos a esta instalacao (executavel dentro da pasta de instalacao
# ou linha de comando apontando para ela), para o desinstalador conseguir
# apagar as pastas (erro 145 = pasta nao vazia/arquivo em uso). Nunca encerra o
# proprio desinstalador, nem este script, nem processos de fora da pasta.
param(
 [Parameter(Mandatory=$true)][string]$InstallDir
)
$ErrorActionPreference='Continue'
$alvo=$InstallDir.TrimEnd('\')
$prefixo=$alvo+'\'
$cmp=[System.StringComparison]::OrdinalIgnoreCase
# Bug 12: uma varredura so nao basta - filho gerado entre a varredura e
# o encerramento (supervisor respawnando runner/relay/painel) sobrevivia
# ao setup e a pilha antiga coexistia com a nova. Re-varre ate nao
# restar processo da instalacao (teto de tentativas); bandeja primeiro
# para nao gerar filho novo durante a parada.
for($tentativa=0;$tentativa -lt 10;$tentativa++){
 $lista=@(Get-CimInstance Win32_Process | Where-Object {
  $_.ProcessId -ne $PID -and $_.Name -notlike 'unins*' -and (
   ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefixo,$cmp)) -or
   ($_.CommandLine -and $_.CommandLine.IndexOf($prefixo,$cmp) -ge 0 -and
    @('powershell.exe','pythonw.exe','python.exe') -contains $_.Name))
 })
 if($lista.Count -eq 0){break}
 foreach($pr in @($lista | Where-Object {$_.CommandLine -like '*omni-tray.ps1*'})){
  Stop-Process -Id $pr.ProcessId -Force -ErrorAction SilentlyContinue
 }
 foreach($pr in $lista){
  Stop-Process -Id $pr.ProcessId -Force -ErrorAction SilentlyContinue
 }
 Start-Sleep -Seconds 1
}
