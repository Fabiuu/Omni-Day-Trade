# Launcher do painel Omni Day Trade (PWA Next.js standalone).
# decisao registrada: este launcher e o MESMO que o app final usa para
# abrir o painel - nao existe um launcher especial de teste. O ensaio
# 5 apenas passa -ApiUrl apontando ao trial e registra os PIDs.
#
# O que ele faz, em ordem:
# 1. Sobe o servidor standalone (node server.js) como PROCESSO FILHO
#    deste launcher, com OMNIDAYT_API_URL (rotas server-side) e
#    PORT/HOSTNAME. NEXT_PUBLIC_API_URL e embutida no build; para o
#    trial use um build feito com ela apontando ao trial.
# 2. Espera o painel responder HTTP na porta (pronto de verdade).
# 3. Abre o navegador na URL como filho, de preferencia com PERFIL
#    DEDICADO (-PerfilDir): janela isolada so do painel (o dono
#    01:22:00) e PID capturado com -PassThru. Sem exe conhecido,
#    cai no navegador padrao via shell (PID fica 0 no JSON e o
#    navegador NAO entra na arvore - o JSON deixa isso visivel).
# 4. Escreve o JSON de identidade (launcher/node/navegador, porta,
#    api_url) em -PidFile e imprime o mesmo JSON na saida. O
#    controlador do ensaio recebe o PID DESTE launcher em
#    -PainelPid: a arvore CIM cobre node + navegador + launcher.
# 5. Com -ApiPorta>0 sobe ANTES a API SOMENTE-LEITURA do ensaio
#    (engine.api.painel_readonly, mode=ro no DB do trial) como
#    filha: a arvore do -PainelPid cobre launcher+API+node+
#    navegador (Driver 05:12 bloqueio 2).
# 6. Fica VIVO ate Ctrl+C ou -DuracaoSegundos; ao sair, encerra o
#    node e a API (Stop-Process somente nos PIDs que ele mesmo
#    abriu, nunca por nome). NUNCA toca em outros processos.
#
# Modo de EXECUCAO (decisao registrada): PADRAO = somente leitura
# (OMNIDAYT_PAINEL_READONLY=1: consultas via proxy local e
# controles gerais desabilitados no cliente). -ModoCompleto e
# so para o app final do dono (start/stop e botao REAL ficam
# preservados no codigo - o modo e flag, NUNCA remocao).
# Seguranca: DEMO apenas no trial; este script NUNCA define
# OMNIDAYT_DEMO_STOP_BRIDGE (controle de stop fica desabilitado,
# 503) e nao escreve em banco/work do app. Variaveis automaticas do
# PS ($Pid, $Host, $Error, $Args, $Input, $Home, $Matches) NUNCA
# sao parametros/variaveis (bind falha em 5.1).
param(
 [Parameter(Mandatory=$true)][string]$StandaloneDir,
 [string]$ApiUrl='http://127.0.0.1:8000',
 [int]$Porta=3000,
 [string]$BindHost='127.0.0.1',
 [string]$PidFile='',
 [int]$DuracaoSegundos=0,
 [string]$NavegadorExe='',
 [string]$PerfilDir='',
 # f9o (decisao registrada): otimizacoes de RAM do navegador, SEM cortar
 # nada do painel. ADITIVO e OFF por padrao (o ensaio em curso mantem
 # o envelope); a medicao antes/depois do Driver liga esta chave.
 # --app na janela dedicada + perfil limpo, sem extensoes, sem
 # prefetch/rede de fundo e renderer-process-limit=1.
 [switch]$OtimizarNavegador,
 # f9w (decisao registrada): --disable-gpu no navegador do painel.
 # ATENCAO (decisao registrada): pode SUBIR a CPU do renderer -
 # medicao pos-teste-5 com RAM+CPU juntos; so adotar com saldo
 # liquido positivo. ADITIVO, OFF por padrao.
 [switch]$EdgeSemGpu,
 [int]$ApiPorta=0,
 [string]$ApiLeituraDb='',
 [string]$ApiLeituraRoot='',
 [string]$ApiRepoDir='',
 [string]$PythonExe='',
 [switch]$ModoCompleto,
 [switch]$SemNavegador,
 # f9s (decisao registrada): com -EstaticoDir, NAO sobe node: a propria
 # FastAPI (ApiPorta) serve o export estatico do painel + as rotas
 # /api/* (paridade com os route.ts). Node (-83 MiB) e o conhost
 # dele (-12,5) saem da arvore. ADITIVO, OFF por padrao.
 [string]$EstaticoDir=''
)
$ErrorActionPreference='Stop'
if($EstaticoDir -ne '' -and $ApiPorta -le 0){
 throw '-EstaticoDir exige -ApiPorta (a FastAPI serve o painel)'}
$servidor=Join-Path $StandaloneDir 'server.js'
if($EstaticoDir -eq '' -and -not (Test-Path $servidor)){
 throw "server.js ausente em $StandaloneDir"}
$api=$null
$node=$null
# f9t (Driver revisao f9s item 1): a API le OMNIDAYT_API_URL e
# OMNIDAYT_PAINEL_READONLY AO SUBIR - as envs precisam estar prontas
# ANTES do Start-Process, senao o modo estatico herda base 8000 e
# readonly errado.
if($ApiPorta -gt 0){$ApiUrl=('http://127.0.0.1:{0}' -f $ApiPorta)}
$env:OMNIDAYT_API_URL=$ApiUrl
if($ModoCompleto){$env:OMNIDAYT_PAINEL_READONLY='0'}
else{$env:OMNIDAYT_PAINEL_READONLY='1'}
# v22x4 (decisao registrada): botao PARAR TUDO/RETOMAR funcional SO no
# modo completo - as rotas /api/forex/stop|resume (node) e a API
# estatica falam com o stop server dedicado (modo ARQUIVO, porta
# 8137, subido pelo supervisor) que grava/remove STOP_DONO
# persistente. Readonly NUNCA controla: sem as envs as rotas
# respondem desabilitado e o botao some.
if($ModoCompleto){
 $env:OMNIDAYT_DEMO_STOP_BRIDGE='1'
 $env:OMNIDAYT_DEMO_STOP_URL='http://127.0.0.1:8137'
}else{
 Remove-Item Env:OMNIDAYT_DEMO_STOP_BRIDGE -ErrorAction SilentlyContinue
 Remove-Item Env:OMNIDAYT_DEMO_STOP_URL -ErrorAction SilentlyContinue
}
if($ApiPorta -gt 0){
 # Driver 05:12 (bloqueio 2): a API do ensaio e filha DESTE launcher,
 # entra na arvore medida e serve SOMENTE-LEITURA o DB/work do trial
 # (mode=ro, sem rotas de controle). NUNCA banco sintetico/producao.
 if($ApiLeituraDb -eq ''){throw 'ApiPorta exige -ApiLeituraDb (sqlite do ensaio)'}
 if($ApiRepoDir -eq ''){throw 'ApiPorta exige -ApiRepoDir (raiz do repo do pacote)'}
 if($PythonExe -eq ''){$PythonExe=(Join-Path $ApiRepoDir '.venv\Scripts\pythonw.exe')}
 $env:OMNIDAYT_DB=$ApiLeituraDb
 if($ApiLeituraRoot -ne ''){$env:OMNIDAYT_FOREX_ROOT=$ApiLeituraRoot}
 if($EstaticoDir -ne ''){$env:OMNIDAYT_PAINEL_ESTATICO_DIR=$EstaticoDir}
 # Driver 05:53 (smoke host): o uvicorn CLI morre sob pythonw
 # (stdout=None) ao configurar o log do console - a API nem subia. A
 # entrada canonica commitada roda log_config=None (sem console) e
 # loga em ARQUIVO no work do trial (OMNIDAYT_FOREX_ROOT).
 $apiArgs=@('-m','engine.api.painel_readonly_main',
  '--host','127.0.0.1','--port',[string]$ApiPorta)
 $api=Start-Process -FilePath $PythonExe -ArgumentList $apiArgs `
  -WorkingDirectory $ApiRepoDir -PassThru -WindowStyle Hidden
 $apiPronta=$false
 $limiteApi=(Get-Date).AddSeconds(60)
 while((Get-Date) -lt $limiteApi){
  # Bug 12: HTTP 200 de painel ANTIGO na mesma porta nao e prontidao
  # deste filho. Se a API propria saiu (bind ocupado/duplicado), falha
  # alto em vez de adotar a pilha antiga como se fosse a nova.
  if($api.HasExited){
   throw 'API do painel saiu antes de responder (porta ocupada por painel antigo?)'
  }
  try{
   $ra=Invoke-WebRequest -Uri ($ApiUrl + '/preview-meta') -UseBasicParsing -TimeoutSec 2
   if($ra.StatusCode -eq 200 -and -not $api.HasExited){$apiPronta=$true;break}
  }catch{Start-Sleep -Milliseconds 500}
 }
 if(-not $apiPronta){throw "API do ensaio nao respondeu em 60s em $ApiUrl"}
}
if($EstaticoDir -ne ''){
 # sem node: o painel e a API respondem na MESMA porta
 $url=($ApiUrl + '/')
}else{
 $env:PORT=[string]$Porta
 $env:HOSTNAME=$BindHost
 $url=('http://{0}:{1}/' -f $BindHost,$Porta)
 $node=Start-Process -FilePath 'node' -ArgumentList ('"{0}"' -f $servidor) `
  -WorkingDirectory $StandaloneDir -PassThru -WindowStyle Hidden
}
try{
 $pronto=$false
 $limite=(Get-Date).AddSeconds(60)
 while((Get-Date) -lt $limite){
  if($null -ne $api -and $api.HasExited){
   throw 'API do painel saiu antes de responder (porta ocupada por painel antigo?)'
  }
  if($null -ne $node -and $node.HasExited){
   throw 'node do painel saiu antes de responder (porta ocupada por painel antigo?)'
  }
  try{
   $r=Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2
   if($r.StatusCode -lt 500 -and
      ($null -eq $api -or -not $api.HasExited) -and
      ($null -eq $node -or -not $node.HasExited)){$pronto=$true;break}
  }catch{Start-Sleep -Milliseconds 500}
 }
 if(-not $pronto){throw "painel nao respondeu em 60s em $url"}
 $navPid=0
 if(-not $SemNavegador){
  $exe=$NavegadorExe
  if($exe -eq ''){
   $candidatos=@(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:LOCALAPPDATA\BraveSoftware\Brave-Browser\Application\brave.exe")
   foreach($c in $candidatos){if(Test-Path $c){$exe=$c;break}}
  }
  if($exe -ne ''){
   $navArgs=@('--new-window',$url)
   if($PerfilDir -ne ''){$navArgs=@("--user-data-dir=$PerfilDir")+$navArgs}
   if($OtimizarNavegador){
    $navArgs=@("--app=$url",
     '--disable-extensions',
     '--disable-background-networking',
     '--disable-component-update',
     '--disable-sync',
     '--disable-renderer-backgrounding',
     '--disable-backgrounding-occluded-windows',
     '--disable-features=BackgroundSync,PushMessaging,OptimizationHints,Translate,MediaRouter',
     '--no-first-run',
     '--no-default-browser-check',
     '--mute-audio',
     '--renderer-process-limit=1')
    if($PerfilDir -ne ''){$navArgs=@("--user-data-dir=$PerfilDir")+$navArgs}
   }
   if($EdgeSemGpu){$navArgs=$navArgs+'--disable-gpu'}
   $nav=Start-Process -FilePath $exe -ArgumentList $navArgs -PassThru
  }else{
   # fallback: navegador padrao via shell; -PassThru costuma ser $null
   $nav=Start-Process -FilePath $url -PassThru
  }
  if($null -ne $nav){$navPid=[int]$nav.Id}
 }
 $apiPid=0
 if($null -ne $api){$apiPid=[int]$api.Id}
 $nodePid=0
 if($null -ne $node){$nodePid=[int]$node.Id}
 $ident=[ordered]@{launcher_pid=$PID;node_pid=$nodePid;api_pid=$apiPid;
  navegador_pid=$navPid;porta=$Porta;url=$url;api_url=$ApiUrl}
 $json=$ident | ConvertTo-Json -Compress
 if($PidFile -ne ''){
  [IO.File]::WriteAllText($PidFile,$json,(New-Object Text.UTF8Encoding($false)))
 }
 Write-Output $json
 $esperaId=0
 if($null -ne $node){$esperaId=[int]$node.Id}
 elseif($null -ne $api){$esperaId=[int]$api.Id}
 if($DuracaoSegundos -gt 0){
  Wait-Process -Id $esperaId -Timeout $DuracaoSegundos -ErrorAction SilentlyContinue
 }else{
  Wait-Process -Id $esperaId
 }
}finally{
 if($null -ne $node -and -not $node.HasExited){
  Stop-Process -Id $node.Id -Force -ErrorAction SilentlyContinue
 }
 if($null -ne $api -and -not $api.HasExited){
  Stop-Process -Id $api.Id -Force -ErrorAction SilentlyContinue
 }
}
