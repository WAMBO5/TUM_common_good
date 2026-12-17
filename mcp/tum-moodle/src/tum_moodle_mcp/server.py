"""TUM Moodle MCP server (stdio)."""

from __future__ import annotations

import html
import time
from datetime import datetime
from typing import Literal

from mcp.server.mcpserver import MCPServer

from . import content
from .client import MoodleClient

mcp = MCPServer("tum-moodle", instructions="Access to the user's TUM Moodle (courses, deadlines, course materials and file downloads). The server logs in via TUM SSO automatically. If a tool reports a login problem, tell the user to run `uv run tum-moodle login` in a terminal.")
client = MoodleClient()


def _ts(epoch: int | None) -> str | None:
    if not epoch:
        return None
    return datetime.fromtimestamp(epoch).astimezone().isoformat(timespec="minutes")


@mcp.tool()
async def check_session() -> dict:
    """Check that the stored TUM Moodle session works and how long it stays valid."""
    data = await client.call("core_session_time_remaining")
    return {
        "logged_in": True,
        "userid": data.get("userid"),
        "minutes_remaining": round(data.get("timeremaining", 0) / 60),
    }


@mcp.tool()
async def list_courses(
    classification: Literal["inprogress", "future", "past", "all", "favourites"] = "inprogress",
) -> list[dict]:
    """List the user's TUM Moodle courses (default: currently running ones)."""
    data = await client.call(
        "core_course_get_enrolled_courses_by_timeline_classification",
        {
            "offset": 0,
            "limit": 0,
            "classification": classification,
            "sort": "fullname",
            "customfieldname": "",
            "customfieldvalue": "",
        },
    )
    return [
        {
            "id": c["id"],
            "name": html.unescape(c["fullname"]),
            "shortname": c.get("shortname"),
            "category": c.get("coursecategory"),
            "url": c.get("viewurl"),
            "favourite": c.get("isfavourite", False),
            "progress": c.get("progress") if c.get("hasprogress") else None,
        }
        for c in data.get("courses", [])
    ]


@mcp.tool()
async def upcoming_deadlines(days: int = 14) -> list[dict]:
    """List upcoming deadlines and actionable events (assignments, quizzes, ...)
    from the Moodle timeline for the next `days` days, soonest first."""
    now = int(time.time())
    data = await client.call(
        "core_calendar_get_action_events_by_timesort",
        {
            "timesortfrom": now - 86400,  # include things due earlier today
            "timesortto": now + days * 86400,
            "limitnum": 50,
            "limittononsuspendedevents": True,
        },
    )
    events = []
    for e in data.get("events", []):
        action = e.get("action") or {}
        events.append(
            {
                "name": html.unescape(e.get("activityname") or e.get("name") or ""),
                "type": e.get("modulename"),
                "course": html.unescape((e.get("course") or {}).get("fullname") or ""),
                "due": _ts(e.get("timesort")),
                "overdue": e.get("overdue", False),
                "action": action.get("name"),
                "url": action.get("url") or e.get("url"),
            }
        )
    return events


@mcp.tool()
async def get_course_contents(course_id: int) -> list[dict]:
    """Sections of a course with their activities (id, name, type such as resource,
    folder, forum, assign, quiz, url, page; whether the user can access it; link).
    Get course ids from list_courses."""
    return await content.course_outline(client, course_id)


@mcp.tool()
async def download_course_files(
    course_id: int,
    activity_ids: list[int] | None = None,
    dest_dir: str | None = None,
    overwrite: bool = False,
) -> dict:
    """Download course files (activities of type 'resource' and 'folder') to disk.

    Without activity_ids, downloads every file of the course (a sync: files that
    are already present with the same size are skipped). Pass activity_ids from
    get_course_contents to download only those. Default location:
    ~/Downloads/TUM-Moodle/<course>/<NN section>/. Returns the directory, the
    newly written files, the number unchanged and any failures."""
    return await content.download_course_files(
        client, course_id, activity_ids, dest_dir, overwrite
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
