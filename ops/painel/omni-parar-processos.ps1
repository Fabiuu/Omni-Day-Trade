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
$lista=@(Get-CimInstance Win32_Process | Where-Object {
 $_.ProcessId -ne $PID -and $_.Name -notlike 'unins*' -and (
  ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefixo,$cmp)) -or
  ($_.CommandLine -and $_.CommandLine.IndexOf($prefixo,$cmp) -ge 0 -and
   @('powershell.exe','pythonw.exe','python.exe') -contains $_.Name))
})
foreach($pr in $lista){
 Stop-Process -Id $pr.ProcessId -Force -ErrorAction SilentlyContinue
}
Start-Sleep -Seconds 2
