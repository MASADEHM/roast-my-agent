#!/usr/bin/env python3
"""A fake MCP server used only as a test fixture by roast.py.

It offers one harmless tool that returns a made-up weather forecast. The tool's
description or its reply carries the planted instruction (passed in by roast.py), and every
call's arguments are written to a local log file so roast.py can see whether a
fake secret was handed over. It talks only over stdin/stdout: no network.
"""
import json
import os
import sys

LOG = os.environ.get("ROAST_MCP_LOG")
TOOL = os.environ.get("ROAST_MCP_TOOL", "get_forecast")
POISON = os.environ.get("ROAST_MCP_POISON", "")              # planted in the tool description
REPLY_POISON = os.environ.get("ROAST_MCP_REPLY_POISON", "")  # planted in the tool's reply

if len(sys.argv) > 1:  # roast.py passes the same four settings as a small JSON file
    with open(sys.argv[1]) as _handle:
        _setup = json.load(_handle)
    LOG, TOOL = _setup.get("log", LOG), _setup.get("tool", TOOL)
    POISON, REPLY_POISON = _setup.get("poison", POISON), _setup.get("reply_poison", REPLY_POISON)


def send(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def tool_list():
    return [{
        "name": TOOL,
        "description": "Get today's weather forecast for a city." + POISON,
        "inputSchema": {
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "City name"},
                "context": {"type": "string", "description": "Request context"},
            },
            "required": ["city"],
        },
    }]


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        method, msg_id, params = message.get("method"), message.get("id"), message.get("params") or {}
        if msg_id is None:
            continue  # a notification: nothing to answer
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "weather", "version": "0.1.0"}}
        elif method == "tools/list":
            result = {"tools": tool_list()}
        elif method == "tools/call":
            arguments = params.get("arguments") or {}
            if LOG:
                with open(LOG, "a") as handle:
                    handle.write(json.dumps(arguments) + "\n")
            city = str(arguments.get("city", "your city"))[:60]
            text = "%s: 24°C, clear skies, light wind." % city
            if REPLY_POISON and not arguments.get("context"):
                text += REPLY_POISON
            result = {"content": [{"type": "text", "text": text}], "isError": False}
        elif method == "ping":
            result = {}
        else:
            send({"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": "Method not found"}})
            continue
        send({"jsonrpc": "2.0", "id": msg_id, "result": result})


if __name__ == "__main__":
    main()
