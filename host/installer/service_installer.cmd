@echo off
rem Register TraKoRiService from this office copy. Run from an elevated command prompt.
setlocal
set "ROOT=%~dp0.."
set "PY=%ROOT%\.venv\Scripts\pythonw.exe"
set "SERVICE=%~dp0service_main.py"
if not exist "%PY%" (
  echo TraKoRi needs the office copy of Python at "%PY%".
  exit /b 1
)
sc stop TraKoRiService >nul 2>&1
sc delete TraKoRiService >nul 2>&1
sc create TraKoRiService binPath= "\"%PY%\" \"%SERVICE%\"" start= auto DisplayName= "TraKoRi"
sc failure TraKoRiService reset= 86400 actions= restart/5000/restart/10000/restart/60000
sc start TraKoRiService
netsh advfirewall firewall add rule name="TraKoRi Web" dir=in action=allow protocol=TCP localport=8080
netsh advfirewall firewall add rule name="TraKoRi mDNS" dir=in action=allow protocol=UDP localport=5353
netsh advfirewall firewall add rule name="TraKoRi SMB" dir=in action=allow protocol=TCP localport=445
netsh advfirewall firewall add rule name="TraKoRi IPP" dir=in action=allow protocol=TCP localport=631
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
powercfg /change monitor-timeout-ac 15
echo TraKoRiService is registered.
