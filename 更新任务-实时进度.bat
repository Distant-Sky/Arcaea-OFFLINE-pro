@echo off
chcp 65001 >nul
title 自动更新任务 - 实时进度
echo ============================================================
echo  自动更新任务（实时进度监控）
echo  启动时间: %date% %time%
echo ============================================================
echo.
if not exist "%~dp0ArcaeaOFFLINEpro.exe" (
    echo  [错误] 找不到 ArcaeaOFFLINEpro.exe
    echo  请把本 bat 放在 exe 同目录（dist 文件夹）
    pause
    exit /b 1
)
"%~dp0ArcaeaOFFLINEpro.exe" --bg-update
set RC=%errorlevel%
echo.
echo ============================================================
echo  任务结束（退出码 %RC%）
if "%RC%"=="0" echo  [OK] 已是最新版本或更新成功
if "%RC%"=="1" echo  [失败] 检查失败（网络/更新源问题）
if "%RC%"=="2" echo  [失败] 部分文件下载失败
echo  按任意键关闭窗口...
pause >nul