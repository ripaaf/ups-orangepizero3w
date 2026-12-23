#!/bin/sh
# Install the OPI3W UPS software on the Orange Pi (run as root).
set -e
cd "$(dirname "$0")"
install -m 755 opi_ups.py /usr/local/bin/opi_ups.py
[ -f /etc/opi-ups.conf ] || install -m 644 opi-ups.conf /etc/opi-ups.conf
install -m 755 opi-ups-halt /usr/lib/systemd/system-shutdown/opi-ups-halt
install -m 644 opi-ups.service /etc/systemd/system/opi-ups.service
systemctl daemon-reload
systemctl enable --now opi-ups.service
echo "Installed. Edit /etc/opi-ups.conf (I2C bus + GPIO lines), then: systemctl restart opi-ups"
echo "Status: opi_ups.py status"
