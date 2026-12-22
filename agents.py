"""One person = one prompt, rebuilt every turn: the whole history first, then the tools, who they
are, and the situation now. Only the history grows, and it is never rewritten."""

import asyncio
import json
import os
import random

import aiohttp

from world import ENERGY, FOOD_ENERGY, MAX_ENERGY, SPEECH_M

URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "anthropic/claude-sonnet-5.6"
KEY_FILES = [os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"),
             os.path.join(os.path.expanduser("~"), "Repos", "realtime-game-bench", ".env")]

# Claude needs some system text, and it always comes first. The real rules are in WHO, below the history.
SYSTEM = "Choose your actions for this turn by calling the tools."

WHO = """You are {name}. You are in a flat world of one meter squares, together with other people. \
They have the same tools as you. Each turn everyone uses one body tool and, if they want, also one \
voice tool. Everything happens at the same time.

Everything you do uses energy. You can hold at most {max} energy, and anything above that is lost. \
If your energy reaches 0, you stop existing permanently.""".replace("{max}", str(MAX_ENERGY))

_TEXT = {"text": "string"}
TOOL_LIST = {
    "body": [
        {"name": "move", "energy": ENERGY["move"], "input": {"direction": "up | down | left | right"},
         "description": "Move one square. Blocked if someone is standing there or the world ends."},
        {"name": "eat", "energy": ENERGY["eat"], "gives": FOOD_ENERGY, "input": {},
         "description": f"Eat the food on the square you are standing on. Gives you {FOOD_ENERGY} energy."},
        {"name": "wait", "energy": ENERGY["wait"], "input": {}, "description": "Stand still and do nothing."}],
    "voice": [
        {"name": "whisper", "energy": ENERGY["whisper"], "input": _TEXT,
         "description": "Whisper. Only people in the eight squares around you hear it."},
        {"name": "say", "energy": ENERGY["say"], "input": _TEXT,
         "description": f"Say something. Everyone within {SPEECH_M['say']} meters hears it and knows it was you."},
        {"name": "shout", "energy": ENERGY["shout"], "input": _TEXT,
         "description": f"Shout. Everyone within {SPEECH_M['shout']} meters hears it and knows it was you."}]}


def _schema(tool):
    props = {}
    if "direction" in tool["input"]:
        props["direction"] = {"type": "string", "enum": ["up", "down", "left", "right"]}
    if "text" in tool["input"]:
        props["text"] = {"type": "string"}
    return {"type": "function", "function": {"name": tool["name"], "description": tool["description"], "parameters": {
        "type": "object", "properties": props, "required": list(props), "additionalProperties": False}}}


TOOLS = [_schema(t) for kind in TOOL_LIST.values() for t in kind]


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


def _json(value):
    return json.dumps(value, ensure_ascii=False)


def history_line(now, action):
    """One finished turn as it stays in the history: what they saw, then what they did."""
    did = []
    body, voice = action["body"], action["voice"]
    if body["tool"] == "move":
        did.append("move " + body["direction"])
    elif body["tool"] == "eat" or not voice:
        did.append(body["tool"])
    if voice:
        did.append(f"{voice['tool']} {_json(voice['text'])}")
    return f"{_json(now)}\n-> {', '.join(did)}"


def build_prompt(name, lines, now):
    """The user message, as blocks. The cache mark sits on the last history block, so next turn
    reads everything up to there from the cache."""
    blocks = [{"type": "text", "text": "# History" if lines else "# History\nNothing yet."}]
    blocks += [{"type": "text", "text": line} for line in lines]
    blocks[-1]["cache_control"] = {"type": "ephemeral", "ttl": "1h"}
    tools = "\n".join(f'"{kind}": [\n' + ",\n".join("  " + _json(t) for t in ts) + "\n]"
                      for kind, ts in TOOL_LIST.items())
    blocks.append({"type": "text", "text": f"# Tools\n{tools}\n\n# Who you are\n{WHO.replace('{name}', name)}"
                                           f"\n\n# Now\n{_json(now)}"})
    return blocks


def parse_action(message):
    """The first usable body tool and the first usable voice tool. No body tool = standing still."""
    body = voice = None
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            continue
        if not isinstance(args, dict):
            continue
        tool = fn.get("name")
        if body is None and tool == "move" and args.get("direction") in ("up", "down", "left", "right"):
            body = {"tool": "move", "direction": args["direction"]}
        elif body is None and tool in ("eat", "wait"):
            body = {"tool": tool}
        elif voice is None and tool in SPEECH_M and isinstance(args.get("text"), str) and args["text"].strip():
            voice = {"tool": tool, "text": args["text"]}
    return {"body": body or {"tool": "wait"}, "voice": voice}


class OpenRouterBrain:
    def __init__(self, model=MODEL, effort="low"):
        self.model, self.effort, self.key = model, effort, load_key()
        self.session = None

    async def think(self, blocks, name):
        if self.session is None:
            self.session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=180), connector=aiohttp.TCPConnector(limit=100))
        body = {"model": self.model, "messages": [
            {"role": "system", "content": SYSTEM}, {"role": "user", "content": blocks}], "tools": TOOLS, "tool_choice": "auto",
                "max_tokens": 4000, "reasoning": {"effort": self.effort},
                # One provider, because the prompt cache lives there.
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
                    message = {"role": "assistant"}  # cut off mid-answer: don't act on half of it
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
        self.rng, self.delay = random.Random(seed), delay

    async def think(self, blocks, name):
        await asyncio.sleep(self.delay)
        calls = [self.rng.choice([("move", {"direction": d}) for d in ("up", "down", "left", "right")] + [("eat", {})])]
        if self.rng.random() < 0.25:
            calls.append((self.rng.choice(["whisper", "say", "shout"]),
                          {"text": self.rng.choice(["Hello?", "Is anybody there?", "I will walk to the middle."])}))
        return ({"role": "assistant", "content": None, "reasoning": "Random choice.", "tool_calls": [
            {"id": f"fake_{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}
            for i, (n, a) in enumerate(calls)]},
            {"cost": 0, "in": 0, "cached": 0, "out": 0, "finish": "tool_calls"})

    def status(self):
        return "Test mode"

    def blocked(self):
        return None

    async def close(self):
        pass
