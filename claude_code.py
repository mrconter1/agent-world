"""The same agents on the Claude plan: each decision is one short Claude Code run that resumes
that agent's own session. Only a few run at once, since every process takes memory."""

import asyncio
import json
import os
import shutil
import uuid

from aiohttp import web

from agents import SYSTEM, TOOLS, AgentError

PREFIX = "mcp__world__"
# Dollars per million tokens: input, cache write (1 h), cache read, output. Only to show what the
# same tokens would have cost; the plan itself is not billed per token.
PRICES = {"claude-sonnet-5-6": (2, 4, .1, 10), "claude-opus-5-6": (4, 8, .2, 20)}


def find_claude():
    exe = os.environ.get("CLAUDE_CODE_EXECPATH")
    if exe and os.path.exists(exe):
        return exe
    exe = shutil.which("claude") or ""
    if exe.lower().endswith((".cmd", ".ps1")) or (os.name == "nt" and not exe.lower().endswith(".exe")):
        # npm's wrapper goes through cmd.exe, which mangles a prompt with line breaks
        exe = os.path.join(os.path.dirname(exe), "node_modules", "@anthropic-ai", "claude-code", "bin", "claude.exe")
    if not os.path.exists(exe):
        raise SystemExit("claude was not found")
    return exe


async def mcp(req):
    """The world's tools as a minimal MCP server. The choice is read from Claude Code's output,
    so a call only needs an acknowledgement; its outcome comes with the next turn."""
    m = await req.json()
    if "id" not in m:
        return web.Response(status=202)
    method, reply = m.get("method"), {"jsonrpc": "2.0", "id": m["id"]}
    if method == "initialize":
        reply["result"] = {"protocolVersion": m["params"]["protocolVersion"], "capabilities": {"tools": {}},
                           "serverInfo": {"name": "world", "version": "2"}}
    elif method == "tools/list":
        reply["result"] = {"tools": [{"name": f["name"], "description": f["description"],
                                      "inputSchema": f["parameters"]} for f in (t["function"] for t in TOOLS)]}
    elif method == "tools/call":
        reply["result"] = {"content": [{"type": "text", "text": "Chosen."}]}
    elif method == "ping":
        reply["result"] = {}
    else:
        reply["error"] = {"code": -32601, "message": "Method not found"}
    return web.json_response(reply)


def parse_output(lines, model):
    """Claude Code's stream -> (message in the form the simulation uses, usage, week share, error)."""
    calls, texts, thoughts, week, result = [], [], [], None, None
    for line in lines:
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") == "assistant":
            for b in e["message"].get("content") or []:
                if b["type"] == "tool_use" and b["name"].startswith(PREFIX):
                    calls.append({"id": b["id"], "type": "function", "function": {
                        "name": b["name"][len(PREFIX):], "arguments": json.dumps(b["input"], ensure_ascii=False)}})
                elif b["type"] == "text":
                    texts.append(b["text"])
                elif b["type"] == "thinking" and b.get("thinking"):
                    thoughts.append(b["thinking"])
        elif e.get("type") == "rate_limit_event":
            w = (e["rate_limit_info"].get("unifiedWindows") or {}).get("seven_day") or {}
            week = w.get("utilization", week)
        elif e.get("type") == "result":
            result = e
    if result is None:
        return None, None, week, "Claude Code stopped without an answer"
    if result.get("subtype") not in ("success", "error_max_turns") or (
            result.get("is_error") and result.get("subtype") == "success"):
        return None, None, week, str(result.get("result") or result.get("errors") or result.get("subtype"))[:400]
    u = result.get("usage") or {}
    new, wrote = u.get("input_tokens", 0), u.get("cache_creation_input_tokens", 0)
    read, out = u.get("cache_read_input_tokens", 0), u.get("output_tokens", 0)
    p = PRICES.get(model, (0, 0, 0, 0))
    message = {"role": "assistant", "content": "\n".join(texts) or None}
    if calls:
        message["tool_calls"] = calls
    if thoughts:
        message["reasoning"] = "\n".join(thoughts)
    return message, {"cost": (new * p[0] + wrote * p[1] + read * p[2] + out * p[3]) / 1e6,
                     "in": new + wrote + read, "cached": read, "out": out,
                     "finish": result.get("subtype")}, week, None


class ClaudeCodeBrain:
    def __init__(self, folder, port, model="claude-sonnet-5-6", effort="low", parallel=3, week_stop=.8):
        self.cli_model, self.effort, self.week_stop, self.week = model, effort, week_stop, None
        self.model = "claude-code/" + model
        self.exe, self.port, self.slots = find_claude(), port, asyncio.Semaphore(parallel)
        self.cwd, self.path = os.path.join(folder, "cwd"), os.path.join(folder, "sessions.json")
        self.sessions = {}
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                self.sessions = json.load(f)
        # The plan's own sign-in, and nothing inherited from a Claude Code session that started us.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))}
        self.env.update(ENABLE_TOOL_SEARCH="false", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1")

    def status(self):
        return "On the Claude plan" + (f", week {self.week:.0%} used" if self.week is not None else "")

    def blocked(self):
        if self.week is not None and self.week >= self.week_stop:
            return f"{self.week:.0%} of the weekly Claude limit is used; this world stops at {self.week_stop:.0%}."

    async def _run(self, name, text):
        old = self.sessions.get(name)
        sid = old or str(uuid.uuid4())
        os.makedirs(self.cwd, exist_ok=True)
        config = {"mcpServers": {"world": {"type": "http", "url": f"http://127.0.0.1:{self.port}/mcp"}}}
        p = await asyncio.create_subprocess_exec(
            self.exe, "-p", "--model", self.cli_model, "--effort", self.effort,
            "--system-prompt", SYSTEM.replace("{name}", name), "--tools", "", "--setting-sources", "",
            "--settings", '{"showThinkingSummaries": true}', "--disable-slash-commands",
            "--strict-mcp-config", "--mcp-config", json.dumps(config), "--allowedTools", PREFIX + "*",
            "--max-turns", "1", "--output-format", "stream-json", "--verbose",
            *(["--resume", sid] if old else ["--session-id", sid]),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            cwd=self.cwd, env=self.env, creationflags=0x08000000 if os.name == "nt" else 0)  # no console window
        try:
            out, err = await asyncio.wait_for(p.communicate(text.encode("utf-8")), 120)
        except asyncio.TimeoutError:
            raise AgentError("Claude Code gave no answer within two minutes") from None
        finally:
            if p.returncode is None:
                p.kill()
        message, usage, week, error = parse_output(out.decode("utf-8", "replace").splitlines(), self.cli_model)
        if week is not None:
            self.week = max(week, self.week or 0)
        if error:
            raise AgentError(f"{error} {err.decode('utf-8', 'replace')[:200]}".strip())
        if not old:
            self.sessions[name] = sid
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.sessions, f, ensure_ascii=False, indent=1)
        return message, usage

    async def think(self, messages, name):
        async with self.slots:
            if self.blocked():
                raise AgentError(self.blocked())
            try:
                return await self._run(name, messages[-1]["content"])
            except AgentError as e:
                if "limit" in str(e).lower():
                    raise
                await asyncio.sleep(3)
                return await self._run(name, messages[-1]["content"])

    async def close(self):
        pass
