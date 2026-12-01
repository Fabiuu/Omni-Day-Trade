$env:PYTHONASYNCIODEBUG=$null
$ErrorActionPreference='Stop'
if(@(Get-CimInstance Win32_Process|Where-Object {$_.CommandLine -and ($_.CommandLine.Contains('aceite_1_live_demo.py') -or $_.CommandLine.Contains('launcher_demo_continuo.py'))}).Count -gt 0){throw 'EXCLUSIVITY_FAILED'}
$history='C:\Users\Operador\OmniDayTrade-review-5cf087e-20261123\continuo-demo-20261123-0746'
$s=Get-Content ($history+'\work\state.json') -Raw|ConvertFrom-Json
if($null -ne $s.contrato_aberto){throw 'PRODUCTION_CONTRACT_OPEN'}
if(-not(Test-Path ($history+'\work\HALT_SISTEMA'))){throw 'PRODUCTION_NOT_PAUSED'}
if((Get-Content 'C:\Users\Operador\OmniDayTrade-dry-ee545414-20261125\venv-install.exit.txt' -Raw).Trim() -ne '0'){throw 'VENV_NOT_READY'}
$ErrorActionPreference='Stop'
$r='C:\Users\Operador\OmniDayTrade-dry-ee545414-20261125'
$b=$r+'\source-clean'
$o=$r+'\ops\ensaio1'
try {
 if(Test-Path -LiteralPath $o){throw 'OUTDIR_ALREADY_EXISTS'}
 $os=Get-CimInstance Win32_OperatingSystem;if((1-$os.FreePhysicalMemory/$os.TotalVisibleMemorySize)*100 -ge 85){throw 'RAM_LIMIT_PRECHECK'}
 New-Item -ItemType Directory -Path $o -ErrorAction Stop | Out-Null
 $env:PYTHONUTF8='1';$env:PYTHONDONTWRITEBYTECODE='1'
 $source='C:\Users\Operador\OmniDayTrade-acceptance1-v14b-20261120-1911\aceite1-v14b-live-wrapper.py'
 $text=[IO.File]::ReadAllText($source)
 $quote='['+[char]34+[char]39+']'
 foreach($name in @('service','username','pin','llm-service','llm-username')){
  $pattern=$quote+'--'+$name+$quote+'\s*,\s*[rR]?('+$quote+')(?<value>.*?)\1'
  $matchesFound=[regex]::Matches($text,$pattern)
  if($matchesFound.Count -ne 1){throw 'CONFIG_SHAPE_MISMATCH'}
  $envName='ODT_CFG_'+($name.Replace('-','_').ToUpperInvariant())
  [Environment]::SetEnvironmentVariable($envName,$matchesFound[0].Groups['value'].Value,'Process')
 }
 $text=$null;$matchesFound=$null
 # Match v4 launcher _PERFIL_ENV_FIXA. Absent means removed, not '0'.
 foreach($flag in @('ODT_APRENDIZADO_NUMERICO','ODT_ATLAS_MOEDAS','ODT_ATLAS_CALIBRA','ODT_PRE_TREINO','ODT_GRAFICO','ODT_STOOQ_FNG')){[Environment]::SetEnvironmentVariable($flag,$null,'Process')}
 foreach($flag in @('ODT_APRENDIZADO_LLM','ODT_ATLAS_USD_FEED','ODT_FEED_WARMUP')){[Environment]::SetEnvironmentVariable($flag,'1','Process')}
 $env:ODT_FOREX_NEWS_DB='C:\Users\Operador\OmniDayTrade-review-2adaa1e-20261122\news-runtime\news\news.sqlite'
 $controller=$b+'\ops\host\controlador-ensaio1-live-demo.ps1'
 $env:ODT_FOREX_NEWS_STATUS='C:\Users\Operador\OmniDayTrade-review-2adaa1e-20261122\news-runtime\news\news_runtime_status.json'
 $ramJob=Start-Job -ArgumentList $o -ScriptBlock {param($out)
 $peak=0;while(-not(Test-Path ($out+'\ram-guard-stop'))){
  $os=Get-CimInstance Win32_OperatingSystem;$used=(1-$os.FreePhysicalMemory/$os.TotalVisibleMemorySize)*100;$peak=[math]::Max($peak,$used)
  @{at=(Get-Date -Format o);used_percent=$used;peak_percent=$peak}|ConvertTo-Json -Compress|Add-Content ($out+'\ram-samples.jsonl')
  if($used -ge 85){Get-ChildItem $out -Directory -Filter 'trial*'|ForEach-Object {$w=$_.FullName+'\work';if(Test-Path $w){[IO.File]::WriteAllText(($w+'\ENCERRAR_RUNNER'),(@{motivo='ram_ge85_abort_test_only';origem='driver_ram_guard';at=(Get-Date -Format o)}|ConvertTo-Json -Compress))}}}
  Start-Sleep -Seconds 3
 }
 }
 & $controller -RepoDir $b -RuntimeRoot $r -OutDir $o -CodeHash 'ee5454147fe23f3940058daf46b08e0f2337687b' -Etapa Dry -UniversoForexCompleto -MaxMinutes 20 -DeadlineSeconds 1800 -DryDeadlineSeconds 1800 -RunnerExtraFlags @('--feed-reconnect-infinito','--perfil-demo-96','--readonly-keepalive-s','75','--telemetria-s','10') -UsarWatchdog *> ($o+'\controller.all.txt')
 $child=[pscustomobject]@{ExitCode=$LASTEXITCODE}
 [IO.File]::WriteAllText(($o+'\ram-guard-stop'),'done')
 Wait-Job $ramJob -Timeout 10 | Out-Null
 Receive-Job $ramJob | Out-Null
 [IO.File]::WriteAllText($o+'\task-exit.txt',[string]$child.ExitCode)
 exit $child.ExitCode
} catch {
 $problem=($_|Out-String)
 if($env:ODT_CFG_PIN){$problem=$problem.Replace($env:ODT_CFG_PIN,'[REDACTED]')}
 [IO.File]::WriteAllText($r+'\dry-task-launch-error.log',$problem)
 exit 1
} finally {
 foreach($n in @('SERVICE','USERNAME','PIN','LLM_SERVICE','LLM_USERNAME')){[Environment]::SetEnvironmentVariable(('ODT_CFG_'+$n),$null,'Process')}
}
