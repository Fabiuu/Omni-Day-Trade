# Run only after the operator has verified the real end of the DEMO trial.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$PastaOmni,
    [Parameter(Mandatory=$true)][string]$Ensaio,
    [Parameter(Mandatory=$true)][string]$PythonRel,
    [Parameter(Mandatory=$true)][string]$RepoRel,
    [Parameter(Mandatory=$true)][string]$Fechamento
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$etapa = 'pasta'
$log = $null
$stream = $null
$lease = $null
$gitHash = '^[0-9a-f]{40}$'
$shaHash = '^[0-9a-f]{64}$'
$utf8 = New-Object System.Text.UTF8Encoding($false)
$rows = New-Object 'System.Collections.Generic.List[object]'

function Guard($ok) { if (-not $ok) { throw 'gate recusado' } }
function SemLink([string]$p) {
    $i = Get-Item -LiteralPath $p -Force
    while ($null -ne $i) {
        Guard (-not ($i.Attributes -band [IO.FileAttributes]::ReparsePoint))
        if ($i -is [IO.FileInfo]) { $i = $i.Directory } else { $i = $i.Parent }
    }
}
function PathUnder([string]$base,[string]$rel) {
    Guard (-not [IO.Path]::IsPathRooted($rel) -and -not $rel.Contains(':'))
    $p = [IO.Path]::GetFullPath((Join-Path $base $rel))
    $prefix = $base.TrimEnd([char[]]'/\') + [IO.Path]::DirectorySeparatorChar
    Guard ($p.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase))
    return $p
}
function HashFile([string]$p) { return (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash.ToLowerInvariant() }
function Gate([string]$name,[bool]$ok,[hashtable]$hashes) {
    $rows.Add([ordered]@{ gate=$name; ok=$ok; utc=[DateTimeOffset]::UtcNow.ToString('o'); sha256=$hashes })
    $json = ConvertTo-Json -Depth 8 -InputObject ([ordered]@{schema=1; gates=@($rows.ToArray())})
    # Write via replace in the same directory; never resume or overwrite an earlier trial log.
    $tmp = $log + '.tmp'
    Guard (-not (Test-Path -LiteralPath $tmp))
    [IO.File]::WriteAllText($tmp, $json, $utf8)
    if ([IO.File]::Exists($log)) { [IO.File]::Replace($tmp, $log, [NullString]::Value) }
    else { [IO.File]::Move($tmp, $log) }
}
function NoSidecars([string]$p) {
    $directory = [IO.Path]::GetDirectoryName($p)
    $name = [IO.Path]::GetFileName($p)
    foreach ($s in @('-wal','-shm','-journal')) {
        Guard (-not @(Get-ChildItem -LiteralPath $directory -Force | Where-Object { $_.Name -ieq ($name+$s) }).Count)
    }
}
function ParseTime([string]$s) {
    Guard ($s -cmatch '^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(Z|[+-]\d\d:\d\d)$')
    return [DateTimeOffset]::Parse($s,[Globalization.CultureInfo]::InvariantCulture)
}
function RunPython([string[]]$argv) {
    & $py @argv 2>&1 | Out-Null
    Guard ($LASTEXITCODE -eq 0)
}

function PythonCode([string]$code) {
    $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($code))
    return "import base64;exec(base64.b64decode('$b64'))"
}

try {
    $base = (Get-Item -LiteralPath $PastaOmni -Force).FullName
    SemLink $base
    $item2 = PathUnder $base 'item2'
    Guard (-not (Test-Path -LiteralPath $item2))
    $ev = Join-Path $item2 'evidencia'
    [IO.Directory]::CreateDirectory($ev) | Out-Null
    SemLink $ev
    $leasePath = Join-Path $ev 'execucao.lock'
    $lease = [IO.File]::Open($leasePath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    $log = Join-Path $ev 'gates.json'
    Guard (-not (Test-Path -LiteralPath $log))
    Gate $etapa $true @{}
    $etapa = 'revisoes'
    $py = PathUnder $base $PythonRel
    $repo = PathUnder $base $RepoRel
    $gerador = PathUnder $repo 'scripts/item2_snapshot_offline.py'
    $medidor = PathUnder $repo 'analysis/medicao.py'
    foreach ($p in @($py,$repo,$gerador,$medidor)) { SemLink $p }
    $hashGerador = HashFile $gerador
    $hashMedidor = HashFile $medidor
    # Exact bytes validated in #430 and #429. Fail if either revision differs.
    Guard ($hashGerador -ceq '2156acfe84f2e358323aa54629133bd39856746afe943dc3ee89221802db0e62')
    Guard ($hashMedidor -ceq '2c43aea17f06fc0c6bb6583f14c2925bb16df23579986ebb78449568623fb8ae')
    Gate $etapa $true @{gerador=$hashGerador; medidor=$hashMedidor}

    $etapa = 'encerramento_demo'
    $work = PathUnder $base $Ensaio
    Guard ($work -ine $repo -and -not $work.StartsWith($item2+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase) -and $work -ine $item2 -and -not $work.StartsWith($repo+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase) -and -not $repo.StartsWith($work+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase))
    $atestado = PathUnder $work 'item2-fechamento.json'
    $aPath = PathUnder $work 'checkpoint-A.json'
    $bPath = PathUnder $work 'checkpoint-B.json'
    $rPath = PathUnder $work 'resumo-longa.json'
    foreach ($p in @($atestado,$aPath,$bPath,$rPath)) { SemLink $p }
    $at = Get-Content -LiteralPath $atestado -Raw -Encoding UTF8 | ConvertFrom-Json
    Guard (@($at.PSObject.Properties).Count -eq 12 -and $at.schema -eq 1 -and $at.exit_code -eq 0 -and $at.filhos_ativos -eq 0 -and $at.outros_escritores -eq 0 -and $at.intents_pendentes -eq 0)
    foreach ($n in @('schema','exit_code','filhos_ativos','outros_escritores','intents_pendentes','fechamento_epoch')) { Guard ($at.$n -is [int] -or $at.$n -is [long]) }
    Guard ($at.demonstrado_demo -is [bool] -and $at.demonstrado_demo)
    Guard ($at.build -cmatch $gitHash -and $at.pacote_sha256 -cmatch $shaHash -and $at.journal_sha256 -cmatch $shaHash)
    $aHash = HashFile $aPath; $bHash = HashFile $bPath; $rHash = HashFile $rPath
    Guard ($at.ultima_linha -cmatch ('^decisao=concluida partes=A,B resumo_sha256=' + $rHash + ' encerramento=ok$'))
    $fim = ParseTime $Fechamento
    Guard ($fim.ToUnixTimeSeconds() -eq $at.fechamento_epoch)
    $db = PathUnder $work $at.db_rel
    foreach ($p in @($db)) { SemLink $p }
    Guard ([IO.Path]::GetFileName($db) -ieq 'omni.db')
    $a = Get-Content -LiteralPath $aPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $b = Get-Content -LiteralPath $bPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $r = Get-Content -LiteralPath $rPath -Raw -Encoding UTF8 | ConvertFrom-Json
    Guard ($a.schema -eq 1 -and $b.schema -eq 1 -and $r.schema -eq 1 -and @($r.partes).Count -eq 2)
    Guard ($a.parte -ceq 'A' -and $b.parte -ceq 'B' -and $r.partes[0].parte -ceq 'A' -and $r.partes[1].parte -ceq 'B')
    foreach ($p in @($a,$b)) {
        Guard ($p.build -ceq $at.build -and $p.exe_sha256 -ceq $at.pacote_sha256 -and ($p.fim_utc-$p.inicio_utc) -eq 12600)
    }
    Guard ($b.inicio_utc -eq $a.fim_utc -and $fim.ToUnixTimeSeconds() -ge $b.fim_utc)
    Guard ($r.partes[0].checkpoint -ceq $aHash -and $r.partes[1].checkpoint -ceq $bHash -and $r.partes[1].checkpoint_anterior -ceq $aHash)
    foreach ($i in 0,1) {
        $cp = @($a,$b)[$i]
        Guard ($r.partes[$i].inicio_utc -eq $cp.inicio_utc -and $r.partes[$i].fim_utc -eq $cp.fim_utc)
    }
    Gate $etapa $true @{atestado=(HashFile $atestado); checkpoint_a=$aHash; checkpoint_b=$bHash; resumo=$rHash; pacote=$at.pacote_sha256}

    $etapa = 'copia_journal'
    NoSidecars $db
    RunPython @('-I','-c',(PythonCode "import pathlib,sys; p=pathlib.Path(sys.argv[1]); sys.exit(0 if p.is_file() and p.stat().st_nlink==1 else 1)"),$db)
    $info = Get-Item -LiteralPath $db -Force
    $bytes = $info.Length; $mtime = $info.LastWriteTimeUtc.Ticks
    Guard ($bytes -gt 0 -and $bytes -le 2GB)
    $staging = Join-Path $item2 'entrada'
    [IO.Directory]::CreateDirectory($staging) | Out-Null
    $copia = Join-Path $staging 'entrada-destacada.sqlite'
    # FileShare.None blocks concurrent handles on Windows; not a substitute for the operator's check.
    $stream = [IO.File]::Open($db,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::None)
    try {
        NoSidecars $db
        $algo = [Security.Cryptography.SHA256]::Create()
        try { $origHash = [BitConverter]::ToString($algo.ComputeHash($stream)).Replace('-','').ToLowerInvariant() }
        finally { $algo.Dispose() }
        Guard ($origHash -ceq $at.journal_sha256)
        $stream.Position = 0
        $dst = [IO.File]::Open($copia,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
        try { $stream.CopyTo($dst); $dst.Flush() } finally { $dst.Dispose() }
    } finally { $stream.Dispose(); $stream = $null }
    NoSidecars $db
    $info = Get-Item -LiteralPath $db -Force
    Guard ($origHash -ceq (HashFile $db) -and $origHash -ceq (HashFile $copia) -and $info.Length -eq $bytes -and $info.LastWriteTimeUtc.Ticks -eq $mtime)
    NoSidecars $db
    Gate $etapa $true @{origem=$origHash; copia=$origHash}

    # Native calls use the verified source tree; suppress its diagnostics as they may include paths.
    Push-Location -LiteralPath $repo
    try {
        $etapa = 'reconciliacao'
        $check = @'
import sqlite3, sys
from contextlib import closing
from decimal import Decimal
from pathlib import Path
p, settled, no_buy, wins = sys.argv[1:]
with closing(sqlite3.connect(Path(p).as_uri() + '?mode=ro&immutable=1', uri=True)) as c:
    if c.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
        raise SystemExit(2)
    states = dict(c.execute('SELECT state,count(*) FROM order_intents GROUP BY state'))
    profits = [Decimal(str(x)) for (x,) in c.execute("SELECT settle_profit FROM order_intents WHERE state='settled'") if x is not None]
    if set(states) - {'settled','resolved_no_buy'} or any(not x.is_finite() for x in profits):
        raise SystemExit(3)
    if (states.get('settled',0),states.get('resolved_no_buy',0),sum(x>0 for x in profits)) != tuple(map(int,(settled,no_buy,wins))):
        raise SystemExit(4)
'@
        $settled = [long]$b.totais.settled; $noBuy = [long]$b.totais.resolved_no_buy
        $wins = [long]$r.partes[0].acertos + [long]$r.partes[1].acertos
        Guard (($r.partes[0].trades + $r.partes[1].trades) -eq $settled -and ($r.partes[0].resolved_no_buy + $r.partes[1].resolved_no_buy) -eq $noBuy -and $wins -ge 0 -and $wins -le $settled)
        RunPython @('-I','-X','utf8','-c',(PythonCode $check),$copia,"$settled","$noBuy","$wins")
        Gate $etapa $true @{copia=$origHash; checkpoint_b=$bHash; resumo=$rHash}

        $etapa = 'gerador'
        $par = Join-Path $item2 'par-gerado'
        $runGenerator = 'import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module("scripts.item2_snapshot_offline",run_name="__main__")'
        RunPython @('-B','-I','-X','utf8','-c',(PythonCode $runGenerator),$repo,'--staging',$staging,'--saida',$par,'--sha256-copia',$origHash,'--horario-ensaio',$Fechamento)
        $pairs = @(Get-ChildItem -LiteralPath $par -File -Force)
        $gzs = @($pairs | Where-Object { $_.Name -cmatch '^backup_\d{8}_\d{6}_\d{6}\.db\.gz$' })
        Guard ($pairs.Count -eq 2 -and $gzs.Count -eq 1)
        $gz = $gzs[0].FullName; $man = $gz + '.manifest.json'
        SemLink $gz; SemLink $man
        $gzHash = HashFile $gz; $manHash = HashFile $man
        Gate $etapa $true @{gzip=$gzHash; manifesto=$manHash; copia=$origHash}

        $etapa = 'par_validado'
        $sqlite = Join-Path $item2 'snapshot-copia.db'
        $extract = @'
import gzip, hashlib, json, sqlite3, sys
from contextlib import closing
from pathlib import Path
sys.path.insert(0, sys.argv.pop(1))
from scripts.item2_snapshot_offline import sha256_par
p, m, d = map(Path, sys.argv[1:4])
sha, utc, gzip_sha = sys.argv[4:]
meta = json.loads(m.read_text(encoding='utf-8'))
limit = meta['raw_bytes']
if (type(limit) is not int or not 0 < limit <= 2**31 or meta['version'] != 1
    or meta['file'] != p.name or meta['format'] != 'db' or meta['bytes'] != p.stat().st_size
    or meta['sha256'] != gzip_sha or meta['sha256_origem'] != sha or meta['ensaio_utc'] != utc
    or meta['verified'] != 'sqlite_integrity_ok+sha256' or meta['sha256_par'] != sha256_par(meta)):
    raise SystemExit(2)
h = hashlib.sha256()
with gzip.open(p, 'rb') as source, d.open('xb') as target:
    left = limit
    while left:
        chunk = source.read(min(left, 2**20))
        if not chunk:
            raise SystemExit(3)
        h.update(chunk)
        target.write(chunk)
        left -= len(chunk)
    if source.read(1) or h.hexdigest() != sha:
        raise SystemExit(4)
with closing(sqlite3.connect(d.as_uri() + '?mode=ro&immutable=1', uri=True)) as c:
    if c.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
        raise SystemExit(5)
'@
        $utc = $fim.UtcDateTime.ToString("yyyy-MM-ddTHH:mm:ss'Z'",[Globalization.CultureInfo]::InvariantCulture)
        RunPython @('-B','-I','-X','utf8','-c',(PythonCode $extract),$repo,$gz,$man,$sqlite,$origHash,$utc,$gzHash)
        Gate $etapa $true @{gzip=$gzHash; manifesto=$manHash; sqlite=(HashFile $sqlite)}

        $etapa = 'amostra'
        $sample = @'
import sys
sys.path.insert(0, sys.argv.pop(1))
from analysis.medicao import gerar_relatorio
raise SystemExit(0 if gerar_relatorio(sys.argv[1])['resumo']['operacoes'] > 0 else 1)
'@
        RunPython @('-B','-I','-X','utf8','-c',(PythonCode $sample),$repo,$sqlite)
        Gate $etapa $true @{sqlite=$origHash}

        $etapa = 'export'
        $out = Join-Path $item2 'saida'
        RunPython @('-B','-I','-X','utf8',$medidor,'--db',$sqlite,'--saida',$out)
        $report = Join-Path $out 'relatorio.json'; $md = Join-Path $out 'relatorio.md'
        $rel = Get-Content -LiteralPath $report -Raw -Encoding UTF8 | ConvertFrom-Json
        $rootKeys = @('schema_version','resumo','por_par','por_hora','por_direcao','por_agente','notas')
        Guard (@($rel.PSObject.Properties).Count -eq $rootKeys.Count -and -not @($rel.PSObject.Properties | Where-Object { $_.Name -cnotin $rootKeys }).Count)
        foreach ($p in @($md,$report)) {
            Guard ((Get-Content -LiteralPath $p -Raw -Encoding UTF8) -notmatch 'login.?id|contract.?id|\b(?:VRTC?|CR)\d{5,}\b')
        }
        Guard ($gzHash -ceq (HashFile $gz) -and $manHash -ceq (HashFile $man) -and $origHash -ceq (HashFile $sqlite) -and $origHash -ceq (HashFile $copia))
        $sumKeys = @('operacoes','wins','losses','profit_total','origens','ignoradas','sem_agente','win_rate','ev')
        Guard (@($rel.resumo.PSObject.Properties).Count -eq $sumKeys.Count -and -not @($rel.resumo.PSObject.Properties | Where-Object { $_.Name -cnotin $sumKeys }).Count)
        Guard ($rel.resumo.operacoes -gt 0 -and ($rel.resumo.wins+$rel.resumo.losses) -eq $rel.resumo.operacoes -and ($rel.resumo.origens.real+$rel.resumo.origens.paper) -eq $rel.resumo.operacoes)
        $counts = [ordered]@{}
        $keys = @('n','wins','losses','win_rate','profit_total','ev')
        foreach ($cut in @('por_par','por_hora','por_direcao','por_agente')) {
            $counts[$cut] = [ordered]@{}
            foreach ($kv in $rel.$cut.PSObject.Properties) {
                Guard ($kv.Name -cmatch '^[A-Za-z0-9_.-]{1,64}$' -and $kv.Name -notmatch '^\d{5,}$')
                Guard (@($kv.Value.PSObject.Properties).Count -eq $keys.Count -and -not @($kv.Value.PSObject.Properties | Where-Object { $_.Name -cnotin $keys }).Count)
                $counts[$cut][$kv.Name] = $kv.Value.n
            }
        }
        $proof = [ordered]@{schema=1; ensaio_utc=$utc; build=$at.build; pacote_sha256=$at.pacote_sha256; sha256_gzip=$gzHash; sha256_manifesto=$manHash; sha256_sqlite=$origHash; sha256_json=(HashFile $report); sha256_md=(HashFile $md); operacoes=$rel.resumo.operacoes; recortes=$counts}
        $proofPath = Join-Path $ev 'manifesto-export.json'
        [IO.File]::WriteAllText($proofPath,(ConvertTo-Json -Depth 8 -InputObject $proof),$utf8)
        Gate $etapa $true @{manifesto_export=(HashFile $proofPath); agregados=$proof.sha256_json}
    } finally { Pop-Location }
    Write-Output 'item 2: evidencias locais prontas para revisao; nada publicado'
    exit 0
} catch {
    if ($null -ne $log) {
        try { Gate $etapa $false @{} } catch { [Console]::Error.WriteLine('gates.json nao atualizado') }
    }
    [Console]::Error.WriteLine('item 2 pendente: ' + $etapa)
    exit 1
} finally { if ($null -ne $lease) { $lease.Dispose() } }
