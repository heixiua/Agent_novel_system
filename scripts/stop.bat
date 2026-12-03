@echo off
REM 停止墨案工作台的前后端服务（按端口精确杀，不误伤其它 node/python）
setlocal
echo 停止 8770 (backend) 与 5173 (frontend) ...

for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8770" ^| findstr "LISTENING"') do (
  echo   kill backend pid %%a
  taskkill /F /PID %%a >nul 2>&1
)
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":5173" ^| findstr "LISTENING"') do (
  echo   kill frontend pid %%a
  taskkill /F /PID %%a >nul 2>&1
)

echo 完成。
endlocal
