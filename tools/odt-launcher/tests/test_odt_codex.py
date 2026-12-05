import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / 'odt_codex.py'


def harness(tmp_path, monkeypatch, output='', native_rc=1, listen=True):
    home = tmp_path / 'home'
    codex = home / '.local/bin/codex'
    pronto = home / 'odt-launcher/codex_pronto.py'
    codex.parent.mkdir(parents=True)
    pronto.parent.mkdir(parents=True)
    codex.write_text('#!/usr/bin/env python3\nimport sys\nsys.stdout.write(' + repr(output) + ')\nsys.exit(' + str(native_rc) + ')\n')
    codex.chmod(0o755)
    node = home / '.local/bin/node'
    node.write_text('#!/bin/sh\nexit 0\n')
    node.chmod(0o755)
    fcc = home / 'odt-launcher/venv/bin/fcc-codex'
    fcc.parent.mkdir(parents=True)
    fcc.write_text('#!/bin/sh\nexit 0\n')
    fcc.chmod(0o755)
    marker = home / 'pronto-called'
    pronto.write_text('from pathlib import Path\nPath(' + repr(str(marker)) + ').write_text("called")\nraise SystemExit(0)\n')
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('ODT_FCC_PORT', str(free_port()))
    spec = importlib.util.spec_from_file_location('odt_codex_under_test', SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.H = os.path.expanduser('~')
    module.ROOT = os.path.join(module.H, 'odt-launcher')
    module.STATE = os.path.join(module.H, '.odt-launcher', 'estado.json')
    module.LOG = os.path.join(module.H, 'logs-odt', 'launcher-troca.log')
    module.NATIVE_HOME = os.path.join(module.H, '.codex-odt')
    module.CODEX = os.path.join(module.H, '.local', 'bin', 'codex')
    module.PRONTO = os.path.join(module.ROOT, 'codex_pronto.py')
    listener = None
    thread = None
    port = int(os.environ['ODT_FCC_PORT'])
    if listen:
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(('127.0.0.1', port))
        listener.listen()
        listener.settimeout(2)
        def accept_once():
            try:
                conn, _ = listener.accept()
                conn.close()
            except OSError:
                pass
        thread = threading.Thread(target=accept_once, daemon=True)
        thread.start()
    return module, home, marker, listener, thread


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def invoke(module, tmp_path, monkeypatch):
    prompt = tmp_path / 'prompt.txt'
    prompt.write_text('do task')
    old_stdin = os.dup(0)
    fd = os.open(prompt, os.O_RDONLY)
    os.dup2(fd, 0)
    os.close(fd)
    monkeypatch.setattr(sys, 'argv', ['odt_codex.py'])
    try:
        return module.main()
    finally:
        os.dup2(old_stdin, 0)
        os.close(old_stdin)


def read_log(home):
    path = home / 'logs-odt/launcher-troca.log'
    return path.read_text() if path.exists() else ''


def finish(listener, thread):
    if listener:
        listener.close()
    if thread:
        thread.join(timeout=2)


def test_quota_switches_to_fcc_and_saves_retry(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, "You've hit your usage limit. Try again in 2 hours.", 1)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 0
        state = json.loads((home / '.odt-launcher/estado.json').read_text())
        assert state['modo'] == 'fcc'
        assert 7100 <= state['retry_ts'] - time.time() <= 7200
        assert marker.exists()
        assert 'TROCA' in read_log(home) and 'rc=1' in read_log(home)
    finally:
        finish(sock, thread)


def test_empty_nonquota_error_falls_back_without_saving_state(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, '', 2)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 0
        assert marker.exists()
        state = home / '.odt-launcher/estado.json'
        assert not state.exists() or json.loads(state.read_text()).get('modo') != 'fcc'
        assert 'FALLBACK para FCC; rc=2; saida vazia' in read_log(home)
    finally:
        finish(sock, thread)


def test_auth_error_falls_back_and_redacts_secret(tmp_path, monkeypatch):
    secret = 'sk-abcdefgh12345678'
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, 'ERROR: 401 Unauthorized token=' + secret, 1)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 0
        log = read_log(home)
        assert marker.exists() and 'FALLBACK' in log and '401 Unauthorized' in log
        assert secret not in log and 'abcdefgh12345678' not in log
    finally:
        finish(sock, thread)


def test_useful_non_auth_error_keeps_native_rc(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, 'Traceback boom na tarefa', 1)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 1
        assert not marker.exists()
        assert 'NAO troco; rc=1; Traceback boom na tarefa' in read_log(home)
    finally:
        finish(sock, thread)


def test_success_does_not_call_fcc(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, 'ok', 0)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 0
        assert not marker.exists()
    finally:
        finish(sock, thread)


def test_missing_fcc_returns_three_and_logs_native_reason(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, '', 2, listen=False)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 3
        assert any('Nao ha fallback' in l and 'rc=2; saida vazia' in l for l in read_log(home).splitlines())
    finally:
        finish(sock, thread)


def test_redact_and_motivo_format():
    m = importlib.util.module_from_spec(importlib.util.spec_from_file_location('redact_module', SOURCE))
    m.__spec__.loader.exec_module(m)
    secrets = 'sk-abcdefgh12345678 Bearer abcdefgh api_key=xyz token:foo SECRET=bar password baz Authorization=abc eyJabcdefghijk.abcdef'
    redacted = m.redact(secrets)
    assert 'sk-abcdefgh12345678' not in redacted and 'abcdefgh12345678' not in redacted
    assert 'Bearer abcdefgh' not in redacted and 'xyz' not in redacted and 'foo' not in redacted
    out = '\n'.join([''] + [str(i) + 'x' * 240 for i in range(7)])
    reason = m.motivo(9, out)
    assert reason.startswith('rc=9; ')
    lines = reason[6:].split(' | ')
    assert len(lines) == 5 and all(len(line) == 200 for line in lines)


def test_trusted_directory_error_falls_back(tmp_path, monkeypatch):
    output = 'Not inside a trusted directory and --skip-git-repo-check was not specified.\n'
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, output, 1)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 0
        assert marker.exists()
        assert 'FALLBACK' in read_log(home)
    finally:
        finish(sock, thread)


def test_no_such_file_no_longer_triggers_fallback(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, 'error: No such file or directory: foo.py\n', 1)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 1
        assert not marker.exists()
        assert 'NAO troco' in read_log(home)
    finally:
        finish(sock, thread)


def test_generic_log_in_no_longer_triggers_fallback(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, 'failed to log in to remote server X\n', 1)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 1
        assert not marker.exists()
    finally:
        finish(sock, thread)


@pytest.mark.parametrize('output', [
    'Please log in again\n',
    'run codex login first\n',
    'Not logged in\n',
    'failed to load config: bad toml\n',
])
def test_codex_own_login_phrases_fall_back(tmp_path, monkeypatch, output):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, output, 1)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 0
        assert marker.exists()
    finally:
        finish(sock, thread)


def prepare_git_repo(repo):
    repo.mkdir()
    subprocess.run(['git', 'init'], cwd=repo, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.email', 'test@example.com'], cwd=repo, check=True)
    subprocess.run(['git', 'config', 'user.name', 'Test'], cwd=repo, check=True)
    (repo / 'initial.txt').write_text('initial\n')
    subprocess.run(['git', 'add', 'initial.txt'], cwd=repo, check=True)
    subprocess.run(['git', 'commit', '-m', 'initial'], cwd=repo, check=True, capture_output=True)


def run_native_touch_case(tmp_path, monkeypatch, touch):
    repo = tmp_path / 'repo'
    prepare_git_repo(repo)
    monkeypatch.chdir(repo)
    m, home, marker, sock, thread = harness(tmp_path / 'harness', monkeypatch, '401 Unauthorized\n', 1)
    codex = home / '.local/bin/codex'
    script = '#!/usr/bin/env python3\nfrom pathlib import Path\nimport sys\n'
    if touch:
        script += "Path('tocado.txt').write_text('tocado\\n')\n"
    script += "sys.stdout.write('401 Unauthorized\\n')\nsys.exit(1)\n"
    codex.write_text(script)
    codex.chmod(0o755)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 0
        assert marker.exists()
        return read_log(home)
    finally:
        finish(sock, thread)


def test_fallback_after_native_touched_files_logs_warning(tmp_path, monkeypatch):
    log = run_native_touch_case(tmp_path, monkeypatch, True)
    assert 'AVISO: o nativo ja alterou arquivos' in log


def test_fallback_after_native_without_changes_does_not_log_warning(tmp_path, monkeypatch):
    log = run_native_touch_case(tmp_path, monkeypatch, False)
    assert 'AVISO: o nativo ja alterou' not in log


@pytest.mark.parametrize('output', [
    'Not inside a trusted directory\n',
    'pass --skip-git-repo-check to continue\n',
])
def test_trusted_directory_phrases_fall_back_separately(tmp_path, monkeypatch, output):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, output, 1)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 0
        assert marker.exists()
        assert 'FALLBACK' in read_log(home)
    finally:
        finish(sock, thread)


def invoke_args(module, tmp_path, monkeypatch, argv):
    prompt = tmp_path / 'prompt.txt'
    prompt.write_text('do task')
    old_stdin = os.dup(0)
    fd = os.open(prompt, os.O_RDONLY)
    os.dup2(fd, 0)
    os.close(fd)
    monkeypatch.setattr(sys, 'argv', argv)
    try:
        return module.main()
    finally:
        os.dup2(old_stdin, 0)
        os.close(old_stdin)


def test_exec_fora_de_repo_recebe_skip_git(tmp_path, monkeypatch):
    fora = tmp_path / 'fora'
    fora.mkdir()
    monkeypatch.chdir(fora)
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch)
    argv_file = home / 'argv.json'
    codex = home / '.local/bin/codex'
    codex.write_text('#!/usr/bin/env python3\nimport json, sys\njson.dump(sys.argv, open(' + repr(str(argv_file)) + ', "w"))\nsys.exit(0)\n')
    codex.chmod(0o755)
    try:
        assert invoke_args(m, tmp_path, monkeypatch, ['odt_codex.py', 'exec', '-s', 'workspace-write']) == 0
        recorded = json.loads(argv_file.read_text())
        assert recorded.index('--skip-git-repo-check') == recorded.index('exec') + 1
        assert 'FORA de repo git' in read_log(home)
    finally:
        finish(sock, thread)


def test_exec_em_repo_roda_na_raiz_sem_flag(tmp_path, monkeypatch):
    repo = tmp_path / 'repo'
    prepare_git_repo(repo)
    (repo / 'sub').mkdir()
    monkeypatch.chdir(repo / 'sub')
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch)
    argv_file = home / 'argv.json'
    codex = home / '.local/bin/codex'
    codex.write_text('#!/usr/bin/env python3\nimport json, os, sys\njson.dump({"argv": sys.argv, "cwd": os.getcwd()}, open(' + repr(str(argv_file)) + ', "w"))\nsys.exit(0)\n')
    codex.chmod(0o755)
    try:
        assert invoke_args(m, tmp_path, monkeypatch, ['odt_codex.py', 'exec', '-s', 'workspace-write']) == 0
        recorded = json.loads(argv_file.read_text())
        assert '--skip-git-repo-check' not in recorded['argv']
        assert recorded['cwd'] == str(repo.resolve())
        assert 'cwd em repo git' in read_log(home)
    finally:
        finish(sock, thread)


def test_wait_from_le_data_absoluta_do_texto_real(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch)
    texto = "You\u2019ve hit your usage limit. Upgrade to Plus to continue using Codex (https://chatgpt.com/explore/plus), or try again at Jan 3rd, 2027 12:20 AM."
    esperado = int(time.mktime(time.strptime('Jan 03 2027 12:20 AM', '%b %d %Y %I:%M %p')) - time.time())
    assert m.wait_from(texto) > 86400
    assert abs(m.wait_from(texto) - esperado) <= 5
    finish(sock, thread)


def test_wait_from_data_proxima():
    m = importlib.util.module_from_spec(importlib.util.spec_from_file_location('wait_from_module', SOURCE))
    m.__spec__.loader.exec_module(m)
    local = time.localtime(time.time() + 3 * 3600)
    texto = 'try again at %s %d, %d %02d:%02d %s' % (
        time.strftime('%b', local),
        int(time.strftime('%d', local)),
        int(time.strftime('%Y', local)),
        int(time.strftime('%I', local)),
        int(time.strftime('%M', local)),
        time.strftime('%p', local),
    )
    assert 10500 <= m.wait_from(texto) <= 10800


def test_cota_com_data_longe_tem_teto_de_24h_e_loga(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(
        tmp_path,
        monkeypatch,
        "You\u2019ve hit your usage limit. Upgrade to Plus to continue using Codex (https://chatgpt.com/explore/plus), or try again at Jan 3rd, 2027 12:20 AM.",
        1,
    )
    try:
        assert invoke(m, tmp_path, monkeypatch) == 0
        state = json.loads((home / '.odt-launcher/estado.json').read_text())
        assert state['modo'] == 'fcc'
        assert 86300 <= state['retry_ts'] - time.time() <= 86400
        assert marker.exists()
        log = read_log(home)
        assert 'proxima tentativa do nativo em' in log and 'teto 86400s' in log
    finally:
        finish(sock, thread)


def test_exec_com_C_respeita_o_alvo(tmp_path, monkeypatch):
    fora = tmp_path / 'fora'
    fora.mkdir()
    monkeypatch.chdir(fora)
    repo = tmp_path / 'repo'
    prepare_git_repo(repo)
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch)
    argv_file = home / 'argv.json'
    codex = home / '.local/bin/codex'
    codex.write_text('#!/usr/bin/env python3\nimport json, os, sys\njson.dump({"argv": sys.argv, "cwd": os.getcwd()}, open(' + repr(str(argv_file)) + ', "w"))\nsys.exit(0)\n')
    codex.chmod(0o755)
    try:
        argv = ['odt_codex.py', 'exec', '-C', str(repo), '-s', 'workspace-write']
        assert invoke_args(m, tmp_path, monkeypatch, argv) == 0
        recorded = json.loads(argv_file.read_text())
        assert '--skip-git-repo-check' not in recorded['argv']
        assert 'cwd em repo git' in read_log(home)
        assert recorded['cwd'] == str(fora.resolve())
    finally:
        finish(sock, thread)


def test_prepara_exec_nao_mexe_em_outros_comandos():
    m = importlib.util.module_from_spec(importlib.util.spec_from_file_location('prepara_module', SOURCE))
    m.__spec__.loader.exec_module(m)
    assert m.prepara_exec(['login']) == (['login'], None)
    assert m.prepara_exec([]) == ([], None)


def test_exec_fora_de_repo_com_flag_ja_presente_nao_duplica(tmp_path, monkeypatch):
    fora = tmp_path / 'fora'
    fora.mkdir()
    monkeypatch.chdir(fora)
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch)
    argv_file = home / 'argv.json'
    codex = home / '.local/bin/codex'
    codex.write_text('#!/usr/bin/env python3\nimport json, sys\njson.dump(sys.argv, open(' + repr(str(argv_file)) + ', "w"))\nsys.exit(0)\n')
    codex.chmod(0o755)
    try:
        argv = ['odt_codex.py', 'exec', '--skip-git-repo-check', '-s', 'workspace-write']
        assert invoke_args(m, tmp_path, monkeypatch, argv) == 0
        recorded = json.loads(argv_file.read_text())
        assert recorded.count('--skip-git-repo-check') == 1
    finally:
        finish(sock, thread)


def test_node_ausente_retorna_4_e_loga_caminho(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, listen=False)
    (home / '.local/bin/node').unlink()
    try:
        assert invoke(m, tmp_path, monkeypatch) == 4
        assert not marker.exists()
        assert any('ERRO ALTO' in l and str(home / '.local/bin/node') in l for l in read_log(home).splitlines())
    finally:
        finish(sock, thread)


def test_fcc_codex_sem_permissao_de_execucao_retorna_4(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, listen=False)
    (home / 'odt-launcher/venv/bin/fcc-codex').chmod(0o644)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 4
        assert not marker.exists()
        assert any('ERRO ALTO' in l and str(home / 'odt-launcher/venv/bin/fcc-codex') in l for l in read_log(home).splitlines())
    finally:
        finish(sock, thread)


def test_codex_ausente_retorna_4(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, listen=False)
    (home / '.local/bin/codex').unlink()
    try:
        assert invoke(m, tmp_path, monkeypatch) == 4
        assert not marker.exists()
        assert any('ERRO ALTO' in l and str(home / '.local/bin/codex') in l for l in read_log(home).splitlines())
    finally:
        finish(sock, thread)


def test_path_do_fcc_inclui_bin_dir_mesmo_com_path_minimo(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, "You've hit your usage limit. Try again in 2 hours.", 1)
    (home / 'odt-launcher/codex_pronto.py').write_text('import os\nfrom pathlib import Path\nPath(' + repr(str(home / 'path-visto')) + ').write_text(os.environ["PATH"])\nraise SystemExit(0)\n')
    monkeypatch.setenv('PATH', '/usr/bin:/bin')
    try:
        assert invoke(m, tmp_path, monkeypatch) == 0
        assert (home / 'path-visto').read_text().split(os.pathsep)[0] == str(home / '.local/bin')
    finally:
        finish(sock, thread)


def test_fcc_rc_127_loga_erro_alto_com_caminhos(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, "You've hit your usage limit. Try again in 2 hours.", 1)
    (home / 'odt-launcher/codex_pronto.py').write_text('raise SystemExit(127)\n')
    try:
        assert invoke(m, tmp_path, monkeypatch) == 127
        assert any('ERRO ALTO: FCC rc=127' in l and str(home / 'odt-launcher/venv/bin/fcc-codex') in l and str(home / '.local/bin/node') in l for l in read_log(home).splitlines())
    finally:
        finish(sock, thread)


def test_nativo_rc_127_loga_erro_alto(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, '', 127)
    try:
        assert invoke(m, tmp_path, monkeypatch) == 0
        assert any('ERRO ALTO: nativo rc=127' in l and str(home / '.local/bin/codex') in l for l in read_log(home).splitlines())
    finally:
        finish(sock, thread)


def test_erro_127_so_loga_se_rc_127(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch)
    try:
        m.erro_127('x', ['/p'], 1, '')
        assert 'ERRO ALTO' not in read_log(home)
        m.erro_127('x', ['/p'], 127, '')
        assert 'ERRO ALTO: x rc=127' in read_log(home)
    finally:
        finish(sock, thread)


def test_path_do_nativo_inclui_bin_dir_mesmo_com_path_minimo(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, '', 0, listen=False)
    (home / '.local/bin/codex').write_text('#!/usr/bin/env python3\nimport os\nfrom pathlib import Path\nPath(' + repr(str(home / 'path-nativo')) + ').write_text(os.environ["PATH"])\n')
    monkeypatch.setenv('PATH', '/usr/bin:/bin')
    try:
        assert invoke(m, tmp_path, monkeypatch) == 0
        assert (home / 'path-nativo').read_text().split(os.pathsep)[0] == str(home / '.local/bin')
    finally:
        finish(sock, thread)


def test_node_que_e_diretorio_retorna_4(tmp_path, monkeypatch):
    m, home, marker, sock, thread = harness(tmp_path, monkeypatch, listen=False)
    (home / '.local/bin/node').unlink()
    (home / '.local/bin/node').mkdir()
    try:
        assert invoke(m, tmp_path, monkeypatch) == 4
        assert not marker.exists()
        assert any('ERRO ALTO' in l and str(home / '.local/bin/node') in l for l in read_log(home).splitlines())
    finally:
        finish(sock, thread)
