#!/usr/bin/env bash
# Start three fake printers for development: a driverless color copier, a color MFP
# with low cyan toner, and an older non-driverless mono device.
cd "$(dirname "$0")/.."
start() { setsid nohup python3 tools/fake_printer.py "$@" --quiet > "/tmp/fake_printer_$2.log" 2>&1 < /dev/null & }
start --port 8631 --model "Kyocera TASKalfa MZ5001ci" --toner 80,65,72,45
start --port 8632 --model "Ricoh IM C4500" --toner 12,40,55,70
start --port 8633 --model "Sharp MX-M350" --toner 30 --legacy
# A copier whose IPP printing is broken but raw TCP/IP printing (port 9101 here, 9100 on real devices) works
start --port 8634 --model "Kyocera ECOSYS M3655idn" --toner 55 --ipp-print-broken --raw-port 9101
sleep 1
echo "Fake printers on 127.0.0.1:8631, :8632, :8633, :8634 (raw TCP/IP on :9101)"
echo "Run TrakoRi with: PRINTHUB_EXTRA_TARGETS=127.0.0.1:8631,127.0.0.1:8632,127.0.0.1:8633,127.0.0.1:8634"
