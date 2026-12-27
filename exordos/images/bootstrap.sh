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

files=(address iam-host client provider secret comfy-url)
for _ in {1..150}; do
    missing=""
    for name in "${files[@]}"; do
        if [[ ! -s "$config/$name" ]]; then
            missing=$name
            break
        fi
    done
    [[ -z "$missing" ]] && break
    sleep 2
done
if [[ -n "$missing" ]]; then
    echo "Missing Radio42 configuration file: $missing" >&2
    exit 1
fi

systemctl enable --now radio42.service
address=$(<"$config/address")
for _ in {1..60}; do
    # Check TLS and the login challenge without sending credentials.
    if [[ -s "$state/cert.pem" ]] && [[ $(curl -s --noproxy '*' --max-time 3 \
        --cacert "$state/cert.pem" -o /dev/null -w '%{http_code}' \
        "https://$address:18420/api/v1/me") == 401 ]]; then
        exit 0
    fi
    sleep 2
done
echo "Radio42 did not become ready" >&2
exit 1
