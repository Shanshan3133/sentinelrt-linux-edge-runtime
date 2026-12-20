#!/usr/bin/env bash
# Explicit administrative deployment on a dedicated systemd Linux device.
set -euo pipefail
if [ "$(id -u)" -ne 0 ]; then echo 'Run as root on the target Linux device' >&2; exit 2; fi
test -d /run/systemd/system
test -f sentinelrt/agent.py
test -x build/sentinel-runtime
if ! id sentinelrt >/dev/null 2>&1; then
  useradd --system --no-create-home --shell /usr/sbin/nologin sentinelrt
fi
install -d -m 0755 /opt/sentinelrt
install -d -m 0755 -o root -g root /var/lib/sentinelrt
install -d -m 0750 -o sentinelrt -g sentinelrt /var/lib/sentinelrt/health
install -d -m 0755 /opt/sentinelrt/sentinelrt /opt/sentinelrt/scripts
install -m 0644 sentinelrt/*.py sentinelrt/*.bt /opt/sentinelrt/sentinelrt/
install -m 0644 scripts/health_check.py /opt/sentinelrt/scripts/
install -m 0755 build/sentinel-runtime build/sentinel-net /usr/local/bin/
install -m 0644 deploy/sentinelrt-slot@.service deploy/sentinelrt-recover.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable sentinelrt-recover.service
echo 'Installed. Provision a signed release using --service-unit sentinelrt-slot.'
