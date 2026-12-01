@echo off
rem Wrapper de NOTICIAS (pacote 4): liga ODT_TRADING_TIMES_CHECK=1 SO neste processo e chama
rem o news_runtime_service. Uso: noticias_trading_times.cmd <pythonw.exe> <args...>
rem O Agendador do Windows nao tem env por task; por isso o wrapper versionado.
rem Preserva argumentos com espacos e propaga o codigo de saida do filho.
setlocal
set "ODT_TRADING_TIMES_CHECK=1"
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
start "" /b /wait "%PY%" %ARGS%
exit /b %ERRORLEVEL%
