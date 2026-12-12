@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found: .venv
    echo Create it and install requirements first.
    pause
    exit /b 1
)

echo [1/3] Installing build dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pyinstaller

if errorlevel 1 (
    echo [ERROR] Could not install PyInstaller.
    pause
    exit /b 1
)

echo [2/3] Removing previous build...
if exist build rmdir /s /q build
if exist "dist\Alvon Launcher v1.1.exe" del /q "dist\Alvon Launcher.exe"

echo [3/3] Building one-file windowed executable...
".venv\Scripts\python.exe" -m PyInstaller --clean --noconfirm "Alvon_Launcher.spec"

if errorlevel 1 (
    echo [ERROR] Build failed. Scroll up and check the first error.
    pause
    exit /b 1
)

echo.
echo [SUCCESS] Export completed:
echo %CD%\dist\Alvon Launcher.exe
pause
