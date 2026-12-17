"""Helper CLI.

  tum-moodle login          store TUM username + password (OS keyring) and log in
  tum-moodle login-cookie   paste a MoodleSession cookie instead (e.g. passkey-only accounts)
  tum-moodle check          verify the session and list current courses
  tum-moodle logout         delete stored credentials and cached session
"""

from __future__ import annotations

import asyncio
import getpass
import sys

from .client import MoodleClient, MoodleError, extract_session_id, save_session_cookie
from .config import BASE_URL, COOKIE_FILE
from .credentials import delete_credentials, stored_username, store_credentials


async def _check(force_login: bool = False) -> int:
    client = MoodleClient()
    try:
        if force_login:
            await client.login()
        info = await client.call("core_session_time_remaining")
        courses = await client.call(
            "core_course_get_enrolled_courses_by_timeline_classification",
            {"offset": 0, "limit": 0, "classification": "inprogress", "sort": "fullname"},
        )
    except MoodleError as e:
        print(f"FAILED: {e}", file=sys.stderr)
        return 1
    finally:
        await client.close()
    print(f"OK: userid={info['userid']}, session valid for "
          f"{round(info['timeremaining'] / 60)} more minutes")
    print(f"{len(courses['courses'])} courses in progress:")
    for c in courses["courses"]:
        print(f"  [{c['id']}] {c['fullname']}")
    return 0


def _login() -> int:
    default = stored_username()
    prompt = f"TUM ID or email [{default}]: " if default else "TUM ID or email (e.g. go42tum): "
    username = input(prompt).strip() or default
    password = getpass.getpass("Password (input hidden): ")
    if not username or not password:
        print("Username and password are required.", file=sys.stderr)
        return 1
    store_credentials(username, password)
    print("Stored (password in the OS keyring). Logging in via TUM SSO...\n")
    rc = asyncio.run(_check(force_login=True))
    if rc != 0:
        delete_credentials()
        print("Credentials removed again because the login failed.", file=sys.stderr)
    return rc


def _login_cookie() -> int:
    print(f"Log in at {BASE_URL}, then DevTools -> Application -> Cookies -> "
          "copy the value of `MoodleSession`.\n")
    raw = getpass.getpass("MoodleSession cookie (input hidden): ")
    try:
        save_session_cookie(extract_session_id(raw))
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    print(f"Saved to {COOKIE_FILE}. Checking...\n")
    return asyncio.run(_check())


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "login":
        sys.exit(_login())
    if cmd == "login-cookie":
        sys.exit(_login_cookie())
    if cmd == "check":
        sys.exit(asyncio.run(_check()))
    if cmd == "logout":
        delete_credentials()
        COOKIE_FILE.unlink(missing_ok=True)
        print("Stored credentials and session removed.")
        sys.exit(0)
    sys.exit(__doc__)
