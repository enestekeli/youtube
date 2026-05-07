@echo off
setlocal

REM Resolve repo root from scripts\ folder
cd /d "%~dp0.."

if not exist "logs" mkdir "logs"

set "PYTHON_EXE=.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=python"

echo [%date% %time%] Starting scheduled pipeline run...>> "logs\scheduler_runner.log"
"%PYTHON_EXE%" main.py run --perf-profile gpu_turbo >> "logs\scheduler_runner.log" 2>&1
set "EXIT_CODE=%ERRORLEVEL%"
echo [%date% %time%] Scheduled pipeline finished with exit code %EXIT_CODE%.>> "logs\scheduler_runner.log"

exit /b %EXIT_CODE%
