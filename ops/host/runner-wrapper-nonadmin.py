"""Wrapper de streams do ENSAIO 5 (R_100, DEMO): mesmo padrao do launcher do
coletor — os QUATRO objetos de stream do Python apontam para o log, com
flush+fsync ao final e traceback duravel em qualquer falha. Nao muda o
runner: recebe o caminho dele e os argumentos e executa via runpy."""
import argparse,sys,os,runpy,traceback
from pathlib import Path
from contextlib import contextmanager
@contextmanager
def streams(log):
 names=('stdout','stderr','__stdout__','__stderr__');old={n:getattr(sys,n) for n in names}
 try:
  for n in names:setattr(sys,n,log)
  yield
 finally:
  log.flush();os.fsync(log.fileno())
  for n,v in old.items():setattr(sys,n,v)
def diag_privilegio():
 """Somente DIAGNOSTICO (nao decide nada): elevacao do TOKEN do processo.
 elevated = TokenElevation; tipo = TokenElevationType (1 Default/UAC off ou
 sem split, 2 Full/elevado, 3 Limited/filtrado). Fora do Windows ou em
 qualquer falha: None. Vai para o marcador para provar sob S4U vs Interactive
 se o IsUserAnAdmin (que olha o token, SID Administradores deny-only quando
 filtrado) bate com o token."""
 try:
  import ctypes
  from ctypes import wintypes
  adv=ctypes.WinDLL('advapi32',use_last_error=True);k32=ctypes.WinDLL('kernel32',use_last_error=True)
  k32.GetCurrentProcess.restype=wintypes.HANDLE
  adv.OpenProcessToken.argtypes=[wintypes.HANDLE,wintypes.DWORD,ctypes.POINTER(wintypes.HANDLE)]
  adv.GetTokenInformation.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD)]
  k32.CloseHandle.argtypes=[wintypes.HANDLE]
  tok=wintypes.HANDLE()
  if not adv.OpenProcessToken(k32.GetCurrentProcess(),0x0008,ctypes.byref(tok)):return None
  try:
   out={}
   for nome,classe in (('elevated',20),('tipo',18)):
    v=wintypes.DWORD();n=wintypes.DWORD()
    if not adv.GetTokenInformation(tok,classe,ctypes.byref(v),ctypes.sizeof(v),ctypes.byref(n)):return None
    out[nome]=int(v.value)
   out['elevated']=bool(out['elevated']);return out
  finally:k32.CloseHandle(tok)
 except Exception:return None
def main():
 import ctypes,json,datetime
 windll=getattr(ctypes,'windll',None)
 admin=bool(windll.shell32.IsUserAnAdmin()) if windll else False
 rpc=Path(os.environ.get('ODT_RPC_DIR') or (Path(__file__).parent/'firewall-rpc'))
 # Driver 06:42 + decisão registrada: o WRAPPER cria as pastas de que
 # precisa (contrato fechado nele, nunca no controlador): o archive
 # recem-extraido NAO tem firewall-rpc/ e o ensaio 5 nao define
 # ODT_RPC_DIR - sem isso o marker.write_text abaixo dava
 # FileNotFoundError ANTES de qualquer execucao (aborto 06:39:48).
 rpc.mkdir(parents=True,exist_ok=True)
 marker=rpc/(f'runner-privilege-{os.getpid()}.json')
 marker.write_text(json.dumps(dict(runner_is_admin=admin,token_diag=diag_privilegio(),pid=os.getpid(),run_id=os.environ.get('ODT_RUN_ID'),checked=datetime.datetime.now(datetime.timezone.utc).isoformat())))
 if admin:raise SystemExit('RUNNER_MUST_NOT_BE_ADMIN')
 p=argparse.ArgumentParser();p.add_argument('--log',required=True,type=Path)
 p.add_argument('rest',nargs=argparse.REMAINDER);args=p.parse_args()
 rest=args.rest
 if rest and rest[0]=='--':rest=rest[1:]
 if not rest:raise SystemExit('RUNNER_SOURCE_REQUIRED')
 source=Path(rest[0])
 args.log.parent.mkdir(parents=True,exist_ok=True)
 # v22x2 (Driver 00:29, repro 34e7be8b): criacao EXCLUSIVA ('x') e
 # reabertura em APPEND. Com o watchdog versionado o filho escreve no
 # MESMO arquivo por handle proprio (O_APPEND); um handle de escrita
 # com offset proprio mandaria a linha final do wrapper para o offset
 # antigo e sobrescreveria o INICIO do log do runner.
 _f=args.log.open('x',encoding='utf-8');_f.close()
 with args.log.open('a',encoding='utf-8',buffering=1) as log:
  try:
   with streams(log):
    sys.argv=[str(source)]+rest[1:]
    runpy.run_path(str(source),run_name='__main__')
  except SystemExit as exc:
   # fim esperado do runner (ex.: no_signal, exit 2): uma linha limpa, sem traceback.
   with streams(log):print(f'fim da janela: SystemExit codigo={exc.code}',flush=True)
   raise
  except BaseException:
   with streams(log):traceback.print_exc()
   raise
if __name__=='__main__':main()
