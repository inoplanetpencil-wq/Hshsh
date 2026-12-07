@echo off
cd /d "%~dp0"
echo Starting Blood Arena server...
python server.py
if %errorlevel%==0 goto end
py server.py
if %errorlevel%==0 goto end
python3 server.py
:end
echo.
echo Server stopped or failed to start. See the message above.
pause
