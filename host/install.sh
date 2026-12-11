#!/usr/bin/env bash
# TrakoRi installer for Raspberry Pi OS (Bookworm or newer, 64-bit) and Debian/Ubuntu.
#
#   sudo ./install.sh                    # install, hostname "trakori"
#   sudo ./install.sh --hostname hub-abc # choose a different network name
#   sudo ./install.sh --keep-hostname    # leave the hostname alone
#
# Safe to run again: it upgrades the app and keeps all printers and settings.
set -euo pipefail

HOSTNAME_NEW="trakori"
KEEP_HOSTNAME=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --hostname) HOSTNAME_NEW="$2"; shift 2 ;;
    --keep-hostname) KEEP_HOSTNAME=1; shift ;;
    *) echo "Unknown option: $1"; exit 1 ;;
  esac
done

if [[ $EUID -ne 0 ]]; then echo "Run with sudo: sudo ./install.sh"; exit 1; fi
SRC="$(cd "$(dirname "$0")" && pwd)"
APP=/opt/printhub
DATA=/var/lib/printhub

on_fail() {
  if [[ -f "$DATA/updates/software.request.running" ]]; then
    python3 - <<'PY'
import json
from pathlib import Path
Path("/var/lib/printhub/updates/status.json").write_text(json.dumps({
    "state": "failed",
    "message": "The installer did not finish. Printers and settings were kept.",
}))
PY
    chown printhub:printhub "$DATA/updates/status.json" 2>/dev/null || true
  fi
}
trap on_fail ERR

step() { echo; echo "==> $*"; }

step "Installing system packages (CUPS, Bonjour, Python)"
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
  cups cups-client cups-filters avahi-daemon libnss-mdns python3 python3-venv python3-pip rsync openssl >/dev/null

step "Installing open-source copier drivers (Ricoh, Savin, Lanier, Sharp, Xerox, Lexmark and more)"
# Roughly 10,000 PostScript drivers that appear under Drivers > Built-in drivers in the portal.
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openprinting-ppds foomatic-db-compressed-ppds >/dev/null \
  || echo "   (optional driver packages unavailable; continuing)"

step "Configuring CUPS to share printers on the local network"
systemctl enable --now cups avahi-daemon >/dev/null 2>&1
# Share queues, allow LAN clients to print, keep remote administration OFF.
cupsctl --share-printers --remote-any --no-remote-admin
# Queues stay shared so computers can print. TrakoRi announces each printer name
# itself, which is what Windows Add device lists.
cupsctl BrowseLocalProtocols=none
sed -i 's/^Browsing .*/Browsing On/' /etc/cups/cupsd.conf
grep -q "^DefaultShared" /etc/cups/cupsd.conf || echo "DefaultShared Yes" >> /etc/cups/cupsd.conf
systemctl restart cups

if [[ $KEEP_HOSTNAME -eq 0 && "$(hostname)" != "$HOSTNAME_NEW" ]]; then
  step "Setting network name to $HOSTNAME_NEW (reachable as http://$HOSTNAME_NEW.local)"
  hostnamectl set-hostname "$HOSTNAME_NEW"
  sed -i "s/127.0.1.1.*/127.0.1.1\t$HOSTNAME_NEW/" /etc/hosts
  grep -q "127.0.1.1" /etc/hosts || echo -e "127.0.1.1\t$HOSTNAME_NEW" >> /etc/hosts
  systemctl restart avahi-daemon
fi

step "Creating the printhub service account"
id printhub >/dev/null 2>&1 || useradd --system --home "$DATA" --shell /usr/sbin/nologin printhub
usermod -aG lpadmin printhub

step "Installing TrakoRi to $APP"
mkdir -p "$APP" "$DATA" /etc/printhub
rsync -a --delete --exclude venv --exclude fake_jobs --exclude '__pycache__' --exclude '.git' "$SRC"/ "$APP"/
python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --upgrade pip
"$APP/venv/bin/pip" install -q -r "$APP/requirements.txt"
chown -R printhub:printhub "$DATA"
chmod 750 "$DATA"

if [[ ! -f /etc/printhub/printhub.env ]]; then
  cat > /etc/printhub/printhub.env <<CONF
# TrakoRi settings. Restart after changes: sudo systemctl restart printhub
PRINTHUB_DATA_DIR=$DATA
PRINTHUB_PORT=80
PRINTHUB_TLS=1
PRINTHUB_HTTPS_PORT=443
PRINTHUB_MONITOR_INTERVAL=60
PRINTHUB_SNMP_COMMUNITY=public
CONF
fi

step "Allowing Settings to install updates"
mkdir -p "$DATA/updates"
chown printhub:printhub "$DATA/updates"
install -m 755 "$APP/tools/trakori-apply-update" /usr/local/sbin/trakori-apply-update
install -m 755 "$APP/tools/trakori-system-update" /usr/local/sbin/trakori-system-update
install -m 644 "$APP/systemd/trakori-update.service" /etc/systemd/system/trakori-update.service
install -m 644 "$APP/systemd/trakori-update.path" /etc/systemd/system/trakori-update.path
install -m 644 "$APP/systemd/trakori-system.service" /etc/systemd/system/trakori-system.service
install -m 644 "$APP/systemd/trakori-system.path" /etc/systemd/system/trakori-system.path

step "Starting TrakoRi"
install -m 644 "$APP/systemd/printhub.service" /etc/systemd/system/printhub.service
systemctl daemon-reload
systemctl enable trakori-update.path trakori-system.path >/dev/null 2>&1
systemctl restart trakori-update.path trakori-system.path >/dev/null 2>&1 || true
systemctl enable printhub >/dev/null 2>&1
systemctl restart printhub

sleep 3
IP=$(hostname -I | awk '{print $1}')
if systemctl is-active --quiet printhub; then
  if [[ -f "$DATA/updates/software.request.running" ]]; then
    rm -f "$DATA/updates/software.request.running"
    python3 - <<'PY'
import json
from pathlib import Path
Path("/var/lib/printhub/updates/status.json").write_text(json.dumps({
    "state": "installed",
    "message": "TrakoRi was updated. Printers and settings were kept.",
}))
PY
    chown printhub:printhub "$DATA/updates/status.json" 2>/dev/null || true
  fi
  echo
  echo "TrakoRi is running."
  echo "  Open http://$(hostname).local  or  http://$IP  from a computer or phone on this network."
  echo "  Logs: journalctl -u printhub -f"
else
  echo "TrakoRi did not start. See: journalctl -u printhub -n 50"
  exit 1
fi
