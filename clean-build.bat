@echo off
cd /d "%~dp0"
echo Removing old Tauri, Cargo and Vite outputs...
if exist "src-tauri\target" rmdir /s /q "src-tauri\target"
if exist "dist" rmdir /s /q "dist"
if exist "src-tauri\Cargo.lock" del /q "src-tauri\Cargo.lock"
echo Clean complete. Starting build...
call build.bat
