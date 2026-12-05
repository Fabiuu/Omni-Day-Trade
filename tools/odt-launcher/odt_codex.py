#!/usr/bin/env python3
"""odt-codex: Codex nativo (ChatGPT) com troca automatica para o perfil FCC (127.0.0.1:8082)
quando a cota nativa acaba, e volta ao nativo quando a cota renova.
Uso (igual ao codex): odt_codex.py exec ... < /tmp/task.txt
Tudo fora de pasta de repo: estado em ~/.odt-launcher, log em ~/logs-odt/launcher-troca.log.
Segredos: nenhum aqui dentro (token do FCC vive em ~/odt-launcher/home/.fcc/.env, chmod 600)."""
import json, os, re, socket, subprocess, sys, tempfile, time
from datetime import datetime, timezone
H = os.path.expanduser('~')
ROOT = os.path.join(H, 'odt-launcher')
STATE = os.path.join(H, '.odt-launcher', 'estado.json')
LOG = os.path.join(H, 'logs-odt', 'launcher-troca.log')
NATIVE_HOME = os.path.join(H, '.codex-odt')
CODEX = os.path.join(H, '.local', 'bin', 'codex')
PRONTO = os.path.join(ROOT, 'codex_pronto.py')
BIN_DIR = os.path.join(H, '.local', 'bin')
NODE = os.path.join(BIN_DIR, 'node')
FCC_CODEX = os.path.join(ROOT, 'venv', 'bin', 'fcc-codex')
QUOTA = re.compile(r"usage limit|hit your .{0,40}limit|rate.?limit|too many requests|\b429\b|insufficient_quota|quota (exceeded|exhausted)|limit (has been )?reached", re.I)
DEFAULT_WAIT = 3600
MAX_WAIT = 86400
AUTH_CFG = re.compile(r"unauthorized|\b401\b|\b403\b|not logged in|please log in|codex login|trusted directory|skip-git-repo-check|invalid (api )?key|authentication|auth(orization)? (failed|error)|config(uration)? (error|invalid)|failed to load config", re.I)
SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"Bearer\s+\S+", re.I),
    re.compile(r"(api[_-]?key|token|secret|password|authorization)\s*[=:]\s*\S+", re.I),
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_.-]+"),
]

def redact(text):
    for pattern in SECRET_PATTERNS:
        text = pattern.sub('[REDACTED]', text)
    return text

def motivo(rc, out):
    lines = [line[:200] for line in redact(out).splitlines() if line.strip()][:5]
    return 'rc=%d; ' % rc + (' | '.join(lines) if lines else 'saida vazia')

def saida_util(out):
    ignored = ('Reading prompt from stdin', 'WARNING:', '[odt-codex]')
    for line in out.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(ignored) or re.fullmatch(r'-+', stripped):
            continue
        return True
    return False

def log(msg):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, 'a') as f:
        f.write(datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ') + ' ' + msg + '\n')
    print('[odt-codex] ' + msg, file=sys.stderr)

def load():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}

def save(d):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(d, open(STATE, 'w'))
    os.chmod(STATE, 0o600)

def wait_from(text):
    m = re.search(r"in (\d+) (minute|hour|day)s?", text, re.I)
    if m:
        n = int(m.group(1)); u = m.group(2).lower()
        return n * {'minute': 60, 'hour': 3600, 'day': 86400}[u]
    # Fuso: a mensagem do Codex nao traz fuso; assumimos a hora local do host. Erro de fuso nao trava nada:
    # main limita a espera a MAX_WAIT (24h), entao o nativo e re-testado de qualquer jeito.
    d = re.search(r"try again at ([A-Z][a-z]{2}) (\d{1,2})(?:st|nd|rd|th)?, (\d{4}) (\d{1,2}):(\d{2}) (AM|PM)", text)
    if d:
        try:
            alvo = time.mktime(time.strptime('%s %s %s %s:%s %s' % (d.group(1), d.group(2), d.group(3), d.group(4), d.group(5), d.group(6)), '%b %d %Y %I:%M %p'))
            return max(60, int(alvo - time.time()))
        except ValueError:
            pass
    return DEFAULT_WAIT

def binarios_ausentes(caminhos):
    return [c for c in caminhos if not (os.path.isfile(c) and os.access(c, os.X_OK))]

def env_com_bin(base):
    env = dict(base)
    env['PATH'] = BIN_DIR + os.pathsep + env.get('PATH', '')
    return env

def erro_127(quem, caminhos, rc, out):
    if rc == 127:
        log('ERRO ALTO: %s rc=127 (comando nao encontrado); caminhos tentados: %s ; %s' % (quem, ', '.join(caminhos), motivo(rc, out)))

def run(cmd, env, stdin_path, cwd=None):
    tail = []
    with open(stdin_path, 'rb') as fin:
        p = subprocess.Popen(cmd, env=env, stdin=fin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace', cwd=cwd)
        for line in p.stdout:
            sys.stdout.write(line); sys.stdout.flush()
            tail.append(line)
            if len(tail) > 400: tail.pop(0)
        rc = p.wait()
    return rc, ''.join(tail)

def fcc_up():
    try:
        socket.create_connection(('127.0.0.1', int(os.environ.get('ODT_FCC_PORT', '8082'))), timeout=3).close(); return True
    except Exception:
        return False

def git_status():
    try:
        r = subprocess.run(['git', 'status', '--porcelain'], capture_output=True, text=True, timeout=10)
        return r.stdout if r.returncode == 0 else None
    except Exception:
        return None

def raiz_git(path):
    try:
        r = subprocess.run(['git', '-C', path, 'rev-parse', '--show-toplevel'], capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None
    except Exception:
        return None

def prepara_exec(args):
    """Retorna (args, cwd). So mexe em 'exec'. cwd = raiz do repo git (do -C/--cd dos args, ou do cwd atual); fora de repo, adiciona --skip-git-repo-check e loga."""
    if not args or args[0] != 'exec':
        return args, None
    alvo = os.getcwd()
    for i, a in enumerate(args):
        if a in ('-C', '--cd') and i + 1 < len(args):
            alvo = args[i + 1]; break
        if a.startswith('--cd='):
            alvo = a[5:]; break
    raiz = raiz_git(alvo)
    if raiz:
        log('modo: cwd em repo git (raiz=%s); sem --skip-git-repo-check' % raiz)
        return args, (raiz if alvo == os.getcwd() else None)
    if '--skip-git-repo-check' not in args:
        args = [args[0], '--skip-git-repo-check'] + args[1:]
    log('modo: cwd FORA de repo git (%s); usando --skip-git-repo-check' % alvo)
    return args, None

def main():
    args, workdir = prepara_exec(sys.argv[1:])
    ausentes = binarios_ausentes([CODEX, NODE, FCC_CODEX])
    if ausentes:
        log('ERRO ALTO: binario ausente ou sem permissao de execucao: %s (caminhos absolutos fixos no launcher; PATH da sessao nao e usado). Nao ha fallback.' % ', '.join(ausentes)); return 4
    import stat as st
    s0 = os.fstat(0)
    if not (st.S_ISREG(s0.st_mode) and s0.st_size > 0):
        sys.exit('ERRO: o prompt deve vir de um arquivo nao vazio no stdin (< /tmp/task.txt).')
    data = os.fdopen(0, 'rb', closefd=False).read()
    tmp = tempfile.NamedTemporaryFile(prefix='odt-task-', dir=os.path.join(H, '.odt-launcher') if os.path.isdir(os.path.join(H, '.odt-launcher')) else None, delete=False)
    tmp.write(data); tmp.close(); os.chmod(tmp.name, 0o600)
    state = load()
    use_native = True
    if state.get('modo') == 'fcc' and time.time() < state.get('retry_ts', 0):
        use_native = False
    elif state.get('modo') == 'fcc':
        log('cota nativa pode ter renovado (retry_ts vencido): tentando nativo de novo')
    try:
        fallback_motivo = None
        if use_native:
            status_antes = git_status()
            env = env_com_bin(os.environ.copy()); env['CODEX_HOME'] = NATIVE_HOME
            if os.environ.get('ODT_SIMULA_COTA') == '1':
                out = "ERROR: You've hit your usage limit. Try again in 3 hours. (SIMULADO por ODT_SIMULA_COTA=1)\n"
                sys.stdout.write(out); rc = 1; log('SIMULACAO: nativo "falhou" com erro de cota (nao chamou o ChatGPT)')
            else:
                rc, out = run([CODEX] + args, env, tmp.name, cwd=workdir)
                erro_127('nativo', [CODEX, NODE], rc, out)
            if rc == 0:
                if state.get('modo') == 'fcc':
                    log('VOLTA AO NATIVO: chamada nativa ok, cota renovada'); save({'modo': 'nativo', 'desde': time.time()})
                return 0
            if not QUOTA.search(out):
                reason = motivo(rc, out)
                if not saida_util(out) or AUTH_CFG.search(out):
                    fallback_motivo = reason
                    log('nativo rc!=0 sem cota: FALLBACK para FCC; ' + reason)
                    if status_antes is not None and git_status() != status_antes:
                        log('AVISO: o nativo ja alterou arquivos do repo antes do FALLBACK para FCC (git status mudou); confira o diff antes de continuar')
                else:
                    log('nativo saiu rc!=0 SEM padrao de cota: NAO troco; ' + reason)
                    return rc
            else:
                w = min(wait_from(out), MAX_WAIT)
                save({'modo': 'fcc', 'desde': time.time(), 'retry_ts': time.time() + w, 'motivo': 'cota_nativa'})
                log('proxima tentativa do nativo em %s UTC (teto %ds)' % (datetime.fromtimestamp(time.time() + w, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), MAX_WAIT))
                log('TROCA nativo -> FCC (127.0.0.1:8082): erro de cota detectado; volta a tentar o nativo em %ds ; %s' % (w, motivo(rc, out)))
        if not fcc_up():
            detail = ('; ' + fallback_motivo) if fallback_motivo else ''
            log('ERRO: FCC nao responde em 127.0.0.1:8082 (tmux fcc parado?). Nao ha fallback.' + detail); return 3
        log('executando via FCC (codex_pronto.py -> fcc-codex)')
        rc, out = run([sys.executable, PRONTO] + args, env_com_bin(os.environ.copy()), tmp.name, cwd=workdir)
        log('FCC terminou rc=%d' % rc)
        erro_127('FCC', [FCC_CODEX, CODEX, NODE], rc, out)
        return rc
    finally:
        try: os.unlink(tmp.name)
        except Exception: pass

if __name__ == '__main__':
    sys.exit(main())
