@echo off
rem Builds dist\KVKK-PDF-Redactor.exe. Needs Python 3.12 or later from python.org.
rem The working files go to your local profile, not into this folder (it may be a synced drive).
setlocal
cd /d "%~dp0"
set "W=%LOCALAPPDATA%\KVKK-PDF-Redactor-build"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% -m venv "%W%\venv" || goto :error
"%W%\venv\Scripts\python" -m pip install --quiet --upgrade pip || goto :error
"%W%\venv\Scripts\python" -m pip install --quiet -r requirements.txt pyinstaller || goto :error
"%W%\venv\Scripts\python" -m PyInstaller --noconfirm --clean --workpath "%W%\work" --distpath dist redact.spec || goto :error
echo.
echo Ready: dist\KVKK-PDF-Redactor.exe
explorer dist
pause
exit /b 0
:error
echo.
echo It did not work. The message above says why.
pause
exit /b 1
