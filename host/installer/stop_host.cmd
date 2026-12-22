@echo off
rem Stop the running host so an update can replace its files. The installer is already elevated.
setlocal
sc config TraKoRiService start= disabled >nul 2>&1
sc stop TraKoRiService >nul 2>&1
set /a n=0
:wait
sc query TraKoRiService | find "STOPPED" >nul
if not errorlevel 1 goto down
sc query TraKoRiService | find "1060" >nul
if not errorlevel 1 goto down
set /a n+=1
if %n% GEQ 8 goto down
ping -n 2 127.0.0.1 >nul
goto wait
:down
taskkill /F /T /IM TraKoRiEngine.exe >nul 2>&1
ping -n 2 127.0.0.1 >nul
taskkill /F /T /IM TraKoRiEngine.exe >nul 2>&1
exit /b 0
