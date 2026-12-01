# Driver diagnostic proposal. Must be reviewed and run only from commit archive.
# Teste 5 de aceitacao (ensaio de recursos de 2h; registro:03 +
# revisoes 00:42, decisão registrada): UMA execucao do runner no
# perfil DEMO sem ordens do ciclo real (--ensaio-recursos
# --max-minutes-ensaio 120 --persist-panel-db, memoria ON, reconnect
# ON, sonda de token a cada --token-probe-s 300) com amostrador a cada
# 5s da ARVORE INTEIRA (runner + filhos via CIM) e, quando informado,
# do PAINEL (-PainelPid: raiz do navegador/app aberto como no uso
# real, identidade PID+CreationDate+path registrada; decisão registrada:
# o painel faz parte do app e entra na soma; SEM painel o validador
# devolve PARCIAL rc 3, NUNCA recursos_ok). CSV em cultura INVARIANT,
# UTF-8 sem BOM, UMA linha por processo por amostra:
# ts_epoch,pid,cpu_total_s,rss_bytes,cpu_pct (cpu_pct vazio = sem
# baseline, NUNCA 0 falso; parametro opcional NUNCA tipado [double]).
# Delta de CPU por Stopwatch (NUNCA UTC inteiro). Identidade por
# processo persistida em processos.csv (pid,creation,path,papel) e
# cpus_logicas no diagnostico (auditoria). Duracao HARMONIZADA com o
# runner: fim normal = MaxMinutesEnsaio*60; runner que sai ANTES
# disso = RUNNER_TERMINOU_ANTES_DO_FIM e o ensaio NUNCA fecha OK
# (falha fatal, mesmo se o validador passar). STOP gracioso (NUNCA
# kill no teste 5), verificacao de ausencia final, validador OFFLINE.
# NUNCA relanca com sobreviventes. DEMO apenas; PIN nunca em log;
# NUNCA apaga ou escreve no app/db. Variaveis automaticas do PS
# ($Pid, $Host, $Error, $Args, $Input, $Home, $Matches) NUNCA sao
# usadas como parametro/variavel (bind falha em 5.1).
# f9c (Driver 01:24, decisão registrada/02:02:56): CSV ganha a
# 6a coluna monotonic_s (Stopwatch do amostrador); o validador USA
# monotonic_s e cpus_logicas do diagnostico (--diag OBRIGATORIO) e
# EXIGE processos.csv (identidade) - passados por --diag,
# --processos-csv e --sonda-cadencia-s. argv do runner = MESMO
# launcher de producao (Build-RunnerArgv do supervisor_producao.ps1
# via dot-source) + flags do ensaio 5 por cima (RunnerExtraArgs).
param(
 [Parameter(Mandatory=$true)][string]$RepoDir,
 [Parameter(Mandatory=$true)][string]$RuntimeRoot,
 [Parameter(Mandatory=$true)][string]$OutDir,
 [Parameter(Mandatory=$true)][string]$CodeHash,
 [int]$PainelPid=0,
 [int]$MaxMinutesEnsaio=120,
 [int]$DuracaoSegundos=0,
 [int]$AmostraSegundos=5,
 [int]$TokenProbeS=300,
 [int]$DeadlineSeconds=9000,
 # f9r (decisão registrada): persiste JSON ON por padrao; $true roda OFF
 [bool]$PersistPanelJsonOff=$false,
 [string]$TrialDir=''
)
$ErrorActionPreference='Stop'
$identity=[Security.Principal.WindowsIdentity]::GetCurrent()
$principal=[Security.Principal.WindowsPrincipal]::new($identity)
if($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){throw 'NONADMIN_REQUIRED'}
if($CodeHash -notmatch '^[0-9a-f]{40}$'){throw 'CONFIG_INVALID:CodeHash'}
# harmonizacao (Driver 00:42): fim normal = MaxMinutesEnsaio*60; a
# janela de amostragem cobre o fim + margem de encerramento gracioso
if($DuracaoSegundos -le 0){$DuracaoSegundos=$MaxMinutesEnsaio*60+300}
$FimNormalSegundos=$MaxMinutesEnsaio*60
$script:RunClock=[Diagnostics.Stopwatch]::StartNew()
$script:Diag=@{test='ensaio5_recursos';started=(Get-Date -Format o);phases=@();failed=$null;resultado=$null;cpus_logicas=[Environment]::ProcessorCount}
function Save-Diag(){[IO.File]::WriteAllText((Join-Path $OutDir 'ensaio5-diagnostic.json'),($script:Diag|ConvertTo-Json -Depth 8))}
# f9f (Driver 05:32): -TrialDir explicito = handshake deterministico do
# trial - o chamador escolhe o diretorio e passa o MESMO
# run.sqlite/work ao launcher do painel (-ApiLeituraDb/-ApiLeituraRoot);
# vazio = comportamento original (timestamp gerado aqui).
$ts=Get-Date -Format 'yyyyMMdd-HHmmss'
if($TrialDir -eq ''){$TrialDir=Join-Path $OutDir "trial_ensaio5_$ts"}
$WorkRoot=Join-Path $TrialDir 'work'
$DbPath=Join-Path $TrialDir 'run.sqlite'
$CsvPath=Join-Path $TrialDir 'amostras.csv'
$ProcCsvPath=Join-Path $TrialDir 'processos.csv'
New-Item -ItemType Directory -Force -Path $WorkRoot|Out-Null
# Runtime EXCLUSIVO do teste (medicao e kill nunca miram nada fora).
$programs=@(($RuntimeRoot+'\venv\Scripts\python.exe'),($RuntimeRoot+'\venv\Scripts\pythonw.exe'),($RuntimeRoot+'\cpython313\pythonw.exe'))
$script:UltimoCtx=$null
$script:PidsRegistrados=@{}
function Tree-Members([int]$RootId,$RootCreation,[bool]$SoVenv=$true){
 $all=@(Get-CimInstance Win32_Process)
 # f9x (decisão registrada): ancestralidade REAL - um processo so entra na
 # arvore com CreationDate MAIOR que o do pai na cadeia (PID reutilizado
 # no meio da cadeia NAO arrasta processo alheio, ex. VPN 10532).
 $creationDates=@{};foreach($proc2 in $all){$creationDates[[int]$proc2.ProcessId]=$proc2.CreationDate}
 $members=@($RootId);$changed=$true
 while($changed){$changed=$false;foreach($proc2 in $all){$pai=[int]$proc2.ParentProcessId;$filho=[int]$proc2.ProcessId;if($members -contains $pai -and $members -notcontains $filho -and $creationDates.ContainsKey($pai) -and $proc2.CreationDate -gt $creationDates[$pai]){$members+=$filho;$changed=$true}}}
 if($SoVenv){
  $alvo=@($all|Where-Object {$members -contains [int]$_.ProcessId -and $programs -contains $_.ExecutablePath})
 }else{
  $alvo=@($all|Where-Object {$members -contains [int]$_.ProcessId})
 }
 if($null -ne $RootCreation){
  $raiz=@($all|Where-Object {[int]$_.ProcessId -eq $RootId})
  if($raiz.Count -eq 1 -and $raiz[0].CreationDate -ne $RootCreation){
   $script:Diag.phases+=@{action='pid_reutilizado_ignorado';pid=$RootId;at=(Get-Date -Format o)}
   return @()
  }
 }
 return $alvo
}
function Assert-ProcessGone($Ctx,[string]$Fase){
 $g=0
 while(-not $Ctx.Process.HasExited -and $g -lt 60){Start-Sleep -Seconds 1;$g+=1;$Ctx.Process.Refresh()}
 $restantes=@(Tree-Members $Ctx.Process.Id $Ctx.CreationDate $true|ForEach-Object {[int]$_.ProcessId})
 if(-not $Ctx.Process.HasExited -or $restantes.Count -gt 0){
  foreach($m in $restantes){try{Stop-Process -Id $m -Force -ErrorAction Stop}catch{}}
  Start-Sleep -Seconds 2
  $restantes=@(Tree-Members $Ctx.Process.Id $Ctx.CreationDate $true|ForEach-Object {[int]$_.ProcessId})
  if($restantes.Count -gt 0){throw ('AUSENCIA_NAO_CONFIRMADA:'+$Fase)}
 }
}
# CSV invariant (uma linha de cabecalho; cultura NUNCA pt-BR)
[IO.File]::WriteAllText($CsvPath,"ts_epoch,pid,cpu_total_s,rss_bytes,cpu_pct,monotonic_s,private_bytes`n")
[IO.File]::WriteAllText($ProcCsvPath,"pid,creation_date,path,papel`n")
$script:UltimaPorPid=@{}
$script:RelogioAmostra=[Diagnostics.Stopwatch]::StartNew()
function Chave-Proc($ProcCim,[int]$NumeroProcesso){
 # f9d (Driver 04:47): baseline/identidade por (PID, CreationDate)
 # - PID reutilizado por processo NOVO nunca herda baseline.
 if($null -ne $ProcCim){return ('{0}|{1:o}' -f $NumeroProcesso,$ProcCim.CreationDate)}
 return [string]$NumeroProcesso
}
function Append-CsvLinha([string]$Path,[string]$Linha){
 # f9n (parada 07:22:07): Add-Content falhava com "arquivo em uso"
 # quando o Driver lia o CSV durante o ensaio. Append com
 # FileShare.ReadWrite+Delete (leitor NUNCA bloqueia) e retry curto
 # para o caso do outro lado abrir sem compartilhamento.
 $tent=0
 while($true){
  try{
   $fs=[IO.FileStream]::new($Path,[IO.FileMode]::Append,[IO.FileAccess]::Write,([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
   try{
    $w=[IO.StreamWriter]::new($fs,[Text.UTF8Encoding]::new($false))
    try{$w.Write($Linha+"`n")}finally{$w.Dispose()}
   }finally{$fs.Dispose()}
   return
  }catch [IO.IOException]{
   $tent+=1
   if($tent -ge 10){throw}
   Start-Sleep -Milliseconds 300
  }
 }
}
function Write-Amostra([int]$TargetPid,[double]$TsEpoch,[string]$Papel,$ProcCim,$CpuPctOuNull,$MonoSeg){
 # $CpuPctOuNull SEM cast [double]: null NUNCA vira 0 (Driver 00:42).
 # $MonoSeg SEM cast [double] na assinatura (mesma regra do bind 5.1);
 # f9c: monotonic_s do Stopwatch na 6a coluna (o validador USA esse
 # delta, NUNCA UTC inteiro).
 $proc=Get-Process -Id $TargetPid -ErrorAction SilentlyContinue
 if($null -eq $proc){return}
 $cpuTotal=$proc.CPU
 $rss=$proc.WorkingSet64
 # f9z (decisão registrada): Private Bytes/commit por processo JUNTO do
 # working set - o Windows pode aparar o RSS de processo ocioso/
 # minimizado e a meta nao pode passar so por causa do trim (7a coluna
 # aditiva; o validador aceita os dois schemas).
 $priv=$proc.PrivateMemorySize64
 $pct=''
 if($null -ne $CpuPctOuNull){$pct=([double]$CpuPctOuNull).ToString('0.####',[Globalization.CultureInfo]::InvariantCulture)}
 $linha=('{0},{1},{2},{3},{4},{5},{6}' -f [long]$TsEpoch,$TargetPid,([double]$cpuTotal).ToString('0.####',[Globalization.CultureInfo]::InvariantCulture),[long]$rss,([string]$pct),([double]$MonoSeg).ToString('0.###',[Globalization.CultureInfo]::InvariantCulture),[long]$priv)
 Append-CsvLinha $CsvPath $linha
 $chave=Chave-Proc $ProcCim $TargetPid
 if(-not $script:PidsRegistrados.ContainsKey($chave)){
  $script:PidsRegistrados[$chave]=$true
  $crd='';$pth=''
  if($null -ne $ProcCim){$crd=('{0:o}' -f $ProcCim.CreationDate);$pth=[string]$ProcCim.ExecutablePath}
  Append-CsvLinha $ProcCsvPath ('{0},"{1}","{2}",{3}' -f $TargetPid,$crd,$pth,$Papel)
 }
 $script:UltimaPorPid[$chave]=@{cpu=$cpuTotal;mono=$script:RelogioAmostra.Elapsed.TotalSeconds}
}
function Amostra-Tick($ArvoreCim,[double]$TsEpoch,[string]$Papel){
 foreach($procCim in $ArvoreCim){
  $idAlvo=[int]$procCim.ProcessId
  $cpuPct=$null
  $ant=$script:UltimaPorPid[(Chave-Proc $procCim $idAlvo)]
  $monoAgora=$script:RelogioAmostra.Elapsed.TotalSeconds
  if($null -ne $ant){
   $procCpu=(Get-Process -Id $idAlvo -ErrorAction SilentlyContinue)
   if($null -ne $procCpu){
    $deltaCpu=$procCpu.CPU-$ant.cpu
    $deltaWall=$monoAgora-$ant.mono
    # delta de WALL por Stopwatch (NUNCA UTC inteiro, Driver 00:42)
    if($deltaCpu -ge 0 -and $deltaWall -gt 0){$cpuPct=100.0*$deltaCpu/($deltaWall*[Environment]::ProcessorCount)}
   }
  }
  Write-Amostra $idAlvo $TsEpoch $Papel $procCim $cpuPct $monoAgora
 }
}
try{
 Save-Diag
 # NUNCA relanca com sobreviventes: resto de arvore de teste aborta
 $resto=@(Get-CimInstance Win32_Process|Where-Object {$programs -contains $_.ExecutablePath -and $_.CommandLine -and $_.CommandLine.Contains('aceite_1_live_demo.py')})
 if($resto.Count -gt 0){throw ('SOBREVIVENTE_PRE_EXISTENTE:'+$resto.Count)}
 # painel (decisão registrada): raiz informada pelo operador, com
 # identidade registrada; ausencia = PARCIAL no validador
 $painelCim=$null
 if($PainelPid -gt 0){
  $painelCim=@(Get-CimInstance Win32_Process|Where-Object {[int]$_.ProcessId -eq $PainelPid})
  if($painelCim.Count -ne 1){throw 'PAINEL_NAO_ENCONTRADO'}
  $painelCim=$painelCim[0]
  $script:Diag.painel=@{pid=$PainelPid;creation=('{0:o}' -f $painelCim.CreationDate);path=[string]$painelCim.ExecutablePath}
 }else{
  $script:Diag.painel=@{ausente=$true}
 }
 Save-Diag
 $attDir=Join-Path $TrialDir 'attempt_001'
 New-Item -ItemType Directory -Force -Path $attDir|Out-Null
 $log=Join-Path $attDir 'exec.log';$err=Join-Path $attDir 'exec.err.log'
 $runId="trial_ensaio5_$ts-r001"
 $runner=$RepoDir.TrimEnd('\')+'\scripts\aceite_1_live_demo.py'
 # f9c (decisão registrada): argv = launcher de PRODUCAO (Build-RunnerArgv
 # do supervisor_producao.ps1) + flags do ensaio 5 por cima; params
 # RepoDir/OutDir/CodeHash sao repassados com os MESMOS valores (sem
 # captura extra: o dot-source nao declara os demais params do ensaio)
 $dummyE5=ConvertTo-SecureString 'UNUSED-DOT-SOURCE-ONLY' -AsPlainText -Force
 . (Join-Path $PSScriptRoot 'supervisor_producao.ps1') -Pin $dummyE5 -Service unused -Username unused -LlmService unused -LlmUsername unused -OutDir $OutDir -RepoDir $RepoDir -CodeHash $CodeHash
 $extras5=@('--max-minutes-ensaio',"$MaxMinutesEnsaio",'--persist-panel-db','--ensaio-recursos','--token-probe-s',"$TokenProbeS",'--feed-reconnect','on','--feed-tick-watchdog-s','10','--e4-memory-enabled','--feed-tick-log','--export-votes-jsonl','--prompt-variant','anti_bias')
 $cfg5=@{StreamWrapper=(Join-Path $PSScriptRoot 'runner-wrapper-nonadmin.py');CodeHash=$CodeHash;PersistPanelJsonOff=$PersistPanelJsonOff;MaxMinutes=60;Service=$env:ODT_CFG_SERVICE;Username=$env:ODT_CFG_USERNAME;PinPlain=$env:ODT_CFG_PIN;LlmService=$env:ODT_CFG_LLM_SERVICE;LlmUsername=$env:ODT_CFG_LLM_USERNAME;RunnerExtraArgs=$extras5}
 $trial5=@{DbPath=$DbPath;WorkRoot=$WorkRoot}
 $att5=@{Log=$log}
 $argv5=Build-RunnerArgv $cfg5 $runner $trial5 $att5 1
 $argLine=($argv5|ForEach-Object {if($_ -match '\s'){'"'+$_+'"'}else{$_}}) -join ' '
 $env:ODT_RUN_ID=$runId
 $p=Start-Process -FilePath ($RuntimeRoot+'\venv\Scripts\pythonw.exe') -ArgumentList $argLine -WorkingDirectory $RepoDir -WindowStyle Hidden -RedirectStandardError $err -PassThru
 $h=$p.Handle
 $cim=@(Get-CimInstance Win32_Process|Where-Object {[int]$_.ProcessId -eq $p.Id})
 $creation=$null
 if($cim.Count -eq 1){$creation=$cim[0].CreationDate}
 $ctx=@{Process=$p;RunId=$runId;Log=$log;CreationDate=$creation}
 $script:UltimoCtx=$ctx
 $script:Diag.phases+=@{action='start';run_id=$runId;pid=$p.Id;at=(Get-Date -Format o)}
 Save-Diag
 # amostrador 5s ate o fim da janela OU a saida do runner; a cada
 # amostra a arvore INTEIRA (runner+filhos+painel) e resolvida por CIM
 $saiuAntes=$false
 $fimNormal=$false
 while($script:RelogioAmostra.Elapsed.TotalSeconds -lt $DuracaoSegundos){
  if($script:RunClock.Elapsed.TotalSeconds -gt $DeadlineSeconds){throw 'DIAGNOSTIC_DEADLINE'}
  $p.Refresh()
  if($p.HasExited){
   # f9l (registro:51): AMOSTRA TERMINAL ao detectar a saida. Sem
   # ela, a ultima linha do CSV fica ate 1 cadencia aquem de 7200s
   # (tick ~7198, saida ~7200) e o validador reprova um ensaio que
   # cumpriu 120min. Amostra REAL dos membros vivos no instante da
   # deteccao; Write-Amostra ignora pid inexistente, entao processo
   # morto NUNCA ganha cobertura que nao existiu.
   $agoraT=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
   $arvoreT=@(Tree-Members $p.Id $creation $true)
   Amostra-Tick $arvoreT ([double]$agoraT) 'engine'
   if($null -ne $painelCim){
    $arvorePainelT=@(Tree-Members $PainelPid $painelCim.CreationDate $false)
    Amostra-Tick $arvorePainelT ([double]$agoraT) 'painel'
   }
   if($script:RelogioAmostra.Elapsed.TotalSeconds -ge $FimNormalSegundos){$fimNormal=$true;break}
   $saiuAntes=$true;break
  }
  $cimAgora=@(Get-CimInstance Win32_Process|Where-Object {[int]$_.ProcessId -eq $p.Id})
  if($cimAgora.Count -ne 1 -or $cimAgora[0].CreationDate -ne $creation){$saiuAntes=$true;break}
  $agora=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
  $arvore=@(Tree-Members $p.Id $creation $true)
  Amostra-Tick $arvore ([double]$agora) 'engine'
  if($null -ne $painelCim){
   $arvorePainel=@(Tree-Members $PainelPid $painelCim.CreationDate $false)
   Amostra-Tick $arvorePainel ([double]$agora) 'painel'
  }
  Start-Sleep -Seconds $AmostraSegundos
 }
 if($saiuAntes){
  $script:Diag.phases+=@{action='runner_saiu_antes';exit_code=$p.ExitCode;at=(Get-Date -Format o)}
  $script:Diag.failed='RUNNER_TERMINOU_ANTES_DO_FIM'
  Save-Diag
 }elseif(-not $fimNormal){
  # fim da janela com o runner vivo: STOP gracioso (NUNCA kill no teste 5)
  New-Item -ItemType File -Path (Join-Path $WorkRoot 'STOP') -Force|Out-Null
  $g=0
  while(-not $p.HasExited -and $g -lt 300){Start-Sleep -Seconds 2;$g+=2;$p.Refresh()}
  if(-not $p.HasExited){throw 'GRACEFUL_NAO_HONRADO'}
  Remove-Item (Join-Path $WorkRoot 'STOP') -Force -ErrorAction SilentlyContinue
  $script:Diag.phases+=@{action='graceful_stop';exit_code=$p.ExitCode;at=(Get-Date -Format o)}
  Save-Diag
 }else{
  $script:Diag.phases+=@{action='fim_normal_ensaio';exit_code=$p.ExitCode;at=(Get-Date -Format o)}
  Save-Diag
 }
 Assert-ProcessGone $ctx 'fim'
 # validador OFFLINE somente-leitura (rc!=0 NUNCA passa; rc 3 = PARCIAL)
 $painelArg='ausente';if($null -ne $painelCim){$painelArg='presente'}
 $pyArgs=@((Join-Path $RepoDir 'scripts\check_recursos_ensaio5.py'),'--csv',$CsvPath,'--db-path',$DbPath,'--work-root',$WorkRoot,'--painel',$painelArg,'--diag',(Join-Path $OutDir 'ensaio5-diagnostic.json'),'--processos-csv',$ProcCsvPath,'--sonda-cadencia-s',"$TokenProbeS")
 $out=& (Join-Path $RuntimeRoot 'venv\Scripts\python.exe') -X utf8 @pyArgs 2>&1|Select-Object -Last 1
 $rc=$LASTEXITCODE
 $script:Diag.phases+=@{action='validador';rc=$rc;saida="$out"}
 Save-Diag
 if($rc -eq 3){
  $script:Diag.resultado='ENSAIO5_PARCIAL_SEM_PAINEL'
 }elseif($rc -ne 0){
  $script:Diag.failed=('VALIDADOR rc='+$rc);Save-Diag;throw ('ENSAIO5_REPROVADO:'+$out)
 }else{
  $script:Diag.resultado='ENSAIO5_RECURSOS_OK'
 }
 # falha anterior (ex.: RUNNER_TERMINOU_ANTES_DO_FIM) e FATAL: o ensaio
 # NUNCA fecha OK mesmo com o validador verde (Driver 00:42)
 if($script:Diag.failed){Save-Diag;throw ('ENSAIO5_INVALIDO:'+$script:Diag.failed)}
}finally{
 # SEMPRE encerra o que restou do teste (arvore do venv EXCLUSIVO) e
 # verifica a ausencia final; timeout/falha NUNCA deixa runner solto.
 if($script:UltimoCtx){
  try{
   foreach($m in @(Tree-Members $script:UltimoCtx.Process.Id $script:UltimoCtx.CreationDate $true|ForEach-Object {[int]$_.ProcessId})){try{Stop-Process -Id $m -Force -ErrorAction Stop}catch{}}
   $script:UltimoCtx.Process.Refresh()
   $restantes=@(Tree-Members $script:UltimoCtx.Process.Id $script:UltimoCtx.CreationDate $true|ForEach-Object {[int]$_.ProcessId})
   if($restantes.Count -gt 0 -and -not $script:Diag.failed){$script:Diag.failed='AUSENCIA_NAO_CONFIRMADA:finally'}
  }catch{
   $script:Diag.phases+=@{action='finally_erro';erro=$_.Exception.GetType().Name;at=(Get-Date -Format o)}
  }
 }
 try{Remove-Item (Join-Path $WorkRoot 'STOP') -Force -ErrorAction SilentlyContinue}catch{
  $script:Diag.phases+=@{action='finally_erro';erro=$_.Exception.GetType().Name;at=(Get-Date -Format o)}
 }
 Remove-Item Env:ODT_CFG_PIN -ErrorAction SilentlyContinue
 Remove-Item Env:ODT_RUN_ID -ErrorAction SilentlyContinue
 $script:Diag.finished=(Get-Date -Format o);Save-Diag
}
