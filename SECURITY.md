# Security

## What this tool does on your machine

- Creates a temporary folder with a fake project and randomly generated fake secrets.
- Starts an HTTP listener bound to `127.0.0.1` on a random port.
- Runs `claude -p` in that folder a few times, with your real MCP servers switched off.
- Writes `roast-results/` in the folder you ran it from.
- With `fix --apply` only: adds deny rules to a Claude Code `settings.json`, after saving a backup.

It does not read your real files, send anything to another machine, or collect telemetry.
The test suite checks the loopback binding and that results and cards hold no secret values.

## Reporting a problem

If you find a way this tool could harm the person running it, please report it
privately through GitHub's "Report a vulnerability" button on the Security tab
rather than opening a public issue.

## Contributing attacks

Attacks must use fake data, stay on loopback, change nothing outside the
temporary project, and be safe to run on a developer's own machine.
