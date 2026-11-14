@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
REM =====================================================================
REM  小说工坊 v2 · 把源码接回 DSH profile（恢复目录联接 / junction）
REM
REM  为什么需要它：
REM    profile 里的 dsh-novel-studio 现在是「真实复制」而非目录联接，
REM    改源码后界面仍旧加载旧副本（实测 service.js 307 行无 gameState）。
REM    本脚本把该位置换回指向源码的 junction —— 之后改源码只需重启 DSH，
REM    不必再 install，也不必再跑本脚本。
REM
REM  ⚠ 必须先【完全退出 DSH 全部 DeepSeek Harness.exe 进程】（任务管理器
REM    结束进程树 / 退出托盘，不是关窗口）。目录被占用时 move 会失败，
REM    脚本会自动回滚，不会破坏现状。
REM
REM  ⚠ 绝对不要在这个 profile 里跑 pnpm install / --force：
REM    会把 sharp 覆盖回 0.32.6，导致「对话功能不可用」。
REM    详见 README 第 4 节。
REM
REM  ⚠ 对 junction 绝不用 rmdir /S（会连目标内容一起删）。
REM    脚本只用 rmdir（不带 /S）摘链接、move 改联接名。
REM =====================================================================

set "SRC=D:\桌面\xdf\Agent novel\Agent_novel_system\01_代码/Agent_Novel"
set "LNK=%USERPROFILE%\.dsh\profiles\desktop\node_modules\dsh-novel-studio"
set "BAK=%LNK%.v2backup"

echo 源码  : %SRC%
echo 目标  : %LNK%
echo 备份名: %BAK%
echo.

REM ---- 1. 前置检查 -----------------------------------------------------
tasklist /FI "IMAGENAME eq DeepSeek Harness.exe" 2>nul | find /I "DeepSeek Harness.exe" >nul
if not errorlevel 1 (
  echo [中止] 检测到 DSH 仍在运行。
  echo        请先完全退出全部 DeepSeek Harness.exe 进程（不是关窗口），再重跑。
  echo        现状未做任何改动。
  pause & exit /b 1
)
if not exist "%SRC%\client.js" (
  echo [中止] 找不到源码 client.js：%SRC%
  pause & exit /b 1
)
if not exist "%LNK%" (
  echo [提示] 目标位置本就不存在，直接建 junction。
  goto :mklik
)
if exist "%BAK%" (
  echo [中止] 备份名 %BAK% 已存在（上次运行留下的），请先手工处理它再重跑。
  pause & exit /b 1
)

REM ---- 2. 把现有目录/联接改名留底（同一父目录内 rename，可逆）---------
echo [1/3] 备份现有副本…
move "%LNK%" "%BAK%" >nul 2>&1
if errorlevel 1 (
  echo [中止] move 失败（目录仍被占用？）。现状未改动。
  pause & exit /b 1
)

:mklik
REM ---- 3. 建 junction -------------------------------------------------
echo [2/3] 建立目录联接…
mklink /J "%LNK%" "%SRC%" >nul 2>&1
if errorlevel 1 (
  echo [失败] mklink 未成功，正在回滚…
  if exist "%LNK%" rmdir "%LNK%" 2>nul
  if exist "%BAK%" move "%BAK%" "%LNK%" >nul 2>&1
  echo        已回滚到原状。
  pause & exit /b 1
)

REM ---- 4. 验证：透过 junction 读到的必须是源码版本 ---------------------
echo [3/3] 验证…
set "OK=1"
findstr /C:"gm-cols" "%LNK%\client.js" >nul 2>&1
if errorlevel 1 set "OK=0"
findstr /C:"gameState:" "%LNK%\lib\service.js" >nul 2>&1
if errorlevel 1 set "OK=0"
if "%OK%"=="0" (
  echo [失败] 验证未通过（透过 junction 读到的不是 v2 源码），正在回滚…
  rmdir "%LNK%" 2>nul
  if exist "%BAK%" move "%BAK%" "%LNK%" >nul 2>&1
  echo        已回滚到原状。
  pause & exit /b 1
)

echo.
echo ✅ 完成。client.js 含 gm-cols、service.js 含 gameState: —— 已是 v2 源码。
echo.
echo   旧副本已留底：%BAK%
echo   （确认界面正常后可自行删除该备份。）
echo.
echo 下一步：启动 DSH → 打开「小说工坊」→ 默认即「游戏模式」。
echo   Host 半（service.js 的新 action）不热加载，必须重启才生效。
echo   以后改源码：重启 DSH 即生效，不必再跑本脚本、更不要 pnpm install。
echo.
pause
endlocal
