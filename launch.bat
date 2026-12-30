@echo off
cd /d "%~dp0"
where pythonw >nul 2>nul && (start "" pythonw "%~dp0main.py" & exit /b)
where pyw >nul 2>nul && (start "" pyw "%~dp0main.py" & exit /b)
echo Python 3.10 or newer was not found. Install it from python.org and try again.
pause
