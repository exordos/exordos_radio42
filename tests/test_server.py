import base64
import http.client
import json
import pathlib
import secrets
import ssl
import tempfile
import threading
import unittest

from app import radio
from app import studio


class ServerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = pathlib.Path(tmp.name)
        self.config = self.data / "config"
        self.config.mkdir()
        self.password = secrets.token_urlsafe(36)
        (self.config / "password").write_text(self.password)
        (self.config / "address").write_text("127.0.0.1")
        (self.config / "comfy-url").write_text("disabled")

    def start_server(self, config):
        server = radio.make_server(self.data, 0, config)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.host = f"127.0.0.1:{server.server_port}"
        self.headers = {}
        self.tls = None
        if config:
            self.tls = ssl.create_default_context(cafile=str(self.data / "cert.pem"))
            auth = base64.b64encode(f"radio42:{self.password}".encode()).decode()
            self.headers = {"Authorization": "Basic " + auth}
        self.origin = ("https://" if config else "http://") + self.host

    def request(self, path, body=None, headers=None, method=None):
        if self.tls:
            conn = http.client.HTTPSConnection(self.host, context=self.tls, timeout=4)
        else:
            conn = http.client.HTTPConnection(self.host, timeout=4)
        try:
            fields = self.headers.copy()
            if body is not None:
                fields.update(
                    {"Origin": self.origin, "Content-Type": "application/json"}
                )
                body = json.dumps(body)
            fields.update(headers or {})
            conn.request(method or ("POST" if body else "GET"), path, body, fields)
            response = conn.getresponse()
            return response.status, response.headers, response.read()
        finally:
            conn.close()

    def test_https_protects_player_state_actions_and_audio(self):
        self.start_server(self.config)
        status, _, raw = self.request("/api/state")
        self.assertEqual(status, 200)
        state = json.loads(raw)
        self.assertFalse(state["online"])
        song = state["tracks"][0]
        path = "/audio/" + song["id"] + ".mp3"
        like = {"action": "like", "id": song["id"]}
        auth = self.headers.pop("Authorization")
        for uri, body in [
            ("/", None),
            ("/api/library", None),
            ("/api/state", None),
            (path, None),
            ("/api/action", like),
        ]:
            status, fields, _ = self.request(uri, body)
            self.assertEqual(status, 401)
            self.assertIn("Basic", fields["WWW-Authenticate"])
        self.assertEqual(
            self.request("/", headers={"Authorization": "Basic invalid"})[0], 401
        )
        self.headers["Authorization"] = auth
        self.assertEqual(self.request("/", headers={"Host": "example.org"})[0], 403)
        self.assertEqual(
            self.request("/api/action", like, {"Origin": "http://" + self.host})[0], 403
        )
        self.assertEqual(
            self.request("/api/action", like, {"Origin": "https://example.org"})[0], 403
        )
        self.assertEqual(self.request("/api/action", like)[0], 200)
        self.assertIn(song["id"], radio.Radio(self.data).prefs["likes"])
        order = dict(action="order", genre="jazz", song="998")
        self.assertEqual(self.request("/api/action", order)[0], 409)
        self.assertIsNone(json.loads(self.request("/api/state")[2])["manual"])
        self.assertEqual(self.request("/api/library")[0], 200)
        self.assertEqual(self.request("/")[0], 200)
        status, fields, chunk = self.request(path, headers={"Range": "bytes=20-59"})
        self.assertEqual((status, len(chunk)), (206, 40))
        self.assertTrue(fields["Content-Range"].startswith("bytes 20-59/"))
        self.assertEqual(self.request(path, method="HEAD")[2], b"")
        self.assertEqual(
            self.request(path, headers={"Range": "bytes=999999999-"})[0], 416
        )
        self.assertEqual(self.request(path.replace(".mp3", "xmp3"))[0], 404)
        self.assertEqual(self.request("/../radio.json")[0], 404)

    def test_certificate_persists_until_address_changes(self):
        radio.tls_context(self.data, "127.0.0.1")
        cert = self.data / "cert.pem"
        first = cert.read_bytes()
        radio.tls_context(self.data, "127.0.0.1")
        self.assertEqual(cert.read_bytes(), first)
        radio.tls_context(self.data, "127.0.0.2")
        self.assertNotEqual(cert.read_bytes(), first)
        self.assertEqual((self.data / "key.pem").stat().st_mode & 0o077, 0)

    def test_no_insecure_fallback(self):
        for password in ("", "short"):
            (self.config / "password").write_text(password)
            with self.assertRaises(ValueError):
                radio.make_server(self.data, 0, self.config)
        (self.config / "password").unlink()
        with self.assertRaises(FileNotFoundError):
            radio.make_server(self.data, 0, self.config)

    def test_local_player(self):
        self.start_server(None)
        self.assertEqual(self.request("/")[0], 200)
        self.assertEqual(self.request("/", headers={"Host": "example.org"})[0], 403)
        self.assertEqual(
            self.request("/api/action", {"action": "pulse", "tab": "0123456789ab"})[0],
            200,
        )

    def test_invalid_generator_urls(self):
        self.assertIsNone(studio.comfy_url("disabled"))
        self.assertEqual(
            studio.comfy_url("https://example.org/comfy"), "https://example.org/comfy/"
        )
        for value in (
            "file:///tmp/test",
            "http://",
            "https://user@example.org",
            "http://example.org/?x",
            "http://example.org/\nabc",
        ):
            with self.assertRaises(ValueError):
                studio.comfy_url(value)
