@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Wiseman AI Launcher 4.0.0 - Clean Build

where node >nul 2>nul || (echo [ERROR] Install Node.js LTS from https://nodejs.org/ & pause & exit /b 1)
where npm >nul 2>nul || (echo [ERROR] npm was not found. & pause & exit /b 1)
where cargo >nul 2>nul || (echo [ERROR] Install Rust from https://rustup.rs/ & pause & exit /b 1)
where rustup >nul 2>nul || (echo [ERROR] rustup was not found. & pause & exit /b 1)
rem Faster-Whisper needs ONNX Runtime wheels; Python 3.15 is too new.
rem Use Python 3.13 explicitly, regardless of which Python is on PATH.
py -3.13 -c "import sys; assert sys.version_info[:2] == (3,13)" >nul 2>nul
if errorlevel 1 (
  echo [Python] Python 3.13 missing. Installing through winget...
  winget install --id Python.Python.3.13 -e --source winget --accept-package-agreements --accept-source-agreements --silent --disable-interactivity
  if errorlevel 1 goto :python_fail
  py -3.13 -c "import sys; assert sys.version_info[:2] == (3,13)" >nul 2>nul
  if errorlevel 1 goto :python_fail
)
echo [Python] Using Python 3.13 for Faster-Whisper and ONNX Runtime.

echo [1/8] Validating project configuration...
py -3.13 -m json.tool package.json >nul || goto :fail
py -3.13 -m json.tool src-tauri\tauri.conf.json >nul || goto :fail
findstr /c:"\"version\": \"4.0.0\"" src-tauri\tauri.conf.json >nul || (echo [ERROR] Tauri version is not 4.0.0 & goto :fail)
findstr /c:"setup-required.flag" src-tauri\windows\hooks.nsi >nul || (echo [ERROR] NSIS first-run hook is malformed & goto :fail)

echo [2/8] Selecting the 64-bit MSVC Rust toolchain...
rustup target add x86_64-pc-windows-msvc || goto :fail
rustup default stable-x86_64-pc-windows-msvc || goto :fail

echo [3/8] Removing stale Rust resources and linker output...
if exist "src-tauri\target" rmdir /s /q "src-tauri\target"
if exist "dist" rmdir /s /q "dist"
if exist "src-tauri\Cargo.lock" del /q "src-tauri\Cargo.lock"

echo [4/8] Installing Python dependencies...
py -3.13 -m pip install -U pip || goto :fail
py -3.13 -m pip install -r requirements.txt || goto :fail

echo [5/8] Installing browser runtime...
py -3.13 -m patchright install chromium 2>nul || py -3.13 -m playwright install chromium || goto :fail

echo [6/8] Installing web dependencies...
if exist package-lock.json (
  call npm ci
) else (
  call npm install
)
if errorlevel 1 goto :fail

echo [7/8] Building frontend...
call npm run build || goto :fail

echo [8/8] Building Tauri 2 and NSIS installer...
set CARGO_INCREMENTAL=0
call npx tauri build --bundles nsis --target x86_64-pc-windows-msvc || goto :fail

echo.
echo [OK] Wiseman AI Launcher 4.0.0 build complete.
echo Installer folder: src-tauri\target\x86_64-pc-windows-msvc\release\bundle\nsis
if exist "src-tauri\target\x86_64-pc-windows-msvc\release\bundle\nsis" start "" "src-tauri\target\x86_64-pc-windows-msvc\release\bundle\nsis"
pause
exit /b 0

:fail
echo.
echo [ERROR] Build failed. Review the first error above.
echo If the error is LNK1123 again, repair Visual Studio Build Tools and select:
echo   Desktop development with C++
echo   MSVC v143 x64/x86 build tools
echo   Windows 11 SDK
pause
exit /b 1

:python_fail
echo [ERROR] Python 3.13 could not be installed or selected.
echo Install Python 3.13 x64 and the Python launcher, then rerun build.bat.
pause
exit /b 1
