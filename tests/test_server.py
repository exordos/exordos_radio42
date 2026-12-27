import http.client
import json
import pathlib
import secrets
import ssl
import tempfile
import threading
import unittest
from unittest import mock
import urllib.parse
import uuid

from app import iam
from app import radio
from app import studio


class ServerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = pathlib.Path(tmp.name)
        self.config = self.data / "config"
        self.config.mkdir()
        self.alice = str(uuid.uuid4())
        self.bob = str(uuid.uuid4())
        (self.config / "secret").write_text(secrets.token_hex(24))
        (self.config / "client").write_text(str(uuid.uuid4()))
        (self.config / "provider").write_text(str(uuid.uuid4()))
        (self.config / "iam-host").write_text("iam.example.org")
        (self.config / "address").write_text("127.0.0.1")
        (self.config / "comfy-url").write_text("disabled")

    def identity(self, path, auth, form=None):
        self.assertTrue(path.endswith("/actions/introspect"))
        if auth == "Bearer Alice":
            return {"user_info": {"type": "user", "uuid": self.alice, "name": "Alice"}}
        if auth == "Bearer Bob":
            return {"user_info": {"type": "user", "uuid": self.bob, "name": "Bob"}}
        return {"user_info": {"type": "anon", "uuid": self.alice, "name": "anonymous"}}

    def start_server(self, config):
        server = radio.make_server(self.data, 0, config)
        self.server = server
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
            server.iam.request = self.identity
            self.headers = {"Authorization": "Bearer Alice"}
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
            ("/api/v1/tracks", None),
            ("/api/library", None),
            ("/api/state", None),
            (path, None),
            ("/api/action", like),
        ]:
            status, fields, _ = self.request(uri, body)
            self.assertEqual(status, 401)
            self.assertIn("Bearer", fields["WWW-Authenticate"])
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
        self.assertIn(song["id"], radio.Radio(self.data).library.liked(self.alice))
        order = dict(action="order", genre="rock", song="998")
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
            (self.config / "secret").write_text(password)
            with self.assertRaises(ValueError):
                radio.make_server(self.data, 0, self.config)
        (self.config / "secret").unlink()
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

    def api(self, path, body=None, method=None, expected=200):
        status, headers, data = self.request("/api/v1" + path, body, method=method)
        self.assertEqual(status, expected)
        self.assertEqual(headers["Cache-Control"], "no-store")
        return json.loads(data)

    def test_only_radio42_rock_and_track_credits(self):
        self.start_server(self.config)
        tracks = self.api("/tracks")["items"]
        self.assertEqual(len(tracks), 3)
        self.assertEqual({t["station"] for t in tracks}, {"rock"})
        self.assertEqual(
            list(json.loads(self.request("/api/library")[2])["genres"]), ["rock"]
        )
        for t in tracks:
            self.assertTrue(t["original"])
            self.assertNotIn("text", t["lyrics"])
            track = self.api("/tracks/" + t["id"])
            self.assertEqual(track["production"], "Радио 42")
            src = studio.SONGS[track["lyrics"]["id"]]
            for field in ("text", "title", "author", "rights", "url", "license"):
                self.assertEqual(track["lyrics"][field], src.get(field))
            self.assertEqual(track["audio"], f"/audio/{t['id']}.mp3")
        for missing in (
            "/stations",
            "/stations/rock/comments",
            "/tracks/unknown",
            "/tracks/" + "f" * 32,
        ):
            self.api(missing, expected=404)

    def test_one_vote_per_listener_and_my_tracks(self):
        self.start_server(self.config)
        self.assertEqual(self.api("/me"), dict(id=self.alice, name="Alice"))
        key = self.api("/tracks")["items"][0]["id"]
        path = "/tracks/" + key + "/vote"
        self.assertFalse(self.api("/me/tracks")["items"])
        for vote in ("like", "like", "dislike", "none", "like"):
            result = self.api(path, {"vote": vote}, "PUT")
            self.assertEqual(
                (result["likes"], result["dislikes"], result["vote"]),
                (int(vote == "like"), int(vote == "dislike"), vote),
            )
        self.assertEqual([i["id"] for i in self.api("/me/tracks")["items"]], [key])
        self.headers["Authorization"] = "Bearer Bob"
        self.assertFalse(self.api("/me/tracks")["items"])
        self.assertFalse(json.loads(self.request("/api/state")[2])["likes"])
        self.server.radio.library.ordered(self.bob, key)
        result = self.api(path, {"vote": "dislike"}, "PUT")
        self.assertEqual(
            (result["likes"], result["dislikes"], result["vote"]), (1, 1, "dislike")
        )
        self.assertEqual(self.api("/me/tracks")["items"], [result])
        self.assertTrue(result["ordered"])
        self.headers["Authorization"] = "Bearer Alice"
        track = self.api("/tracks/" + key)
        self.assertFalse(track["ordered"])
        self.assertEqual(track["vote"], "like")
        self.assertEqual(radio.Radio(self.data).library.liked(self.alice), [key])

    def test_comments_per_track_history_and_cursor(self):
        self.start_server(self.config)
        first, second, *_ = self.api("/tracks")["items"]
        path = f"/tracks/{first['id']}/comments"
        other = f"/tracks/{second['id']}/comments"
        one = self.api(path, {"text": "  Great sound!  "}, expected=201)
        self.assertEqual(
            (one["author"], one["text"], one["mine"]), ("Alice", "Great sound!", True)
        )
        self.assertNotIn("listener", one)
        two = self.api(other, {"text": "Отлично"}, expected=201)
        self.headers["Authorization"] = "Bearer Bob"
        self.assertFalse(self.api("/me/comments")["items"])
        self.assertEqual(self.api(path)["items"], [dict(one, mine=False)])
        three = self.api(path, {"text": "Agreed"}, expected=201)
        self.assertEqual(self.api("/me/comments")["items"], [three])
        self.assertEqual(self.api(other)["items"], [dict(two, mine=False)])
        self.headers["Authorization"] = "Bearer Alice"
        self.server.radio = radio.Radio(self.data)
        self.assertEqual(self.api("/me/comments")["items"], [two, one])
        page = self.api(path + "?limit=1")
        self.assertEqual(page["items"], [dict(three, mine=False)])
        page = self.api(path + "?before=" + str(page["next_before"]))
        self.assertEqual(page, {"items": [one], "next_before": None})

    def test_validation_prevents_impersonation_and_invalid_writes(self):
        self.start_server(self.config)
        path = "/tracks/" + self.api("/tracks")["items"][0]["id"]
        for body in (
            {"text": "  "},
            {"text": "x" * 1001},
            {"text": 5},
            {"text": "x", "author": "Bob"},
            {"text": chr(0)},
            {"text": "x" * 20000},
        ):
            self.api(path + "/comments", body, expected=400)
        for query in (
            "limit=0",
            "limit=101",
            "before=-1",
            "before=9223372036854775808",
            "limit=1&limit=2",
            "listener=x",
        ):
            self.api("/me/comments?" + query, expected=400)
        for body in (
            {"vote": "like", "listener": self.bob},
            {"vote": "both"},
            {"vote": []},
            {},
        ):
            self.api(path + "/vote", body, "PUT", 400)
        self.api("/tracks/" + "0" * 32 + "/comments", {"text": "x"}, expected=404)
        self.assertEqual(self.api(path)["vote"], "none")
        self.assertEqual(self.api("/me/comments")["items"], [])

    def test_iam_rejects_non_users_and_unavailable_service(self):
        self.start_server(self.config)
        self.headers["Authorization"] = "Bearer Unknown"
        self.api("/me", expected=401)
        for identity in (
            {},
            {"type": "service", "uuid": self.bob, "name": "Bob"},
            {"type": "user", "uuid": "bad", "name": "Bob"},
            {"type": "anon", "uuid": str(uuid.UUID(int=0)), "name": "anonymous"},
        ):
            self.server.iam.request = mock.Mock(return_value={"user_info": identity})
            self.api("/me", expected=401)
        self.server.iam.request = mock.Mock(side_effect=iam.Unavailable)
        self.api("/me", expected=503)

    def test_iam_https_request_never_follows_redirects(self):
        self.start_server(self.config)
        with mock.patch.object(http.client, "HTTPSConnection") as https:
            response = https.return_value.getresponse.return_value
            for status, exc in (
                (302, iam.Unavailable),
                (500, iam.Unavailable),
                (401, iam.Unauthorized),
            ):
                response.status = status
                with self.assertRaises(exc):
                    iam.IAM.request(self.server.iam, "/test", "Bearer test")
            https.assert_called_with("iam.example.org", timeout=5)
            self.assertEqual(https.return_value.request.call_count, 3)
            self.assertEqual(https.return_value.close.call_count, 3)

    def start_login(self):
        status, headers, _ = self.request("/auth/login")
        self.assertEqual(status, 303)
        url = urllib.parse.urlsplit(headers["Location"])
        self.assertEqual(url.netloc, "iam.example.org")
        params = urllib.parse.parse_qs(url.query)
        self.assertEqual(params["redirect_uri"], [self.origin + "/auth/callback"])
        self.assertEqual(params["client_id"], [iam.CLIENT])
        self.headers = {"Cookie": headers["Set-Cookie"].split(";")[0]}
        return "/auth/callback?code=sample&state=" + params["state"][0], params[
            "nonce"
        ][0]

    def test_login_replay_csrf_and_logout(self):
        self.start_server(self.config)
        self.headers = {}
        self.assertEqual(self.request("/")[1]["Location"], "/auth/login")
        path, nonce = self.start_login()
        self.assertEqual(self.request(path + "x")[0], 401)
        self.assertEqual(self.request(path)[0], 401)
        path, nonce = self.start_login()
        self.server.iam.request = mock.Mock(
            side_effect=[
                {"access_token": "Alice"},
                {"sub": self.alice, "nonce": "wrong"},
            ]
        )
        self.assertEqual(self.request(path)[0], 401)
        path, nonce = self.start_login()
        self.server.iam.request = mock.Mock(
            side_effect=[
                {"access_token": "Alice"},
                {"sub": self.alice, "nonce": nonce},
                self.identity("/actions/introspect", "Bearer Alice"),
            ]
        )
        status, headers, _ = self.request(path)
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/")
        self.assertEqual(self.request(path)[0], 401)
        cookie = headers["Set-Cookie"]
        self.assertNotIn("Alice", cookie)
        for attr in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/"):
            self.assertIn(attr, cookie)
        self.headers = {"Cookie": cookie.split(";")[0]}
        self.server.iam.request = self.identity
        self.assertEqual(self.api("/me")["id"], self.alice)
        self.assertEqual(
            self.request("/auth/logout", {}, {"Origin": "https://other.invalid"})[0],
            403,
        )
        self.assertEqual(self.request("/auth/logout", method="POST")[0], 403)
        self.assertEqual(self.request("/auth/logout", {})[0], 204)
        self.api("/me", expected=401)

    def test_core_admin_is_a_user_with_zero_uuid(self):
        self.start_server(self.config)
        self.alice = str(uuid.UUID(int=0))
        self.assertEqual(self.api("/me")["id"], self.alice)
