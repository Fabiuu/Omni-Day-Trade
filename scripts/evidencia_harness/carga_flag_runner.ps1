# Carga de UMA flag pesada, SEM POST e SEM relancamento (decisao registrada).
# Roda o runner direto com --dry-dispatch (orders_sent=0), uma unica
# execucao, perfil fixo do launcher + a flag pedida SO por env do processo.
# Nao chama o controlador oficial, nao gera zip/POST, nao muda perfil.
# Credenciais: ODT_CFG_SERVICE/USERNAME/PIN/LLM_SERVICE/LLM_USERNAME ja no
# ambiente (mesmo metodo dos dries; nunca em argumento deste script).
# Guard de RAM: ram_guard_amostrador.ps1 (aviso 92%, guard 95%, 2 s).
# Exemplo:
#   .\carga_flag_runner.ps1 -RepoDir C:\...\source -RuntimeRoot C:\...\rt `
#       -OutDir C:\...\carga-pretreino -CodeHash <40> -Flag PRE_TREINO
param(
 [Parameter(Mandatory=$true)][string]$RepoDir,
 [Parameter(Mandatory=$true)][string]$RuntimeRoot,
 [Parameter(Mandatory=$true)][string]$OutDir,
 [Parameter(Mandatory=$true)][string]$CodeHash,
 [Parameter(Mandatory=$true)][ValidateSet('PRE_TREINO','GRAFICO','NUMERICO')][string]$Flag,
 [int]$MaxMinutes = 20,
 [double]$AvisoPct = 92,
 [double]$GuardPct = 95
)
$ErrorActionPreference='Stop'
foreach($n in @('ODT_CFG_SERVICE','ODT_CFG_USERNAME','ODT_CFG_PIN','ODT_CFG_LLM_SERVICE','ODT_CFG_LLM_USERNAME')){
 if([string]::IsNullOrEmpty([Environment]::GetEnvironmentVariable($n,'Process'))){throw ('CONFIG_AUSENTE:'+$n)}
}
if(Test-Path -LiteralPath $OutDir){throw 'OUTDIR_ALREADY_EXISTS'}
if(@(Get-CimInstance Win32_Process|Where-Object {$_.CommandLine -and ($_.CommandLine.Contains('aceite_1_live_demo.py') -or $_.CommandLine.Contains('launcher_demo_continuo.py'))}).Count -gt 0){throw 'OUTRO_MOTOR_ATIVO'}
$py=$RuntimeRoot+'\venv\Scripts\python.exe'
$runner=$RepoDir+'\scripts\aceite_1_live_demo.py'
$work=$OutDir+'\trial1\work'
New-Item -ItemType Directory -Path $work -ErrorAction Stop | Out-Null
$env:PYTHONUTF8='1';$env:PYTHONDONTWRITEBYTECODE='1'
# Perfil fixo atual (ausente = removido) + a flag da carga.
foreach($f in @('ODT_APRENDIZADO_NUMERICO','ODT_PRE_TREINO','ODT_GRAFICO')){[Environment]::SetEnvironmentVariable($f,$null,'Process')}
foreach($f in @('ODT_FEED_WARMUP','ODT_ATLAS_USD_FEED','ODT_APRENDIZADO_LLM','ODT_STOOQ_FNG','ODT_ATLAS_CALIBRA','ODT_ATLAS_MOEDAS')){[Environment]::SetEnvironmentVariable($f,'1','Process')}
$flagEnv=@{PRE_TREINO='ODT_PRE_TREINO';GRAFICO='ODT_GRAFICO';NUMERICO='ODT_APRENDIZADO_NUMERICO'}[$Flag]
[Environment]::SetEnvironmentVariable($flagEnv,'1','Process')
$guard=Start-Job -ArgumentList $OutDir,$AvisoPct,$GuardPct,(Join-Path $PSScriptRoot 'ram_guard_amostrador.ps1') -ScriptBlock {param($o,$a,$g,$s) & $s -OutDir $o -AvisoPct $a -GuardPct $g}
$argv=@('-X','utf8','-I','-B',$runner,'--aceite1-live-demo','--code-hash',$CodeHash,
 '--max-minutes',"$MaxMinutes",'--db-path',($OutDir+'\trial1\aceite1.sqlite'),'--work-root',$work,
 '--service',$env:ODT_CFG_SERVICE,'--username',$env:ODT_CFG_USERNAME,'--pin',$env:ODT_CFG_PIN,
 '--llm-service',$env:ODT_CFG_LLM_SERVICE,'--llm-username',$env:ODT_CFG_LLM_USERNAME,
 '--universo-forex-25','--dry-dispatch',
 '--feed-reconnect','on','--feed-tick-watchdog-s','10','--e4-memory-enabled','--feed-tick-log',
 '--export-votes-jsonl','--prompt-variant','anti_bias',
 '--feed-reconnect-infinito','--perfil-demo-96','--readonly-keepalive-s','75','--telemetria-s','10')
$t0=Get-Date
try{
 $p=Start-Process -FilePath $py -ArgumentList $argv -WorkingDirectory $RepoDir -NoNewWindow -PassThru -RedirectStandardOutput ($OutDir+'\runner.out.txt') -RedirectStandardError ($OutDir+'\runner.err.txt')
 # Windows PowerShell: ExitCode vem NULL se o handle do processo nao foi
 # obtido enquanto ele rodava. Pegar .Handle logo apos o start e usar o
 # WaitForExit() sem argumento ao final (flush) antes de ler ExitCode.
 $null=$p.Handle
 # Uma execucao so: espera o fim natural; teto = MaxMinutes + 5 min, sem kill forcado.
 if(-not $p.WaitForExit(($MaxMinutes+5)*60*1000)){
  [IO.File]::WriteAllText(($work+'\ENCERRAR_RUNNER'),(@{motivo='carga_teto_tempo';origem='carga_flag_runner';at=(Get-Date -Format o)}|ConvertTo-Json -Compress))
  $null=$p.WaitForExit(120000)
 }
 if($p.HasExited){$p.WaitForExit();$p.Refresh()}
 $codigo=$null
 if($p.HasExited){$codigo=$p.ExitCode}
 @{flag=$Flag;exit=$(if(-not $p.HasExited){'ainda_rodando'}elseif($null -eq $codigo){'sem_exitcode'}else{[int]$codigo});segundos=[int]((Get-Date)-$t0).TotalSeconds}|ConvertTo-Json -Compress|Set-Content ($OutDir+'\carga-resultado.json')
}finally{
 [IO.File]::WriteAllText(($OutDir+'\ram-guard-stop'),'done')
 $null=Wait-Job $guard -Timeout 15
 Remove-Job $guard -Force -ErrorAction SilentlyContinue
}
