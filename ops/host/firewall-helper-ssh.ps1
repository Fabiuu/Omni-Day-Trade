# firewall-helper-ssh.ps1 v2 (v16, Driver 05:05 + decisão registrada):
# helper ADMIN do firewall do ensaio 3 nao-elevado - o UNICO processo
# elevado do harness (sessao SSH admin do Driver); supervisor/runner
# seguem SEM admin como na producao.
# RPC por ARQUIVO com allowlist ESTRITA (sem comando livre):
#   - show  rule name=all
#   - add   rule name=<Prefix>-* dir=out action=block program=<1 dos 3
#           paths fixos do venv>  (marca o corte: timeout CutTimeoutSec;
#           EMENDA Driver 19:53 item 3: nono arg OPCIONAL ttl=<5..600> (v22m2f: piso 5s para remocao agendada do corte)
#           por regra, p/ cortes que precisam viver mais que o padrao)
#   - delete rule name=<Prefix>-*
# Corte com TIMEOUT (padrao 90s): limpeza automatica conferida por
# re-query (OWN_RULE_CLEANUP_FAILED). Preflight add+cleanup antes do
# ready.json. Gate de colisao de prefixo na partida. No finally: regras
# proprias removidas e conferidas + TAREFA AGENDADA da sessao removida
# com ausencia verificada (HELPER_TASK_REMOVAL_FAILED). Caminhos e
# identidade da sessao sao PARAMETROS (v16; antes: literais 0459/0501).
param(
  [Parameter(Mandatory=$true)][string]$RehearsalRoot,
  [Parameter(Mandatory=$true)][string]$RulePrefix,
  [Parameter(Mandatory=$true)][string]$VenvRoot,
  [Parameter(Mandatory=$true)][string]$TaskName,
  [string]$RpcName = 'firewall-rpc',
  [int]$CutTimeoutSec = 90,
  [int]$MaxMinutes = 15
)
$ErrorActionPreference='Stop'
$r=$RehearsalRoot
$rpc=$r+'\'+$RpcName
$prefix=$RulePrefix
$venv=$VenvRoot
# Os 3 programs REAIS da arvore (venv python.exe + venv pythonw.exe +
# base pythonw.exe): a regra program-scoped so cobre estes.
$programs=@(($venv+'\venv\Scripts\python.exe'),($venv+'\venv\Scripts\pythonw.exe'),($venv+'\cpython313\pythonw.exe'))
New-Item -ItemType Directory -Force $rpc|Out-Null
$log=$rpc+'\admin-helper.log'

# === HELPER-FUNCOES-BEGIN ===
function HLog([string]$s){Add-Content $log ((Get-Date -Format o)+' '+$s)}
function Run-Netsh([string[]]$a){$out=& netsh @a 2>&1|Out-String -Stream;return @{Rc=$LASTEXITCODE;Out=@($out)}}
# Allowlist ESTRITA do RPC (sem comando livre): devolve '' (rejeitado),
# 'show', 'add' (corte) ou 'delete'.
function Test-HelperRequest([string[]]$a,[string]$Prefix,[string[]]$Programs){
  if($a.Count -eq 5 -and ($a -join '|') -eq 'advfirewall|firewall|show|rule|name=all'){return 'show'}
  # add: 8 args fixos + extras OPCIONAIS (v22m2c, decisão registrada):
  #   ttl=<30..600>  — so do helper (EMENDA Driver 19:53), NUNCA ao netsh
  #   remoteip=<1..16 IPv4 csv> — VAI ao netsh: corte SOMENTE nos IPs da
  #   Deriv, SEMPRE junto com program= (nunca regra global: o executor e
  #   o collector de producao seguem fora do escopo).
  if($a.Count -ge 8 -and $a.Count -le 10 -and ($a[0..3] -join '|') -eq 'advfirewall|firewall|add|rule' -and $a[4] -like ('name='+$Prefix+'-*') -and $a[5] -eq 'dir=out' -and $a[6] -eq 'action=block' -and $a[7].StartsWith('program=') -and $Programs -contains $a[7].Substring(8)){
   $ttlN=0;$ipN=0;$ok=$true
   if($a.Count -gt 8){
    foreach($x in @($a[8..($a.Count-1)])){
     if($x -match '^ttl=(\d{1,3})$'){$v=[int]$Matches[1];if($v -lt 5 -or $v -gt 600){$ok=$false};$ttlN++}
     elseif($x -match '^remoteip=([0-9A-Fa-f.,:]+)$'){
      # v22m2e (registro:30): a Deriv conecta via IPv6 (Cloudflare).
      # IPv4 E IPv6 estritos, 1..16 enderecos; SEM ranges/mascaras/any.
      $ips=$Matches[1].Split(',')
      if($ips.Count -lt 1 -or $ips.Count -gt 16){$ok=$false}
      foreach($ip in $ips){
       if($ip.IndexOf('.') -ge 0){
        $o=$ip.Split('.')
        if($o.Count -ne 4){$ok=$false;break}
        foreach($part in $o){$n=-1;if(-not [int]::TryParse($part,[ref]$n) -or $n -lt 0 -or $n -gt 255 -or $part.Length -gt 3){$ok=$false}}
        if($ip -eq '0.0.0.0'){$ok=$false}
       }else{
        $addr=$null
        if($ip.IndexOf(':') -lt 0 -or -not [System.Net.IPAddress]::TryParse($ip,[ref]$addr)){$ok=$false}
        elseif($addr.Equals([System.Net.IPAddress]::IPv6Any)){$ok=$false}
       }
      }
      $ipN++
     }else{$ok=$false}
    }
   }
   if($ok -and $ttlN -le 1 -and $ipN -le 1){return 'add'}
  }
  if($a.Count -eq 5 -and ($a[0..3] -join '|') -eq 'advfirewall|firewall|delete|rule' -and $a[4] -like ('name='+$Prefix+'-*')){return 'delete'}
  return ''
}
function Cleanup-Own(){
 $names=@(Get-NetFirewallRule -ErrorAction Stop|Where-Object {$_.DisplayName.StartsWith($prefix)}|Select-Object -ExpandProperty DisplayName -Unique)
 foreach($n in $names){$x=Run-Netsh @('advfirewall','firewall','delete','rule',('name='+$n));HLog ('cleanup '+$n+' rc='+$x.Rc)}
 if(@(Get-NetFirewallRule|Where-Object {$_.DisplayName.StartsWith($prefix)}).Count -ne 0){throw 'OWN_RULE_CLEANUP_FAILED'}
}
# Remocao da tarefa agendada da sessao com AUSENCIA VERIFICADA (o dono
# 05:01:12): falha propaga (nunca rc limpo com tarefa possivelmente viva).
function Remove-HelperTask([string]$Name){
 $t=Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
 if($null -ne $t){Unregister-ScheduledTask -TaskName $Name -Confirm:$false}
 if($null -ne (Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue)){throw 'HELPER_TASK_REMOVAL_FAILED'}
 HLog 'HELPER_TASK_ABSENCE_VERIFIED'
}
# === HELPER-FUNCOES-END ===

if ($MyInvocation.InvocationName -ne '.') {
$cutEnd=$null;$cutTtl=$CutTimeoutSec;$end=(Get-Date).AddMinutes($MaxMinutes)
try{
 $id=[Security.Principal.WindowsIdentity]::GetCurrent();$wp=[Security.Principal.WindowsPrincipal]::new($id)
 if(-not $wp.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){throw 'HELPER_NOT_ADMIN'}
 if(@(Get-NetFirewallRule|Where-Object {$_.DisplayName.StartsWith($prefix)}).Count -gt 0){throw 'PREFIX_COLLISION'}
 # Preflight rule uses the exclusive runtime while no runner exists.
 $test=$prefix+'-PREFLIGHT'
 try{
  $x=Run-Netsh @('advfirewall','firewall','add','rule',('name='+$test),'dir=out','action=block',('program='+$programs[0]))
  HLog ('PREFLIGHT_ADD rc='+$x.Rc)
  if($x.Rc -ne 0){throw 'PREFLIGHT_ADD_FAILED'}
 }finally{Cleanup-Own}
 HLog ('PREFLIGHT_PASS cleanup=0 admin_only_helper=true cut_timeout_s='+$CutTimeoutSec)
 [IO.File]::WriteAllText(($rpc+'\ready.json'),('{"ready":true,"admin_only_helper":true,"preflight_add_rc":0,"preflight_cleanup_rules":0,"cut_timeout_s":'+$CutTimeoutSec+'}'))
 while((Get-Date) -lt $end -and -not (Test-Path ($rpc+'\STOP'))){
  if($null -ne $cutEnd -and (Get-Date) -ge $cutEnd){Cleanup-Own;HLog ('CUT_TIMEOUT_'+$cutTtl+'S cleanup confirmed');$cutEnd=$null}
  foreach($f in @(Get-ChildItem $rpc -Filter '*.req.json'|Sort-Object Name)){
   $reply=$f.FullName.Replace('.req.json','.res.json')
   try{
    $q=Get-Content $f.FullName -Encoding UTF8 -Raw|ConvertFrom-Json;$a=@($q.Args)
    $kind=Test-HelperRequest $a $prefix $programs
    if($kind -eq ''){throw 'RPC_NOT_ALLOWLISTED'}
    if($kind -eq 'add' -and $null -eq $cutEnd){
     # ttl opcional por regra (padrao = CutTimeoutSec); v22m2c: ttl pode
     # vir em qualquer posicao extra (8..9) junto com remoteip=.
     $ttl=$CutTimeoutSec
     if($a.Count -gt 8){foreach($x in @($a[8..($a.Count-1)])){if($x -match '^ttl=(\d+)$'){$ttl=[int]$Matches[1]}}}
     $cutEnd=(Get-Date).AddSeconds($ttl);$cutTtl=$ttl
    }
    # ttl= e do HELPER, nunca chega ao netsh; remoteip= PASSA (escopo).
    $netshArgs=@($a[0..7])
    if($a.Count -gt 8){foreach($x in @($a[8..($a.Count-1)])){if($x.StartsWith('remoteip=')){$netshArgs+=$x}}}
    $res=Run-Netsh ([string[]]$netshArgs)
    if($a[2] -ne 'show'){HLog (($a[2..4] -join ' ')+' rc='+$res.Rc)}
    $json=$res|ConvertTo-Json -Compress
   }catch{$json=@{Rc=999;Out=@('RPC_REJECTED_OR_FAILED');error_class=$_.Exception.GetType().Name}|ConvertTo-Json -Compress;HLog 'RPC_REJECTED_OR_FAILED'}
   [IO.File]::WriteAllText(($reply+'.tmp'),$json);Move-Item ($reply+'.tmp') $reply -Force
   Remove-Item $f.FullName
  }
  Start-Sleep -Milliseconds 150
 }
}finally{
 try{Cleanup-Own;HLog 'HELPER_FINALLY_CLEAN'}finally{
  Remove-HelperTask $TaskName
 }
}
}
