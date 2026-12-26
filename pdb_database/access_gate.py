# access_gate.py
# 공유 비밀번호 문 (ASGI 미들웨어). 화면·websocket(/_event)·업로드 파일(/_upload)을 모두 서버 입구에서 막는다.
# 화면 요소만 숨기는 방식은 websocket 으로 직접 이벤트를 보내면 우회되므로 쓰지 않는다.
#
# ops.serve 로 이 PC 에서 실행할 때만 쓴다. Reflex Cloud 배포에는 적용되지 않는다(화면과 서버 주소가 달라 쿠키가 막힘).
# 비밀번호: ops.serve --share 일 때 켜진다.
# 공개용인데 APP_PASSWORD 가 비어 있으면 앱이 시작되지 않는다(무방비 공개 방지).
# --share 가 아니면 LocalOnly 가 내 PC·Tailscale 주소로 온 요청만 받는다. 터널을 실수로 연결해도 열리지 않는다.
from __future__ import annotations

import asyncio
import hashlib
import hmac
import html
import os
import time
from http.cookies import SimpleCookie
from urllib.parse import parse_qs

COOKIE = "pdb_gate"
MAX_AGE = 30 * 86400
LOGIN_PATH = "/_gate"
_FAIL_LIMIT, _FAIL_WINDOW = 20, 300      # 5분에 20회 실패하면 잠시 잠금

_PAGE = """<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>PDB database</title><style>body{{background:#111113;color:#edeef0;font:16px system-ui;display:grid;
place-items:center;min-height:95vh}}form{{display:grid;gap:12px;width:280px}}input,button{{font:inherit;padding:10px;
border-radius:10px;border:1px solid #43484e;background:#212225;color:inherit}}button{{cursor:pointer}}p{{color:#ff9592;margin:0}}
</style><form method="post" action="{action}"><h2>PDB database</h2><label for="p">접속 비밀번호</label>
<input id="p" name="password" type="password" autofocus autocomplete="current-password" required>
<button>들어가기</button>{msg}</form></html>"""


def required_password() -> str:
    """문을 켜야 하면 비밀번호, 아니면 빈 문자열."""
    if not os.environ.get("PDB_SHARE"):
        return ""
    from pdb_database.db.connection import _load_secrets
    pw = str(_load_secrets().get("APP_PASSWORD") or os.environ.get("APP_PASSWORD") or "")
    if not pw:
        raise RuntimeError(
            "공개용으로 실행하려면 .secrets/secrets.toml 의 APP_PASSWORD 를 먼저 채우세요.")
    return pw


def protect(asgi):
    """ops.serve 실행이면 앱 전체를 감싼다: --share 는 비밀번호, 아니면 내 PC·Tailscale 전용."""
    if not os.environ.get("PDB_LOCAL_SERVE"):
        return asgi
    pw = required_password()
    return PasswordGate(asgi, pw) if pw else LocalOnly(asgi)


class LocalOnly:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            host = dict(scope.get("headers", [])).get(b"host", b"").decode("latin-1").lower()
            name = host.rsplit(":", 1)[0]
            if name not in ("localhost", "127.0.0.1") and not name.endswith(".ts.net"):
                if scope["type"] == "websocket":
                    await receive()
                    return await send({"type": "websocket.close", "code": 1008})
                return await PasswordGate._send(send, 403, b"local use only", [(b"content-type", b"text/plain")])
        await self.app(scope, receive, send)


class PasswordGate:
    def __init__(self, app, password: str):
        self.app = app
        self._pw = password.encode()
        self._key = hashlib.sha256(b"pdb-gate:" + self._pw).digest()
        self._fails: list[float] = []

    def _token(self, exp: int) -> str:
        return f"{exp}.{hmac.new(self._key, str(exp).encode(), hashlib.sha256).hexdigest()}"

    def _valid(self, token: str) -> bool:
        exp, _, _sig = token.partition(".")
        if not (exp.isascii() and exp.isdigit()) or int(exp) < time.time():
            return False
        return hmac.compare_digest(token.encode(), self._token(int(exp)).encode())

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = {k.lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        jar = SimpleCookie()
        try:
            jar.load(headers.get(b"cookie", ""))
        except Exception:
            pass
        if scope["path"] == "/ping" or (COOKIE in jar and self._valid(jar[COOKIE].value)):
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            await receive()
            return await send({"type": "websocket.close", "code": 1008})
        if scope["path"] == LOGIN_PATH and scope["method"] == "POST":
            return await self._login(headers, receive, send)
        if "text/html" in headers.get(b"accept", ""):
            return await self._html(send, 401)
        await self._send(send, 401, b"login required", [(b"content-type", b"text/plain")])

    async def _login(self, headers, receive, send):
        body, more = b"", True
        while more and len(body) < 4096:
            m = await receive()
            body += m.get("body", b"")
            more = m.get("more_body", False)
        now = time.time()
        self._fails = [t for t in self._fails if now - t < _FAIL_WINDOW]
        if len(self._fails) >= _FAIL_LIMIT:
            return await self._html(send, 429, "시도가 너무 많습니다. 5분 뒤 다시 시도하세요.")
        given = parse_qs(body.decode("utf-8", "replace")).get("password", [""])[0]
        if not hmac.compare_digest(given.encode(), self._pw):
            self._fails.append(now)
            await asyncio.sleep(1)
            return await self._html(send, 401, "비밀번호가 맞지 않습니다.")
        cookie = (f"{COOKIE}={self._token(int(now) + MAX_AGE)}; Path=/; Max-Age={MAX_AGE}; HttpOnly; SameSite=Lax"
                  + ("; Secure" if headers.get(b"x-forwarded-proto") == "https" else ""))
        await self._send(send, 303, b"", [(b"location", b"/"), (b"set-cookie", cookie.encode())])

    async def _html(self, send, status: int, msg: str = ""):
        page = _PAGE.format(action=LOGIN_PATH, msg=f"<p>{html.escape(msg)}</p>" if msg else "")
        await self._send(send, status, page.encode(), [(b"content-type", b"text/html; charset=utf-8")])

    @staticmethod
    async def _send(send, status: int, body: bytes, headers: list):
        headers = headers + [(b"cache-control", b"no-store"), (b"content-length", str(len(body)).encode())]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
