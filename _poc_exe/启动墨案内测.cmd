@echo off
setlocal
set "DATA_DIR=%~dp0data"
set "MOAN_PORT=8791"
start "" "%~dp0dist_current\MoAn\MoAn.exe"
endlocal
