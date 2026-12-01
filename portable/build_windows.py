"""Build a curated portable ZIP from verified vendor archives, never from a venv."""
from __future__ import annotations
import argparse
import hashlib
import json
import shutil
import tempfile
import zipfile
from pathlib import Path

PYTHON_SHA='90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159'
WEBSOCKETS_SHA='c6bd2c9781915592b209160d0f017d4c7c82ad53075e6b0c24d2a89299e7f9e9'
SOURCES={
 'python':'https://www.python.org/ftp/python/3.14.10/python-3.14.10-embed-amd64.zip',
 'python_release':'https://www.python.org/downloads/release/python-31410/',
 'websockets':'https://files.pythonhosted.org/packages/eb/27/9db924cb0dbf22eade78d98fbae77790f9bf6bc729e6ab29aef9d68e4156/websockets-17.4-py3-none-any.whl',
 'websockets_metadata':'https://pypi.org/pypi/websockets/17.4/json',
}
FILES=['engine/__init__.py','engine/models.py','engine/relay/public_capture.py',
       'engine/relay/guarded_runner.py','engine/relay/resource_guard.py','engine/storage/db.py']
SCHEMA='''CREATE TABLE IF NOT EXISTS candles (
 symbol TEXT NOT NULL,granularity_s INTEGER NOT NULL,epoch INTEGER NOT NULL,
 open REAL NOT NULL,high REAL NOT NULL,low REAL NOT NULL,close REAL NOT NULL,
 PRIMARY KEY(symbol,granularity_s,epoch));
'''
README='''OMNI - COLETOR PÚBLICO DERIV - PREPARAÇÃO WINDOWS64

Este ZIP não instala motor, modelos, conta ou serviço. Não precisa senha/token.
Pré-requisito: Windows64 compatível com Python3.14. Não exige Python instalado.

1. Extraia TODO o ZIP numa pasta onde você possa gravar. Não rode dentro do ZIP.
2. Não precisa administrador. Não instale nada no computador da empresa sem permissão.
3. Primeiro abra Diagnostico_Offline.bat: usa dados SINTÉTICOS temporários, sem rede.
4. Só após o diagnóstico, abra Iniciar.bat. Escolha R_100/R_75/R_50 e confirme SIM.
5. A captura pública usa uma conexão, no máximo60s e sem repetição automática.
6. Veja data\\readonly_deriv: SQLite com histórico, CSV da última captura bem-sucedida
   e JSON de origem. Feche a janela para parar. Não há upload automático.

Não operamos nem enviamos ordens. Não há login, token, auto-start ou tarefas agendadas.
Não é monitor contínuo. Não inclui LLM/servidor/painel/pip.
Endpoint público: wss://ws.derivws.com/websockets/v3?app_id=1089
Somente ping/ticks_history,1000 candles de1min por captura manual.
Candle mais recente pode ainda estar aberto; os dados não são sinal de trading.

Recursos: prioridade baixa,500MiB por processo e50%CPU total sustentada10s por
amostragem1s. Não é teto rígido do Windows; picos entre amostras são possíveis.
Guarda falhou? Não conecta. Limite disparou? Para e invalida resultado final.
Não contorne antivírus, firewall ou regras da empresa. Não há assinatura Authenticode
própria do launcher. Se o Windows bloquear, pare e peça revisão, não desative proteção.

STATUS DESTE CANDIDATO: verificado offline em Linux, não executado no Windows alvo.
O Python.exe/DLL é oficial Windows64, mas o ZIP combinado e o duplo-clique real
precisam de validação Windows. O diagnóstico não confirma acesso à Deriv.
Pode haver bloqueio do serviço/rede. Falha não é captura bem-sucedida.
SQLite/CSV/JSON são gravados por etapas; não há transação única entre os3 arquivos.
Se houver erro de disco/guard, uma etapa pode ter gravado dados. Confira status,
JSON e horários. Arquivos de execução anterior permanecem; não são nova captura.

Para remover, feche e apague a pasta. Preserve data se quiser guardar seu histórico.
Os dados ficam locais. Não envie senha, token ou arquivos da empresa em diagnósticos.
Licenças de Python e websockets acompanham o pacote. Hashes e fontes no MANIFEST.json.
'''


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def build(source, python_zip, wheel, output):
    source,output=Path(source),Path(output)
    if digest(python_zip)!=PYTHON_SHA or digest(wheel)!=WEBSOCKETS_SHA:
        raise ValueError('Vendor archive hash mismatch')
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)/'Omni Coletor Deriv';root.mkdir()
        runtime=root/'runtime';runtime.mkdir()
        with zipfile.ZipFile(python_zip) as archive:
            archive.extractall(runtime)
        (runtime/'python314._pth').write_text('python314.zip\n.\n../app\nLib/site-packages\n',encoding='utf-8')
        site=runtime/'Lib'/'site-packages';site.mkdir(parents=True)
        with zipfile.ZipFile(wheel) as archive:
            for name in archive.namelist():
                if name.startswith('websockets/') or name.startswith('websockets-17.4.dist-info/'):
                    archive.extract(name,site)
        app=root/'app';app.mkdir()
        for name in FILES:
            target=app/name;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source/name,target)
        (app/'engine/storage/schema.sql').write_text(SCHEMA,encoding='utf-8')
        shutil.copyfile(source/'portable/launcher.py',app/'launcher.py')
        shutil.copyfile(source/'portable/offline_check.py',app/'offline_check.py')
        for name,script in [('Iniciar.bat','launcher.py'),('Diagnostico_Offline.bat','offline_check.py')]:
            text='\r\n'.join(['@echo off','setlocal','chcp 65001 >nul','cd /d "%~dp0"',f'"%~dp0runtime\\python.exe" -X utf8 "%~dp0app\\{script}"','set "EXITCODE=%ERRORLEVEL%"','echo.','echo Pressione uma tecla para fechar.','pause >nul','exit /b %EXITCODE%',''])
            (root/name).write_bytes(text.encode('utf-8'))
        (root/'LEIA_PRIMEIRO.txt').write_text(README,encoding='utf-8')
        manifest={'status':'offline_verified_candidate_windows_execution_pending','python':'3.14.10-amd64','websockets':'17.4-py3-none-any',
                  'vendor_archive_sha256':{'python':PYTHON_SHA,'websockets':WEBSOCKETS_SHA},'sources':SOURCES,
                  'files':{str(p.relative_to(root)).replace('\\','/'):digest(p) for p in sorted(root.rglob('*')) if p.is_file()}}
        (root/'MANIFEST.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
        output.parent.mkdir(parents=True,exist_ok=True)
        with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
            for path in sorted(root.rglob('*')):
                if path.is_file():archive.write(path,str(path.relative_to(root.parent)))
    print(json.dumps({'output':str(output),'bytes':output.stat().st_size,'sha256':digest(output)}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--python-zip',required=True);p.add_argument('--wheel',required=True);p.add_argument('--out',required=True)
    a=p.parse_args();build(a.source,a.python_zip,a.wheel,a.out)
