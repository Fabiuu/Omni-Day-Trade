# v22x37zz28z: verificacao SOMENTE LEITURA da tarefa de boot (opcao 1: Logon, sem senha, sem admin).
# Nao registra, nao altera, nao le o blob (so existencia/tamanho), nao
# imprime PIN nem senha. Saida: PASS/FAIL por item; exit 1 se algum FAIL.
# Uso: .\verifica_boot.ps1 -Usuario DOMINIO\usuario -BlobPin C:\...\blob
#      [-PosReinicio]  (confere tambem 1 launcher vivo e uptime)
param(
  [Parameter(Mandatory=$true)][string]$Usuario,
  [Parameter(Mandatory=$true)][string]$BlobPin,
  [string]$NomeTarefa = 'OmniDemoContinuo',
  [string]$LogLauncher = '',
  [string[]]$IgnorarTarefas = @(),   # allowlist explicita (so por parametro)
  [switch]$PosReinicio
)
$ErrorActionPreference = 'Stop'
$falhas = 0
function Item($ok, $nome, $det) {
  if ($ok) { Write-Output "PASS $nome $det" } else { Write-Output "FAIL $nome $det"; $script:falhas++ }
}
$todas = @(Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -like 'Omni*' })
$hab = @($todas | Where-Object { $_.State -ne 'Disabled' })
$des = @($todas | Where-Object { $_.State -eq 'Disabled' })
function TemAutostart($tk) {
  foreach ($g in @($tk.Triggers)) {
    $n = $g.CimClass.CimClassName
    if ($n -eq 'MSFT_TaskLogonTrigger' -or $n -eq 'MSFT_TaskBootTrigger') { return $true }
  }
  return $false
}
function InvocaRobo($tk) {
  foreach ($ac in @($tk.Actions)) {
    if (("" + $ac.Execute + " " + $ac.Arguments) -match 'launcher_demo_continuo\.py') { return $true }
  }
  return $false
}
# Autostart "do robo" = habilitada + gatilho Logon/Boot + acao que invoca
# launcher_demo_continuo.py. Autostart que NAO invoca o launcher (ex.: coletor
# publico) e so INFO por nome (alerta visivel, sem FAIL); -IgnorarTarefas
# silencia nomes explicitos. Gate/teste sem gatilho Logon/Boot: so contagem.
$robo = @($hab | Where-Object { (TemAutostart $_) -and (InvocaRobo $_) })
$outrosAuto = @($hab | Where-Object { (TemAutostart $_) -and -not (InvocaRobo $_) -and ($IgnorarTarefas -notcontains $_.TaskName) })
$semAuto = @($hab | Where-Object { -not (TemAutostart $_) })
Item ($robo.Count -le 1) 'no_maximo_um_autostart_do_robo' ("robo=" + $robo.Count + " nomes=" + (($robo | ForEach-Object { $_.TaskName }) -join ','))
Item ($robo.Count -ge 1) 'existe_autostart_do_robo' ''
foreach ($x in $outrosAuto) { Write-Output ("INFO ALERTA autostart_que_nao_invoca_launcher=" + $x.TaskName) }
$gateRobo = @($semAuto | Where-Object { InvocaRobo $_ })
Write-Output ("INFO habilitadas_sem_autostart=" + $semAuto.Count + " (invocam launcher sem autostart: " + $gateRobo.Count + ")")
if ($des.Count -gt 0) { Write-Output ("INFO desabilitadas_legadas=" + (($des | ForEach-Object { $_.TaskName }) -join ',')) }
$t = Get-ScheduledTask -TaskName $NomeTarefa -ErrorAction SilentlyContinue
Item ($null -ne $t) 'tarefa_existe' $NomeTarefa
if ($t) {
  Item ($t.Principal.UserId -ieq $Usuario) 'principal_usuario' $t.Principal.UserId
  Item ($t.Principal.LogonType -eq 'Interactive') 'logon_type_interactive_sem_senha' ([string]$t.Principal.LogonType)
  Item ($t.Principal.RunLevel -eq 'Limited') 'run_level_limited' ([string]$t.Principal.RunLevel)
  $cls = @($t.Triggers | ForEach-Object { $_.CimClass.CimClassName })
  Item ($cls.Count -eq 1 -and $cls[0] -eq 'MSFT_TaskLogonTrigger') 'so_gatilho_logon' ($cls -join ',')
  Item ($t.Settings.MultipleInstances -eq 'IgnoreNew') 'uma_instancia' ([string]$t.Settings.MultipleInstances)
  Item ($t.Settings.RestartCount -eq 0) 'sem_restart_em_falha' ([string]$t.Settings.RestartCount)
  Item ($t.Settings.Enabled -eq $true) 'habilitada' ([string]$t.Settings.Enabled)
  $a = $t.Actions[0]
  $cmd = ($a.Execute + ' ' + $a.Arguments)
  Item ($a.Arguments -match '--pin-dpapi') 'usa_blob_dpapi' ''
  Item (-not ($a.Arguments -match '(?i)(--pin(\s|=)|pin=|password|senha|token)')) 'sem_segredo_no_argv' ''
  Item ($a.Arguments -match 'launcher_demo_continuo\.py') 'launcher_correto' ''
  $h = [System.Security.Cryptography.SHA256]::Create()
  $hash = ($h.ComputeHash([Text.Encoding]::UTF8.GetBytes($cmd)) | ForEach-Object { $_.ToString('x2') }) -join ''
  Write-Output "INFO sha256_linha_de_comando=$hash"
}
# Autologon: so existencia/flag; o valor de DefaultPassword NUNCA e lido nem impresso.
$wk = Get-Item 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon' -ErrorAction SilentlyContinue
$auto = $false
if ($wk) { $auto = (($wk.GetValueNames() -contains 'DefaultPassword') -or ($wk.GetValue('AutoAdminLogon') -eq '1')) }
Item (-not $auto) 'sem_autologon' ''
$bl = Get-Item -LiteralPath $BlobPin -ErrorAction SilentlyContinue
Item ($bl -and $bl.Length -gt 0) 'blob_existe_nao_vazio' ''
if ($PosReinicio) {
  $up = (Get-Date) - (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
  Write-Output ("INFO uptime_min=" + [int]$up.TotalMinutes)
  $proc = @(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'launcher_demo_continuo\.py' })
  Item ($proc.Count -le 1) 'no_maximo_um_launcher' ("processos=" + $proc.Count)
  if ($proc.Count -eq 1) {
    Item $true 'launcher_vivo' ''
  } else {
    # Fail-closed legitimo: launcher parou por evidencia ausente, com razao no
    # log e 0 ordens. Sem log informado = nao da pra provar = FAIL.
    $ok = $false
    if ($LogLauncher -and (Test-Path -LiteralPath $LogLauncher -PathType Leaf)) {
      $txt = Get-Content -LiteralPath $LogLauncher -Raw
      $razao = ($txt -match 'gate_evidencia') -or ($txt -match 'evidencia_ausente')
      $ordens = ($txt -match '"orders_sent":\s*[1-9]')
      $ok = ($razao -and -not $ordens)
    }
    Item $ok 'parou_fail_closed_sem_ordens' 'exige -LogLauncher com gate_evidencia/evidencia_ausente e 0 ordens'
  }
  $sessoes = @(query user 2>$null)
  Write-Output ("INFO sessoes_interativas=" + [Math]::Max(0, $sessoes.Count - 1))
}
if ($falhas -gt 0) { Write-Output "RESULTADO: $falhas FAIL"; exit 1 }
Write-Output 'RESULTADO: tudo PASS'
