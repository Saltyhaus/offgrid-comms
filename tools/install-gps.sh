#!/usr/bin/env bash
# GPS support for OffGrid -- run as root (OffGrid runs it through pkexec).
# gpsd finds a USB GPS by itself; chrony takes the time from it, so the
# clock is right with no internet (WS/JS8Call need it within a second).
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get install -y gpsd gpsd-clients chrony

# gpsd: start with the receiver (-n), find USB receivers by itself
f=/etc/default/gpsd
if [ -f "$f" ]; then
    grep -q '^USBAUTO=' "$f" && sed -i 's/^USBAUTO=.*/USBAUTO="true"/' "$f" || echo 'USBAUTO="true"' >> "$f"
    if grep -q '^GPSD_OPTIONS=""' "$f"; then sed -i 's/^GPSD_OPTIONS=""/GPSD_OPTIONS="-n"/' "$f"; fi
fi

# chrony: the GPS time from gpsd's shared memory (left alone if already set)
d=/etc/chrony/conf.d
if [ -d "$d" ] && ! grep -rqs 'refclock SHM 0' /etc/chrony/; then
    printf '# OffGrid: time from the GPS through gpsd\nrefclock SHM 0 refid GPS precision 1e-1 offset 0.5 delay 0.2\n' \
        > "$d/offgrid-gps.conf"
    echo ">> chrony: added $d/offgrid-gps.conf"
fi

systemctl enable --now gpsd.socket >/dev/null 2>&1 || true
systemctl restart gpsd >/dev/null 2>&1 || true
systemctl restart chrony >/dev/null 2>&1 || systemctl restart chronyd >/dev/null 2>&1 || true
echo ">> GPS support installed. Plug in the GPS; give it a few minutes outside for a fix."
