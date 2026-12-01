# Guard de RAM do harness dos dries (decisao registrada): aviso 92%,
# guard 95% (antes 84/85), amostragem a cada 2 s, por processo.
# Limites configuraveis: parametros -AvisoPct/-GuardPct ou env
# ODT_RAM_AVISO_PCT / ODT_RAM_GUARD_PCT. Sem aceitar guard < aviso.
# Saida em OutDir: ram-samples.jsonl (1 linha por amostra), ram-aviso.flag
# (aviso, so informativo) e ENCERRAR_RUNNER em trial*\work ao cruzar o guard.
# Soak: -SoakWorkRoot <work do continuo> grava HALT_SISTEMA + ENCERRAR_RUNNER ao cruzar o guard.
# Teste controlado: -UsedPercentSimulado 96 -UmaVez (nao toca a RAM real).
# Uso: Start-Job com este arquivo; pare criando OutDir\ram-guard-stop.
param(
 [Parameter(Mandatory=$true)][string]$OutDir,
 [double]$AvisoPct = $(if($env:ODT_RAM_AVISO_PCT){[double]$env:ODT_RAM_AVISO_PCT}else{92}),
 [double]$GuardPct = $(if($env:ODT_RAM_GUARD_PCT){[double]$env:ODT_RAM_GUARD_PCT}else{95}),
 [double]$IntervaloS = 2,
 [string]$SoakWorkRoot = '',
 [double]$UsedPercentSimulado = -1,
 [switch]$UmaVez
)
$ErrorActionPreference='Continue'
if($GuardPct -le $AvisoPct){ throw 'GuardPct deve ser maior que AvisoPct' }
$peak=0; $tick=0; $runnerPids=@()
while(-not(Test-Path ($OutDir+'\ram-guard-stop'))){
 try{
  $os=Get-CimInstance Win32_OperatingSystem
  $used=(1-$os.FreePhysicalMemory/$os.TotalVisibleMemorySize)*100
  if($UsedPercentSimulado -ge 0){ $used=$UsedPercentSimulado }
  $peak=[math]::Max($peak,$used)
  if(($tick % 5) -eq 0){
   $runnerPids=@(Get-CimInstance Win32_Process|Where-Object {$_.CommandLine -and $_.CommandLine.Contains('aceite_1_live_demo')}|ForEach-Object {$_.ProcessId})
   $kids=@(Get-CimInstance Win32_Process|Where-Object {$runnerPids -contains $_.ParentProcessId}|ForEach-Object {$_.ProcessId})
   $runnerPids=@($runnerPids+$kids)
  }
  $procs=@(Get-Process -ErrorAction SilentlyContinue)
  $chrome=@($procs|Where-Object {$_.ProcessName -like 'chrome*'})
  $runner=@($procs|Where-Object {$runnerPids -contains $_.Id}|ForEach-Object {@{pid=$_.Id;ws_mb=[math]::Round($_.WorkingSet64/1MB,1)}})
  $top=@($procs|Sort-Object WorkingSet64 -Descending|Select-Object -First 6|ForEach-Object {@{pid=$_.Id;nome=$_.ProcessName;ws_mb=[math]::Round($_.WorkingSet64/1MB,1)}})
  @{at=(Get-Date -Format o);used_percent=$used;peak_percent=$peak;aviso_pct=$AvisoPct;guard_pct=$GuardPct;
    runner=$runner;chrome_n=$chrome.Count;chrome_ws_mb=[math]::Round((($chrome|Measure-Object WorkingSet64 -Sum).Sum)/1MB,1);top=$top}|ConvertTo-Json -Compress -Depth 4|Add-Content ($OutDir+'\ram-samples.jsonl')
  if($used -ge $AvisoPct){ [IO.File]::WriteAllText(($OutDir+'\ram-aviso.flag'),(Get-Date -Format o)) }
  if($used -ge $GuardPct){
   # Soak continuo (decisao registrada): no work-root do soak grava
   # HALT_SISTEMA (parada automatica; o launcher nao relanca episodio) e
   # depois ENCERRAR_RUNNER (encerramento gracioso). Sem kill, sem apagar.
   if($SoakWorkRoot -and (Test-Path $SoakWorkRoot)){
    $halt=$SoakWorkRoot+'\HALT_SISTEMA'
    if(-not(Test-Path $halt)){[IO.File]::WriteAllText($halt,(@{motivo=('ram_ge'+$GuardPct+'_guard');origem='driver_ram_guard';at=(Get-Date -Format o)}|ConvertTo-Json -Compress))}
    [IO.File]::WriteAllText(($SoakWorkRoot+'\ENCERRAR_RUNNER'),(@{motivo=('ram_ge'+$GuardPct+'_guard');origem='driver_ram_guard';at=(Get-Date -Format o)}|ConvertTo-Json -Compress))
   }
   Get-ChildItem $OutDir -Directory -Filter 'trial*'|ForEach-Object {$w=$_.FullName+'\work';if(Test-Path $w){[IO.File]::WriteAllText(($w+'\ENCERRAR_RUNNER'),(@{motivo=('ram_ge'+$GuardPct+'_guard');origem='driver_ram_guard';at=(Get-Date -Format o)}|ConvertTo-Json -Compress))}}
  }
 }catch{}
 $tick++
 if($UmaVez){ break }
 Start-Sleep -Milliseconds ([int]($IntervaloS*1000))
}
