@echo off
setlocal
set "NANOSTEADY_PYTHON=%~dp0..\training\.venv\Scripts\python.exe"
if not exist "%NANOSTEADY_PYTHON%" (
    echo NanoSteady Python environment not found. See host_validation/README.md.
    exit /b 1
)
"%NANOSTEADY_PYTHON%" -m unittest discover -s "%~dp0." -p "test_*.py" %*
exit /b %errorlevel%
