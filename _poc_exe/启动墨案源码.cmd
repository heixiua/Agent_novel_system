@echo off
setlocal
set "DATA_DIR=C:\Users\ADMINI~1\AppData\Local\MOAN_~1"
set "MOAN_PORT=8791"
start "" "%~dp0..\backend\.venv\Scripts\pythonw.exe" "%~dp0shell_v3.py"
endlocal
