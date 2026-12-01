@echo off
rem Omni Day Trade - atalho principal (DEMO). NAO pede admin.
rem v22x35.1 (Driver achado 2): delega para a BANDEJA (omni-tray.ps1),
rem que sobe motor + relay + painel escondidos; so o painel aparece,
rem no monitor da direita. O .bat nao abre mais PowerShell visivel.
setlocal
set APP=%~dp0
if "%APP:~-1%"=="\" set APP=%APP:~0,-1%
start "" powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%APP%\app\ops\painel\omni-tray.ps1" -InstallDir "%APP%"
