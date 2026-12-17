"""Paths and constants."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse

BASE_URL = os.environ.get("MOODLE_BASE_URL", "https://www.moodle.tum.de").rstrip("/")
MOODLE_HOST = urlparse(BASE_URL).hostname or "www.moodle.tum.de"

CONFIG_DIR = Path(
    os.environ.get("TUM_MOODLE_CONFIG_DIR", Path.home() / ".config" / "tum-moodle-mcp")
)
COOKIE_FILE = CONFIG_DIR / "cookie"  # cached MoodleSession (secret, mode 600)
CONFIG_FILE = CONFIG_DIR / "config.json"  # non-secret settings (username)

KEYRING_SERVICE = "tum-moodle-mcp"
USER_AGENT = "tum-moodle-mcp/0.1"
