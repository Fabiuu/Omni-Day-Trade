# build_payload.ps1 - monta installer\payload para o Inno compilar .
# decisao registrada: instalador Inno + updater + icone, setup no Drive.
# Roda NO WINDOWS do Driver, num checkout do SHA aprovado:
#   powershell -NoProfile -ExecutionPolicy Bypass -File installer\build_payload.ps1 -RepoDir C:\caminho\OmniDayT
# Pre-requisitos na maquina de build: Node LTS (para o export estatico
# do painel) e curl.exe (Windows 10+ ja traz). O ALVO nao precisa de
# NADA instalado: o payload leva Python embeddable proprio (v22x35.1).
# Regra dura: so a pasta do projeto; NAO varre rede; NAO pede admin.
param(
 [Parameter(Mandatory=$true)][string]$RepoDir,
 [Parameter(Mandatory=$true)][string]$EvidencePath,
 [Parameter(Mandatory=$true)][string]$Commit,
 [string]$EmbedVersion='3.13.17',
 [string]$LlmService='',
 [string]$LlmUsername='',
 # Bug 7: so build de TESTE (CI) pode levar evidencia placeholder;
 # build de verdade exige evidencia DRY do MESMO commit, com zip.
 [switch]$PermitirEvidenciaTeste
)
# -LlmService/-LlmUsername (Driver 22:21): NOMES das entradas do
# Credential Manager usadas pelo runner (nao segredos). Default: as
# envs ODT_CFG_LLM_SERVICE/ODT_CFG_LLM_USERNAME da sessao de build.
# Vao em payload\llm-labels.json: app aberto pelo Explorer/logon NAO
# herda as envs do wrapper, entao o bootstrap le o arquivo.
if(-not $LlmService){$LlmService=$env:ODT_CFG_LLM_SERVICE}
if(-not $LlmUsername){$LlmUsername=$env:ODT_CFG_LLM_USERNAME}
if(-not $LlmService -or -not $LlmUsername){
 throw 'labels LLM ausentes: passe -LlmService/-LlmUsername ou defina ODT_CFG_LLM_SERVICE/ODT_CFG_LLM_USERNAME na sessao de build'
}
# -Commit: SHA git (40 hex) do checkout - o launcher do continuo exige
# --runner-commit com 40 chars; vai em payload\COMMIT.
if($Commit -notmatch '^[0-9a-f]{40}$'){throw 'Commit precisa ser o SHA git completo (40 hex)'}
$ErrorActionPreference='Stop'
# v22x36b (Driver 16:38, PS 5.1): stderr de comando nativo (npm notice,
# warning de pip) virava NativeCommandError com ErrorActionPreference=Stop
# e abortava o script no meio. Todo nativo passa pelo Invoke-Native:
# ErrorActionPreference Continue so em volta da chamada + checagem de
# $LASTEXITCODE (stderr benigno tolerado, falha real NUNCA mascarada).
function Invoke-Native([string]$Exe,[string[]]$Argumentos){
 $prev=$ErrorActionPreference
 $ErrorActionPreference='Continue'
 try{
  & $Exe @Argumentos
  if($LASTEXITCODE -ne 0){throw "$Exe $Argumentos saiu com codigo $LASTEXITCODE"}
 }finally{
  $ErrorActionPreference=$prev
 }
}
$inst=Join-Path $RepoDir 'installer'
$payload=Join-Path $inst 'payload'
$iss=Get-Content (Join-Path $inst 'omni_day_trade.iss') -Raw
# Fonte unica da versao: a linha #define MyAppVersion do .iss
$m=[regex]::Match($iss,'#define MyAppVersion "([^"]+)"')
if(-not $m.Success){throw 'MyAppVersion nao encontrada no .iss'}
$versao=$m.Groups[1].Value
Write-Output "VERSAO $versao"
# Bug 15: -Commit era aceito sem conferir o checkout; payload podia
# sair com VERSION de uma versao e COMMIT/rodape de outro commit (ou
# de arvore modificada), parecendo build antigo/errado no painel.
# Fail-closed: checkout git exige HEAD == -Commit e arvore rastreada
# limpa (payload/saida sao untracked e nao contam). Sem .git (export
# de fonte) nao ha como conferir: avisa, sem inventar procedencia.
if(Test-Path (Join-Path $RepoDir '.git')){
 $head=''
 try{ $head=(& git -C $RepoDir rev-parse HEAD 2>$null | Select-Object -First 1).Trim() }catch{ $head='' }
 if($head -ne $Commit){ throw "Commit diverge do checkout: HEAD=$head -Commit=$Commit (build recusado, bug 15)" }
 $sujo=@(& git -C $RepoDir status --porcelain --untracked-files=no 2>$null)
 if($LASTEXITCODE -ne 0){ throw 'git status falhou no checkout (build recusado, bug 15)' }
 if($sujo.Count -gt 0){ throw ('checkout com alteracoes nao commitadas: ' + ($sujo -join '; ') + ' (build recusado, bug 15)') }
}else{
 Write-Output 'AVISO_BUG15: RepoDir sem .git; -Commit nao conferido contra checkout'
}

if(Test-Path $payload){Remove-Item $payload -Recurse -Force}
New-Item -ItemType Directory -Path $payload | Out-Null
New-Item -ItemType Directory -Path (Join-Path $payload 'data') | Out-Null
New-Item -ItemType Directory -Path (Join-Path $payload 'work') | Out-Null

# 1. App (motor + painel estatico FastAPI + launcher)
$appDir=Join-Path $payload 'app'
New-Item -ItemType Directory -Path $appDir | Out-Null
# Pacotes python do app: sementes fixas + DERIVADOS dos imports do
# proprio codigo empacotado (#347: analysis faltando fez a rota do
# medidor responder 500 no instalado). Regra: todo diretorio da raiz
# com __init__.py importado (from X / import X em qualquer ponto do
# arquivo) por engine/scripts/ops, ou por outro pacote derivado, entra
# no payload em fixpoint. Pacote novo importado pelas rotas entra
# junto no instalador em vez de quebrar so no PC.
$sementes=@('engine','scripts','ops')
$fixos=@('vendor','vendored','references')
$pacotesRaiz=@(Get-ChildItem $RepoDir -Directory | Where-Object { Test-Path (Join-Path $_.FullName '__init__.py') } | ForEach-Object { $_.Name })
$derivados=@{}
$fila=@($sementes)
while($fila.Count -gt 0){
 $novos=@()
 foreach($p in $fila){
  $hits=@(Get-ChildItem (Join-Path $RepoDir $p) -Recurse -Filter *.py -File |
   Select-String -Pattern '^\s*(?:from|import)\s+([A-Za-z_]\w*)' -AllMatches |
   ForEach-Object { $_.Matches } | ForEach-Object { $_.Groups[1].Value } | Sort-Object -Unique)
  foreach($h in $hits){
   if($pacotesRaiz -contains $h -and -not $derivados.ContainsKey($h) -and $sementes -notcontains $h){
    $derivados[$h]=$true; $novos+=$h
   }
  }
 }
 $fila=$novos
}
$copiar=@($sementes)+@($fixos)+@($derivados.Keys | Sort-Object)
Write-Output ('PAYLOAD_PACOTES: ' + ($copiar -join ', '))
foreach($p in $copiar){
 robocopy (Join-Path $RepoDir $p) (Join-Path $appDir $p) /E /NFL /NDL /NJH /NJS /XD __pycache__ .git | Out-Null
}
# Verificacao POS-copia por CONJUNTO de arquivos: robocopy tolera
# falha silenciosa e um dir PARCIAL passaria num Test-Path simples.
# Compara os arquivos relativos fonte x appDir por pacote (fora os
# caches que o proprio robocopy exclui). Faltando qualquer arquivo,
# o BUILD falha aqui com os NOMES, muito antes de o payload virar
# instalador e chegar quebrado ao alvo.
$naoCopiados=@()
foreach($p in $copiar){
 $src=Join-Path $RepoDir $p; $dst=Join-Path $appDir $p
 $esperados=@(Get-ChildItem $src -Recurse -File | Where-Object { $_.FullName -notmatch '__pycache__|\.pytest_cache|\.git[\\/]' } | ForEach-Object { $_.FullName.Substring($src.Length + 1) } | Sort-Object)
 $copiados=@(Get-ChildItem $dst -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.FullName -notmatch '__pycache__|\.pytest_cache|\.git[\\/]' } | ForEach-Object { $_.FullName.Substring($dst.Length + 1) } | Sort-Object)
 $faltam=@($esperados | Where-Object { $copiados -notcontains $_ })
 if($faltam.Count -gt 0){ $naoCopiados+=($p + ': ' + ($faltam -join ', ')) }
}
if($naoCopiados.Count -gt 0){ throw ('PAYLOAD_INCOMPLETO: nao copiados: ' + ($naoCopiados -join '; ')) }
# Lista VERIFICADA no disco: o bootstrap do app instalado confere
# (preflight fail-closed, #347). Faltando qualquer pacote, o app
# NAO sobe e reporta os nomes, em vez de instalar quebrado.
[IO.File]::WriteAllText((Join-Path $appDir 'PACOTES_ESPERADOS.txt'),((@($sementes)+@($derivados.Keys) | Sort-Object) -join "`n") + "`n",(New-Object Text.UTF8Encoding($false)))

# Camada de COMPILACAO (#347): payload\pacotes-check.isi com um
# #ifnexist por pacote sobre um arquivo REAL ja verificado acima. O
# .iss inclui esse arquivo: faltando pacote, o ISCC falha com #error
# citando o pacote - instalador quebrado nao e mais geravel. Sem o
# .isi (compilar sem rodar este script) o #include falha igual.
# Cobertura: exclusao de pacote INTEIRO; completude por arquivo fica
# na verificacao de build acima e no MANIFEST.sha256 em runtime.
$linhasChk=New-Object System.Collections.Generic.List[string]
foreach($p in ($copiar | Sort-Object)){
 $primeiro=@(Get-ChildItem (Join-Path $appDir $p) -Recurse -File | Where-Object { $_.FullName -notmatch '__pycache__|\.pytest_cache|\.git[\\/]' } | Sort-Object FullName | Select-Object -First 1)
 if($primeiro.Count -eq 0){ throw ('PAYLOAD_INCOMPLETO: pacote vazio: ' + $p) }
 $rel='payload\' + $primeiro[0].FullName.Substring($payload.Length + 1).Replace('/','\')
 $linhasChk.Add('#ifnexist "' + $rel + '"')
 $linhasChk.Add('#error "PAYLOAD_INCOMPLETO: pacote ausente: ' + $p + '"')
 $linhasChk.Add('#endif')
}
[IO.File]::WriteAllText((Join-Path $payload 'pacotes-check.isi'),($linhasChk -join "`r`n") + "`r`n",(New-Object Text.UTF8Encoding($false)))
Copy-Item (Join-Path $RepoDir 'requirements.txt') $appDir
Copy-Item (Join-Path $RepoDir 'conftest.py') $appDir -ErrorAction SilentlyContinue

# 1b. MANIFEST.sha256 do app INSTALADO (Driver achado 1, pacote 45de2ec):
# sem .git no alvo, o launcher prova o commit por este manifesto
# (_confere_manifesto: linha 'commit:' + conjunto EXATO de arquivos,
# fora o proprio MANIFEST e caches __pycache__/.pytest_cache). Sem ele o
# motor NAO sobe (fail-closed), mesmo com DRY aceito.
$linhasMan = New-Object System.Collections.Generic.List[string]
$linhasMan.Add('commit: ' + $Commit)
Get-ChildItem $appDir -Recurse -File |
 Where-Object { $_.Name -ne 'MANIFEST.sha256' -and $_.FullName -notmatch '__pycache__|\.pytest_cache' } |
 Sort-Object FullName |
 ForEach-Object {
  $h = (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower()
  $rel = $_.FullName.Substring($appDir.Length + 1).Replace('\','/')
  $linhasMan.Add($h + '  ./' + $rel)
 }
[IO.File]::WriteAllText((Join-Path $appDir 'MANIFEST.sha256'),($linhasMan -join "`n") + "`n",(New-Object Text.UTF8Encoding($false)))

# 2. Painel estatico (export; a FastAPI serve - sem Node no alvo)
$webBuild=Join-Path $env:TEMP ('omni-web-build-' + [guid]::NewGuid().ToString('N'))
robocopy (Join-Path $RepoDir 'web') $webBuild /E /NFL /NDL /NJH /NJS /XD node_modules .next | Out-Null
Push-Location $webBuild
try{
 if(Test-Path 'app\api'){Rename-Item 'app\api' '_api_node'}
 # update1: /mercado-preview e EXCLUSIVA do deploy Vercel preview (404
 # fora dele) e usa force-dynamic, incompativel com output:'export' -
 # fora do painel estatico do instalado.
 if(Test-Path 'app\mercado-preview'){Remove-Item 'app\mercado-preview' -Recurse -Force}
 $env:PAINEL_EXPORT='1'
 # T10: o build roda num diretorio temporario fora do repo (sem .git),
 # entao `git rev-parse HEAD` do escreve-versao.mjs falha e a versao vira
 # 'desconhecido'. Passa o commit via env para o rodape do painel
 # instalado mostrar o SHA real, igual a Vercel.
 $env:VERCEL_GIT_COMMIT_SHA=$Commit
 # Bug 15: versao X.Y.Z (fonte unica do .iss) para o rodape mostrar
 # vX.Y.Z + SHA; o export roda fora do repo, sem o .iss ao lado.
 $env:OMNI_APP_VERSION=$versao
 Invoke-Native 'npm.cmd' @('ci')
 Invoke-Native 'npm.cmd' @('run','build')
 if(Test-Path '_api_node'){Rename-Item '_api_node' 'app\api' -ErrorAction SilentlyContinue}
 if(-not (Test-Path 'out\index.html')){throw 'export do painel sem out\index.html'}
 robocopy 'out' (Join-Path $payload 'painel') /E /NFL /NDL /NJH /NJS | Out-Null
}finally{
 Pop-Location
 Remove-Item Env:PAINEL_EXPORT -ErrorAction SilentlyContinue
 Remove-Item Env:VERCEL_GIT_COMMIT_SHA -ErrorAction SilentlyContinue
 Remove-Item Env:OMNI_APP_VERSION -ErrorAction SilentlyContinue
 Remove-Item $webBuild -Recurse -Force -ErrorAction SilentlyContinue
}

# 3. Python embeddable (v22x35.1, Driver 16:29 achado 1): venv NAO e
# portavel (pyvenv.cfg e scripts apontam caminho absoluto da maquina de
# build). O payload leva o python-embed oficial + site-packages
# vendorizados pelo PROPRIO python do embed (get-pip), garantindo
# wheels win_amd64/cp313 compativeis. Prova no alvo limpo: roda sem
# Python instalado.
$pyDir=Join-Path $payload 'python'
$embedZip=Join-Path $env:TEMP ('python-' + $EmbedVersion + '-embed-amd64.zip')
$embedUrl=('https://www.python.org/ftp/python/' + $EmbedVersion + '/python-' + $EmbedVersion + '-embed-amd64.zip')
Invoke-Native 'curl.exe' @('-fsSL',$embedUrl,'-o',$embedZip)
Expand-Archive $embedZip -DestinationPath $pyDir -Force
# ._pth: habilita site-packages e a raiz do app (modo isolado do embed
# NAO adiciona cwd nem dir do script ao sys.path; 'import site' +
# 'Lib\site-packages' + '..\app' sao obrigatorios para -m engine.*).
$pth=Get-ChildItem $pyDir -Filter 'python*._pth' | Select-Object -First 1
if(-not $pth){throw 'python*._pth nao encontrado no embed extraido'}
$linhas=Get-Content $pth.FullName
$linhas=$linhas -replace '^#import site','import site'
if($linhas -notcontains 'Lib\site-packages'){$linhas+='Lib\site-packages'}
if($linhas -notcontains '..\app'){$linhas+='..\app'}
Set-Content $pth.FullName $linhas -Encoding ascii
$getPip=Join-Path $env:TEMP 'get-pip.py'
Invoke-Native 'curl.exe' @('-fsSL','https://bootstrap.pypa.io/get-pip.py','-o',$getPip)
Invoke-Native (Join-Path $pyDir 'python.exe') @($getPip,'--no-warn-script-location')
# constraints.txt (versoes exatas das transitivas, win_amd64/cp313) vale para os dois requirements.
# registro: requirements-aceite1.txt TAMBEM entra - e o ambiente
# pinado do runner de aceite (keyring + pywin32-ctypes: o runner le o
# token e as chaves LLM do Credential Manager via keyring.backends.
# Windows, imports TARDIOS que um smoke de painel NAO cobre). Sem ele
# o motor morria com ModuleNotFoundError: keyring no embed limpo.
Invoke-Native (Join-Path $pyDir 'python.exe') @('-m','pip','install','--no-warn-script-location','--constraint',(Join-Path $RepoDir 'constraints.txt'),'-r',(Join-Path $RepoDir 'requirements.txt'),'-r',(Join-Path $RepoDir 'requirements-aceite1.txt'))
$env:PYTHONDONTWRITEBYTECODE='1'
# Smoke do payload: o python do embed importa o motor SEM Python no alvo.
# Aspas: PS 5.1 remove aspas duplas literais de argumento nativo (o -c
# chegava como print(EMBED_OK) e dava NameError); so aspas simples no Python.
Invoke-Native (Join-Path $pyDir 'python.exe') @('-c',"import engine.api.painel_readonly_main;print('EMBED_OK')")
# Smoke do CAMINHO REAL do runner (Driver 22:39): backend Windows do
# keyring (token + chaves LLM) e o modulo do runner inteiro.
$runnerPath=(Join-Path $appDir 'scripts\aceite_1_live_demo.py')
Invoke-Native (Join-Path $pyDir 'python.exe') @('-c',("from keyring.backends.Windows import WinVaultKeyring;import importlib.util as u;s=u.spec_from_file_location('runner',r'" + $runnerPath + "');m=u.module_from_spec(s);s.loader.exec_module(m);print('RUNNER_IMPORT_OK')"))

# Sem __pycache__ no payload (o app instalado nasce com a arvore limpa)
Get-ChildItem $appDir -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
Remove-Item Env:PYTHONDONTWRITEBYTECODE -ErrorAction SilentlyContinue

# 4. Raiz do payload: updater, launcher, icone, VERSION
Copy-Item (Join-Path $inst 'updater.py') $payload
foreach($u in @('update_inplace.py','update_hooks.py','make_update_zip.py','guarda_token_repo.py')){Copy-Item (Join-Path $inst $u) $payload}
Copy-Item (Join-Path $inst 'Iniciar-Omni.bat') $payload
[IO.File]::WriteAllText((Join-Path $payload 'VERSION'),$versao,(New-Object Text.UTF8Encoding($false)))
[IO.File]::WriteAllText((Join-Path $payload 'COMMIT'),$Commit,(New-Object Text.UTF8Encoding($false)))
$llmLabels=@{llm_service=$LlmService;llm_username=$LlmUsername} | ConvertTo-Json -Compress
[IO.File]::WriteAllText((Join-Path $payload 'llm-labels.json'),$llmLabels,(New-Object Text.UTF8Encoding($false)))

# 4b. Evidencia de DRY do commit (v22x35.1, decisao registrada opcao a): o
# gate do launcher (_roda_checker) exige a evidencia ACEITA do mesmo
# commit + pin da conta DEMO do host - sem ela o motor NAO sobe
# (fail-closed de proposito). O Driver aponta -EvidencePath para o
# arquivo gerado no DRY de aceitacao, NA MAQUINA do host.
if(-not (Test-Path $EvidencePath)){throw "evidencia de DRY ausente: $EvidencePath (o motor nao sobe sem ela)"}
$evDir=Join-Path $payload 'evidence'
New-Item -ItemType Directory -Path $evDir | Out-Null
Copy-Item $EvidencePath (Join-Path $evDir 'dry-evidence.json')
# pacote7: o checker do PC abre o ZIP citado pelo manifesto AO LADO dele
# (dirname(evidence)/zip_name, sha256 exato); sem o zip a evidencia vira
# 'zip_ausente' e o motor nao sobe. Copia o zip e confere o sha256 aqui.
$evMan=$null
try{$evMan=Get-Content -Raw -Encoding UTF8 $EvidencePath | ConvertFrom-Json}catch{$evMan=$null}
$evZipNome=$null
if($evMan -and $evMan.PSObject.Properties['zip_name']){$evZipNome=[string]$evMan.zip_name}
# Bug 7: evidencia de outro commit/sem zip passava calada e o motor
# instalado caia em HALT gate_evidencia. Fail-closed no build; a
# excecao de teste e explicita (-PermitirEvidenciaTeste, so CI).
if(-not $PermitirEvidenciaTeste){
 if(-not $evMan){throw 'evidencia de DRY ilegivel: manifesto JSON invalido'}
 if([string]$evMan.code_hash -ne $Commit){throw 'evidencia de DRY de outro commit: code_hash diverge do -Commit'}
 if([string]$evMan.status -ne 'dry_ok' -or [int]$evMan.checker_rc -ne 0){throw 'evidencia de DRY nao aceita: status/checker_rc invalidos'}
 if(-not $evZipNome){throw 'evidencia de DRY sem zip_name: gate reprova sem o zip'}
 if(-not $evMan.PSObject.Properties['zip_sha256'] -or [string]$evMan.zip_sha256 -notmatch '^[0-9a-f]{64}$'){throw 'evidencia de DRY sem zip_sha256 valido'}
}
if($evZipNome){
 if([IO.Path]::GetFileName($evZipNome) -ne $evZipNome){throw "zip_name invalido no manifesto: $evZipNome"}
 $evZipOrigem=Join-Path (Split-Path -Parent (Resolve-Path $EvidencePath).Path) $evZipNome
 if(-not (Test-Path $evZipOrigem)){throw "zip da evidencia ausente ao lado do manifesto: $evZipNome (o motor nao sobe sem ele)"}
 if($evMan.PSObject.Properties['zip_sha256']){
  $evHash=(Get-FileHash $evZipOrigem -Algorithm SHA256).Hash.ToLower()
  if($evHash -ne ([string]$evMan.zip_sha256).ToLower()){throw 'sha256 do zip da evidencia diverge do manifesto'}
 }
 Copy-Item $evZipOrigem (Join-Path $evDir $evZipNome)
 Write-Output ('EVIDENCIA_ZIP_OK ' + $evZipNome)
}else{
 Write-Output 'EVIDENCIA_SEM_ZIP (build de TESTE com -PermitirEvidenciaTeste; motor nao sobe com ela)'
}

$bytes=(Get-ChildItem $payload -Recurse -File | Measure-Object Length -Sum).Sum
Write-Output ("PAYLOAD_OK {0} MB em {1}" -f [math]::Round($bytes/1MB,1),$payload)
Write-Output 'PROXIMO PASSO: compilar installer\omni_day_trade.iss com ISCC e conferir o sha256 do setup.'
