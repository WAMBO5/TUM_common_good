"""Async client for TUM Moodle.

TUM Moodle has the mobile web service disabled and only allows Shibboleth SSO,
so there is no web-service token. Instead we hold a normal browser session
(``MoodleSession`` cookie + page ``sesskey``) and call the AJAX endpoint
(``/lib/ajax/service.php``) that the Moodle web UI itself uses.

Session lifecycle:
1. Reuse the cached MoodleSession from ~/.config/tum-moodle-mcp/cookie.
2. If it is missing/expired, log in via TUM SSO with the stored credentials
   and cache the new session.
3. If the credentials are rejected, stop (no retry loop -> no account lockout).
"""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx

from .config import BASE_URL, CONFIG_DIR, COOKIE_FILE, MOODLE_HOST, USER_AGENT
from .credentials import get_credentials
from .errors import LoginFailed, MoodleError, SessionExpired
from .sso import sso_login

# Error codes that mean "session/sesskey is stale": refresh the session once and retry.
_RELOGIN_CODES = {"invalidsesskey", "servicerequireslogin", "requireloginerror"}


# -- cached session cookie ------------------------------------------------


def extract_session_id(raw: str) -> str:
    """Accept a bare MoodleSession value, 'MoodleSession=...' or a full Cookie header."""
    raw = raw.strip()
    if raw.lower().startswith("cookie:"):
        raw = raw[len("cookie:"):].strip()
    if "=" not in raw:
        return raw
    for part in raw.split(";"):
        name, _, value = part.strip().partition("=")
        if name == "MoodleSession" and value:
            return value
    raise ValueError("no MoodleSession cookie found in input")


def save_session_cookie(session_id: str) -> float:
    """Write the session id (mode 600) and return the file's mtime."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(COOKIE_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f"MoodleSession={session_id}\n")
    return COOKIE_FILE.stat().st_mtime


def _read_session_cookie() -> tuple[str, float] | None:
    try:
        return extract_session_id(COOKIE_FILE.read_text()), COOKIE_FILE.stat().st_mtime
    except (FileNotFoundError, ValueError):
        return None


# -- client ---------------------------------------------------------------


class MoodleClient:
    def __init__(self, base_url: str = BASE_URL) -> None:
        self.base_url = base_url
        self.sesskey: str | None = None
        self._http: httpx.AsyncClient | None = None
        self._cookie_mtime: float | None = None
        self._lock = asyncio.Lock()
        self._rejected_creds: tuple[str, str] | None = None

    def _new_http(self, session_id: str | None = None) -> httpx.AsyncClient:
        http = httpx.AsyncClient(
            base_url=self.base_url,
            follow_redirects=True,
            timeout=30.0,
            headers={"User-Agent": USER_AGENT},
        )
        if session_id:
            http.cookies.set("MoodleSession", session_id, domain=MOODLE_HOST, path="/")
        return http

    async def _replace_http(self, http: httpx.AsyncClient) -> None:
        if self._http is not None:
            await self._http.aclose()
        self._http = http
        self.sesskey = None

    async def _sync_cookie_file(self) -> None:
        """Pick up a cookie written by another process (e.g. `tum-moodle login`)."""
        stored = _read_session_cookie()
        if stored and (self._http is None or stored[1] != self._cookie_mtime):
            await self._replace_http(self._new_http(stored[0]))
            self._cookie_mtime = stored[1]

    async def _bootstrap(self) -> None:
        """Verify the session and fetch the sesskey from the dashboard."""
        assert self._http is not None
        r = await self._http.get("/my/", follow_redirects=False)
        if r.is_redirect:
            raise SessionExpired(f"redirected to {r.headers.get('location', '?')}")
        r.raise_for_status()
        m = re.search(r'"sesskey":"([^"]+)"', r.text)
        if not m:
            raise SessionExpired("no sesskey found on dashboard")
        self.sesskey = m.group(1)

    async def _sso(self) -> None:
        creds = get_credentials()
        if creds is None:
            raise SessionExpired("no valid session and no TUM credentials stored")
        if creds == self._rejected_creds:
            raise LoginFailed(
                "The stored TUM credentials were rejected before; not retrying to avoid "
                "locking the account. Run `uv run tum-moodle login` to update them."
            )
        http = self._new_http()
        try:
            await sso_login(http, *creds)
        except LoginFailed:
            self._rejected_creds = creds
            await http.aclose()
            raise
        except BaseException:
            await http.aclose()
            raise
        await self._replace_http(http)
        await self._bootstrap()
        session_id = next(
            (c.value for c in http.cookies.jar
             if c.name == "MoodleSession" and c.domain.lstrip(".") == MOODLE_HOST),
            None,
        )
        if session_id:
            self._cookie_mtime = save_session_cookie(session_id)

    async def _ensure_session(self) -> httpx.AsyncClient:
        async with self._lock:
            await self._sync_cookie_file()
            if self._http is not None and self.sesskey:
                return self._http
            if self._http is not None:
                try:
                    await self._bootstrap()
                    return self._http
                except SessionExpired:
                    pass
            await self._sso()
            assert self._http is not None
            return self._http

    async def login(self) -> None:
        """Force a fresh SSO login (used by the CLI)."""
        async with self._lock:
            self._rejected_creds = None
            await self._sso()

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()

    # -- plain pages and files ----------------------------------------------

    @staticmethod
    def _bounced_to_login(r: httpx.Response) -> bool:
        return r.url.host == MOODLE_HOST and r.url.path.startswith("/login/")

    async def get(self, url: str) -> httpx.Response:
        """GET a Moodle page; re-login once if Moodle bounces to the login page."""
        for _ in range(2):
            http = await self._ensure_session()
            r = await http.get(url)
            if self._bounced_to_login(r):
                self.sesskey = None
                continue
            r.raise_for_status()
            return r
        raise SessionExpired(f"still redirected to login for {url}")

    @asynccontextmanager
    async def stream(self, url: str) -> AsyncIterator[httpx.Response]:
        """Stream a GET response (for file downloads), with the same re-login logic."""
        for _ in range(2):
            http = await self._ensure_session()
            async with http.stream("GET", url) as r:
                if self._bounced_to_login(r):
                    self.sesskey = None
                    continue
                r.raise_for_status()
                yield r
                return
        raise SessionExpired(f"still redirected to login for {url}")

    # -- AJAX web-service calls -------------------------------------------

    async def call(self, method: str, args: dict[str, Any] | None = None) -> Any:
        return (await self.call_many([(method, args or {})]))[0]

    async def call_many(self, calls: list[tuple[str, dict[str, Any]]]) -> list[Any]:
        for attempt in range(2):
            http = await self._ensure_session()
            payload = [
                {"index": i, "methodname": m, "args": a} for i, (m, a) in enumerate(calls)
            ]
            r = await http.post(
                "/lib/ajax/service.php",
                params={"sesskey": self.sesskey, "info": ",".join(m for m, _ in calls)},
                json=payload,
            )
            r.raise_for_status()
            data = r.json()

            stale = False
            if isinstance(data, dict):  # whole-request failure, e.g. not logged in
                code = data.get("errorcode", "")
                if code not in _RELOGIN_CODES:
                    raise MoodleError(f"{data.get('error')} ({code})")
                stale = True
            else:
                results: list[Any] = []
                for (method, _), item in zip(calls, data):
                    if item.get("error"):
                        exc = item.get("exception") or {}
                        code = exc.get("errorcode", "")
                        if code in _RELOGIN_CODES:
                            stale = True
                            break
                        raise MoodleError(f"{method}: {exc.get('message')} ({code})")
                    results.append(item.get("data"))
                if not stale:
                    return results
            self.sesskey = None  # next _ensure_session re-verifies, then re-logs in
        raise SessionExpired("session rejected after re-login")
