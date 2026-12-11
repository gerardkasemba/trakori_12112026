@echo off
rem Runs elevated at the end of TraKoRi-Host-Setup. Registers the service and opens the firewall.
setlocal
set "ENGINE=%~dp0TraKoRiEngine.exe"
if not exist "%ENGINE%" (
  echo TraKoRiEngine.exe is missing from "%~dp0".
  exit /b 1
)
rem The setup runs as administrator. The desktop shortcut runs as the signed-in user.
rem That user can change the database. Other Windows accounts cannot.
rem DriverCache can be changed by administrators only.
set "DATA=%ProgramData%\TraKoRi"
if not exist "%DATA%" mkdir "%DATA%"
set "TRAKORI_DATA=%DATA%"
set "TRAKORI_ACCOUNT=%USERDOMAIN%\%USERNAME%"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0lock_data.ps1"

netsh advfirewall firewall delete rule name="TraKoRi Web" >nul 2>&1
netsh advfirewall firewall delete rule name="TraKoRi mDNS" >nul 2>&1
netsh advfirewall firewall delete rule name="TraKoRi IPP" >nul 2>&1
netsh advfirewall firewall add rule name="TraKoRi Web" dir=in action=allow protocol=TCP localport=8080 >nul
netsh advfirewall firewall add rule name="TraKoRi mDNS" dir=in action=allow protocol=UDP localport=5353 >nul
netsh advfirewall firewall add rule name="TraKoRi IPP" dir=in action=allow protocol=TCP localport=631 >nul
netsh advfirewall firewall delete rule name="TraKoRi Scan SMTP" >nul 2>&1
netsh advfirewall firewall add rule name="TraKoRi Scan SMTP" dir=in action=allow protocol=TCP localport=2525 profile=private >nul

schtasks /Delete /TN "TraKoRi Host" /F >nul 2>&1
del /f /q "%ProgramData%\Microsoft\Windows\Start Menu\Programs\StartUp\TraKoRi.lnk" >nul 2>&1
sc stop TraKoRiService >nul 2>&1
sc delete TraKoRiService >nul 2>&1
sc create TraKoRiService binPath= "\"%ENGINE%\" --service" start= auto DisplayName= "TraKoRi"
sc failure TraKoRiService reset= 86400 actions= restart/5000/restart/10000/restart/60000 >nul
sc start TraKoRiService
schtasks /Delete /TN "TraKoRi Tray" /F >nul 2>&1
schtasks /Create /TN "TraKoRi Tray" /SC ONLOGON /RL LIMITED /F /TR "\"%ENGINE%\" --tray" >nul
exit /b 0
