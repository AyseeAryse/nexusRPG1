@echo off
setlocal
cd /d "%~dp0"
if not exist ".mvp-venv\Scripts\python.exe" (
  where py >nul 2>nul
  if errorlevel 1 (
    echo Install Python 3.11 or newer from python.org, then run this file again.
    pause
    exit /b 1
  )
  echo The first run creates a local .mvp-venv folder and downloads game dependencies.
  echo It can use Ollama if already installed. It does not download a model.
  choice /C YN /M "Continue"
  if errorlevel 2 exit /b 0
  py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" || goto failed
  py -3 -m venv .mvp-venv || goto failed
)
".mvp-venv\Scripts\python.exe" -c "import flask, requests, numpy" >nul 2>nul
if errorlevel 1 (
  ".mvp-venv\Scripts\python.exe" -m pip install "Flask>=3,<4" "requests>=2.31,<3" "numpy>=1.24,<3" || goto failed
)
set "HOST=127.0.0.1"
set "PORT=8080"
set "DEBUG=false"
echo Open http://127.0.0.1:8080/ in your browser. Close this window to stop the game.
".mvp-venv\Scripts\python.exe" -m scripts.start_mvp || goto failed
exit /b 0
:failed
echo Startup failed. Check Python 3.11 or newer and the messages above.
pause
exit /b 1
