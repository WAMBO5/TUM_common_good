"""Course structure and file downloads.

Structure comes from ``core_courseformat_get_state`` (AJAX-enabled at TUM).
Files are fetched like a browser does:
  resource: /mod/resource/view.php?id=<cmid>&redirect=1  -> pluginfile.php/... (the file)
  folder:   /mod/folder/view.php?id=<cmid>                -> links to pluginfile.php/...
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import os
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

from bs4 import BeautifulSoup

from .client import MoodleClient
from .config import MOODLE_HOST
from .errors import MoodleError

DOWNLOAD_ROOT = Path(
    os.environ.get("TUM_MOODLE_DOWNLOAD_DIR", Path.home() / "Downloads" / "TUM-Moodle")
)
DOWNLOADABLE = {"resource", "folder"}
_PARALLEL_DOWNLOADS = 4


def safe_name(name: str, maxlen: int = 120) -> str:
    """Make a Moodle title usable as a single path component."""
    name = html.unescape(name)
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:maxlen] or "_"


# -- structure ------------------------------------------------------------


async def course_outline(client: MoodleClient, course_id: int) -> list[dict]:
    """Sections (in course order) with their activities."""
    state = json.loads(
        await client.call("core_courseformat_get_state", {"courseid": course_id})
    )
    cms = {str(cm["id"]): cm for cm in state["cm"]}
    sections = []
    for sec in state["section"]:
        activities = []
        for cmid in sec.get("cmlist") or []:
            cm = cms.get(str(cmid))
            if cm is None:
                continue
            activities.append(
                {
                    "id": int(cm["id"]),
                    "name": html.unescape(cm["name"]),
                    "type": cm.get("module"),
                    "available": bool(cm.get("uservisible", True)),
                    "url": cm.get("url"),
                }
            )
        sections.append(
            {
                "number": int(sec.get("number") or 0),
                "title": html.unescape(sec.get("title") or ""),
                "activities": activities,
            }
        )
    return sections


async def course_name(client: MoodleClient, course_id: int) -> str:
    data = await client.call(
        "core_course_get_enrolled_courses_by_timeline_classification",
        {"offset": 0, "limit": 0, "classification": "allincludinghidden", "sort": "fullname"},
    )
    for c in data.get("courses", []):
        if int(c["id"]) == course_id:
            return html.unescape(c["fullname"])
    return f"course-{course_id}"


# -- downloads ------------------------------------------------------------


def _filename(r) -> str:
    cd = r.headers.get("content-disposition", "")
    m = re.search(r"filename\*=(?:UTF-8|utf-8)''([^;]+)", cd) or re.search(
        r'filename="?([^";]+)"?', cd
    )
    raw = m.group(1) if m else r.url.path.rsplit("/", 1)[-1]
    return safe_name(unquote(raw), maxlen=180)


def _unchanged(path: Path, headers) -> bool:
    """Moodle's ETag for pluginfile.php is the file's SHA-1 content hash, so we can
    compare against the local file without keeping any sync state."""
    etag = headers.get("etag", "").strip('"').removeprefix("W/").strip('"')
    if re.fullmatch(r"[0-9a-f]{40}", etag):
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest() == etag
    size = headers.get("content-length")
    return size is not None and path.stat().st_size == int(size)


async def _save(client: MoodleClient, url: str, dest_dir: Path, overwrite: bool) -> tuple[Path, bool]:
    """Download `url` into `dest_dir`. Returns (path, True if written / False if unchanged)."""
    async with client.stream(url) as r:
        if (
            r.url.host == MOODLE_HOST
            and "/pluginfile.php/" not in r.url.path
            and "text/html" in r.headers.get("content-type", "")
        ):
            raise MoodleError(f"did not lead to a file (ended at {r.url})")
        path = dest_dir / _filename(r)
        if not overwrite and path.exists() and _unchanged(path, r.headers):
            return path, False
        dest_dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        with open(tmp, "wb") as f:
            async for chunk in r.aiter_bytes():
                f.write(chunk)
        tmp.replace(path)
        return path, True


async def _folder_files(client: MoodleClient, cmid: int) -> list[tuple[str, list[str]]]:
    """(file url, sub-directories inside the folder) for every file in a folder activity."""
    r = await client.get(f"/mod/folder/view.php?id={cmid}")
    soup = BeautifulSoup(r.text, "html.parser")
    files, seen = [], set()
    for a in soup.select('a[href*="/pluginfile.php/"]'):
        href = a["href"]
        path = urlparse(href).path
        if "/mod_folder/content/" not in path or path in seen:
            continue
        seen.add(path)
        # .../mod_folder/content/<revision>/<sub/dirs>/<file>
        parts = path.split("/mod_folder/content/", 1)[1].split("/")[1:-1]
        files.append((href, [safe_name(unquote(p)) for p in parts if p]))
    return files


async def download_activity(
    client: MoodleClient, activity: dict, dest_dir: Path, overwrite: bool = False
) -> list[tuple[Path, bool]]:
    if activity["type"] == "resource":
        url = f"/mod/resource/view.php?id={activity['id']}&redirect=1"
        return [await _save(client, url, dest_dir, overwrite)]
    if activity["type"] == "folder":
        folder_dir = dest_dir / safe_name(activity["name"])
        results = []
        for url, subdirs in await _folder_files(client, activity["id"]):
            results.append(await _save(client, url, folder_dir.joinpath(*subdirs), overwrite))
        return results
    raise MoodleError(f"activity type '{activity['type']}' has no downloadable files")


async def download_course_files(
    client: MoodleClient,
    course_id: int,
    activity_ids: list[int] | None = None,
    dest_dir: str | None = None,
    overwrite: bool = False,
) -> dict:
    sections = await course_outline(client, course_id)
    root = (
        Path(dest_dir).expanduser()
        if dest_dir
        else DOWNLOAD_ROOT / safe_name(await course_name(client, course_id))
    )
    wanted = set(activity_ids or [])

    jobs = []
    for sec in sections:
        sec_dir = root / safe_name(f"{sec['number']:02d} {sec['title']}")
        for act in sec["activities"]:
            if wanted and act["id"] not in wanted:
                continue
            if act["type"] in DOWNLOADABLE and act["available"]:
                jobs.append((act, sec_dir))

    sem = asyncio.Semaphore(_PARALLEL_DOWNLOADS)

    async def run(act: dict, sec_dir: Path):
        async with sem:
            try:
                return act, await download_activity(client, act, sec_dir, overwrite), None
            except MoodleError as e:
                return act, [], str(e)
            except Exception as e:  # network errors etc.: report, keep going
                return act, [], f"{type(e).__name__}: {e}"

    downloaded, unchanged, failed = [], 0, []
    for act, results, error in await asyncio.gather(*(run(a, d) for a, d in jobs)):
        if error:
            failed.append({"id": act["id"], "name": act["name"], "error": error})
        for path, written in results:
            if written:
                downloaded.append(str(path.relative_to(root)))
            else:
                unchanged += 1

    found = {a["id"] for a, _ in jobs}
    return {
        "directory": str(root),
        "downloaded": downloaded,
        "unchanged": unchanged,
        "failed": failed,
        "not_downloadable": sorted(wanted - found) if wanted else [],
    }
