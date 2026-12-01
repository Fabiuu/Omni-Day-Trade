@echo off
rem Wrapper FINAL de NOTICIAS (assistente 30/11): liga a coleta BLS+Eurostat (ODT_MACRO_OFICIAL_FETCH=1)
rem so neste processo e encadeia o wrapper do pacote 4 (noticias_trading_times.cmd), que liga o
rem horario Deriv e chama o pythonw. Uso: noticias_final.cmd <pythonw.exe> <args...>
setlocal
set "ODT_MACRO_OFICIAL_FETCH=1"
call "%~dp0noticias_trading_times.cmd" %*
exit /b %ERRORLEVEL%
