#!/usr/bin/env bash
set -euo pipefail
cd /opt/radar
sudo install -m 644 ops/systemd/radar-*.service ops/systemd/radar-*.timer /etc/systemd/system/
sudo systemctl daemon-reload
# Use the same EnvironmentFile and permissions as recurring drills.
sudo systemctl start radar-drill.service
sudo systemctl enable --now radar-backup.timer radar-drill.timer radar-monitor.timer
sudo systemctl list-timers 'radar-*'
