# Radio42 for Exordos Core

Radio42 is a shared radio player. Each installation has one queue, listening
history and list of favorites. Volume, station and the automatic generation
switch belong to each browser. The interface is in Russian.

## Listen locally

Run `./run` with Python 3.10 or later and open
[the local player](http://127.0.0.1:18420/). The standalone server accepts
loopback connections only. Set `RADIO42_PORT` to change the port and
`RADIO42_DATA` to use a different data directory. The default data location
is `~/.local/share/radio42`. Use a separate directory for each instance.

Select a station in **Эфир** and press **Слушать**. Use **Тексты** to
search by author, title or line. The heart adds the current performance
to **Избранное**. All six stations work from the eight packaged recordings,
including when no generator is available.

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
| `password` | Core-generated password for HTTP Basic user `radio42` |
| `comfy_url` | Optional generation backend, initially `disabled` |

Before entering credentials, verify the self-signed certificate through
a trusted node session. Only transfer the public certificate. Use
`openssl x509 -in /var/lib/radio42/cert.pem -noout -fingerprint -sha256`
on the node to compare fingerprints. The certificate is reissued on startup
if the address changes or fewer than 30 days of validity remain. Restart
the service within the renewal window. Treat the password as a service
credential and retrieve it through Core. Anyone with access shares the
same controls and can submit work to the configured backend.

The service runs as `radio42`. Bootstrap waits for the dedicated mount and
the three Core-managed files under `/etc/radio42`. Configuration updates
restart a running service. Check `systemctl status radio42.service` and
`mountpoint /var/lib/radio42` on the node. An unauthenticated HTTPS request
to `/api/state` should return 401. After login, confirm that you can play
a recording, switch stations and see a favorite after reloading the page.

`/var/lib/radio42` holds the TLS identity, `radio.json` and the generated
`tracks/` cache. Retain the data disk across image updates. Each station
keeps up to eight ordinary cached recordings in addition to the starter,
favorite and active tracks. Favorites are uncapped, so monitor free space.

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
