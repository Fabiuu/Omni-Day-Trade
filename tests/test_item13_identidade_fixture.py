import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from scripts import sonda_item13_v1


def test_fixture_sintetica_preflight_forma_serie_completa_e_rejeita_artefato_ausente(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    fixture = tmp_path / 'fixture sintetica'
    fixture.mkdir()
    helper = repo / 'scripts/evidencia_harness/item13_identidade_fixture.py'
    agregador = Path(sonda_item13_v1.__file__)
    # Reproduz o layout e as flags do modo stage do preflight, sem executar probe.
    for script in (helper, agregador):
        shutil.copyfile(script, fixture / script.name)
    series = fixture / 'series'
    python = [sys.executable, '-E', '-s', '-S', '-B']
    subprocess.run([*python, str(fixture / helper.name), 'stage', str(series)],
                   check=True, capture_output=True, timeout=15)

    assert {arquivo.name for arquivo in series.iterdir()} == {
        f'episodio-{indice:02}.{ext}' for indice in range(10) for ext in ('json', 'xml')
    }
    comando = [*python, str(fixture / agregador.name), str(series)]
    resumo = subprocess.run(comando, check=True, capture_output=True, timeout=15)
    dados = json.loads(resumo.stdout)
    assert dados['amostras'] == dados['aquecimentos_excluidos'] == 40

    # O agregador deve falhar fechado, sem imprimir resumo parcial, nos dois formatos.
    for ext in ('json', 'xml'):
        artefato = series / f'episodio-09.{ext}'
        ausente = artefato.with_suffix('.ausente')
        artefato.rename(ausente)
        rejeitado = subprocess.run(comando, check=False, capture_output=True, timeout=15)
        ausente.rename(artefato)
        assert rejeitado.returncode != 0 and rejeitado.stdout == b''
        assert b'FileNotFoundError' in rejeitado.stderr and artefato.name.encode() in rejeitado.stderr


def test_probe_recusa_sid_inesperado_antes_de_tcp_sem_stdout(monkeypatch, capsys):
    import runpy
    from types import SimpleNamespace

    import pytest

    caminho = Path(__file__).resolve().parents[1] / 'scripts/evidencia_harness/item13_identidade_fixture.py'
    monkeypatch.syspath_prepend(str(caminho.parent.parent))
    probe = runpy.run_path(str(caminho))['probe']
    monkeypatch.setenv('SystemRoot', 'fixture-windows')

    def whoami_simulado(*_args, **_kwargs):
        return SimpleNamespace(stdout='"fixture-user","synthetic-sid-observed"\n')

    def tcp_nao_deve_executar(*_args, **_kwargs):
        pytest.fail('TCP nao pode rodar com a identidade errada')

    monkeypatch.setattr(subprocess, 'run', whoami_simulado)
    monkeypatch.setitem(probe.__globals__, 'tcp', tcp_nao_deve_executar)
    with pytest.raises(SystemExit) as rejeicao:
        probe(SimpleNamespace(sid='synthetic-sid-expected'))
    assert rejeicao.value.code == 23
    assert capsys.readouterr() == ('', 'ITEM13_IDENTITY_MISMATCH\n')


# --- Guards estaticos da emenda defensiva do preflight (spec 12-13/12) ---
# O ps1 so executa no runner Windows; aqui o contrato e verificado no
# texto versionado. A evidencia comportamental da mecanica .NET (timeout,
# dreno, stdin, evidencia parcial) vem do arnes local reportado no PR e da
# execucao instrumentada no runner.

REPO = Path(__file__).resolve().parents[1]
PS1 = (REPO / 'scripts/evidencia_harness/item13_isolamento_windows.ps1').read_text(encoding='utf-8')
WORKFLOW = (REPO / '.github/workflows/item13-isolamento-windows.yml').read_text(encoding='utf-8')


def test_ps1_stdin_fechado_e_teto_total_em_todo_filho():
    assert PS1.count('RedirectStandardInput = $true') >= 2  # probes e filhos diretos
    assert 'StandardInput.Close()' in PS1
    assert 'TETO_FILHO_MS = 20000' in PS1  # teto total inalterado, nunca subir
    assert not re.search(r'WaitForExit\(\s*\)', PS1)  # nunca espera sem teto


def test_ps1_agregador_direto_sob_teto_com_timeout_nomeado():
    # Caso de timeout do agregador: a chamada direta sem teto foi removida e
    # o agregador passa pelo mesmo helper limitado, que nomeia o filho.
    assert not re.search(r'&\s*\$pythonExe[^\n]*sonda_item13_v1\.py', PS1)
    assert "'agregador-sentinela'" in PS1
    assert PS1.count('Invoke-FilhoDireto') >= 3  # definicao + fixtures + agregador
    assert 'filho=$ImageAlias-$IdentityAlias' in PS1
    assert 'INCONCLUSIVO' in PS1 and 'estado=timeout-inconclusivo' in PS1


def test_ps1_diagnostico_e_log_so_depois_do_kill():
    assert 'stdout-parcial' in PS1 and 'stderr-parcial' in PS1
    idx_kill = PS1.index('$proc.Kill($true)')
    idx_diag = PS1.index('Get-DiagnosticoFilho $proc')
    idx_log = PS1.index('estado=timeout-inconclusivo')
    # regra dura: Kill primeiro; diagnostico e logging so DEPOIS
    assert idx_kill < idx_diag < idx_log
    # EOF retido: descendente NUNCA contado como limpo sem prova real Windows
    assert 'descendentes=nao-comprovados' in PS1


def test_ps1_evidencia_sempre_json_e_junit_ternario():
    assert 'Write-Evidencia' in PS1
    assert 'veredito = ' in PS1 and "'inconclusivo'" in PS1
    assert 'skipped' in PS1 and 'failure' in PS1  # inconclusivo != falha no JUnit
    assert 'item13-preflight-etapas.xml' in PS1


def test_workflow_gate_nunca_verde_sem_veredito_ok():
    assert "veredito -cne 'ok'" in WORKFLOW
    assert WORKFLOW.count('item13-preflight-etapas.xml') >= 2  # validacao + upload
    # v9: a regressao antivazamento roda ANTES do preflight (log publico sempre)
    assert 'item13-antivazamento-junit.xml' in WORKFLOW
    assert WORKFLOW.index('Regressao antivazamento') < WORKFLOW.index('Prova controles sinteticos')
    # v10/v11: scrub independente por XML com staging de nome DISTINTO; o
    # upload (inclusive always()) lista SO os sanitizados, nunca os brutos
    assert 'falhasScrub' in WORKFLOW
    assert 'item13-formato-junit.sanitizado.xml' in WORKFLOW
    assert 'item13-antivazamento-junit.sanitizado.xml' in WORKFLOW
    bloco_upload = WORKFLOW[WORKFLOW.index('upload-artifact'):]
    assert 'item13-formato-junit.xml' not in bloco_upload
    assert 'item13-antivazamento-junit.xml' not in bloco_upload


def test_ps1_projecao_antivazamento_executada_no_pwsh(tmp_path):
    """Regressao anti-vazamento NA CI: executa a projecao REAL (ConvertTo-
    LinhaPublica extraida do ps1 via AST) num pwsh de verdade e confere que
    prefixo valido + campo extra tipo segredo vira alias, valor fora da
    allowlist vira alias, e o JSON valido vira projecao fixa. Roda na suite
    (runners GA tem pwsh) e no job Windows do item 13 (workflow). Sem pwsh,
    falha explicita — nunca skip silencioso de uma guarda anti-vazamento."""
    pwsh = shutil.which('pwsh')
    assert pwsh, 'pwsh ausente: a regressao anti-vazamento precisa executar a projecao de verdade'
    ps1_path = REPO / 'scripts/evidencia_harness/item13_isolamento_windows.ps1'
    roteiro = tmp_path / 'projecao_antivazamento.ps1'
    roteiro.write_text("""
$ErrorActionPreference = 'Stop'
$toks = $null; $errs = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($args[0], [ref]$toks, [ref]$errs)
if ($errs.Count) { throw 'parse falhou' }
$f = $ast.Find({ param($a) $a -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $a.Name -eq 'ConvertTo-LinhaPublica' }, $true)
Invoke-Expression $f.Extent.Text
$casos = @(
    @('{"matches_sid": true, "tcp": "allowed", "senha": "s3cr3t"}', '[linha-fora-da-allowlist]'),
    @('{"matches_sid": true, "tcp": "C:\\Users\\x"}', '[linha-fora-da-allowlist]'),
    @('{"matches_sid": true, "tcp": "allowed"}', 'sonda matches_sid=true tcp=allowed'),
    @('{"matches_sid":true,"tcp":"denied"}', 'sonda matches_sid=true tcp=denied'),
    @('ITEM13_IDENTITY_MISMATCH', 'ITEM13_IDENTITY_MISMATCH')
)
foreach ($caso in $casos) {
    $r = ConvertTo-LinhaPublica $caso[0]
    if ($r -cne $caso[1]) { throw ('caso falhou: ' + $caso[0]) }
}
'PROJECAO-OK'
""", encoding='utf-8')
    r = subprocess.run([pwsh, '-NoProfile', '-File', str(roteiro), str(ps1_path)],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and 'PROJECAO-OK' in r.stdout, r.stderr


def test_ps1_arvore_omitida_por_teto_sem_job():
    # Fechamento v7 (revisao conjunta): coleta pos-Kill limitada nao existe em
    # PowerShell sem furar o teto; o timeout registra SEMPRE o marcador
    # pre-aprovado. Nenhum job/CIM em lugar nenhum do arquivo.
    assert 'omitida_por_teto' in PS1
    assert 'Start-ThreadJob -ScriptBlock' not in PS1
    assert 'Get-CimInstance' not in PS1
    assert 'Get-ArvorePosKill' not in PS1 and 'Get-ArvorePronta' not in PS1


def test_ps1_dreno_com_clamp_residual():
    # O sleep do dreno nunca passa do teto: cada dormida e o minimo entre o
    # passo e os milissegundos residuais.
    assert 'Min(25, [int]$restante)' in PS1
    assert 'Start-Sleep -Milliseconds 25' not in PS1


def test_ps1_saida_publica_projeta_campos_fixos():
    # Revisao da Muse: NUNCA devolver a linha de entrada; so projecao de
    # campos/valores da allowlist ou alias fixo (campo extra tipo segredo vira alias).
    corpo = PS1[PS1.index('function ConvertTo-LinhaPublica'):PS1.index('function Get-DiagnosticoFilho')]
    assert 'return $t' not in corpo and 'return $Texto' not in corpo
    assert "'sonda matches_sid='" in corpo
    assert '[linha-fora-da-allowlist]' in corpo
    assert 'PADROES_LINHA_PUBLICA' not in PS1 and 'ConvertTo-LogSeguro' not in PS1
    assert 'stdout-linhas=' in PS1 and 'stderr-linhas=' in PS1


def test_ps1_deadline_absoluto_desde_o_spawn():
    # Regra dura v4: o cronometro comeca no spawn do filho, antes de qualquer
    # setup (stdin, captura).
    corpo = PS1[PS1.index('function Invoke-Filho('):PS1.index('function Invoke-FilhoDireto')]
    idx_inicio = corpo.index('$relogio = [Diagnostics.Stopwatch]::StartNew()')
    assert idx_inicio < corpo.index('StandardInput.Close()')
    assert idx_inicio < corpo.index('BeginOutputReadLine()')


def test_ps1_espera_e_dreno_usam_tempo_restante():
    assert 'WaitForExit($TETO_FILHO_MS)' not in PS1  # nunca o teto cheio
    assert 'WaitForExit([int]$restante)' in PS1
    assert '$TETO_FILHO_MS - $relogio.ElapsedMilliseconds' in PS1
    # Borda v7: saida propria com prazo esgotado NUNCA e verde
    assert 'ElapsedMilliseconds -gt $TETO_FILHO_MS' in PS1
    assert 'prazo-esgotado-apos-saida' in PS1
    # Borda v8: aceitacao final pos-dreno reconfer o relogio (igualdade inclusa)
    assert 'ElapsedMilliseconds -ge $TETO_FILHO_MS' in PS1
    assert 'prazo-esgotado-apos-dreno' in PS1


def test_ps1_kill_garantido_em_excecao_de_setup():
    # Setup pos-spawn dentro do try/finally; o finally mata o filho se algo
    # entre o spawn e a espera lancar excecao.
    assert '$matarPendente = $true' in PS1
    assert 'if ($matarPendente) {' in PS1
    corpo = PS1[PS1.index('function Invoke-Filho('):PS1.index('function Invoke-FilhoDireto')]
    idx_spawn = corpo.index('[Diagnostics.Process]::Start')
    idx_finally = corpo.index('} finally {', idx_spawn)
    assert corpo.index('if ($matarPendente) {') > idx_finally
    # NENHUM Write-Host entre o spawn e o primeiro Kill (caminho de vida)
    assert 'Write-Host' not in corpo[idx_spawn:corpo.index('$proc.Kill($true)')]


def test_ps1_controle_externo_sem_afrouxar_veredito():
    # Destino local do runner e isento da filtragem de saida; o controle do
    # veredito usa destino externo anycast nos tres probes (python,
    # powershell e referencia) e segue exigindo denied durante.
    assert PS1.count("'1.1.1.1', '443'") == 3
    assert '$target.IPAddress, $port' not in PS1
    assert "Assert-Result $observed 'denied' 'durante/python'" in PS1
    assert "'denied' 'durante/powershell'" in PS1
    assert "'allowed' 'durante/outra-identidade'" in PS1
