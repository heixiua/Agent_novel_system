@echo off
REM ============================================
REM  墨案 · 小说创作工作台 · 一键启动
REM  后端 FastAPI(8770) + 前端 Vite(5173)
REM  纯 ASCII / CRLF / 无 BOM，勿用 chcp
REM ============================================
setlocal
set "ROOT=%~dp0.."
set "ROOT=%ROOT:~0,-1%"

echo [1/3] 检查后端依赖...
if not exist "%ROOT%\backend\.venv\Scripts\python.exe" (
  echo   !! backend\.venv 不存在，请先建虚拟环境：
  echo      cd backend ^&^& python -m venv .venv ^&^& .venv\Scripts\pip install fastapi uvicorn[standard] pydantic pydantic-settings sqlalchemy[asyncio] aiosqlite pyjwt pwdlib[argon2] python-multipart httpx python-dotenv
  pause
  exit /b 1
)

echo [2/3] 启动后端 http://127.0.0.1:8770
start "novel-backend" cmd /c "cd /d "%ROOT%\backend" && .venv\Scripts\python.exe run_dev.py --port 8770"

echo [3/3] 启动前端 http://127.0.0.1:5173
start "novel-frontend" cmd /c "cd /d "%ROOT%\frontend" && pnpm run dev"

echo.
echo 等 6 秒后自动打开浏览器...
timeout /t 6 /nobreak >nul
start "" http://127.0.0.1:5173

echo.
echo 已完成。关闭本窗口不影响服务（服务在各自窗口里）。
echo 停止服务：关掉 novel-backend / novel-frontend 两个窗口即可。
endlocal
