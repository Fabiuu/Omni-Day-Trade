# v22m2f2 (decisão registrada + contrato de preflight do Driver).
# Preflight ANTES de qualquer janela: valida o pacote SEM fallback.
# 1) MANIFEST.commit: regex exata de 40 hex minusculas e IGUAL a -CodeHash.
# 2) Guard de caminho do zip: nome NAO pode comecar com / ou letra de
#    drive, nem conter '..' ou backslash (mesmo guard do empacotamento).
# 3) Presenca + sha256 de CADA arquivo listado.
# Saida: rc 0 e uma linha PREFLIGHT_OK; qualquer falha = throw nomeando
# o campo (nunca valores, argv ou PIN).
[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][string]$ManifestPath,
 [Parameter(Mandatory=$true)][string]$CodeHash
)
$ErrorActionPreference='Stop'
if($CodeHash -notmatch '^[0-9a-f]{40}$'){throw 'CONFIG_INVALID:CodeHash'}
if(-not (Test-Path $ManifestPath)){throw 'CONFIG_INVALID:MANIFEST.ausente'}
$man=Get-Content -Encoding UTF8 -Raw $ManifestPath | ConvertFrom-Json
if([string]$man.commit -notmatch '^[0-9a-f]{40}$'){throw 'CONFIG_INVALID:MANIFEST.commit'}
if([string]$man.commit -ne $CodeHash){throw 'CONFIG_INVALID:CodeHashDivergeManifest'}
$pkgDir=Split-Path -Parent $ManifestPath
$n=0
foreach($prop in $man.files.PSObject.Properties){
 $rel=[string]$prop.Name
 if($rel.StartsWith('/') -or $rel -match '^[A-Za-z]:' -or ($rel.Split('/') -contains '..') -or $rel.Contains([char]92)){throw 'CONFIG_INVALID:MANIFEST.path'}
 $p=Join-Path $pkgDir $rel
 if(-not (Test-Path $p)){throw 'CONFIG_INVALID:MANIFEST.missing'}
 $sha=(Get-FileHash -Algorithm SHA256 $p).Hash.ToLower()
 if($sha -ne [string]$prop.Value){throw 'CONFIG_INVALID:MANIFEST.hash'}
 $n++
}
Write-Output ("PREFLIGHT_OK files={0}" -f $n)
