@echo off
rem Wrapper do MOTOR (pacote 4): liga ODT_ANTI_OVERFIT=1 SO neste processo e chama
rem o launcher. Uso: motor_anti_overfit.cmd <python.exe> <args do launcher...>
rem O Agendador do Windows nao tem env por task; por isso o wrapper versionado.
rem Preserva argumentos com espacos e propaga o codigo de saida do filho.
setlocal
set "ODT_ANTI_OVERFIT=1"
set "PY=%~1"
if "%PY%"=="" exit /b 64
shift
set "ARGS="
:loop
if "%~1"=="" goto run
set ARGS=%ARGS% "%~1"
shift
goto loop
:run
"%PY%" %ARGS%
exit /b %ERRORLEVEL%
