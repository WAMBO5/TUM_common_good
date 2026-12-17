# TUM_common_good

Tools, apps and guides that make studying at TUM easier. Built by students, free to reuse.
Take what helps you, improve it, and send it back as a pull request.

## What's inside

| Folder | What it is |
|---|---|
| [`mcp/tum-moodle`](mcp/tum-moodle) | MCP server for TUM Moodle: lets Claude (or any MCP client) list your courses, show upcoming deadlines and download course materials |

## Layout

```
mcp/      MCP servers (connect AI assistants to TUM systems)
apps/     standalone apps and scripts
guides/   how-tos for organizing your studies
```

Every project lives in its own folder with its own README and setup steps, so you can use
one without installing the rest.

## Authors

- Wilhelm Pfaffenroth ([@WAMBO5](https://github.com/WAMBO5)), creator and maintainer

## Contributing

1. Put your project in its own folder under the matching top-level directory.
2. Add a README that says what it does and how to set it up.
3. Never commit credentials, session cookies or personal data. Tools here read secrets
   from the OS keyring or environment variables, never from files in the repo.

## License

[MIT](LICENSE): use, change and share freely, keep the copyright notice.
