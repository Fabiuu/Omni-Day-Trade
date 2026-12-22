# omni-tray.ps1 - bandeja do app INSTALADO (v22x35.1, decisao registrada/
# 18:06:27/18:30:29/21:36). Roda no logon (HKCU Run, opcao do
# assistente marcada por padrao) e ao abrir o Omni:
#   * sobe motor (launcher continuo) + relay + painel local ESCONDIDOS
#     (plano sai do bootstrap: token do Credential Manager + authorize
#     Deriv + pin da conta DEMO do host);
#   * icone na bandeja: Abrir painel (janela na tela da DIREITA),
#     Parar tudo (STOP_DONO via stop server local, sinal persistente),
#     Retomar, Sair (encerra os filhos);
#   * sem token no Credential Manager: sobe so o painel e abre a
#     Configuracao Inicial (decisao registrada - com token a tela e pulada,
#     abre direto no painel).
# SEM admin, so o usuario. NAO testado fora do Windows (sandbox nao
# tem pwsh): o host valida .
param(
 [string]$InstallDir='',
 [int]$ApiPorta=3100,
 [int]$StopPorta=8137
)
$ErrorActionPreference='Stop'
if($InstallDir -eq ''){
 # ops\painel -> app -> {app}
 $InstallDir=(Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
}
$pyExe=Join-Path $InstallDir 'python\python.exe'
if(-not (Test-Path $pyExe)){throw "python do payload ausente em $pyExe"}
# Nada grava em app\: sem bytecode em app\ (bootstrap, relay e painel sobem sem -B);
# filhos herdam esta env. Prova no ensaio (g): hash da arvore app\ igual.
$env:PYTHONDONTWRITEBYTECODE='1'

# Bug 12: bandeja identificavel. Versao vem do VERSION do payload
# (fonte unica do instalador); tooltip, baloes e cabecalho do menu
# mostram nome + versao + modo, nunca um icone generico sem dono.
$script:versaoOmni=''
try{
 $v=(Get-Content (Join-Path $InstallDir 'VERSION') -Raw).Trim()
 if($v -match '^\d+\.\d+\.\d+$'){$script:versaoOmni=$v}
}catch{}
$script:rotuloBandeja='Omni Day Trade (DEMO)'
if($script:versaoOmni -ne ''){
 $script:rotuloBandeja=('Omni Day Trade v{0} (DEMO)' -f $script:versaoOmni)
}
$script:orfaoRestou=$false

Add-Type -AssemblyName System.Windows.Forms,System.Drawing

# Bug 6: janela do painel e unica. Reabrir (atalho, bandeja ou segunda
# execucao) foca a janela 'Omni Day Trade' existente em vez de abrir
# outra; so abre janela nova se nenhuma existir.
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class OmniJanela {
  delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
  // Bug 12 (completa o bug 6): janela unica de verdade. Focar mantem a
  // primeira janela do painel e FECHA as duplicadas de mesmo titulo;
  // FecharTodas encerra as janelas da pilha anterior na subida de uma
  // bandeja nova, para a janela aberta ser sempre a da versao atual.
  public static bool Focar(string titulo) {
    bool achou = false;
    EnumWindows((h, l) => {
      if (!IsWindowVisible(h)) return true;
      var sb = new StringBuilder(256);
      GetWindowText(h, sb, sb.Capacity);
      if (sb.ToString() == titulo) {
        if (!achou) {
          ShowWindow(h, 9);
          SetForegroundWindow(h);
          achou = true;
        } else {
          PostMessage(h, 0x0010, IntPtr.Zero, IntPtr.Zero);
        }
      }
      return true;
    }, IntPtr.Zero);
    return achou;
  }
  public static int FecharTodas(string titulo) {
    int n = 0;
    EnumWindows((h, l) => {
      if (!IsWindowVisible(h)) return true;
      var sb = new StringBuilder(256);
      GetWindowText(h, sb, sb.Capacity);
      if (sb.ToString() == titulo) {
        PostMessage(h, 0x0010, IntPtr.Zero, IntPtr.Zero);
        n++;
      }
      return true;
    }, IntPtr.Zero);
    return n;
  }
}
"@
function Focar-PainelExistente {
 try { return [OmniJanela]::Focar('Omni Day Trade') } catch { return $false }
}


# Instancia unica: segunda execucao so foca o painel existente e sai
# (bug 6: nunca uma segunda janela; sem janela, abre uma).
# Bug 12: bandeja anterior encerrada a forca (setup/Sair) deixa o mutex
# ABANDONADO e WaitOne lanca AbandonedMutexException - a posse e nossa
# mesmo assim; sem tratar, a bandeja nova morria e o backend orfao da
# pilha antiga seguia vivo ao lado do launcher/motor novos.
$mutex=New-Object System.Threading.Mutex($false,'OmniDayTradeTray')
$mutexAdquirido=$false
try{$mutexAdquirido=$mutex.WaitOne(0)}
catch [System.Threading.AbandonedMutexException]{$mutexAdquirido=$true}
if(-not $mutexAdquirido){
 if(-not (Focar-PainelExistente)){
  Start-Process ('http://127.0.0.1:{0}/' -f $ApiPorta)
 }
 exit 0
}

$script:filhos=@()

function ConvertTo-OmniArgLine([string[]]$Argumentos){
 # update1 (causa provada do ERR_CONNECTION_REFUSED no PC): o
 # Start-Process -ArgumentList recebe string[] e JUNTA os itens com
 # espaco, SEM aspas. Com pasta de instalacao contendo espaco
 # (ex.: "...Omni Day Trade\OmniDayTrade"), o bootstrap recebia
 # "Day Trade\OmniDayTrade" como argumento solto e o plano nao saia.
 # Aqui cada argumento com espaco ou aspa vai entre aspas (barra do
 # fim dobrada, aspa interna escapada) e a LINHA pronta vai para o
 # -ArgumentList. Prova dinamica: workflow prova-caminho-espaco.yml.
 $itens=@()
 foreach($a in $Argumentos){
  if($null -eq $a -or $a -eq ''){$itens+='""';continue}
  if($a -notmatch '[\s"]'){$itens+=$a;continue}
  $b=$a -replace '(\\+)$','$1$1'
  $b=$b -replace '(\\*)"','$1$1\"'
  $itens+=('"'+$b+'"')
 }
 return ($itens -join ' ')
}

function Start-OmniFilho([string]$Exe,[string[]]$Argumentos,[string]$WorkDir){
 $p=Start-Process -FilePath $Exe -ArgumentList (ConvertTo-OmniArgLine $Argumentos) `
   -WorkingDirectory $WorkDir -WindowStyle Hidden -PassThru
 $script:filhos+=$p
 return $p
}

function Get-OmniPlano {
 # pythonw nao tem stdout: roda o python.exe ESCONDIDO com redirect.
 $tmp=Join-Path $env:TEMP ('omni-plano-' + [guid]::NewGuid().ToString('N') + '.json')
 try{
  $p=Start-Process -FilePath $pyExe `
    -ArgumentList (ConvertTo-OmniArgLine @('-m','engine.application.omni_app_bootstrap','--install-dir',$InstallDir)) `
    -WorkingDirectory (Join-Path $InstallDir 'app') `
    -RedirectStandardOutput $tmp -WindowStyle Hidden -Wait -PassThru
  if($p.ExitCode -ne 0){return $null}
  return (Get-Content $tmp -Raw | ConvertFrom-Json)
 }finally{
  Remove-Item $tmp -Force -ErrorAction SilentlyContinue
 }
}

function Start-OmniMotor {
 $plano=Get-OmniPlano
 if($null -eq $plano){return $false}
 if($plano.sem_token){return $false}
 if($plano.sem_config_llm){
  # v22x35.1 (Driver 22:21): labels LLM da maquina ausentes
  # (ODT_CFG_LLM_SERVICE/ODT_CFG_LLM_USERNAME) - o motor NAO sobe
  # sem LLM; avisa em vez de falhar calado.
  $script:semConfigLLM=$true
  return $false
 }
 Start-OmniFilho $plano.motor[0] ($plano.motor[1..($plano.motor.Count-1)]) (Join-Path $InstallDir 'app') | Out-Null
 # decisao registrada: a versao instalada tem a integracao Vercel LIGADA.
 # O relay e default OFF sem ODT_RELAY_ENABLED=1 (sem a env ele sai
 # sem abrir socket); as credenciais vem do Credential Manager
 # (servico ODT_CFG_RELAY) no proprio processo do relay.
 $env:ODT_RELAY_ENABLED='1'
 Start-OmniFilho $plano.relay[0] ($plano.relay[1..($plano.relay.Count-1)]) (Join-Path $InstallDir 'app') | Out-Null
 return $true
}

function Start-OmniPainel {
 # Painel local (API FastAPI + estatico v7) com as rotas da
 # Configuracao Inicial ligadas e a ponte de parada no stop server.
 $env:OMNIDAYT_CONFIG_LOCAL='1'
 # PARAR TUDO local: NAO usa ponte - com forex_root setado (a ps1 leva
 # -ApiLeituraRoot -> OMNIDAYT_FOREX_ROOT), /api/forex/stop do painel
 # grava o STOP_DONO DIRETO no work (v22x351, modo ARQUIVO).
 $ps1=Join-Path $InstallDir 'app\ops\painel\iniciar-painel.ps1'
 $pwsh=(Get-Process -Id $PID).Path
 Start-OmniFilho $pwsh @('-NoProfile','-ExecutionPolicy','Bypass','-File',$ps1,
  '-StandaloneDir',(Join-Path $InstallDir 'app'),
  '-EstaticoDir',(Join-Path $InstallDir 'painel'),
  '-ApiPorta',[string]$ApiPorta,
  '-ApiLeituraDb',(Join-Path $InstallDir 'data\omni.db'),
  '-ApiLeituraRoot',(Join-Path $InstallDir 'work'),
  '-ApiRepoDir',(Join-Path $InstallDir 'app'),
  '-PythonExe',(Join-Path $InstallDir 'python\pythonw.exe'),
  '-SemNavegador') $InstallDir | Out-Null
}

function Get-Navegador {
 $candidatos=@(
  "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
  "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
  "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
  "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe")
 foreach($c in $candidatos){if(Test-Path $c){return $c}}
 return ''
}

function Log-TrayErro([string]$Onde,$Erro){
 try{
  $dir=Join-Path $InstallDir 'work'
  if(-not (Test-Path -LiteralPath $dir)){New-Item -ItemType Directory -Force -Path $dir | Out-Null}
  $linha=('{0} {1} tipo={2} linha={3} msg={4}' -f (Get-Date -Format 's'),$Onde,
   $Erro.Exception.GetType().FullName,$Erro.InvocationInfo.ScriptLineNumber,
   ($Erro.Exception.Message -replace '\r?\n',' '))
  Add-Content -LiteralPath (Join-Path $dir 'tray-erro.log') -Value $linha -Encoding UTF8
 }catch{
  # log nunca derruba a bandeja
  $script:logFalhou=$true
 }
}

function Abrir-Painel([string]$Caminho='/') {
 # Bug 6: painel ja aberto = foca a janela existente, nao duplica.
 if($Caminho -eq '/' -and (Focar-PainelExistente)){ return }
 $url=('http://127.0.0.1:{0}{1}' -f $ApiPorta,$Caminho)
 [string]$exe=[string](@(Get-Navegador)[0])
 if($exe -eq ''){Start-Process $url;return}
 # decisao registrada: a janela do app abre na tela da DIREITA
 # (monitor com maior Bounds.X; com um monitor so, a propria tela).
 $telas=[System.Windows.Forms.Screen]::AllScreens
 $alvo=$telas | Sort-Object { $_.Bounds.X } -Descending | Select-Object -First 1
 $x=$alvo.Bounds.X + [int]($alvo.Bounds.Width*0.04)
 $y=$alvo.Bounds.Y + [int]($alvo.Bounds.Height*0.04)
 $w=[int]($alvo.Bounds.Width*0.9)
 $h=[int]($alvo.Bounds.Height*0.9)
 # pacote7 (achado do Driver no PC, PS 5.1): ArgumentList precisa de string[]
# tipado e -FilePath de string unica; o literal em parenteses virava Object[].
 [string[]]$argsNav=@(
  ('--app={0}' -f $url),
  ('--window-position={0},{1}' -f $x,$y),
  ('--window-size={0},{1}' -f $w,$h))
 try{
  Start-Process -FilePath ([string]$exe) -ArgumentList $argsNav -ErrorAction Stop
 }catch{
  # pacote7: erro COMPLETO (mensagem, tipo e linha) em work\tray-erro.log; sem
  # segredo. Cai no navegador padrao para o assistente nao ficar sem abrir.
  Log-TrayErro 'Abrir-Painel' $_
  try{Start-Process $url}catch{Log-TrayErro 'Abrir-Painel-fallback' $_}
 }
}

function Parar-Tudo {
 # decisao registrada: PARAR TUDO local = STOP_DONO direto no work_root,
 # via a rota do proprio painel local (sempre viva; a sentinela e
 # persistente - o watchdog honra mesmo com o motor caido).
 try{
  Invoke-WebRequest -Method POST -UseBasicParsing -TimeoutSec 5 `
   -Uri ('http://127.0.0.1:{0}/api/forex/stop' -f $ApiPorta) | Out-Null
  $icone.BalloonTipText='PARAR TUDO enviado (STOP_DONO gravado).'
 }catch{
  $icone.BalloonTipText='Painel local nao respondeu.'
 }
 $icone.ShowBalloonTip(4000)
}

function Retomar {
 try{
  Invoke-WebRequest -Method POST -UseBasicParsing -TimeoutSec 5 `
   -Uri ('http://127.0.0.1:{0}/api/forex/resume' -f $ApiPorta) | Out-Null
  $icone.BalloonTipText='Retomar enviado (STOP_DONO removido).'
 }catch{
  $icone.BalloonTipText='Painel local nao respondeu.'
 }
 $icone.ShowBalloonTip(4000)
}

function Parar-Filhos {
 foreach($f in $script:filhos){
  if($null -ne $f -and -not $f.HasExited){
   # arvore inteira (o launcher cria filhos proprios)
   $ids=@($f.Id)
   for($i=0;$i -lt $ids.Count;$i++){
    $filhosCim=@(Get-CimInstance Win32_Process -Filter ("ParentProcessId=" + $ids[$i]) -ErrorAction SilentlyContinue)
    foreach($c in $filhosCim){$ids+=[int]$c.ProcessId}
   }
   foreach($pidKill in ($ids | Sort-Object -Descending)){
    Stop-Process -Id $pidKill -Force -ErrorAction SilentlyContinue
   }
  }
 }
}

function Get-BackendOrfao {
 # Bug 12: relay/painel desta instalacao ainda vivos quando ESTA
 # bandeja sobe sao orfaos da pilha anterior (o mutex prova que nao ha
 # bandeja viva dona deles). Identificacao estreita: mesma sessao,
 # linha de comando dentro desta pasta e papel conhecido. Motor e
 # runner NUNCA entram: o launcher tem lock proprio e matar o motor
 # pode interromper settlement; backup/updater tambem ficam fora.
 $prefixo=$InstallDir.TrimEnd('\')+'\'
 $cmp=[System.StringComparison]::OrdinalIgnoreCase
 $sessao=(Get-Process -Id $PID).SessionId
 $papeis=@('relay_demo_continuo.py','iniciar-painel.ps1',
  'engine.api.painel_readonly_main','server.js')
 $achados=@()
 foreach($pr in @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)){
  if($pr.ProcessId -eq $PID -or $pr.SessionId -ne $sessao){continue}
  if(@('powershell.exe','pythonw.exe','python.exe','node.exe') -notcontains $pr.Name){continue}
  $cmd=[string]$pr.CommandLine
  $exe=[string]$pr.ExecutablePath
  if($cmd.IndexOf($prefixo,$cmp) -lt 0 -and
     -not $exe.StartsWith($prefixo,$cmp)){continue}
  foreach($papel in $papeis){
   if($cmd.IndexOf($papel,$cmp) -ge 0){$achados+=$pr;break}
  }
 }
 return $achados
}

function Parar-BackendOrfao {
 # Encerra o relay/painel orfao e CONFIRMA a saida (re-varredura) antes
 # de subir a pilha nova: sem isso o painel novo morria no bind da
 # porta e o relay duplicava. Se algo restar, avisa na bandeja.
 try{
  for($tentativa=0;$tentativa -lt 6;$tentativa++){
   $orfaos=@(Get-BackendOrfao)
   if($orfaos.Count -eq 0){return}
   foreach($o in $orfaos){
    Stop-Process -Id $o.ProcessId -Force -ErrorAction SilentlyContinue
   }
   Start-Sleep -Milliseconds 500
  }
  if(@(Get-BackendOrfao).Count -gt 0){
   $script:orfaoRestou=$true
   try{throw 'backend_orfao_restou'}catch{Log-TrayErro 'Parar-BackendOrfao' $_}
  }
 }catch{
  $script:orfaoRestou=$true
  Log-TrayErro 'Parar-BackendOrfao' $_
 }
}

# --- sobe os filhos ---
# Bug 12: janela e backend da pilha anterior saem ANTES da pilha nova;
# a janela que Abrir-Painel abrir em seguida e da versao atual.
try{[void][OmniJanela]::FecharTodas('Omni Day Trade')}catch{}
Parar-BackendOrfao
$motorOk=Start-OmniMotor
Start-OmniPainel

# --- icone da bandeja ---
$icoPath=Join-Path $InstallDir 'omni.ico'
if($script:versaoOmni -ne ''){
 # icone versionado (bug 4): o cache do Windows e por caminho; a
 # bandeja com omni.ico podia mostrar a logo antiga/sem identidade.
 $icoVersionado=Join-Path $InstallDir ('omni-{0}.ico' -f $script:versaoOmni)
 if(Test-Path $icoVersionado){$icoPath=$icoVersionado}
}
$icone=New-Object System.Windows.Forms.NotifyIcon
if(Test-Path $icoPath){$icone.Icon=New-Object System.Drawing.Icon($icoPath)}
else{$icone.Icon=[System.Drawing.SystemIcons]::Application}
$icone.Text=$script:rotuloBandeja
$icone.BalloonTipTitle=$script:rotuloBandeja
$icone.BalloonTipIcon=[System.Windows.Forms.ToolTipIcon]::Info
$icone.Visible=$true

$menu=New-Object System.Windows.Forms.ContextMenuStrip
$miCabecalho=$menu.Items.Add($script:rotuloBandeja)
$miCabecalho.Enabled=$false
$menu.Items.Add('-') | Out-Null
$miAbrir=$menu.Items.Add('Abrir painel')
$miAbrir.add_Click({ Abrir-Painel '/' })
$miParar=$menu.Items.Add('PARAR TUDO')
$miParar.add_Click({ Parar-Tudo })
$miRetomar=$menu.Items.Add('Retomar')
$miRetomar.add_Click({ Retomar })
$menu.Items.Add('-') | Out-Null
$miSair=$menu.Items.Add('Sair')
$miSair.add_Click({
 Parar-Filhos
 $icone.Visible=$false
 $icone.Dispose()
 try{$mutex.ReleaseMutex()}catch{}
 [System.Windows.Forms.Application]::Exit()
})
$icone.ContextMenuStrip=$menu
$icone.add_DoubleClick({ Abrir-Painel '/' })

if($script:orfaoRestou){
 $icone.BalloonTipText='ATENCAO: relay/painel da versao anterior nao encerrou. Feche o Omni antigo e reabra.'
 $icone.ShowBalloonTip(8000)
 Abrir-Painel '/'
}elseif($script:semConfigLLM){
 $icone.BalloonTipText='Config LLM da maquina ausente (ODT_CFG_LLM_*). Motor parado - fale com o Driver.'
 $icone.ShowBalloonTip(8000)
 Abrir-Painel '/'
}elseif($motorOk){
 $icone.BalloonTipText='Omni operando (DEMO). Painel no monitor da direita.'
 $icone.ShowBalloonTip(4000)
 Abrir-Painel '/'
}else{
 # Sem token (1a execucao): Configuracao Inicial - com o token ja no
 # Credential Manager esta tela e PULADA (decisao registrada).
 $icone.BalloonTipText='Configure o token Deriv DEMO para ligar o motor.'
 $icone.ShowBalloonTip(6000)
 Abrir-Painel '/config'
}

# Aviso de update (decisao registrada): work\update-status.json gravado pelo
# updater; mostra "Atualizado para vX" uma unica vez (marca avisado).
try{
 $us=Join-Path $InstallDir 'work\update-status.json'
 if(Test-Path $us){
  $ud=Get-Content $us -Raw | ConvertFrom-Json
  if($ud.status -eq 'atualizado' -and -not $ud.avisado){
   $icone.BalloonTipText=('Atualizado para v' + $ud.versao)
   $icone.ShowBalloonTip(8000)
   $ud | Add-Member -NotePropertyName avisado -NotePropertyValue $true -Force
   [IO.File]::WriteAllText($us,($ud | ConvertTo-Json -Compress),(New-Object Text.UTF8Encoding($false)))
  }
 }
}catch{}

# Aviso "atualizacao disponivel" (pacote 7, SO aviso): 1x por dia (e 2 min
# apos abrir = boot) roda o updater em modo --checar ESCONDIDO, que so consulta a
# release e grava work\update-disponivel.json; nada e baixado nem instalado
# sozinho. A cada 10 min a bandeja le o arquivo e mostra UM balao por
# versao + muda o item do menu. Instalar = clique do usuario no menu.
$script:updAvisada=''
$idxUpd=$menu.Items.IndexOf($miSair)-1
$menu.Items.Insert($idxUpd,(New-Object System.Windows.Forms.ToolStripMenuItem('Verificar atualizacoes')))
$miUpd=$menu.Items[$idxUpd]
$miUpd.add_Click({
 try{
  $pw=Join-Path $InstallDir 'python\pythonw.exe'
  $up=Join-Path $InstallDir 'updater.py'
  Start-Process -FilePath $pw -ArgumentList (ConvertTo-OmniArgLine @($up,'--install-dir',$InstallDir,'--modo','zip')) -WindowStyle Hidden
 }catch{}
})
$timerChecaUpd=New-Object System.Windows.Forms.Timer
$timerChecaUpd.Interval=86400000
$timerChecaUpd.add_Tick({
 try{
  $timerChecaUpd.Interval=86400000
  $pw=Join-Path $InstallDir 'python\pythonw.exe'
  $up=Join-Path $InstallDir 'updater.py'
  Start-Process -FilePath $pw -ArgumentList (ConvertTo-OmniArgLine @($up,'--install-dir',$InstallDir,'--checar')) -WindowStyle Hidden
 }catch{}
})
$timerChecaUpd.Interval=120000
$timerChecaUpd.Start()
$timerLeUpd=New-Object System.Windows.Forms.Timer
$timerLeUpd.Interval=600000
$timerLeUpd.add_Tick({
 try{
  $uf=Join-Path $InstallDir 'work\update-disponivel.json'
  if(Test-Path $uf){
   $ud2=Get-Content $uf -Raw | ConvertFrom-Json
   if($ud2.status -eq 'disponivel'){
    $miUpd.Text=('Atualizacao disponivel: v' + $ud2.versao + ' (clique para instalar)')
    if($script:updAvisada -ne [string]$ud2.versao){
     $icone.BalloonTipText=('Atualizacao disponivel: v' + $ud2.versao + '. Nada foi instalado; use o menu da bandeja para atualizar.')
     $icone.ShowBalloonTip(8000)
     $script:updAvisada=[string]$ud2.versao
    }
   }
  }else{$miUpd.Text='Verificar atualizacoes'}
 }catch{}
})
$timerLeUpd.Start()

# Aviso de queda (decisao registrada e 17:16; so aviso, nunca bloqueia):
# o motor continuo grava work\alerta-queda.json {alerta, motivo, dias, ts}.
# A bandeja le a cada 60 s SEM config manual (o work e InstallDir\work),
# mostra o aviso no tooltip e um balao na transicao (e de novo a cada 6 h
# enquanto durar). Arquivo ausente, invalido ou velho (>3 h) = sem aviso.
$script:alertaAtivo=$false
$script:alertaBalaoEm=[datetime]::MinValue
$timerAlerta=New-Object System.Windows.Forms.Timer
$timerAlerta.Interval=60000
$timerAlerta.add_Tick({
 try{
  $on=$false
  $af=Join-Path $InstallDir 'work\alerta-queda.json'
  if(Test-Path $af){
   $d=Get-Content $af -Raw | ConvertFrom-Json
   $idade=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-[int64]$d.ts
   if($d.alerta -eq $true -and $idade -ge 0 -and $idade -le 10800){$on=$true}
  }
  if($on){
   $icone.Text='Omni (DEMO) - ATENCAO: acerto abaixo do break-even'
   if((-not $script:alertaAtivo) -or (((Get-Date)-$script:alertaBalaoEm).TotalHours -ge 6)){
    $icone.BalloonTipText='ATENCAO: o acerto da janela ficou abaixo do break-even por 3 dias seguidos. So aviso, nada foi bloqueado.'
    $icone.ShowBalloonTip(8000)
    $script:alertaBalaoEm=Get-Date
   }
   $script:alertaAtivo=$true
  }elseif($script:alertaAtivo){
   $icone.Text=$script:rotuloBandeja
   $script:alertaAtivo=$false
  }
 }catch{}
})
$timerAlerta.Start()

[System.Windows.Forms.Application]::Run()
