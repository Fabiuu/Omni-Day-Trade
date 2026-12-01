# controlador do ensaio 2 (gate Tokei, decisão registrada + Driver 00:43 +
# correcoes t2b do Driver). UM cenario por execucao, DOIS modos:
#   ao_vivo:   runner real com --symbols frxEURUSD --tokei-fixture-json
#              (fixture High na borda da janela LIDA DO CONFIG), STOP
#              gracioso (arquivo STOP), arvore com CreationDate do venv
#              EXCLUSIVO de teste, espera ciclo QUE PASSOU PELO GATE
#              (tokei_blocked/no_quorum/panel_db_no_order; linha infra
#              nunca conta), market_closed/feed indisponivel =
#              INCONCLUSIVO (rc 3), nunca verde.
#   simulacao: scripts/simulacao_tokei_gate_ensaio2.py (mesmo gate,
#              contexto simulado, rotulado SIMULACAO_CONTROLADA, NUNCA
#              conta como aceite ao vivo).
# Uso: powershell -File controlador-tokei-gate-v22n.ps1 -Modo ao_vivo
#   -Cenario bloqueia_antes -RepoDir <repo> -RuntimeRoot <runtime>
#   -DbPath <db> -WorkRoot <work> -CodeHash <hash7>
[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][ValidateSet('ao_vivo','simulacao')][string]$Modo,
 [Parameter(Mandatory=$true)][ValidateSet('bloqueia_antes','libera_antes','bloqueia_depois','libera_depois')][string]$Cenario,
 [Parameter(Mandatory=$true)][string]$RepoDir,
 [Parameter(Mandatory=$true)][string]$RuntimeRoot,
 [string]$DbPath,
 [string]$WorkRoot,
 [string]$CodeHash,
 [int]$EsperaMaxS=1500
)
$ErrorActionPreference='Stop'
$py=(Join-Path $RuntimeRoot 'venv\Scripts\python.exe')
# janela LIDA DO CONFIG (o dono: "o teste nao deve inventar valor")
$pipeSrc=Get-Content -Raw -Encoding UTF8 (Join-Path $RepoDir 'engine\agents\forex_role_pipeline.py')
$m=[regex]::Match($pipeSrc,'before_min=(\d+),\s*after_min=(\d+)')
if(-not $m.Success){Write-Output '{"status":"config_invalid","detail":"janela_ausente_no_config"}';exit 2}
$beforeMin=[int]$m.Groups[1].Value;$afterMin=[int]$m.Groups[2].Value
$now=[int][double]::Parse((Get-Date -Date ((Get-Date).ToUniversalTime()) -UFormat %s))
$edge=[int]([math]::Floor($now/900)*900)+900
# Driver (defeito 3): borda FUTURA = edge+(before+-1) min; borda PASSADA
# = edge-(after+-1) min (evento no passado recente segue na janela after)
switch($Cenario){
 'bloqueia_antes'{$epoch=$edge+($beforeMin*60-60)}
 'libera_antes'{$epoch=$edge+($beforeMin*60+60)}
 'bloqueia_depois'{$epoch=$edge-($afterMin*60-60)}
 'libera_depois'{$epoch=$edge-($afterMin*60+60)}
}
if($Modo -eq 'simulacao'){
 & $py '-X' 'utf8' (Join-Path $RepoDir 'scripts\simulacao_tokei_gate_ensaio2.py') --cenario $Cenario --edge-epoch $edge
 exit $LASTEXITCODE
}
if(-not $DbPath -or -not $WorkRoot -or -not $CodeHash){Write-Output '{"status":"config_invalid","detail":"DbPath/WorkRoot/CodeHash obrigatorios no modo ao_vivo"}';exit 2}
New-Item -ItemType Directory -Force -Path $WorkRoot|Out-Null
$fixture=Join-Path $WorkRoot ('tokei-fixture-'+$Cenario+'.json')
$ffUrl='https://nfs.faireconomy.media/ff_calendar_thisweek.json'
$ev=[ordered]@{title='CPI (YoY)';currency='EUR';impact='High';forecast='1.0%';previous='0.9%';sourceURL=$ffUrl;source='forex_factory';epoch=$epoch}
# PS 5.1 UTF8 grava BOM: o loader do runner le utf-8-sig (Driver, d6)
@{events=@($ev)}|ConvertTo-Json -Depth 4|Set-Content -Encoding UTF8 $fixture
$ts=Get-Date -Format 'yyyyMMdd-HHmmss'
$runId="trial_ensaio2_${Cenario}_$ts-r001"
$log=Join-Path $WorkRoot 'exec.log';$err=Join-Path $WorkRoot 'exec.err.log'
$runner=$RepoDir.TrimEnd('\')+'\scripts\aceite_1_live_demo.py'
# runtime EXCLUSIVO do teste: a arvore so pode mirar estes executaveis
$programs=@((Join-Path $RuntimeRoot 'venv\Scripts\python.exe'),(Join-Path $RuntimeRoot 'venv\Scripts\pythonw.exe'),(Join-Path $RuntimeRoot 'cpython313\pythonw.exe'))
$argLine=(@('-X','utf8','-I','-B',(Join-Path $PSScriptRoot 'runner-wrapper-nonadmin.py'),'--log',$log,'--',
 $runner,'--aceite1-live-demo','--code-hash',$CodeHash,
 '--max-minutes','25',
 '--db-path',$DbPath,'--work-root',$WorkRoot,
 '--service',$env:ODT_CFG_SERVICE,'--username',$env:ODT_CFG_USERNAME,'--pin',$env:ODT_CFG_PIN,
 '--llm-service',$env:ODT_CFG_LLM_SERVICE,'--llm-username',$env:ODT_CFG_LLM_USERNAME,
 '--symbols','frxEURUSD','--feed-reconnect','on','--feed-tick-watchdog-s','10',
 '--e4-memory-enabled','--persist-panel-db',
 '--tokei-fixture-json',$fixture,
 '--feed-tick-log','--export-votes-jsonl','--prompt-variant','anti_bias'
)|ForEach-Object {if($_ -match '\s'){'"'+$_+'"'}else{$_}}) -join ' '
function Tree-Members([int]$RootPid,$RootCreation){
 $all=@(Get-CimInstance Win32_Process);$members=@($RootPid);$changed=$true
 while($changed){$changed=$false;foreach($pr in $all){if($members -contains [int]$pr.ParentProcessId -and $members -notcontains [int]$pr.ProcessId){$members+=([int]$pr.ProcessId);$changed=$true}}}
 $alvo=@($all|Where-Object {$members -contains [int]$_.ProcessId -and $programs -contains $_.ExecutablePath})
 if($null -ne $RootCreation){
  $raiz=@($all|Where-Object {[int]$_.ProcessId -eq $RootPid})
  if($raiz.Count -eq 1 -and $raiz[0].CreationDate -ne $RootCreation){return @()}
 }
 return @($alvo|ForEach-Object {[int]$_.ProcessId})
}
$env:ODT_RUN_ID=$runId
$script:UltimoCtx=$null
try{
 $p=Start-Process -FilePath (Join-Path $RuntimeRoot 'venv\Scripts\pythonw.exe') -ArgumentList $argLine -WorkingDirectory $RepoDir -WindowStyle Hidden -RedirectStandardError $err -PassThru
 $cim=@(Get-CimInstance Win32_Process|Where-Object {[int]$_.ProcessId -eq $p.Id})
 $creation=$null;if($cim.Count -eq 1){$creation=$cim[0].CreationDate}
 $script:UltimoCtx=@{Process=$p;CreationDate=$creation}
 # espera ciclo QUE PASSOU PELO GATE (Driver, defeito 5): linha infra
 # (collect_window/feed_unavailable/startup_drain/...) NUNCA conta
 $cycleLog=Join-Path $WorkRoot 'cycle-log.jsonl'
 $gateOk='tokei_blocked','no_quorum','panel_db_no_order'
 $achou=$false;$t0=Get-Date
 while(((Get-Date)-$t0).TotalSeconds -lt $EsperaMaxS){
  if(Test-Path $cycleLog){
   $hits=Get-Content $cycleLog -Encoding UTF8|Where-Object {$_ -match [regex]::Escape($runId)}
   foreach($h in $hits){
    try{$ln=$h|ConvertFrom-Json}catch{continue}
    if($gateOk -contains $ln.gate_reason){$achou=$true;break}
   }
   if($achou){break}
  }
  if($p.HasExited){break}
  Start-Sleep -Seconds 10
  $p.Refresh()
 }
 if($achou){
  # STOP gracioso (arquivo STOP); se nao honrar, derruba a arvore do
  # venv de teste com CreationDate conferida e reporta
  New-Item -ItemType File -Path (Join-Path $WorkRoot 'STOP') -Force|Out-Null
  $g=0
  while(-not $p.HasExited -and $g -lt 120){Start-Sleep -Seconds 2;$g+=2;$p.Refresh()}
  Remove-Item (Join-Path $WorkRoot 'STOP') -Force -ErrorAction SilentlyContinue
  if(-not $p.HasExited){
   foreach($m2 in @(Tree-Members $p.Id $creation)){try{Stop-Process -Id $m2 -Force -ErrorAction Stop}catch{}}
  }
 } else {
  if(-not $p.HasExited){foreach($m2 in @(Tree-Members $p.Id $creation)){try{Stop-Process -Id $m2 -Force -ErrorAction Stop}catch{}}}
  $tail=''
  if(Test-Path $log){$tail=(Get-Content $log -Encoding UTF8 -Tail 40) -join "`n"}
  if($tail -match 'market_closed'){
   Write-Output ('{"status":"INCONCLUSIVO","detail":"mercado_fechado","run_id":"'+$runId+'"}');exit 3}
  if($tail -match 'feed_unavailable'){
   Write-Output ('{"status":"INCONCLUSIVO","detail":"feed_indisponivel","run_id":"'+$runId+'"}');exit 3}
  Write-Output ('{"status":"sem_ciclo_observado","run_id":"'+$runId+'"}');exit 5
 }
} finally {
 Remove-Item Env:ODT_RUN_ID -ErrorAction SilentlyContinue
 if($script:UltimoCtx -and -not $script:UltimoCtx.Process.HasExited){
  foreach($m2 in @(Tree-Members $script:UltimoCtx.Process.Id $script:UltimoCtx.CreationDate)){try{Stop-Process -Id $m2 -Force -ErrorAction Stop}catch{}}
 }
}
# ausencia: nenhum processo da arvore do teste pode restar
$resto=@(Tree-Members $p.Id $creation)
if($resto.Count -gt 0){Write-Output ('{"status":"ausencia_nao_confirmada","run_id":"'+$runId+'"}');exit 5}
# checker offline (read-only); cenario do checker = bloqueia|libera
$chk=$Cenario.Split('_')[0]
$checker=$RepoDir.TrimEnd('\')+'\scripts\check_tokei_gate_ensaio2.py'
& $py '-X' 'utf8' $checker --work-root $WorkRoot --db-path $DbPath --cenario $chk --run-id $runId
exit $LASTEXITCODE
