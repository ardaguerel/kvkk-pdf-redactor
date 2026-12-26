@echo off
rem Builds KVKK-PDF-Redactor.exe. Needs Python 3.12 or later from python.org.
rem Everything is written to your local profile, not to this folder: a synced drive can cut the program short.
setlocal
cd /d "%~dp0"
set "W=%LOCALAPPDATA%\KVKK-PDF-Redactor-build"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% -m venv "%W%\venv" || goto :error
"%W%\venv\Scripts\python" -m pip install --quiet --upgrade pip || goto :error
"%W%\venv\Scripts\python" -m pip install --quiet -r requirements.txt pyinstaller || goto :error
"%W%\venv\Scripts\python" -m PyInstaller --noconfirm --clean --workpath "%W%\work" --distpath "%W%\dist" redact.spec || goto :error
start "" /wait "%W%\dist\KVKK-PDF-Redactor.exe" --version
if not "%errorlevel%"=="0" (
  echo The program was built, but it does not start.
  goto :error
)
echo.
echo Ready: %W%\dist\KVKK-PDF-Redactor.exe
explorer /select,"%W%\dist\KVKK-PDF-Redactor.exe"
pause
exit /b 0
:error
echo.
echo It did not work. The message above says why.
pause
exit /b 1
