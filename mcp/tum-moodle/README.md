# tum-moodle-mcp

An MCP server for [TUM Moodle](https://www.moodle.tum.de). It lets Claude (or any MCP client)
see your courses and upcoming deadlines and download course materials.

TUM Moodle offers no API tokens (the mobile web service is disabled, login is SSO only),
so this server logs in through **TUM SSO with your own TUM ID and password**, exactly like
your browser does, and keeps the session alive by logging in again when it expires.

## Setup

You need:
- [Claude Code](https://docs.claude.com/en/docs/claude-code) (or any other MCP client)
- [uv](https://docs.astral.sh/uv/getting-started/installation/). It downloads the right
  Python (3.12+) by itself, so you don't need to install Python separately.

**1. Get the code and log in**

```bash
git clone https://github.com/WAMBO5/TUM_common_good.git
cd TUM_common_good/mcp/tum-moodle
uv sync
uv run tum-moodle login     # asks for TUM ID (e.g. go42tum) and password, then tests the login
```

Your password is stored in your OS keyring (macOS Keychain, Windows Credential Manager,
Linux Secret Service), never in this folder. The username and the cached Moodle session
live in `~/.config/tum-moodle-mcp/` (mode 600). The password is only ever sent to
`https://login.tum.de`.

**2. Add the server to Claude Code** (run this inside `mcp/tum-moodle`)

macOS / Linux:

```bash
claude mcp add -s user tum-moodle -- uv run --directory "$(pwd)" tum-moodle-mcp
```

Windows (PowerShell):

```powershell
claude mcp add -s user tum-moodle -- uv run --directory "$PWD" tum-moodle-mcp
```

`-s user` makes the server available in every Claude Code session, not just this folder.

**3. Check that it works**

```bash
claude mcp list             # tum-moodle should show as connected
```

Then start `claude` and ask, for example, *"What are my Moodle deadlines in the next two
weeks?"* or *"Download the slides of my courses."* Inside Claude Code, `/mcp` shows the
server's status and tools.

**Updating**

```bash
git pull && uv sync         # inside mcp/tum-moodle; then restart Claude Code
```

### Alternatives

- **Environment variables** (CI/headless): set `TUM_USERNAME` and `TUM_PASSWORD` in the
  server's environment instead of using the keyring. Never commit them.
- **Passkey-only accounts**: `uv run tum-moodle login-cookie` and paste the `MoodleSession`
  cookie from your browser. It needs repeating whenever the session expires.

## Commands

| Command | What it does |
|---|---|
| `uv run tum-moodle login` | Store credentials and log in |
| `uv run tum-moodle check` | Test the session, list current courses |
| `uv run tum-moodle logout` | Delete stored credentials and session |

## Tools

| Tool | Description |
|---|---|
| `check_session` | Is the session valid, how long it remains valid |
| `list_courses` | Courses: in progress / future / past / all / favourites |
| `upcoming_deadlines` | Assignments, quizzes etc. due in the next N days |
| `get_course_contents` | Sections and activities of a course (files, folders, forums, assignments, ...) |
| `download_course_files` | Download all or selected files/folders of a course; re-running only fetches new or changed files |

Downloads go to `~/Downloads/TUM-Moodle/<course>/<NN section>/` (override with the
`TUM_MOODLE_DOWNLOAD_DIR` environment variable or the tool's `dest_dir` argument).
Changed files are detected via Moodle's ETag, which is the SHA-1 of the file content.

## Safety

- If TUM rejects your password, the server does **not** retry (to avoid locking your
  account) until you run `tum-moodle login` again.
- If the TUM login asks for an extra step (consent, MFA, password change), the server stops
  and asks you to finish that step once in a browser.
- Use at your own risk and in line with TUM's IT usage rules. The server only does what
  you could do in a browser with your own account.
