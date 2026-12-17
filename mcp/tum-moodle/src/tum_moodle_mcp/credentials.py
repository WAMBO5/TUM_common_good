"""Where TUM credentials come from.

Priority:
1. Environment variables TUM_USERNAME + TUM_PASSWORD (e.g. set in the MCP config).
2. Username in ~/.config/tum-moodle-mcp/config.json, password in the OS keyring
   (macOS Keychain, Windows Credential Manager, Linux Secret Service).
"""

from __future__ import annotations

import json
import os

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from .config import CONFIG_DIR, CONFIG_FILE, KEYRING_SERVICE


def _read_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def stored_username() -> str | None:
    return os.environ.get("TUM_USERNAME") or _read_config().get("username")


def get_credentials() -> tuple[str, str] | None:
    username = stored_username()
    if not username:
        return None
    password = os.environ.get("TUM_PASSWORD")
    if not password:
        try:
            password = keyring.get_password(KEYRING_SERVICE, username)
        except KeyringError:
            password = None
    return (username, password) if password else None


def store_credentials(username: str, password: str) -> None:
    keyring.set_password(KEYRING_SERVICE, username, password)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    CONFIG_FILE.write_text(json.dumps({**_read_config(), "username": username}, indent=2))


def delete_credentials() -> None:
    username = _read_config().get("username")
    if username:
        try:
            keyring.delete_password(KEYRING_SERVICE, username)
        except PasswordDeleteError:
            pass
    CONFIG_FILE.unlink(missing_ok=True)
