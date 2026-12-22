"""One person = one prompt, rebuilt every turn: the tools, the wiki and who they are,
then the whole history, then the situation now. Only the history grows, and it is never rewritten."""

import asyncio
import json
import os
import random

import aiohttp

from world import (CHILD_ENERGY, DAY, DIRECTIONS, ENERGY, FOOD, HALF_GROWN_AT, HARVEST_FOOD, HARVEST_SEEDS, HIT_DAMAGE, ITEMS, MAX_AGE, MAX_ENERGY,
                   MAX_PEOPLE, NIGHT, OFFER_TURNS, PARENT_NEEDS, REACH, RIPE_AT, SEE_DAY, SEE_NIGHT, SEED_EVERY, SEED_M,
                   SEEDS, SLEEP_GIVES, SLOTS, SPEECH_M, STACK, TAKES_ROOT)

URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "anthropic/claude-sonnet-5.6"
KEY_FILES = [os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"),
             os.path.join(os.path.expanduser("~"), "Repos", "realtime-game-bench", ".env")]

# Claude needs some system text, and it always comes first. The real rules are in WIKI and WHO, first in the message.
SYSTEM = "Choose your actions for this turn by calling the tools."

WHO = f"""You are {{name}}, one of the people in the world that the wiki describes.{{birth}} You live for at most \
{MAX_AGE} turns: when you are {MAX_AGE} turns old you die of old age, and so does everyone else. If your energy reaches \
0 you die earlier. Death is permanent: you stop existing and never come back."""

WIKI = f"""**The world** is flat and made of one meter squares. Positions are [x, y]: right makes x larger, left makes x \
smaller, down makes y larger, up makes y smaller. A square is plain dirt or holds food or stone. Nobody can walk \
through stone or through other people. You can walk over food.

**Turns.** Each turn everyone uses one body tool and, if they want, also one voice tool. Everything happens at the same \
time, so you see and hear what others did when the next turn starts. If several people want the same thing or the same \
square, one of them gets it at random. A body tool that fails costs the same energy.

**Energy.** You can hold at most {MAX_ENERGY}, and anything above that is lost. Every body tool except sleep uses energy. \
Talking is free.

**Food** grows on plants. A plant is small_food at first, half_grown_food after {HALF_GROWN_AT} turns and ripe_food \
after {RIPE_AT} turns. Picking a ripe plant gives you {HARVEST_FOOD} ripe_food and {HARVEST_SEEDS[0]} or {HARVEST_SEEDS[1]} seeds, \
and what does not fit in your inventory is lost. \
Picking a plant that is not ripe destroys it and gives you nothing. Eating a ripe_food gives {FOOD["ripe_food"]} energy.

**Farming.** You can plant a seed on plain dirt next to you, and it always grows into a new plant. A ripe plant that is \
left standing also drops a seed by itself every {SEED_EVERY} turns, on a random square at most {SEED_M} squares away, and \
{TAKES_ROOT:.0%} of those that land on plain dirt grow. After {SEEDS} seeds the plant withers and disappears. Picking takes \
the whole plant. Food and seeds in an inventory or lying on the ground after someone died do not grow, spread or go bad.

**Inventory.** You have {SLOTS} slots, and each slot holds a stack of up to {STACK} things of the same kind. The kinds are \
{", ".join(ITEMS)}.

**Sight.** By day you see people within {SEE_DAY[0]} meters, and food and stone within {SEE_DAY[1]} meters. At night it is \
{SEE_NIGHT[0]} and {SEE_NIGHT[1]} meters. You can't see through stone, but you can hear through it. Everything else in view \
is plain dirt. You also see when people in view hit, give, trade, die or have a child.

**Day and night.** {DAY} turns of day are followed by {NIGHT} turns of night.

**Sleep** works only at night (by day trying costs {ENERGY["wait"]}) and lasts until morning, or until someone hits you. It gives {SLEEP_GIVES} energy per turn. \
While you sleep you see and hear nothing and can't act. Others can see that you sleep.

**Hitting** takes {HIT_DAMAGE} energy from the other person and costs you {ENERGY["hit"]}. Someone who reaches 0 energy dies.

**Death.** People die when their energy reaches 0 or when they are {MAX_AGE} turns old. Everything they carried drops on the \
ground around them, and anyone can take it.

**Trade** is safe: both sides change hands at the same moment or not at all. One person makes an offer to a neighbor with \
trade. The neighbor accepts by using trade back with the same terms, seen from their side, in the same turn or within the \
next {OFFER_TURNS} turns. You have one open offer at a time. Give is a gift and needs no answer.

**Children.** Two neighbors can have a child: one uses have_child toward the other, who uses it back in the same turn or \
within the next {OFFER_TURNS} turns. Both need at least {PARENT_NEEDS} energy, and each pays {ENERGY["have_child"]} when \
the child is born. The child appears next to them with {CHILD_ENERGY} energy, an empty inventory and no memories. It can do \
everything an adult can and knows this wiki and who its parents are. There can be at most {MAX_PEOPLE} people at once."""

_TEXT = {"text": "string"}
_WAY, _HERE, _AMOUNT = " | ".join(DIRECTIONS), " | ".join(REACH), f"1-{STACK}"
_ITEM = " | ".join(ITEMS)


def _tool(name, description, **more):
    extra = {"eat": {"gives": FOOD["ripe_food"]}, "sleep": {"gives_per_turn": SLEEP_GIVES}}.get(name, {})
    return {"name": name, "energy": ENERGY[name], **extra, "input": more, "description": description}


TOOL_LIST = {
    "body": [
        _tool("move", "Move one square.", direction=_WAY),
        _tool("pick_up", "Pick the plant on that square, or pick up food or a seed that lies there. It goes into your "
                         "inventory. A plant that is not ripe is destroyed and gives nothing.", direction=_HERE),
        _tool("break", "Break the stone on that square and put it in your inventory.", direction=_WAY),
        _tool("eat", "Eat one ripe_food from your inventory."),
        _tool("place", "Place one stone from your inventory on that square, if it is plain dirt and nobody "
                       "stands there.", direction=_WAY),
        _tool("plant", "Plant one seed from your inventory on that square, if it is plain dirt and nobody stands "
                       "there.", direction=_WAY),
        _tool("give", "Give things from your inventory to the person on that square.",
              direction=_WAY, item=_ITEM, amount=_AMOUNT),
        _tool("trade", "Offer a trade to the person on that square, or accept theirs by using the same terms seen "
                       "from your side.", direction=_WAY, give_item=_ITEM, give_amount=_AMOUNT,
              get_item=_ITEM, get_amount=_AMOUNT),
        _tool("hit", f"Hit the person on that square. They lose {HIT_DAMAGE} energy.", direction=_WAY),
        _tool("have_child", "Offer to have a child with the person on that square, or accept their offer. The energy is "
                            f"used only if the child is born, otherwise it costs {ENERGY['wait']}.", direction=_WAY),
        _tool("sleep", "Sleep until morning or until someone hits you. Only works at night."),
        _tool("wait", "Stand still and do nothing.")],
    "voice": [
        {"name": "whisper", "energy": ENERGY["whisper"], "input": _TEXT,
         "description": "Whisper. Only people in the eight squares around you hear it."},
        {"name": "say", "energy": ENERGY["say"], "input": _TEXT,
         "description": f"Say something. Everyone within {SPEECH_M['say']} meters hears it and knows it was you."},
        {"name": "shout", "energy": ENERGY["shout"], "input": _TEXT,
         "description": f"Shout. Everyone within {SPEECH_M['shout']} meters hears it and knows it was you."}]}


def _schema(tool):
    props = {k: {"type": "string"} if v == "string" else {"type": "integer", "minimum": 1, "maximum": STACK}
             if v == _AMOUNT else {"type": "string", "enum": v.split(" | ")} for k, v in tool["input"].items()}
    return {"type": "function", "function": {"name": tool["name"], "description": tool["description"], "parameters": {
        "type": "object", "properties": props, "required": list(props), "additionalProperties": False}}}


TOOLS = [_schema(t) for kind in TOOL_LIST.values() for t in kind]
BODY = {t["name"]: {k: range(1, STACK + 1) if v == _AMOUNT else v.split(" | ")
                    for k, v in t["input"].items()} for t in TOOL_LIST["body"]}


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
    if body["tool"] != "wait" or not voice:
        did.append(" ".join(f"{k}={v}" if body["tool"] == "trade" and k not in ("tool", "direction") else str(v)
                            for k, v in body.items()))
    if voice:
        did.append(f"{voice['tool']} {_json(voice['text'])}")
    return f"{_json(now)}\n-> {', '.join(did)}"


def build_prompt(name, lines, now, birth=""):
    """The user message, as blocks. Everything above the last cache mark stays the same from turn to turn, so
    next turn reads it from the cache: first the fixed text, then the history, which only grows."""
    tools = "\n".join(f'"{kind}": [\n' + ",\n".join("  " + _json(t) for t in ts) + "\n]"
                      for kind, ts in TOOL_LIST.items())
    who = WHO.replace("{name}", name).replace("{birth}", birth)
    blocks = [{"type": "text", "text": f"# Tools\n{tools}\n\n# Wiki\n{WIKI}\n\n# Who you are\n{who}\n\n# History"}]
    blocks += [{"type": "text", "text": line} for line in lines]
    blocks[-1]["cache_control"] = {"type": "ephemeral", "ttl": "1h"}
    blocks.append({"type": "text", "text": ("" if lines else "Nothing yet.\n\n") + f"# Now\n{_json(now)}"})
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
        for k, v in args.items():  # "2" is as good as 2
            if k.endswith("amount") and isinstance(v, str) and v.strip().isdigit():
                args[k] = int(v)
        if body is None and tool in BODY and all(isinstance(args.get(k), (str, int)) and args[k] in allowed for k, allowed in BODY[tool].items()):
            body = {"tool": tool, **{k: args[k] for k in BODY[tool]}}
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
        tool = self.rng.choice(["move"] * 6 + list(BODY))
        calls = [(tool, {k: self.rng.choice(v) for k, v in BODY[tool].items()})]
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
