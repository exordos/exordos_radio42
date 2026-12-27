# Radio42 for Exordos Core

Radio42 Rock shares a queue and rotation across the installation. Each
listener has a personal library and comment history. See the [API guide](api.md)
for sign-in, track credits, ratings and discussions. The bundled player
interface is in Russian.

## Listen locally

Run `./run` with Python 3.10 or later and open
[the local player](http://127.0.0.1:18420/). The standalone server accepts
loopback connections only. Set `RADIO42_PORT` to change the port and
`RADIO42_DATA` to use a different data directory. The default data location
is `~/.local/share/radio42`. Use a separate directory for each instance.

Open **Эфир** and press **Слушать**. Use **Тексты** to
search by author, title or line. The heart adds the current performance
to **Избранное**. Three rock recordings are included for playback without a generator.

## Build the element

Use a Git checkout with at least one commit. The Exordos CLI derives the
element version from the checkout. The build needs Linux with KVM, Packer,
QEMU, a compatible ISO creation tool, Zstandard and network access to the
base image and Ubuntu packages. Use a clean output directory.

```sh
exordos --config /dev/null build . -c exordos/exordos.yaml -o output
dir="output/exordos-elements/Radio42/$(exordos get-version .)"
exordos --config /dev/null em manifests validate "$dir/manifests/Radio42.yaml"
zstd -t "$dir/images/radio42.raw.zst"
```

The build produces a manifest, an image and an inventory. It includes the
application, static assets, text catalog and starter recordings. It does
not include local history, desktop launchers, a GPU model or an SSH tunnel.

For a managed Realm, select its authenticated repository in the CLI
settings. Confirm that the current Realm and project point to the test
installation. Push the build to that repository, refresh its index and
install the exact version when it becomes available.

```sh
exordos --realm "$REALM" push --target "$DEV_REPOSITORY" --element-dir output
exordos --realm "$REALM" repo refresh "$REALM_REPOSITORY_UUID"
exordos --realm "$REALM" repo elements list --filters name=Radio42
exordos --realm "$REALM" em elements install Radio42 --version "$(exordos get-version .)"
```

## Access and storage

The element provisions a node with 2 vCPUs, 4 GiB RAM, an 8 GiB root disk
and a 20 GiB data disk. Connect from the node network. The element has no
public listener outside that network and does not create an Internet route.

| Export | Purpose |
| --- | --- |
| `endpoint` | HTTPS URL on the node's IPv4 address, port 18420 |
| `iam_host` | Trusted HTTPS host of the Exordos IAM service |
| `comfy_url` | Optional generation backend, initially `disabled` |

Before using the endpoint, verify the self-signed certificate through
a trusted node session. Only transfer the public certificate. Use
`openssl x509 -in /var/lib/radio42/cert.pem -noout -fingerprint -sha256`
on the node to compare fingerprints. The certificate is reissued on startup
if the address changes or fewer than 30 days of validity remain. Restart
the service within the renewal window. Configure the trusted Core host before signing in.
The element registers its own IAM client and provider. The default
`radio42_iam_host` is `core.` followed by the Core local domain. For a Realm
with a different HTTPS hostname, set the variable to its trusted Core
hostname without a scheme, port or path. The listener and the node both
need DNS and trusted HTTPS access to this host. Limit changes to this variable
to trusted administrators because the service sends credentials to it.

The service runs as `radio42`. Bootstrap waits for the dedicated mount and
the Core-managed address, IAM host, client, provider, client secret and
generation URL under `/etc/radio42`. Configuration updates restart a running
service. Check `systemctl status radio42.service` and
`mountpoint /var/lib/radio42` on the node. An unauthenticated HTTPS request
to `/api/v1/me` should return 401. After login, confirm the listener identity
and check that a vote persists after reloading the library.

`/var/lib/radio42` holds the TLS identity, `radio.json`, `listeners.sqlite3`
and the generated `tracks/` cache. Retain the data disk across image updates.
Treat the database as private user data. It stores IAM user IDs, votes,
completed requests, comments and comment author names. Existing shared
favorites stay protected from eviction without assigning them to a new
IAM account. Old non-rock recordings remain on disk outside the active
catalog. The cache keeps up to eight ordinary recordings in addition to
starter, liked, ordered, discussed and active tracks. Monitor free space.

## Optional generation

Set the Core variable `radio42_comfy_url` to a trusted ComfyUI base URL
reachable from the node. Standalone runs use `RADIO42_COMFY_URL` instead.
Use HTTPS with a trusted certificate or an isolated private network. Do
not include credentials, query parameters or fragments in this value.
Use `disabled` to turn the integration off.

The backend needs the ACE Music Flash nodes used by
[`app/music.json`](../app/music.json) and checkpoint
`ace_music_v1_flash_int8_convrot.safetensors`. The player checks the model
list and queue before use. Selected lyrics and generation parameters go to
this backend. It processes one radio job at a time. Manual orders take
priority over automatic replenishment. The player checks the audio duration
and uses FFmpeg with libmp3lame to prepare the MP3. Only performances
between three and seven minutes enter the library.

## Catalog and credits

The original catalog contains 40 poems and 30 rock texts. Keep the source
and license information in [the catalog](../library/catalog.json) and
[the credits](../library/CREDITS.md). The catalog marks 10 texts as CC BY 4.0
and 20 as CC BY-NC-SA 4.0. Check these per-work terms before use or
redistribution, including for adaptations. The packaged performances use
newly synthesized music and vocals. [Lato font license](../public/LICENSE-Lato.txt).

## Tests

Install FFmpeg, ffprobe, OpenSSL, Bash, Node.js and tox. Run the following
from the repository root. Tests use temporary data and do not submit
generation requests to a live model.

```sh
tox -e py,ruff
node --check public/player.js
node --check public/mixer.js
```
