@echo off
chcp 65001 >nul
rem 一键打包器启动脚本：优先启动已构建的入口 exe，否则用系统 Python 运行源码
cd /d "%~dp0"
if exist "%~dp0一键打包器.exe" (
    start "" "%~dp0一键打包器.exe"
    exit /b
)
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
echo [错误] 没有找到「一键打包器.exe」和 Python。
echo        请先双击「构建入口exe.bat」生成入口程序（需要 Python 3.8+ 与 PyInstaller），
echo        或安装 Python：https://www.python.org/downloads/
pause
