@echo off
chcp 65001 >nul
rem 把 packer.py 构建成单文件入口程序「一键打包器.exe」（放在本目录）
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
    set "PY=py -3"
) else (
    set "PY=python"
)
%PY% -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
    echo [错误] 没有找到 PyInstaller，请先运行：%PY% -m pip install pyinstaller
    pause
    exit /b 1
)
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name "一键打包器" --distpath . --workpath build --specpath build packer.py
if errorlevel 1 (
    echo [错误] 构建失败，请查看上方输出。
    pause
    exit /b 1
)
echo.
echo [完成] 已生成入口程序：一键打包器.exe
pause
