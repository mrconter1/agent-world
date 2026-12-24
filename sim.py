"""Runs turns and saves everything. A run folder holds:
  meta.json            settings
  things.json          this world's things, recipes and animals. Change it whenever you like: it is read before every turn
  things.jsonl         every version of it, with the first turn it was used
  state.json           the whole world as it is now, so a run can go on also after the code has changed
  turns.jsonl          one line per finished turn: positions, actions, thoughts
  calls.jsonl          one line per paid model call with the whole answer; the money counter is its sum
  history/<name>.jsonl one line per lived turn, exactly as it stands in that person's prompt
"""

import asyncio
import json
import os
import random
import time

from agents import AgentError, build_prompt, history_line, parse_action
from world import DAY, NIGHT, SEE_DAY, SEE_NIGHT, SLOTS, STACK, World, check_things

RULES = 11  # raise when an old conversation can't go on under new tools or rules
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "things.json")
ROUNDS = 3  # how many times those without an answer are asked again before the world pauses


def _append(path, *rows):
    with open(path, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _read(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def _save(path, value):
    """Written beside the old file first, so a crash never leaves half a file."""
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False)
    for wait in (.05, .2, 1, 0):  # Windows refuses while something else, like a virus scanner, has the file open
        try:
            return os.replace(path + ".new", path)
        except PermissionError:
            if not wait:
                raise
            time.sleep(wait)


def recipe_news(things):
    """The whole list of recipes, when things.json says that everyone knows them. It is told once as news, so it stays in each
    person's history and the fixed text, and with it the cache, is left alone."""
    if not things.get("everyone_knows_recipes"):
        return None
    return {"what": "This is everything that can be made with craft. Use exactly these amounts. Everyone knows this list.",
            "recipes": [{"makes": r["makes"], "from": ", ".join(f"{k} {i}" for i, k in r["from"].items()),
                         **({"only_next_to": r["near"]} if "near" in r else {}),
                         **({"about": things["items"][r["makes"]]["about"]} if "about" in things["items"][r["makes"]] else {})}
                        for r in things["recipes"]]}


class Sim:
    def __init__(self, brain, folder, agents=100, seed=1, limit=5.0, area=100, models=None):
        self.brain, self.folder, self.limit = brain, folder, limit
        self.running, self.error, self.warning, self.pending = False, None, None, {}
        self.wake = asyncio.Event()
        meta_path = self._p("meta.json")
        if os.path.exists(meta_path):
            meta = _load(meta_path)
            if meta.get("rules", 1) != RULES:
                raise SystemExit(f"That run used version {meta.get('rules', 1)} of the rules: git checkout v{meta.get('rules', 1)}")
            if meta["model"] != brain.model:
                raise SystemExit(f"That run was made with {meta['model']}, not {brain.model}")
            state = _load(self._p("state.json"))
            self.versions = _read(self._p("things.jsonl"))
            self.world = World.load(state["world"], self.versions[-1]["things"])
            self.heard, self.saw, self.models = state["heard"], state["saw"], state["models"]
            self.told = state.get("told", {})  # the news about recipes that each person has in their history
            self.start, self.start_ground = meta["start"], _load(self._p("start.json"))
            done = self.world.turn - 1  # what belongs to a turn that never finished is dropped
            self.turns = self._keep("turns.jsonl", done)
            self.history = {n: [r["line"] for r in self._keep(os.path.join("history", n + ".jsonl"), done)] for n in self.world.born}
        else:
            os.makedirs(self._p("history"), exist_ok=True)
            things = check_things(_load(TEMPLATE))
            with open(TEMPLATE, encoding="utf-8-sig") as a, open(self._p("things.json"), "w", encoding="utf-8") as b:
                b.write(a.read())
            self.versions = [{"turn": 1, "things": things}]
            _append(self._p("things.jsonl"), *self.versions)
            self.world = World(things, agents, seed, area)
            self.turns, self.heard, self.saw, self.told = [], {}, {}, {}  # heard, saw: what reached each person last turn
            order = list(self.world.pos)
            random.Random(f"models:{seed}").shuffle(order)
            self.models = {n: (models or [None])[i % len(models or [None])] for i, n in enumerate(order)}
            self.start, self.start_ground = dict(self.world.pos), self._ground()
            self.history = {n: [] for n in self.world.pos}
            _save(self._p("start.json"), self.start_ground)
            _save(meta_path, {"rules": RULES, "model": brain.model, "models": models, "effort": brain.effort, "agents": agents,
                              "area": area, "seed": seed, "start": self.world.pos})
            self._save_state()
        self.money = sum(c["cost"] for c in _read(self._p("calls.jsonl")))
        self.seen = {}  # what each person sees this turn, worked out once

    def _p(self, *parts):
        return os.path.join(self.folder, *parts)

    def _keep(self, name, done):
        rows = _read(self._p(name))
        good = [r for r in rows if r["turn"] <= done]
        if len(good) != len(rows):
            os.remove(self._p(name))
            _append(self._p(name), *good)
        return good

    def _save_state(self):
        _save(self._p("state.json"), {"world": self.world.save(), "heard": self.heard, "saw": self.saw, "models": self.models, "told": self.told})

    def _ground(self):
        return [[x, y, what] for (x, y), what in self.world.ground.items()]

    def _things(self):
        """Takes in a changed things.json. A file that can't be used changes nothing, and the page says why."""
        try:
            things = check_things(_load(self._p("things.json")))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            self.warning = f"things.json was not taken in: {type(e).__name__} {e}"
            return
        self.warning = None
        if things != self.versions[-1]["things"]:
            self.versions.append({"turn": self.world.turn, "things": things})
            _append(self._p("things.jsonl"), self.versions[-1])
            self.world.things = things

    def now(self, name):
        if name not in self.seen:
            self.seen[name] = self.world.observe(name, self.heard.get(name, ()), self.saw.get(name, ()))
            news = recipe_news(self.world.things)
            if news and self.told.get(name) != news:
                self.seen[name]["news"] = news
        return self.seen[name]

    def prompt(self, name):
        parents = self.world.parents.get(name)
        return build_prompt(name, self.history[name], self.now(name),
                            f" You are the child of {' and '.join(parents)}." if parents else "")

    async def _decide(self, name):
        message, usage = await self.brain.think(self.prompt(name), name, self.models.get(name))
        self.money += usage["cost"]
        _append(self._p("calls.jsonl"), {"turn": self.world.turn, "agent": name, "model": self.models.get(name), "time": time.time(),
                                         **usage, "answer": message})
        self.pending[name] = message

    async def _ask(self):
        """Everyone awake decides. Paid answers are kept, and only those without one are asked again."""
        for round_ in range(ROUNDS):
            todo = [n for n in self.world.pos if n not in self.pending and n not in self.world.asleep]
            results = await asyncio.gather(*(self._decide(n) for n in todo), return_exceptions=True)
            faults = [(n, r) for n, r in zip(todo, results) if isinstance(r, BaseException)]
            for _, r in faults:
                if not isinstance(r, AgentError):
                    raise r
            if not faults:
                return
            if self.brain.blocked() or any("limit" in str(r).lower() for _, r in faults):
                break
            await asyncio.sleep(getattr(self.brain, "patience", 5) * round_)
        raise AgentError(f"{len(faults)} of {len(self.world.pos) - len(self.world.asleep)} agents got no answer. "
                         f"{faults[0][0]}: {faults[0][1]}")

    async def step(self):
        """One turn. Those asleep are not asked."""
        if not self.world.pos:
            raise AgentError("Everyone is gone.")
        if not self.pending:
            self._things()
            self.seen = {}
        if len(self.world.asleep) == len(self.world.pos):
            await asyncio.sleep(.3)  # a night when everyone sleeps still takes a moment to watch
        await self._ask()
        turn, answers, world = self.world.turn, self.pending, self.world
        actions = {n: parse_action(m) for n, m in answers.items()}
        lines = {n: history_line(self.now(n), actions[n]) for n in answers}
        before, piles = dict(world.ground), {p: json.dumps(s) for p, s in world.piles.items()}
        results = world.step(actions)
        self.heard = {n: r["heard"] for n, r in results.items() if r["heard"] and not r["gone"]}
        self.saw = {n: r["saw"] for n, r in results.items() if r["saw"] and not r["gone"]}
        for n in world.pos:
            if n not in self.history:  # a newborn starts with nothing and thinks with the model of one of the parents
                self.history[n] = []
                self.models[n] = self.models.get(random.Random(f"model:{world.seed}:{n}").choice(world.parents[n]))
        for n, line in lines.items():
            self.history[n].append(line)
            if "news" in self.seen[n]:
                self.told[n] = self.seen[n]["news"]
            _append(self._p("history", n + ".jsonl"), {"turn": turn, "line": line})
        row = {"turn": turn, "pos": dict(world.pos), "money": self.money, "energy": dict(world.energy), "water": dict(world.water),
               "age": {n: world.age(n) for n in world.pos}, "asleep": sorted(world.asleep),
               "events": [e["text"].format(*e["who"]) for e in world.events],
               "hit": sorted({n for e in world.events if " hit " in e["text"] or " attacked " in e["text"] for n in e["who"][-1:]}),
               "bag": {n: [s and s[:2] for s in world.bag[n]] for n in world.pos}, "hand": {n: world.hand[n] for n in world.pos},
               "animals": [[i, a["kind"], *a["p"]] for i, a in world.animals.items()],
               "changes": [[*p, world.ground.get(p, "dirt")] for p in sorted(before.keys() | world.ground.keys())
                           if before.get(p) != world.ground.get(p)],
               "piles": [[*p, [s[:2] for s in world.piles.get(p, [])]] for p in sorted(piles.keys() | world.piles.keys())
                         if piles.get(p) != (json.dumps(world.piles[p]) if p in world.piles else None)],
               "gone": [n for n in results if results[n]["gone"]], "acts": {
            n: {**actions[n], "ok": results[n]["ok"], "done": results[n]["done"], "heard_by": 0, "saw": results[n]["saw"],
                "thought": answers[n].get("reasoning") or answers[n].get("content") or ""} for n in answers}}
        for n in results:
            for h in results[n]["heard"]:
                row["acts"][h["from"]]["heard_by"] += 1
        self.pending, self.seen = {}, {}
        self.turns.append(row)
        _append(self._p("turns.jsonl"), row)
        self._save_state()

    async def loop(self):
        while True:
            await self.wake.wait()
            if self.money >= self.limit:
                self.pause(f"Money limit of ${self.limit:.2f} reached.")
                continue
            if self.brain.blocked():
                self.pause(self.brain.blocked())
                continue
            try:
                await self.step()
            except AgentError as e:
                self.pause(str(e))
            except Exception as e:  # keep the viewer alive and say what happened
                self.pause(f"{type(e).__name__}: {e}")

    def play(self):
        self.error, self.running = None, True
        self.wake.set()

    def pause(self, error=None):
        self.error, self.running = error, False
        self.wake.clear()

    def snapshot(self, since=0):
        return {"area": self.world.area, "model": self.brain.model, "models": self.models, "status": self.brain.status(),
                "decided": sorted(self.pending), "turn": self.world.turn, "money": self.money, "limit": self.limit,
                "running": self.running, "error": self.error or self.warning,
                "days": {"day": DAY, "night": NIGHT, "see_day": SEE_DAY, "see_night": SEE_NIGHT}, "night": self.world.is_night(),
                "asleep": sorted(self.world.asleep), "stack": STACK, "slots": SLOTS, "start": self.start,
                **({} if since else {"ground": self.start_ground}), "turns": self.turns[since:since + 40]}
