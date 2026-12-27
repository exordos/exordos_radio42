#!/usr/bin/env bash
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get -o DPkg::Lock::Timeout=300 update
apt-get -o DPkg::Lock::Timeout=300 install --no-install-recommends -y \
    ca-certificates curl ffmpeg openssl python3 rsync

groupadd --system radio42
useradd --system --gid radio42 --home-dir /var/lib/radio42 --no-create-home \
    --shell /usr/sbin/nologin radio42
install -d -o radio42 -g radio42 -m 0700 /var/lib/radio42
install -d -o root -g radio42 -m 0750 /etc/radio42
cd /opt/radio42
chown -R root:radio42 .
chmod -R u=rwX,g=rX,o= .
install -m 0644 radio42.service /etc/systemd/system/radio42.service
install -D -m 0755 bootstrap.sh /var/lib/exordos/bootstrap/scripts/0100-radio42.sh
systemctl daemon-reload

# Fail the image build if the service user cannot load the complete offline player.
runuser -u radio42 -- python3 -B - <<'PY'
import pathlib
import tempfile

from app import radio
from app import studio


with tempfile.TemporaryDirectory() as data:
    player = radio.Radio(pathlib.Path(data))
    assert {t["genre"] for t in player.tracks.values()} == set(studio.GENRES)
    assert (radio.STATIC / "index.html").is_file()
PY
ffmpeg -v error -encoders | grep 'libmp3lame' >/dev/null
