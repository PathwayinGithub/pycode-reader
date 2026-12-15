@echo off
setlocal
cd /d "%~dp0"

if exist "%USERPROFILE%\anaconda3\pythonw.exe" (
    start "" "%USERPROFILE%\anaconda3\pythonw.exe" "%~dp0app.py" %*
    exit /b 0
)
if exist "%USERPROFILE%\miniconda3\pythonw.exe" (
    start "" "%USERPROFILE%\miniconda3\pythonw.exe" "%~dp0app.py" %*
    exit /b 0
)
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "%~dp0app.py" %*
    exit /b 0
)
where python >nul 2>&1
if %errorlevel%==0 (
    start "" python "%~dp0app.py" %*
    exit /b 0
)

echo [PyCode Reader] Python environment not found. Please install Python and run: pip install -r requirements.txt
pause
exit /b 1
