@echo off
rem One-command run for Windows.
rem   run.bat path\to\incident_bundle        (or set INCIDENT_PATH first)
rem Optional env: OUTPUT_DIR (default output), AGENT_ENTRY (default src.agent), SKIP_INSTALL=1
setlocal

rem Resolve the incident path relative to where the user is standing, BEFORE changing directory.
if not "%~1"=="" for %%I in ("%~1") do set "ARG_PATH=%%~fI"
cd /d "%~dp0"
if exist ".env" call :loadenv
if defined ARG_PATH set "INCIDENT_PATH=%ARG_PATH%"

if "%INCIDENT_PATH%"=="" goto usage
if not exist "%INCIDENT_PATH%" goto notfound
if "%OUTPUT_DIR%"=="" set "OUTPUT_DIR=output"
if "%AGENT_ENTRY%"=="" set "AGENT_ENTRY=src.agent"
if "%SKIP_INSTALL%"=="1" goto run

if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
  if errorlevel 1 goto nopython
)
call ".venv\Scripts\activate.bat"
python -m pip install -q -r requirements.txt
if errorlevel 1 goto fail

:run
python -m %AGENT_ENTRY% --incident "%INCIDENT_PATH%" --out "%OUTPUT_DIR%"
if errorlevel 1 goto fail
echo.
echo Done. Outputs are in: %OUTPUT_DIR%  - open report.html inside the incident folder.
exit /b 0

:loadenv
for /f "usebackq eol=# tokens=1* delims==" %%A in (".env") do if not "%%B"=="" set "%%A=%%B"
exit /b 0

:usage
echo Usage: run.bat path\to\incident_bundle   (or set INCIDENT_PATH)
exit /b 1

:notfound
echo Incident path not found: %INCIDENT_PATH%
exit /b 1

:nopython
echo Python 3.10 or newer was not found. Install it from python.org and try again.
exit /b 1

:fail
echo The run failed. See the messages above.
exit /b 1
