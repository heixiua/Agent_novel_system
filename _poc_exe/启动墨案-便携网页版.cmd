@echo off
setlocal
set "DATA_DIR=%~dp0data"
set "MOAN_WEB_MODE=1"
set "MOAN_PORT=8791"
if not exist "%DATA_DIR%" mkdir "%DATA_DIR%"
start "" "%~dp0MoAn\MoAn.exe"
endlocal
