#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 -m unittest test_monitor >/dev/null
install -m 700 monitor.py /usr/local/sbin/oldband-monitor
install -m 644 oldband-monitor.service oldband-monitor.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now oldband-monitor.timer
systemctl start oldband-monitor.service
systemctl list-timers oldband-monitor.timer --no-pager
cat /var/lib/oldband-monitor/state.json
echo
