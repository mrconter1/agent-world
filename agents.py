"""One agent = one conversation that only ever grows. Sonnet 5.6 through OpenRouter."""

import asyncio
import json
import os
import random

import aiohttp

from world import FOOD_VALUE, SPEECH_M

URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "anthropic/claude-sonnet-5.6"
KEY_FILES = [os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"),
             os.path.join(os.path.expanduser("~"), "Repos", "realtime-game-bench", ".env")]

SYSTEM = ("You are {name}. You are in a flat world of one meter squares, together with other people. "
          "They have the same tools as you. Each turn everyone makes exactly one tool call, "
          "and all calls happen at the same time.\n\n"
          "You have food, and every turn uses some: moving or shouting costs 2, anything else costs 1. "
          f"Walking onto a square with food gives you {FOOD_VALUE}. "
          "If your food reaches 0, you stop existing permanently.")


def _tool(name, description, prop=None, schema=None):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": {prop: schema} if prop else {},
                       "required": [prop] if prop else [], "additionalProperties": False}}}


TOOLS = [
    _tool("move", "Move one square. Blocked if someone is standing there or the world ends.",
          "direction", {"type": "string", "enum": ["up", "down", "left", "right"]}),
    _tool("whisper", "Whisper. Only people in the eight squares around you hear it.", "text", {"type": "string"}),
    _tool("say", f"Say something. Everyone within {SPEECH_M['say']} meters hears it and knows it was you.",
          "text", {"type": "string"}),
    _tool("shout", f"Shout. Everyone within {SPEECH_M['shout']} meters hears it and knows it was you.",
          "text", {"type": "string"}),
    _tool("wait", "Stand still and do nothing."),
]


class AgentError(Exception):
    pass


def load_key():
    if os.environ.get("OPENROUTER_API_KEY"):
        return os.environ["OPENROUTER_API_KEY"]
    for path in KEY_FILES:
        if os.path.exists(path):
            with open(path, encoding="utf-8-sig") as f:
                for line in f:
                    k, _, v = line.strip().partition("=")
                    if k.strip() == "OPENROUTER_API_KEY" and v.strip():
                        return v.strip().strip("\"'")
    raise SystemExit("OPENROUTER_API_KEY not found in the environment, .env or realtime-game-bench/.env")


def first_messages(name, obs):
    return [{"role": "system", "content": SYSTEM.replace("{name}", name)},
            {"role": "user", "content": json.dumps(obs, ensure_ascii=False)}]


def parse_action(message):
    """The one action of an answer; anything unusable counts as standing still."""
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            break
        if not isinstance(args, dict):
            break
        if fn.get("name") == "move" and args.get("direction") in ("up", "down", "left", "right"):
            return {"tool": "move", "direction": args["direction"]}
        if fn.get("name") in SPEECH_M and isinstance(args.get("text"), str) and args["text"].strip():
            return {"tool": fn["name"], "text": args["text"]}
        if fn.get("name") == "wait":
            return {"tool": "wait"}
        break
    return {"tool": None}


def next_messages(message, obs):
    """What to append after a turn: the answer unchanged, then the new observation."""
    keep = {k: message[k] for k in ("role", "content", "tool_calls", "reasoning_details")
            if message.get(k)}
    keep.setdefault("role", "assistant")
    calls = message.get("tool_calls") or []
    text = json.dumps(obs, ensure_ascii=False)
    out = []
    if calls or message.get("content"):
        keep.setdefault("content", None)
        out.append(keep)
    if calls:
        out.append({"role": "tool", "tool_call_id": calls[0]["id"], "content": text})
        out += [{"role": "tool", "tool_call_id": c["id"], "content": "Ignored: one tool call per turn."}
                for c in calls[1:]]
    else:
        out.append({"role": "user", "content": text})
    return out


class OpenRouterBrain:
    def __init__(self, model=MODEL, effort="low"):
        self.model, self.effort, self.key = model, effort, load_key()
        self.session = None

    async def think(self, messages, name):
        if self.session is None:
            self.session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=180), connector=aiohttp.TCPConnector(limit=100))
        body = {"model": self.model, "messages": messages, "tools": TOOLS, "tool_choice": "auto",
                "max_tokens": 4000, "reasoning": {"effort": self.effort},
                "cache_control": {"type": "ephemeral"},
                # One provider: the prompt cache and the thinking blocks live there.
                "provider": {"order": ["anthropic"], "allow_fallbacks": False}}
        error = "unknown error"
        for attempt in range(5):
            if attempt:
                await asyncio.sleep(2 ** attempt + random.random())
            try:
                async with self.session.post(URL, json=body, headers={
                        "Authorization": f"Bearer {self.key}", "X-Title": "agent-world"}) as r:
                    raw = await r.text()
                    status = r.status
                data = json.loads(raw)
            except (aiohttp.ClientError, asyncio.TimeoutError, json.JSONDecodeError) as e:
                error = f"{type(e).__name__}: {e}"
                continue
            fault = data.get("error") or ((data.get("choices") or [{}])[0].get("error"))
            if status == 200 and not fault and data.get("choices"):
                choice, u = data["choices"][0], data.get("usage") or {}
                message = choice["message"]
                if choice.get("finish_reason") == "length":
                    message = {"role": "assistant"}  # cut off mid-answer: never replay it
                return message, {
                    "cost": u.get("cost") or 0, "in": u.get("prompt_tokens") or 0,
                    "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
                    "out": u.get("completion_tokens") or 0, "finish": choice.get("finish_reason")}
            error = f"HTTP {status}: {json.dumps(fault or data)[:400]}"
            code = (fault or {}).get("code") if isinstance(fault, dict) else None
            if status in (400, 401, 402, 403, 404) or code in (400, 401, 402, 403, 404):
                break
        raise AgentError(error)

    def status(self):
        return ""

    def blocked(self):
        return None

    async def close(self):
        if self.session:
            await self.session.close()


class FakeBrain:
    """Free random agents, for trying the world and the viewer."""
    model, effort = "test mode (random, free)", "none"

    def __init__(self, seed=0, delay=0.05):
        self.rng, self.delay, self.n = random.Random(seed), delay, 0

    async def think(self, messages, name):
        await asyncio.sleep(self.delay)
        self.n += 1
        if self.rng.random() < 0.25:
            tool, args = self.rng.choice(["whisper", "say", "shout"]), {"text": self.rng.choice(["Hello?", "Is anybody there?", "I will walk to the middle."])}
        else:
            tool, args = "move", {"direction": self.rng.choice(["up", "down", "left", "right"])}
        return ({"role": "assistant", "content": None, "reasoning": "Random choice.", "tool_calls": [
            {"id": f"fake_{self.n}", "type": "function",
             "function": {"name": tool, "arguments": json.dumps(args)}}]},
            {"cost": 0, "in": 0, "cached": 0, "out": 0, "finish": "tool_calls"})

    def status(self):
        return "Test mode"

    def blocked(self):
        return None

    async def close(self):
        pass
