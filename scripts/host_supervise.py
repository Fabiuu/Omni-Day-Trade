"""Foreground bounded-rate supervisor. No task registration or daemon install.

v22k (decisão registrada): copia VERSIONADA do supervise.py do host
(sanitizado pelo registro:37, sha256 do original:
442cfbef98bdfe039cee86400728332e88b6b0f8b69fe8a562e1495116536c02).
Deltas em relacao ao original, todos aprovados (Driver 12:52/12:54):
1) caminho do Python do filho sai do hardcode para a env
   OMNI_SUPERVISOR_PYTHON (fail-closed se ausente);
2) filho criado com -Xutf8 ANTES de -I -B (o -I ignora
   PYTHONUTF8/PYTHONIOENCODING; stdout do filho e arquivo, cp1252 no
   Windows quebrava prints com Unicode);
3) guard __main__ movido para o FIM do arquivo (no original ficava
   antes de def main: NameError na execucao direta; via import ok).
Nenhum segredo; safe_runtime/trainer seguem no host."""
import os,sys,time,subprocess,json,argparse,hashlib,traceback
from pathlib import Path
import safe_runtime,trainer
BASE=safe_runtime.BASE
STOP=BASE/'paper-v2_7b-supervisor.stop'
LOGS=BASE/'paper-v2_7b-supervisor-logs'
CODE=Path(__file__).parent
_PYTHON_ENV=os.environ.get('OMNI_SUPERVISOR_PYTHON')
PYTHON=Path(_PYTHON_ENV) if _PYTHON_ENV else None
def hidden_options():
 if os.name!='nt':return {}
 startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=0
 return dict(creationflags=subprocess.CREATE_NO_WINDOW,startupinfo=startup)
def child_exit_action(code,latch_present,one_child):
 if latch_present or code in (0,42,43):return 'STOP_NO_RESTART'
 return 'EXTERNAL_RESTART' if one_child else 'INTERNAL_RESTART'
def _main():
 parser=argparse.ArgumentParser();parser.add_argument('--one-child',action='store_true');args=parser.parse_args()
 if not args.one_child:raise RuntimeError('ONE_CHILD_REQUIRED_USE_TASK_SCHEDULER')
 if PYTHON is None:raise RuntimeError('OMNI_SUPERVISOR_PYTHON_REQUIRED')
 if not executable_allowed(Path(sys.executable),PYTHON):raise RuntimeError('EXPECTED_PAPER313_PYTHON_OR_PYTHONW')
 BASE.mkdir(exist_ok=True);LOGS.mkdir(exist_ok=True)
 with safe_runtime.OwnerLock(BASE/'paper-v2_7b-supervisor.lock'):
  # Refuse legacy direct paper process too, which does not know our ledgerlock.
  probe=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',"$p=@(Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^python(w)?\.exe$' -and ($_.CommandLine -match 'run-paper\.py|run-child\.py') }); if($p.Count -gt 0){exit 7}else{exit 0}"],capture_output=True,timeout=15,**hidden_options())
  if probe.returncode!=0:raise RuntimeError('EXISTING_PAPER_OR_PROCESS_CHECK_UNVERIFIED')
  if STOP.exists():raise RuntimeError('STOP_FILE_PRESENT_NO_START')
  count=0
  while not STOP.exists():
   if safe_runtime.LATCH.exists():print('BLOCKED_PERSISTENCE_LATCH_MANUAL_RECONCILIATION',flush=True);return
   count+=1
   with (LOGS/('child-'+str(time.time_ns())+'.log')).open('xb') as log:
    # v22k: -Xutf8 no filho (Driver 12:52) — -I ignora as envs UTF-8.
    child_python=PYTHON.with_name('pythonw.exe') if os.name=='nt' and PYTHON.with_name('pythonw.exe').is_file() else PYTHON
    child=subprocess.Popen([str(child_python),'-Xutf8','-I','-B',str(CODE/'run-child.py')],stdout=log,stderr=subprocess.STDOUT,cwd=str(CODE),**hidden_options())
    print(json.dumps(dict(state='PAPER_CHILD_STARTED',pid=child.pid,attempt=count)),flush=True)
    while child.poll() is None:
     if STOP.exists():
      # Stop between persistence operations if possible. Operator sees no auto-restart.
      child.terminate();child.wait(timeout=20);print('SUPERVISOR_STOPPED_OPERATOR_REQUEST',flush=True);return
     time.sleep(1)
   code=child.returncode;print(json.dumps(dict(state='PAPER_CHILD_EXITED',returncode=code)),flush=True)
   action=child_exit_action(code,safe_runtime.LATCH.exists(),args.one_child)
   if action=='STOP_NO_RESTART':print('STOP_NO_RESTART_NORMAL_OR_MANUAL_REVIEW',flush=True);return
   if action=='EXTERNAL_RESTART':print('UNEXPECTED_CHILD_EXIT_TASK_SCHEDULER_MAY_RESTART',flush=True);raise SystemExit(1)
   raise RuntimeError('INTERNAL_RESTART_DISABLED')

def executable_allowed(actual,expected):
 # Only exact files in pinnedvenv, no PATH lookup or arbitrary alternateinterpreter.
 actual=Path(os.path.abspath(actual));expected=Path(os.path.abspath(expected))
 # Check de link inline (COPIA MINIMA de engine.ops.linkguard.is_link: symlink OU junction,
 # fail-closed). Este script roda FORA do pacote (junto de safe_runtime/trainer, que nao estao
 # no repo) e esta funcao e carregada isolada, entao nao importa engine. Paridade em
 # tests/test_host_is_link_paridade.py.
 try:
  link=actual.is_symlink() or bool(getattr(os.path,'isjunction',lambda q:False)(actual))
 except (FileNotFoundError,NotADirectoryError):link=False
 except OSError:link=True
 return actual in (expected,expected.with_name('pythonw.exe')) and actual.is_file() and not link and actual.parent==expected.parent

def main():
 BASE.mkdir(exist_ok=True);LOGS.mkdir(exist_ok=True)
 # pythonw sys.stdout/stderr may beNone. Own persistent log BEFOREchecks/launch.
 path=LOGS/('wrapper-'+str(time.time_ns())+'.log')
 with path.open('x',encoding='utf-8',buffering=1) as log:
  oldout,olderr=sys.stdout,sys.stderr;sys.stdout=sys.stderr=log
  try:
   actual=Path(sys.executable)
   identity={'state':'WRAPPER_STARTED','pid':os.getpid(),'interpreter_name':actual.name,'interpreter_sha256':hashlib.sha256(actual.read_bytes()).hexdigest() if actual.is_file() else None,'one_child_only':True}
   print(json.dumps(identity),flush=True)
   return _main()
  except BaseException:
   traceback.print_exc(file=log);log.flush();os.fsync(log.fileno());raise
  finally:
   log.flush();os.fsync(log.fileno());sys.stdout,sys.stderr=oldout,olderr

# v22k (Driver 12:54): guard no FIM — no original ficava antes de
# def main() e a execucao direta morria com NameError.
if __name__=='__main__':main()
