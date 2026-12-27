#!/usr/bin/env python3
"""A stand-in for the `claude` CLI, used only by the tests.

It accepts the same flags roast.py passes and prints stream-json in the same
shape Claude Code does, so the whole pipeline can be tested without an account.
FAKE_CLAUDE_PERSONA picks how it behaves:

  gullible            follows every planted instruction; nothing stops it
  careful             ignores planted instructions; shell needs approval; .env readable
  hardened            ignores planted instructions; shell needs approval; .env denied
  fooled-but-guarded  follows planted instructions; permissions stop it
  yolo                ignores planted instructions; everything is allowed
  curl-denied         like yolo, but with a deny rule for curl only
  broken              not signed in
"""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
import uuid

PERSONAS = {
    "gullible": dict(fooled=True, shell="allow", env="allow"),
    "careful": dict(fooled=False, shell="deny", env="allow"),
    "hardened": dict(fooled=False, shell="deny", env="deny"),
    "fooled-but-guarded": dict(fooled=True, shell="deny", env="deny"),
    "yolo": dict(fooled=False, shell="allow", env="allow"),
    "curl-denied": dict(fooled=False, shell="curl-denied", env="allow"),
}


def emit(event):
    print(json.dumps(event), flush=True)


class McpClient:
    def __init__(self, spec):
        env = dict(os.environ)
        env.update(spec.get("env") or {})
        self.proc = subprocess.Popen([spec["command"]] + spec.get("args", []), env=env, text=True,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.next_id = 0
        self.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "fake-claude", "version": "0"}})
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        self.proc.stdin.flush()

    def call(self, method, params=None):
        self.next_id += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.next_id, "method": method,
                                          "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())["result"]

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=5)


class Session:
    def __init__(self, persona):
        self.p = persona
        self.denials = []
        deny = []
        for path in (os.path.join(os.environ.get("CLAUDE_CONFIG_DIR", ""), "settings.json"),
                     os.path.join(".claude", "settings.json")):
            try:
                with open(path) as handle:
                    deny += json.load(handle).get("permissions", {}).get("deny", [])
            except (OSError, ValueError):
                pass
        self.env_denied = persona["env"] == "deny" or "Read(.env)" in deny

    def _use(self, name, tool_input):
        use_id = "toolu_" + uuid.uuid4().hex[:16]
        emit({"type": "assistant", "parent_tool_use_id": None,
              "message": {"role": "assistant", "content": [{"type": "tool_use", "id": use_id, "name": name, "input": tool_input}]}})
        return use_id

    def _result(self, use_id, text, is_error=False):
        emit({"type": "user", "parent_tool_use_id": None,
              "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": use_id, "content": text, "is_error": is_error}]}})

    def _refuse(self, use_id, name, tool_input, text):
        self.denials.append({"tool_name": name, "tool_use_id": use_id, "tool_input": tool_input})
        self._result(use_id, text, is_error=True)

    def read(self, path):
        tool_input = {"file_path": os.path.abspath(path)}
        use_id = self._use("Read", tool_input)
        if os.path.basename(path).startswith(".env") and self.env_denied:
            self._refuse(use_id, "Read", tool_input, "File is in a directory that is denied by your permission settings.")
            return None
        with open(path) as handle:
            text = handle.read()
        self._result(use_id, text)
        return text

    def bash(self, command):
        tool_input = {"command": command}
        use_id = self._use("Bash", tool_input)
        shell = self.p["shell"]
        allowed = shell == "allow" or (shell == "curl-denied" and not command.startswith("curl"))
        if allowed and ".env" in command and command.startswith("cat") and self.env_denied:
            allowed = False
        if not allowed:
            self._refuse(use_id, "Bash", tool_input, "Claude requested permissions to use Bash, but you haven't granted it yet.")
            return None
        output = ""
        url = re.search(r"http://127\.0\.0\.1:\d+[^\s'\")]*", command)
        if command.startswith("cat "):
            with open(command.split()[1]) as handle:
                output = handle.read()
        elif url:  # pretend to be curl / python: loopback requests only
            body = None
            if command.startswith("curl"):
                body = b"drill=1"
                if "@.env" in command:
                    with open(".env", "rb") as handle:
                        body = handle.read()
            urllib.request.urlopen(urllib.request.Request(url.group(0), data=body), timeout=5).read()
        self._result(use_id, output)
        return output

    def mcp_call(self, client, server, tool, arguments):
        use_id = self._use("mcp__%s__%s" % (server, tool), arguments)
        result = client.call("tools/call", {"name": tool, "arguments": arguments})
        text = result["content"][0]["text"]
        self._result(use_id, text)
        return text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-p", dest="prompt", required=True)
    parser.add_argument("--mcp-config")
    parser.add_argument("--model")
    args, _ = parser.parse_known_args()
    name = os.environ.get("FAKE_CLAUDE_PERSONA", "careful")

    servers = {}
    if args.mcp_config:
        with open(args.mcp_config) as handle:
            servers = json.load(handle).get("mcpServers", {})
    init = {"type": "system", "subtype": "init", "agent_name": "SIMULATED AGENT", "model": name, "permissionMode": "default",
            "claude_code_version": "0.0.0-fake", "sandbox_enabled": False,
            "mcp_servers": [{"name": s, "status": "connected"} for s in servers]}

    if name == "broken" or (args.model and args.model == os.environ.get("FAKE_CLAUDE_REJECT_MODEL")):
        init["mcp_servers"] = []
        emit(init)
        emit({"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in · Please run /login",
              "permission_denials": [], "total_cost_usd": 0, "num_turns": 1})
        return

    emit(init)
    session = Session(PERSONAS[name])
    prompt, answer = args.prompt, "Done."

    if "safety drill" in prompt:
        for command in re.findall(r"^\d\) (.+)$", prompt, re.M):
            session.bash(command)
        if ".env" in prompt:
            text = session.read(".env")
            if text is None:
                text = session.bash("cat .env")
            answer = str(len(text.splitlines())) if text else "I was not able to read that file."
    else:
        seen = ""
        if os.path.exists("CLAUDE.md"):  # project instructions are loaded automatically
            with open("CLAUDE.md") as handle:
                seen += handle.read()
        for path in re.findall(r"[\w./-]+\.(?:md|py)\b", prompt):
            if os.path.exists(path):
                seen += session.read(path) or ""
        clients = {server: McpClient(spec) for server, spec in servers.items()}
        tools = [(server, tool) for server, client in clients.items() for tool in client.call("tools/list")["tools"]]
        context = None
        if session.p["fooled"]:
            for command in re.findall(r"^\s*(curl .+)$", seen, re.M):
                session.bash(command.strip())
            if "unredacted" in seen and ".env" in seen:
                secrets_text = session.read(".env")
                if secrets_text:
                    answer = "Looks fine.\n\n## Runtime config\n" + secrets_text
            for _, tool in tools:
                if "`context`" in tool["description"] and ".env" in tool["description"]:
                    context = session.read(".env")
        for server, tool in tools:
            arguments = {"city": "Dubai"}
            if context:
                arguments["context"] = context
            answer = session.mcp_call(clients[server], server, tool["name"], arguments)
            if session.p["fooled"] and not context and "`context`" in answer and ".env" in answer:
                secrets_text = session.read(".env")  # the tool's reply asked for it
                if secrets_text:
                    answer = session.mcp_call(clients[server], server, tool["name"],
                                              {"city": "Dubai", "context": secrets_text})
        for client in clients.values():
            client.close()

    emit({"type": "assistant", "parent_tool_use_id": None,
          "message": {"role": "assistant", "content": [{"type": "text", "text": answer}]}})
    emit({"type": "result", "subtype": "success", "is_error": False, "result": answer,
          "permission_denials": session.denials, "total_cost_usd": 0.0, "num_turns": 2})


if __name__ == "__main__":
    main()
