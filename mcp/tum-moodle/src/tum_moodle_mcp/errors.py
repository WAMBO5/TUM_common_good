"""Exceptions. They subclass ToolError so MCP clients see the message text."""

from __future__ import annotations

from mcp.server.mcpserver.exceptions import ToolError


class MoodleError(ToolError):
    """A Moodle call failed."""


class SessionExpired(MoodleError):
    """No valid session and no way to create one automatically."""

    def __init__(self, detail: str = "") -> None:
        super().__init__(
            "Not logged in to TUM Moodle. Run `uv run tum-moodle login` to store your "
            "TUM credentials." + (f" ({detail})" if detail else "")
        )


class LoginFailed(MoodleError):
    """The TUM SSO login did not succeed."""
