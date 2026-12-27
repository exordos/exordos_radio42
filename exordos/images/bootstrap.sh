#!/usr/bin/env bash
set -euo pipefail

# shellcheck source=/dev/null
source /usr/local/lib/exordos/lib_bootstrap.sh
set +x

state=/var/lib/radio42
config=/etc/radio42
disk=$(find_persistent_disk)
if [[ -z "$disk" ]]; then
    echo "Radio42 requires a persistent data disk" >&2
    exit 1
fi
prepare_persistent_disk "$disk" "$PERSISTENT_MOUNT"
if ! mountpoint -q "$state"; then
    migrate_to_persistent "$state" "${PERSISTENT_MOUNT}${state}" radio42 radio42
    mountpoint -q "$state"
    persist_migrate_complete
fi

for _ in {1..150}; do
    if [[ -s "$config/address" && -s "$config/password" && -s "$config/comfy-url" ]]; then
        break
    fi
    sleep 2
done
for name in address password comfy-url; do
    if [[ ! -s "$config/$name" ]]; then
        echo "Missing Radio42 configuration file: $name" >&2
        exit 1
    fi
done

systemctl enable --now radio42.service
address=$(<"$config/address")
for _ in {1..60}; do
    # Check TLS and the login challenge without passing the password to curl.
    if [[ -s "$state/cert.pem" ]] && [[ $(curl -s --noproxy '*' --max-time 3 \
        --cacert "$state/cert.pem" -o /dev/null -w '%{http_code}' \
        "https://$address:18420/api/state") == 401 ]]; then
        exit 0
    fi
    sleep 2
done
echo "Radio42 did not become ready" >&2
exit 1
