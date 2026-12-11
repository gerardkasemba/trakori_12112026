@echo off
rem Stop the host and remove the startup task and firewall rules.
setlocal
schtasks /Delete /TN "TraKoRi Host" /F >nul 2>&1
schtasks /Delete /TN "TraKoRi Tray" /F >nul 2>&1
sc stop TraKoRiService >nul 2>&1
sc delete TraKoRiService >nul 2>&1
taskkill /IM TraKoRiEngine.exe /F >nul 2>&1
del /f /q "%ProgramData%\Microsoft\Windows\Start Menu\Programs\StartUp\TraKoRi.lnk" >nul 2>&1
netsh advfirewall firewall delete rule name="TraKoRi Web" >nul 2>&1
netsh advfirewall firewall delete rule name="TraKoRi mDNS" >nul 2>&1
netsh advfirewall firewall delete rule name="TraKoRi IPP" >nul 2>&1
netsh advfirewall firewall delete rule name="TraKoRi Scan SMTP" >nul 2>&1
exit /b 0
