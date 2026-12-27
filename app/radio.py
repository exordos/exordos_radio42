"""Radio42 player with one shared library and a single generation queue."""

import base64
import hmac
import http.server
import ipaddress
import json
import mimetypes
import os
import pathlib
import random
import re
import secrets
import ssl
import subprocess
import threading
import time

from app import studio


os.umask(0o077)
PORT = int(os.getenv("RADIO42_PORT", "18420"))
DATA = pathlib.Path(
    os.environ.get("RADIO42_DATA", pathlib.Path.home() / ".local/share/radio42")
)
STATIC = studio.ROOT / "public"


def request_track(genre, song, manual):
    seed = secrets.randbits(40)
    return dict(
        genre=genre,
        song=song,
        manual=manual,
        seed=seed,
        target=studio.target_seconds(seed),
    )


class Radio:
    def __init__(self, data, seed=studio.ROOT / "seed", generator=True):
        self.data = data
        self.cache = data / "tracks"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Condition()
        self.tracks = {}
        self.files = {}
        self.seed = set()
        self.active = {}
        self.task = self.manual = None
        self.completed = None
        self.issue = None
        self.retry = 0
        self.online = None if generator else False
        self.seed_dir = seed
        self.load(seed, True)
        self.load(self.cache, False)
        state = data / "radio.json"
        self.prefs = (
            json.loads(state.read_text())
            if state.exists()
            else {"likes": [], "heard": {}, "rotation": {}}
        )
        self.prefs["likes"] = [i for i in self.prefs["likes"] if i in self.tracks]
        self.prefs["heard"] = {
            k: t for k, t in self.prefs["heard"].items() if k in self.tracks
        }
        self.prune()

    def load(self, folder, seed):
        for f in folder.glob("*.json"):
            if f.stem in self.tracks:
                continue
            t = json.loads(f.read_text())
            if not studio.MIN_SECONDS <= t["seconds"] <= studio.MAX_SECONDS:
                continue
            if not f.with_suffix(".mp3").is_file() or f.stem != t["id"]:
                continue
            self.files[f.stem] = f.with_suffix(".mp3")
            self.tracks[f.stem] = t
            if seed:
                self.seed.add(f.stem)

    def save(self):
        tmp = self.data / "radio.part"
        tmp.write_text(json.dumps(self.prefs))
        tmp.replace(self.data / "radio.json")

    def prune(self):
        keep = (
            set(self.prefs["likes"]) | self.seed | {x[0] for x in self.active.values()}
        )
        for g in studio.GENRES:
            old = sorted(
                (
                    t
                    for k, t in self.tracks.items()
                    if k not in keep and t["genre"] == g
                ),
                key=lambda t: t["created"],
                reverse=True,
            )
            for t in old[8:]:
                i = t["id"]
                if not re.fullmatch("[a-f0-9]{32}", i):
                    continue
                for ext in (".mp3", ".json"):
                    (self.cache / (i + ext)).unlink(missing_ok=True)
                self.tracks.pop(i)
                self.files.pop(i)
                self.prefs["heard"].pop(i, None)

    def snapshot(self, legacy=False):
        self.load(self.seed_dir, True)
        state = dict(
            tracks=sorted(self.tracks.values(), key=lambda t: t["created"]),
            likes=self.prefs["likes"],
            heard=self.prefs["heard"],
            task=self.task,
            manual=self.manual,
            completed=self.completed,
            issue=self.issue,
            online=self.online,
        )

        # A tab opened before this library update still has the old lyrics map.
        if legacy:
            state["tracks"] = [
                t for t in state["tracks"] if t["song"] in studio.CLASSICS
            ]
            ids = {t["id"] for t in state["tracks"]}
            state["likes"] = [i for i in state["likes"] if i in ids]
            for key in ("manual", "task"):
                if state[key] and state[key]["song"] not in studio.CLASSICS:
                    state[key] = None
        return state

    def update(self, body):
        action = body.get("action")
        i = body.get("id")
        if action == "like" and i in self.tracks:
            likes = self.prefs["likes"]
            if i in likes:
                likes.remove(i)
            else:
                likes.insert(0, i)
            self.save()
        elif action == "pulse":
            tab = body.get("tab", "")
            if not re.fullmatch("[0-9a-f-]{10,50}", tab):
                raise ValueError()
            if i is None:
                self.active.pop(tab, None)
            elif i in self.tracks:
                was = self.active.get(tab)
                self.active[tab] = (i, time.monotonic(), bool(body.get("live")))
                if not was or was[0] != i:
                    self.prefs["heard"][i] = time.time()
                    self.save()
            else:
                raise ValueError()
        elif (
            action == "order"
            and body.get("genre") in studio.GENRES
            and body.get("song") in studio.SONGS
        ):
            if self.online is False:
                raise RuntimeError("Модель недоступна")
            if self.manual or (self.task and self.task["manual"]):
                raise RuntimeError("Одна заявка уже принята")
            self.manual = request_track(body["genre"], body["song"], True)
            self.retry = 0
            self.issue = None
        elif action == "cancel" and self.manual:
            self.manual = None
        else:
            raise ValueError()
        self.lock.notify_all()

    def decorate(self, job):
        # Commit a style only once a recording has passed duration and audio checks.
        if job["genre"] != "rock":
            return job
        history = [x for x in self.prefs.get("rockStyles", []) if x in studio.ROCK]
        if not history:
            ordered = sorted(
                (t for t in self.tracks.values() if t.get("style") in studio.ROCK),
                key=lambda t: t["created"],
            )
            if ordered:
                history = [ordered[-1]["style"]]
        left = set(studio.ROCK) - set(history)
        if not left:
            left = set(studio.ROCK) - set(history[-1:])
        style = random.choice(sorted(left))
        return dict(job, style=style, bpm=studio.rock_details(job["seed"], style)[1])

    def record_choice(self, t):
        genre = t["genre"]
        pool = studio.ROCK_TEXTS if genre == "rock" else studio.CLASSICS
        if t["song"] in pool:
            recent = self.prefs["rotation"].get(genre, [])
            recent = [k for k in recent if k in pool]
            if set(recent) == pool:
                recent = []
            self.prefs["rotation"][genre] = [k for k in recent if k != t["song"]] + [
                t["song"]
            ]
        if genre == "rock" and t.get("style") in studio.ROCK:
            if "rockStyles" not in self.prefs:
                ordered = sorted(
                    (
                        v
                        for v in self.tracks.values()
                        if v.get("style") in studio.ROCK and v["id"] != t["id"]
                    ),
                    key=lambda v: v["created"],
                )
                self.prefs["rockStyles"] = [ordered[-1]["style"]] if ordered else []
            hist = self.prefs["rockStyles"]
            if set(hist) >= set(studio.ROCK):
                hist = []
            self.prefs["rockStyles"] = [s for s in hist if s != t["style"]] + [
                t["style"]
            ]

    def choose(self):
        if self.manual:
            return self.decorate(self.manual)
        live = [x for x in self.active.values() if x[2]]
        if not live:
            return
        i = max(live, key=lambda x: x[1])[0]
        genre = self.tracks[i]["genre"]
        pool = studio.ROCK_TEXTS if genre == "rock" else studio.CLASSICS
        current = [
            t for t in self.tracks.values() if t["genre"] == genre and t["song"] in pool
        ]
        if sum(t["id"] not in self.prefs["heard"] for t in current) >= 2:
            return
        prev = [k for k in self.prefs["rotation"].get(genre, []) if k in pool]
        remaining = pool - set(prev) or pool
        away = {e["song"] for e in current}
        songs = remaining - away or remaining
        last = prev[-1] if prev else self.tracks[i]["song"]
        if genre == "rock":
            others = {
                k
                for k in songs
                if studio.SONGS[k]["artist"] != studio.SONGS[last].get("artist")
            }
            songs = others or songs
        songs = songs - {last} or songs
        return self.decorate(request_track(genre, random.choice(sorted(songs)), False))

    def worker(self):
        while True:
            with self.lock:
                now = time.monotonic()
                self.active = {
                    tab: v for tab, v in self.active.items() if now - v[1] < 24
                }
                next_job = self.choose()
                if (
                    not next_job
                    or self.retry > now
                    or (self.online is False and not next_job["manual"])
                ):
                    self.lock.wait(3)
                    continue
                self.task = dict(next_job, start=time.time())
                if next_job["manual"]:
                    self.manual = None
            try:
                t = studio.generate(
                    next_job["genre"],
                    next_job["song"],
                    self.cache,
                    seed=next_job["seed"],
                    style=next_job.get("style"),
                )
                with self.lock:
                    self.tracks[t["id"]] = t
                    self.files[t["id"]] = self.cache / (t["id"] + ".mp3")
                    g = t["genre"]
                    self.record_choice(t)
                    if next_job["manual"]:
                        self.completed = t["id"]
                    self.prune()
                    self.save()
                    self.online = True
                    self.issue = None
                    print(
                        "Track ready", g, t["song"], t["job"], t["elapsed"], flush=True
                    )
            except studio.TooShort as err:
                print("Rejected track", next_job, str(err), flush=True)
                with self.lock:
                    if next_job["manual"] and not next_job.get("retried"):
                        self.manual = dict(
                            request_track(next_job["genre"], next_job["song"], True),
                            retried=True,
                        )
                        self.issue = "short"
                    else:
                        self.issue = "error" if next_job["manual"] else "short"
                    self.retry = time.monotonic() + 3
            except BlockingIOError:
                with self.lock:
                    if next_job["manual"]:
                        self.manual = next_job
                    self.issue = "busy"
                    self.retry = time.monotonic() + 9
            except Exception as exc:
                print("Generation failed:", type(exc).__name__, flush=True)
                with self.lock:
                    self.issue = "error"
                    self.retry = time.monotonic() + 40
            finally:
                with self.lock:
                    self.task = None

    def health(self):
        while True:
            try:
                ok = "ace_music_v1_flash_int8_convrot.safetensors" in studio.api(
                    "models/checkpoints"
                )
            except Exception:
                ok = False
            with self.lock:
                self.online = ok
            time.sleep(25 if ok else 10)


class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *args):
        pass

    def allowed(self):
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0] not in self.server.hosts:
            self.send_error(403)
            return False
        if self.server.authorization is not None:
            value = self.headers.get("Authorization", "")
            if not hmac.compare_digest(value.encode(), self.server.authorization):
                self.send(
                    b"", code=401, headers={"WWW-Authenticate": 'Basic realm="Radio42"'}
                )
                return False
        return True

    def send(
        self, data, ctype="application/json; charset=utf-8", code=200, headers=None
    ):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
        )
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Cache-Control",
            "no-store"
            if ctype.startswith(
                ("text/", "application/json", "application/javascript", "audio/")
            )
            else "private, max-age=3600",
        )
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def reply(self, obj, code=200):
        self.send(json.dumps(obj, ensure_ascii=False).encode(), code=code)

    def client_state(self):
        legacy = self.headers.get("Sec-Fetch-Mode") and not self.headers.get(
            "X-Radio-Catalog"
        )
        return self.server.radio.snapshot(legacy)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.allowed():
            return
        p = self.path.split("?")[0]
        if p == "/api/library":
            return self.reply(
                dict(
                    genres={k: v[0] for k, v in studio.GENRES.items()},
                    rockStyles={k: v[0] for k, v in studio.ROCK.items()},
                    songs=studio.SONGS,
                )
            )
        if p == "/api/state":
            with self.server.radio.lock:
                data = json.dumps(self.client_state()).encode()
            return self.send(data)
        if re.fullmatch(r"/audio/[0-9a-f]{32}\.mp3", p):
            with self.server.radio.lock:
                f = self.server.radio.files.get(p[7:-4])
                if not f:
                    return self.send_error(404)
                data = f.read_bytes()
            n = len(data)
            headers = {"Accept-Ranges": "bytes"}
            byte_range = self.headers.get("Range", "")
            result = re.fullmatch(r"bytes=(\d{0,14})-(\d{0,14})", byte_range)
            if result and any(result.groups()):
                a, b = result.groups()
                start = int(a) if a else max(0, n - int(b))
                end = min(n - 1, int(b)) if a and b else n - 1
                if start > end:
                    return self.send(
                        b"", "audio/mpeg", 416, {"Content-Range": f"bytes */{n}"}
                    )
                headers["Content-Range"] = f"bytes {start}-{end}/{n}"
                return self.send(data[start : end + 1], "audio/mpeg", 206, headers)
            return self.send(data, "audio/mpeg", headers=headers)
        name = "index.html" if p == "/" else p[1:]
        if not re.fullmatch("[A-Za-z0-9_.-]+", name) or not (STATIC / name).is_file():
            return self.send_error(404)
        return self.send(
            (STATIC / name).read_bytes(),
            mimetypes.guess_type(name)[0] or "application/octet-stream",
        )

    def do_POST(self):
        if not self.allowed():
            return
        origin = self.server.scheme + "://" + self.headers["Host"]
        if (
            self.path != "/api/action"
            or self.headers.get_all("Origin") != [origin]
            or self.headers.get_content_type() != "application/json"
        ):
            return self.send_error(403)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 2048:
                raise ValueError()
            obj = json.loads(self.rfile.read(n))
            if not isinstance(obj, dict):
                raise TypeError()
            with self.server.radio.lock:
                self.server.radio.update(obj)
                resp = json.dumps(self.client_state()).encode()
            return self.send(resp)
        except (ValueError, TypeError):
            return self.reply({"error": "Неверная команда"}, 400)
        except RuntimeError as err:
            return self.reply({"error": str(err)}, 409)


def tls_context(data, address):
    cert = data / "cert.pem"
    key = data / "key.pem"
    # Keep the identity on the data disk across image updates.
    renew_at = int(time.time()) + 30 * 86400
    if not (
        cert.is_file()
        and key.is_file()
        and subprocess.run(
            [
                "openssl",
                "verify",
                "-CAfile",
                cert,
                "-verify_ip",
                address,
                "-attime",
                str(renew_at),
                cert,
            ],
            check=False,
            capture_output=True,
        ).returncode
        == 0
    ):
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "ec",
                "-pkeyopt",
                "ec_paramgen_curve:prime256v1",
                "-nodes",
                "-days",
                "365",
                "-subj",
                "/CN=Radio42",
                "-addext",
                "subjectAltName=IP:" + address,
                "-keyout",
                key,
                "-out",
                cert,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)
    return context


def make_server(data, port, config=None):
    if config is None:
        address = "127.0.0.1"
        url = os.environ.get("RADIO42_COMFY_URL", "disabled")
        authorization = None
    else:
        address = str(ipaddress.IPv4Address((config / "address").read_text().strip()))
        password = (config / "password").read_text().strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}={0,2}", password):
            raise ValueError("Invalid Radio42 password configuration")
        authorization = b"Basic " + base64.b64encode(("radio42:" + password).encode())
        url = (config / "comfy-url").read_text().strip()

    studio.COMFY = studio.comfy_url(url)
    player = Radio(data, generator=bool(studio.COMFY))
    tls = tls_context(data, address) if config is not None else None
    httpd = http.server.ThreadingHTTPServer((address, port), Handler)
    httpd.radio = player
    httpd.authorization = authorization
    httpd.scheme = "https" if tls else "http"
    httpd.hosts = {f"{address}:{httpd.server_port}"}
    if tls:
        httpd.socket = tls.wrap_socket(
            httpd.socket, server_side=True, do_handshake_on_connect=False
        )
    else:
        httpd.hosts.add(f"localhost:{httpd.server_port}")
    return httpd


if __name__ == "__main__":
    config_dir = os.environ.get("RADIO42_CONFIG")
    with make_server(
        DATA, PORT, pathlib.Path(config_dir) if config_dir is not None else None
    ) as httpd:
        if studio.COMFY:
            for target in (httpd.radio.worker, httpd.radio.health):
                threading.Thread(target=target, daemon=True).start()
        print(f"Radio42 listening on port {httpd.server_port}", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
