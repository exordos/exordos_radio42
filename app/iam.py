"""Exordos IAM bearer validation and browser authorization-code login."""

import base64
import collections
import http.client
import json
import re
import secrets
import threading
import time
import urllib.parse
import uuid


class Unauthorized(Exception):
    pass


class Unavailable(Exception):
    pass


LOCAL = ("local", "Local listener")
SESSION = "__Host-radio42"
LOGIN = "__Host-radio42-login"
CLIENT = "radio42-oidc"
ROOT = "/api/core/v1/iam"


def cookie(key, value, seconds):
    return f"{key}={value}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age={seconds}"


def read_cookie(headers, key):
    values = [
        item.strip().partition("=")[2]
        for field in headers.get_all("Cookie", [])
        for item in field.split(";")
        if item.strip().partition("=")[0] == key
    ]
    if len(values) != 1 or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", values[0]):
        raise Unauthorized
    return values[0]


class IAM:
    def __init__(self, config, origin):
        host = (config / "iam-host").read_text().strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", host):
            raise ValueError("Invalid IAM host")
        self.host = host
        self.redirect = origin + "/auth/callback"
        self.lock = threading.Lock()
        self.sessions = collections.OrderedDict()
        self.logins = collections.OrderedDict()
        self.client = str(uuid.UUID((config / "client").read_text().strip()))
        self.provider = str(uuid.UUID((config / "provider").read_text().strip()))
        self.secret = (config / "secret").read_text().strip()
        if not re.fullmatch(r"[0-9a-fA-F]{32,128}", self.secret):
            raise ValueError("Invalid IAM client configuration")

    def request(self, path, authorization, form=None):
        # No proxy discovery or redirects: credentials go only to this IAM host.
        conn = http.client.HTTPSConnection(self.host, timeout=5)
        try:
            headers = {"Authorization": authorization, "Accept": "application/json"}
            body = None
            if form:
                headers["Content-Type"] = "application/x-www-form-urlencoded"
                body = urllib.parse.urlencode(form)
            conn.request("POST" if form else "GET", ROOT + path, body, headers)
            res = conn.getresponse()
            if res.status in (400, 401, 403):
                raise Unauthorized
            if res.status != 200:
                raise Unavailable
            data = json.loads(res.read(1024 * 1024))
            if not isinstance(data, dict):
                raise Unavailable
            return data
        except (OSError, ValueError, http.client.HTTPException) as exc:
            raise Unavailable from exc
        finally:
            conn.close()

    def identify(self, headers):
        auth = headers.get_all("Authorization", [])
        if auth:
            if len(auth) != 1 or not re.fullmatch(
                r"Bearer [a-zA-Z0-9._~+/-]+=*", auth[0]
            ):
                raise Unauthorized
            return self.introspect("default", auth[0])
        key = read_cookie(headers, SESSION)
        with self.lock:
            self.expire()
            session = self.sessions.get(key)
        if session is None:
            raise Unauthorized
        return self.introspect(self.client, session[1])

    def introspect(self, client, authorization):
        data = self.request(f"/clients/{client}/actions/introspect", authorization)
        # Core can return HTTP 200 for an anonymous principal.
        info = data.get("user_info")
        if not isinstance(info, dict) or info.get("type") != "user":
            raise Unauthorized
        try:
            uid = uuid.UUID(str(info.get("uuid")))
        except ValueError as exc:
            raise Unauthorized from exc
        # Core uses the zero UUID for its administrator. The principal type distinguishes anonymous access.
        name = info.get("name") or info.get("username")
        if not isinstance(name, str) or not name.strip():
            raise Unauthorized
        return str(uid), name

    def start(self):
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        query = urllib.parse.urlencode(
            dict(
                client_id=CLIENT,
                redirect_uri=self.redirect,
                response_type="code",
                scope="openid profile",
                state=state,
                nonce=nonce,
            )
        )
        url = f"https://{self.host}{ROOT}/idp/{self.provider}/actions/authorize/invoke?{query}"
        # The browser binding is not sent to IAM.
        binding = secrets.token_urlsafe(32)
        with self.lock:
            self.expire()
            self.logins[binding] = (time.monotonic() + 300, state, nonce)
        return url, cookie(LOGIN, binding, 300)

    def expire(self):
        now = time.monotonic()
        for store in (self.sessions, self.logins):
            while store and (next(iter(store.values()))[0] <= now or len(store) > 2048):
                store.popitem(last=False)

    def finish(self, headers, query):
        binding = read_cookie(headers, LOGIN)
        with self.lock:
            self.expire()
            pending = self.logins.pop(binding, None)
        args = urllib.parse.parse_qs(query, keep_blank_values=True, max_num_fields=6)
        if not pending or args.get("state") != [pending[1]] or "error" in args:
            raise Unauthorized
        codes = args.get("code", [])
        if len(codes) != 1 or not codes[0]:
            raise Unauthorized
        creds = base64.b64encode(f"{CLIENT}:{self.secret}".encode()).decode()
        result = self.request(
            f"/clients/{self.client}/actions/get_token/invoke",
            "Basic " + creds,
            dict(
                grant_type="authorization_code",
                code=codes[0],
                redirect_uri=self.redirect,
                client_id=CLIENT,
            ),
        )
        token = result.get("access_token")
        if not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9._~-]+", token):
            raise Unauthorized
        authorization = "Bearer " + token
        user = self.request(f"/clients/{self.client}/actions/userinfo", authorization)
        if (
            user.get("nonce") != pending[2]
            or user.get("sub") != self.introspect(self.client, authorization)[0]
        ):
            raise Unauthorized
        key = secrets.token_urlsafe(32)
        with self.lock:
            self.expire()
            self.sessions[key] = (time.monotonic() + 3600, authorization)
        return cookie(SESSION, key, 3600)

    def logout(self, headers):
        key = read_cookie(headers, SESSION)
        with self.lock:
            self.sessions.pop(key, None)
        return cookie(SESSION, "", 0)
