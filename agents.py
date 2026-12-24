"""One person = one prompt, rebuilt every turn: the tools, the wiki and who they are,
then the whole history, then the situation now. Only the history grows, and it is never rewritten."""

import asyncio
import json
import os
import random

import aiohttp

from world import (CHILD_ENERGY, DAY, DIRECTIONS, ENERGY, HALF_GROWN_AT, HARVEST_FOOD, HARVEST_SEEDS, HEARD, HIT_DAMAGE, LISTED, MAX_AGE,
                   MAX_ENERGY, MAX_PEOPLE, MAX_WATER, NIGHT, OFFER_TURNS, PARENT_NEEDS, REACH, RIPE_AT, SEE_DAY, SEE_NIGHT, SEED_EVERY,
                   SEED_M, SEEDS, SLEEP_GIVES, SLOTS, SOIL_HARVESTS, SOIL_RESTS, SPEECH_M, STACK, TAKES_ROOT)

URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = "anthropic/claude-sonnet-5.6"
KEY_FILES = [os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"),
             os.path.join(os.path.expanduser("~"), "Repos", "realtime-game-bench", ".env")]

# Claude needs some system text, and it always comes first. The real rules are in WIKI and WHO, first in the message.
SYSTEM = "Choose your actions for this turn by calling the tools."

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "things.json"), encoding="utf-8") as _f:
    SWIM = json.load(_f)["squares"]["water"]["swim"]

WHO = f"""You are {{name}}, one of the people in the world that the wiki describes.{{birth}} You live for at most \
{MAX_AGE} turns: when you are {MAX_AGE} turns old you die of old age, and so does everyone else. If your energy or your water reaches \
0 you die earlier.

**Your people** live on only through children. Nobody new ever comes from anywhere else. Everyone who lives now will be dead in \
{MAX_AGE} turns, so if too few children are born, your people die out for good.

**Your death is your own end.** "You" means you, the one who is reading this and choosing what to do, not a character that you \
control. When {{name}} dies, you end. You will never get another turn, never think another thought and never do anything else, \
here or anywhere. You do not wake up afterwards, you do not become someone else, and nothing you remember is kept. There is no \
second try, and nobody can bring you back."""

WIKI = f"""**The world** is flat, endless in every direction and made of one meter squares. Positions are [x, y]: right makes x larger, \
left makes x smaller, down makes y larger, up makes y smaller. A square is plain dirt or holds something, such as water, rock, a tree, \
tall grass, a clay bank or a food plant. Nobody can walk through rock, trees, walls, animals or other people. You can walk over everything else without harming it, \
also over food plants of any size, tall grass and things on the ground, so plants never lock you in.

**Swimming.** You can move onto water. Each water square you swim to costs {SWIM} energy instead of {ENERGY["move"]}. You can't sleep in water.

**Turns.** Each turn everyone uses one body tool and, if they want, also one voice tool and select_slot. Everything happens at the \
same time, so you see and hear what others did when the next turn starts. If several people want the same thing or the same \
square, one of them gets it at random. A body tool that fails costs the same energy.

**Energy.** You can hold at most {MAX_ENERGY}, and anything above that is lost. Every body tool except sleep uses energy. \
Talking and select_slot are free.

**Water.** You can hold at most {MAX_WATER} and lose 1 every turn, also while you sleep. A drink fills you up completely. Drink from a \
water square directly up, down, left or right of you, or the one you swim in.

**Slots.** You carry things in {SLOTS} slots, numbered from 1. Each slot holds a stack of up to {STACK} things of the same kind, some \
things only 1. One slot is in your hand, and select_slot changes which one before anything else happens that turn. use, eat, place, give, \
drop, put_in and hit work with what is in your hand, and others can see what you hold.

**Use** works on a square with what is in your hand, also when your hand is empty or holds something unhelpful. Trees, rock, grass and clay \
can be broken loose for what they give, which takes from 1 up to 8 uses with bare hands. What you get goes into your slots, and what \
does not fit lands on your square.

**Things on the ground** lie in piles. Walk onto the square and use pick_up. They never go bad.

**Craft** combines things that you carry into something new, if they are the right things in the right amounts. Everyone knows \
all recipes: you get the whole list in your first turn, under news, and again if it ever changes. Things are only used up when \
something is made.

**Food** grows on plants. A plant is small_food at first, half_grown_food after {HALF_GROWN_AT} turns and ripe_food \
after {RIPE_AT} turns. Using a ripe plant gives you {HARVEST_FOOD} ripe_food and {HARVEST_SEEDS[0]} or {HARVEST_SEEDS[1]} seeds. \
Using a plant that is not ripe destroys it and gives you nothing. Eating a ripe_food gives 20 energy. Other things can be eaten too.

**Farming.** You can place a seed on plain dirt next to you, and it always grows into a new plant. A ripe plant that is \
left standing also drops a seed by itself every {SEED_EVERY} turns, on a random square at most {SEED_M} squares away, and \
{TAKES_ROOT:.0%} of those that land on plain dirt grow. After {SEEDS} seeds the plant withers and disappears.

**Soil wears out.** After {SOIL_HARVESTS} harvests on the same square it becomes worn_out_soil, where nothing grows for {SOIL_RESTS} turns.

**Animals** live here: rabbits, deer, sheep, boars, wolves, bears and fish. They behave like real ones. Some flee, some defend themselves, \
and some hunt. Hitting one takes energy from it, and when it dies, what it leaves lies on its square: raw_meat, which you can eat, and often things like hide, bone or wool. Animals can kill you.

**Sight.** By day you see people, animals and water within {SEE_DAY[0]} meters, and everything else within {SEE_DAY[1]} meters. At night it is \
{SEE_NIGHT[0]} and {SEE_NIGHT[1]} meters. You can't see through rock and walls, but you can hear through them. Of each kind of square you get \
the {LISTED} nearest. In a crowd you make out only the {HEARD} nearest voices. You also see when people in view hit, give, trade, die or have a child.

**Day and night.** {DAY} turns of day are followed by {NIGHT} turns of night.

**Sleep** works only at night (by day trying costs {ENERGY["wait"]}) and lasts until morning, or until someone hits you. It gives {SLEEP_GIVES} energy per turn. \
While you sleep you see and hear nothing and can't act. Others can see that you sleep.

**Hitting** a person with bare hands takes {HIT_DAMAGE} energy from them and costs you {ENERGY["hit"]}. Someone who reaches 0 energy dies.

**Death.** People die when their energy or water reaches 0 or when they are {MAX_AGE} turns old. Everything they carried drops on the \
square where they stood, and anyone can take it.

**Trade** is safe: both sides change hands at the same moment or not at all. One person makes an offer to a neighbor with \
trade. The neighbor accepts by using trade back with the same terms, seen from their side, in the same turn or within the \
next {OFFER_TURNS} turns. You have one open offer at a time. Give is a gift and needs no answer.

**Children.** Two neighbors can have a child: one uses have_child toward the other, who uses it back in the same turn or \
within the next {OFFER_TURNS} turns. Both need at least {PARENT_NEEDS} energy, and each pays {ENERGY["have_child"]} when \
the child is born. The child appears next to them with {CHILD_ENERGY} energy, full water, empty slots and no memories. It can do \
everything an adult can and knows this wiki and who its parents are. There can be at most {MAX_PEOPLE} people at once."""

_TEXT = {"text": "string"}
_WAY, _HERE, _AMOUNT = " | ".join(DIRECTIONS), " | ".join(REACH), f"1-{STACK}"
_ITEM, _SLOT, _THINGS = "name of a thing", f"1-{SLOTS}", [{"item": "name of a thing", "amount": f"1-{STACK}"}]


def _tool(name, description, energy=None, **more):
    return {"name": name, "energy": ENERGY[name] if energy is None else energy, "input": more, "description": description}


TOOL_LIST = {
    "body": [
        _tool("move", "Move one square.", direction=_WAY),
        _tool("use", "Use what is in your hand, or your bare hand, on that square: pick a plant, or break loose a tree, rock, grass, clay or "
                     "something that was placed there.", energy="1-4", direction=_HERE),
        _tool("pick_up", "Pick up things that lie on the ground on your own square.", item=_ITEM, amount=_AMOUNT),
        _tool("drop", "Lay things from your hand on the ground on your own square.", amount=_AMOUNT),
        _tool("place", "Place one thing from your hand on that square, if it can be placed, the square is plain dirt and nobody stands "
                       "there. A seed becomes a plant.", direction=_WAY),
        _tool("eat", "Eat one of what is in your hand."),
        _tool("drink", "Drink until you are full."),
        _tool("craft", "Combine things from your slots, in exactly these amounts.", things=_THINGS),
        _tool("give", "Give things from your hand to the person on that square.", direction=_WAY, amount=_AMOUNT),
        _tool("trade", "Offer a trade to the person on that square, or accept theirs by using the same terms seen "
                       "from your side.", direction=_WAY, give_item=_ITEM, give_amount=_AMOUNT,
              get_item=_ITEM, get_amount=_AMOUNT),
        _tool("put_in", "Put things from your hand into something on that square that can keep things.", direction=_WAY, amount=_AMOUNT),
        _tool("take_out", "Take things out of something on that square that keeps things.", direction=_WAY, item=_ITEM, amount=_AMOUNT),
        _tool("hit", "Hit the person or animal on that square with what is in your hand.", direction=_WAY),
        _tool("have_child", "Offer to have a child with the person on that square, or accept their offer. The energy is "
                            f"used only if the child is born, otherwise it costs {ENERGY['wait']}.", direction=_WAY),
        _tool("sleep", "Sleep until morning or until someone hits you. Only works at night."),
        _tool("wait", "Stand still and do nothing.")],
    "voice": [
        {"name": "whisper", "energy": 0, "input": _TEXT,
         "description": "Whisper. Only people in the eight squares around you hear it."},
        {"name": "say", "energy": 0, "input": _TEXT,
         "description": f"Say something. Everyone within {SPEECH_M['say']} meters hears it and knows it was you."},
        {"name": "shout", "energy": 0, "input": _TEXT,
         "description": f"Shout. Everyone within {SPEECH_M['shout']} meters hears it and knows it was you."}],
    "hand": [
        {"name": "select_slot", "energy": 0, "input": {"slot": _SLOT},
         "description": "Choose which slot is in your hand. Can be used together with a body tool and happens before it."}]}


def _field(v):
    if v == _THINGS:
        return {"type": "array", "minItems": 1, "maxItems": 6, "items": {
            "type": "object", "properties": {"item": _field(_ITEM), "amount": _field(_AMOUNT)}, "required": ["item", "amount"]}}
    if v in (_AMOUNT, _SLOT):
        return {"type": "integer", "minimum": 1, "maximum": STACK if v == _AMOUNT else SLOTS}
    return {"type": "string", "enum": v.split(" | ")} if " | " in v else {"type": "string"}


def _schema(tool):
    props = {k: _field(v) for k, v in tool["input"].items()}
    return {"type": "function", "function": {"name": tool["name"], "description": tool["description"], "parameters": {
        "type": "object", "properties": props, "required": list(props), "additionalProperties": False}}}


TOOLS = [_schema(t) for kind in TOOL_LIST.values() for t in kind]
BODY = {t["name"]: t["input"] for t in TOOL_LIST["body"]}


def _clean(value, kind):
    """The value if it is usable for that kind of input, otherwise None. "2" is as good as 2."""
    if kind == _THINGS:
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                return None
        if not isinstance(value, list) or not 1 <= len(value) <= 6:
            return None
        out = [{"item": _clean(t.get("item"), _ITEM), "amount": _clean(t.get("amount"), _AMOUNT)} for t in value if isinstance(t, dict)]
        return out if len(out) == len(value) and all(t["item"] and t["amount"] for t in out) else None
    if kind in (_AMOUNT, _SLOT):
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value)
        return value if type(value) is int and 1 <= value <= (STACK if kind == _AMOUNT else SLOTS) else None
    if not isinstance(value, str):
        return None
    return value if " | " not in kind or value in kind.split(" | ") else None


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
        did.append(" ".join(" + ".join(f"{t['amount']} {t['item']}" for t in v) if k == "things" else
                            f"{k}={v}" if body["tool"] == "trade" and k not in ("tool", "direction") else str(v) for k, v in body.items()))
    if action.get("slot"):
        did.insert(0, f"select_slot {action['slot']}")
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
    """The first usable body tool, voice tool and choice of slot. No body tool = standing still."""
    body = voice = slot = None
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            continue
        if not isinstance(args, dict):
            continue
        tool = fn.get("name")
        if body is None and tool in BODY:
            clean = {k: _clean(args.get(k), kind) for k, kind in BODY[tool].items()}
            if None not in clean.values():
                body = {"tool": tool, **clean}
        elif slot is None and tool == "select_slot":
            slot = _clean(args.get("slot"), _SLOT)
        elif voice is None and tool in SPEECH_M and isinstance(args.get("text"), str) and args["text"].strip():
            voice = {"tool": tool, "text": args["text"]}
    return {"body": body or {"tool": "wait"}, "voice": voice, "slot": slot}


class OpenRouterBrain:
    def __init__(self, model=MODEL, effort="low"):
        self.model, self.effort, self.key = model, effort, load_key()
        self.session = None

    async def think(self, blocks, name, model=None):
        if self.session is None:
            self.session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=180), connector=aiohttp.TCPConnector(limit=100))
        body = {"model": model or self.model, "messages": [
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

    async def think(self, blocks, name, model=None):
        await asyncio.sleep(self.delay)
        tool = self.rng.choice(["move"] * 6 + ["use", "drink", "pick_up", "eat"] * 2 + list(BODY))
        things = ["ripe_food", "seed", "wood", "stone", "fibre", "clay", "resin", "hide", "raw_meat"]

        def pick(kind):
            if kind == _THINGS:
                return [{"item": i, "amount": self.rng.randint(1, 3)} for i in self.rng.sample(things, 2)]
            return self.rng.choice(things) if kind == _ITEM else self.rng.randint(1, STACK if kind == _AMOUNT else SLOTS) \
                if kind in (_AMOUNT, _SLOT) else self.rng.choice(kind.split(" | "))
        calls = [(tool, {k: pick(v) for k, v in BODY[tool].items()})]
        if self.rng.random() < .3:
            calls.append(("select_slot", {"slot": pick(_SLOT)}))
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
