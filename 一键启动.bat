@echo off
rem 一键打包器启动脚本：优先用系统 Python (py)，双击即用
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    start "" py packer.py
    exit /b
)
where python >nul 2>nul
if %errorlevel%==0 (
    start "" python packer.py
    exit /b
)
echo.
echo [错误] 没有找到 Python。请先安装 Python 3.8 或更高版本：
echo        https://www.python.org/downloads/ （安装时勾选 Add to PATH）
echo        或者直接使用打包好的「一键打包器.exe」。
pause
