# TraKoRi

TraKoRi is the print host for one office. It runs on a Windows PC that stays on. Employees do not install TraKoRi. They add the shared printer from that PC.

## Office PC

```
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements-host.txt
installer\install_host.cmd
```

`install_host.cmd` registers the Windows service **TraKoRiService** and a sign-in task for the tray icon. The service is the host. Closing the tray does not stop it.

On that PC, open `http://127.0.0.1:8080`. The admin site answers only on this PC, so the sign-in does not cross the office network. TraKoRi-Connect and scan mail still reach this computer. That choice can be turned off on the Account page.

1. Scan for copiers.
2. Upload the driver file for each copier (often an .exe).
3. Create the shared printer.

Employees reach a printer as `\\ComputerName\ShareName`. The computer name is the name of this PC. Reserve this PC's address on the office router so the copiers keep the same place to reach it. The host page is port 8080 unless `TRAKORI_PORT` is set.

## Employee PCs

Download TraKoRi-Connect from the host page. On the first PC, the code it shows must match the code on the host's Add printer page. A USB copy of that file closes the first download. After that, the employee PC refuses a script or driver that this PC did not sign. TraKoRi-Connect does not stay running. Employees do not install the host.

## Tests

```
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m unittest tests.test_trakori
```

The tests use a temporary data folder. They do not change the office printers. The same run is the GitHub Actions job on `windows-latest`.

## Dealer connection

Settings › Dealer connection connects this PC to the office's copier dealer with a one-time access
code from the dealer. TraKoRi then sends copier status, counters, supplies, alerts and forecasts to
TraKoRi Cloud every 15 minutes (`trakori/cloud.py`). It never sends documents, scans, people's names
or saved passwords, and printing never depends on it. The cloud address is `DEFAULT_URL` in
`trakori/cloud.py`; `TRAKORI_CLOUD_URL` overrides it for testing.
