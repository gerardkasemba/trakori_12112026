"""
End-to-end test of the technician flow through the web interface.
Runs against real CUPS when available (or PRINTHUB_SIMULATE=1) with fake printers from tools/start_fakes.sh.

    bash tools/start_fakes.sh
    PRINTHUB_DATA_DIR=/tmp/phtest python3 tests/test_flow.py
"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("PRINTHUB_EXTRA_TARGETS", "127.0.0.1:8631,127.0.0.1:8632,127.0.0.1:8633,127.0.0.1:8634")
os.environ.setdefault("PRINTHUB_NO_SWEEP", "1")

from printhub.config import Config  # noqa: E402
from printhub.hub import Hub  # noqa: E402
from printhub.web import create_app  # noqa: E402

hub = Hub(Config())
app = create_app(hub)
c = app.test_client()


def csrf(html: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def by_name(name):
    return next((p for p in hub.db.printers() if p["name"] == name), None)


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


r = c.get("/")
ok(r.status_code == 302 and "/welcome" in r.location, "first visit redirects to password setup")
r = c.post("/welcome", data={"password": "copier123", "confirm": "copier123"})
ok(r.status_code == 302, "technician password created")

html = c.get("/add").get_data(as_text=True)
ok("Find printers" in html, "add page offers a scan")
c.post("/scan", data={"csrf": csrf(html)})
while hub.scan["state"] == "running":
    time.sleep(0.2)
html = c.get("/add").get_data(as_text=True)
ok("4 printers found" in html, "scan finds the four fake printers")
ok(c.post("/scan", data={}).status_code == 400, "POST without CSRF token is rejected")

r = c.get("/add/127.0.0.1_8631")
html = r.get_data(as_text=True)
ok("Name this printer" in html, "add form opens")
r = c.post("/add/127.0.0.1_8631", data={"csrf": csrf(html), "name": "Main Copier", "location": "Front office",
                                         "test": "1"}, follow_redirects=True)
html = r.get_data(as_text=True)
ok("Printer added" in html, "printer added for computers")
main = by_name("Main Copier")
main_id, main_q = main["id"], main["queue"]
ok(main["client_mode"] == "simple" and main["driver"] != "raw" and not main["listen_port"],
   "new printer is published for clients")

html = c.get("/add/127.0.0.1_8633").get_data(as_text=True)
ok("Add device" in html, "add form tells Windows to use Add device")
c.post("/add/127.0.0.1_8633", data={"csrf": csrf(html), "name": "Reception"})
reception = by_name("Reception")
ok(reception and reception["client_mode"] == "simple" and reception["driver"] != "raw",
   "second printer is published the same way")

html = c.get("/").get_data(as_text=True)
ok("Main Copier" in html and "Reception" in html, "dashboard lists printers")

html = c.get(f"/printers/{main_id}").get_data(as_text=True)
r = c.post(f"/printers/{main_id}/details", data={"csrf": csrf(html), "name": "Front Copier", "location": "Lobby"},
           follow_redirects=True)
ok(hub.printer(main_id)["queue"] == main_q and hub.printer(main_id)["name"] == "Front Copier",
   "rename keeps the queue name so computers keep working")

bat = c.get("/computers/TrakoRi-Setup.bat").get_data(as_text=True)
ok("TrakoRi-Printers.json" in bat and "schtasks.exe" in bat and "\r\n" in bat,
   "Windows setup file installs the connector")
listing = c.get("/computers/TrakoRi-Printers.json").get_json()
names = {row["name"] for row in listing["printers"]}
ok("Front Copier" in names and "Reception" in names and all(row["mode"] == "simple" for row in listing["printers"]),
   "computers read the printer list from the hub")

# Replace the Kyocera with the Ricoh: queue stays, device changes.
html = c.get(f"/printers/{main_id}/replace").get_data(as_text=True)
r = c.post(f"/printers/{main_id}/replace/127.0.0.1_8632", data={"csrf": csrf(html), "driver": "everywhere"},
           follow_redirects=True)
p = hub.printer(main_id)
ok("Ricoh" in p["make_model"] and p["queue"] == main_q and p["port"] == 8632,
   "Replace device swaps hardware behind the same queue")
if not hub.cups.simulated:
    uri = subprocess.run(["lpstat", "-v", main_q], capture_output=True, text=True).stdout
    ok("8632" in uri, "CUPS queue now points at the new device")

ok(c.post(f"/printers/{main_id}/test", data={"csrf": csrf(html)}).status_code == 302, "test print after replace")
html = c.get("/activity").get_data(as_text=True)
ok("keeps its name on every computer" in html, "activity log records the replacement")

ok(c.get("/api/status").get_json()["printers"][0]["name"], "status API returns heartbeat payload")

# ---- TCP/IP connections and the driver library -------------------------------------------
rid = by_name("Reception")["id"]
html = c.get(f"/printers/{rid}").get_data(as_text=True)
r = c.post(f"/printers/{rid}/setup", data={"csrf": csrf(html), "connection": "socket", "raw_port": "9101",
                                            "driver": "everywhere"}, follow_redirects=True)
ok("only works over IPP" in r.get_data(as_text=True), "driverless + TCP/IP is refused with an explanation")

html = c.get("/drivers").get_data(as_text=True)
ok("Add a manufacturer driver" in html and "Built-in drivers" in html, "drivers page opens")
html = c.get("/drivers?q=IM+C4500").get_data(as_text=True)
builtin_ok = "Add to library" in html
ok(builtin_ok or hub.cups.simulated is False, "built-in driver search returns results")

DRIVER_URL = os.environ.get("TEST_DRIVER_URL")  # nested vendor package served locally, see README
if DRIVER_URL:
    r = c.post("/drivers/download", data={"csrf": csrf(html), "url": DRIVER_URL})
    token = r.location.rsplit("/", 1)[-1]
    while hub.driver_job(token)["state"] == "running":
        time.sleep(0.2)
    html = c.get(f"/drivers/import/{token}").get_data(as_text=True)
    ok("drivers found" in html, "downloaded package unpacks into a model list")
    shas = re.findall(r'name="sha" value="([^"]+)"', html)
    names = re.findall(r'<span>(Kyocera[^<]+)', html)
    pick = [s_ for s_, n in zip(shas, names) if "MZ2501ci" in n]
    r = c.post(f"/drivers/import/{token}", data={"csrf": csrf(html), "sha": pick}, follow_redirects=True)
    ok("Added 1 driver" in r.get_data(as_text=True), "chosen model added to the driver library")
    lib = hub.db.drivers()
    did = next(d["id"] for d in lib if "MZ2501ci" in d["name"])

    html = c.get("/add/127.0.0.1_8634").get_data(as_text=True)
    c.post("/add/127.0.0.1_8634", data={"csrf": csrf(html), "name": "Warehouse"}, follow_redirects=True)
    w = by_name("Warehouse")
    html = c.get(f"/printers/{w['id']}").get_data(as_text=True)
    r = c.post(f"/printers/{w['id']}/setup", data={"csrf": csrf(html), "connection": "socket",
                                                    "raw_port": "9101", "driver": "library", "driver_id": str(did)},
               follow_redirects=True)
    w = by_name("Warehouse")
    ok(w and w["protocol"] == "socket" and w["port"] == 9101 and w["driver_id"] == did,
       "printer switched to TCP/IP with a library driver")

# Switch an existing IPP printer to TCP/IP on its detail page.
rid = by_name("Reception")["id"]
html = c.get(f"/printers/{rid}").get_data(as_text=True)
ok("Connection and driver" in html, "printer page shows connection and driver")
r = c.post(f"/printers/{rid}/setup", data={"csrf": csrf(html), "connection": "socket", "raw_port": "9100",
                                            "driver": "generic-pcl"}, follow_redirects=True)
rp = hub.printer(rid)
ok(rp["protocol"] == "socket" and rp["driver"] == "generic-pcl" and rp["queue"] == by_name("Reception")["queue"],
   "existing printer switched to TCP/IP, same queue")
r = c.post(f"/printers/{rid}/setup", data={"csrf": csrf(html), "connection": "lpd", "lpd_queue": "bad queue!",
                                            "driver": "generic-ps"}, follow_redirects=True)
ok("LPD queue name" in r.get_data(as_text=True), "invalid LPD queue name is rejected")
c.post("/logout", data={"csrf": csrf(c.get("/settings").get_data(as_text=True))})
ok(c.get("/").status_code == 302, "signed out users are redirected to sign in")
print("\nAll web flow checks passed.")
