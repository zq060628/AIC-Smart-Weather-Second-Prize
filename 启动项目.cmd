@echo off
setlocal
cd /d "%~dp0"
set "AEROWEATHER_PYTHON=python"
if exist ".venv-replay\Scripts\python.exe" set "AEROWEATHER_PYTHON=%~dp0.venv-replay\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "AEROWEATHER_PYTHON=%~dp0.venv\Scripts\python.exe"
if exist ".venv-review\Scripts\python.exe" set "AEROWEATHER_PYTHON=%~dp0.venv-review\Scripts\python.exe"
"%AEROWEATHER_PYTHON%" -m streamlit run streamlit_app.py --server.address 127.0.0.1
if errorlevel 1 pause
