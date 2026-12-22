"""Runs turns and saves everything. A run folder holds:
  meta.json            settings
  turns.jsonl          one line per finished turn: positions, actions, thoughts
  calls.jsonl          one line per paid model call with the whole answer; the money counter is its sum
  history/<name>.jsonl one line per lived turn, exactly as it stands in that person's prompt
"""

import asyncio
import json
import math
import os
import time

from agents import AgentError, build_prompt, history_line, parse_action
from world import DAY, NIGHT, SEE_DAY, SEE_NIGHT, STACK, World

NEWS = "News: from now on you can farm. Ripe plants give seeds when picked, and plant puts them in the ground. The wiki has the details."
RULES = 6  # raise when the tools or rules change: an old conversation can't go on under new ones


def _append(path, *rows):
    with open(path, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _read(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class Sim:
    def __init__(self, brain, folder, size=250, agents=25, seed=1, limit=5.0):
        self.brain, self.folder, self.limit = brain, folder, limit
        self.running, self.error, self.pending = False, None, {}
        self.wake = asyncio.Event()
        self.heard, self.saw = {}, {}  # what reached each person last turn
        meta_path = os.path.join(folder, "meta.json")
        if os.path.exists(meta_path):
            with open(meta_path, encoding="utf-8") as f:
                meta = json.load(f)
            if meta.get("rules", 1) != RULES:
                raise SystemExit(f"That run used version {meta.get('rules', 1)} of the rules: git checkout v{meta.get('rules', 1)}")
            if meta["model"] != brain.model:
                raise SystemExit(f"That run was made with {meta['model']}, not {brain.model}")
            size, agents, seed = meta["size"], meta["agents"], meta["seed"]
            self.world = World(size, agents, seed)
            self.world.farming_from = meta.get("farming_from", math.inf)
            self.turns = _read(self._p("turns.jsonl"))
            self.start, self.start_ground = dict(self.world.pos), self._ground()
            for t in self.turns:  # live through the saved actions again: the world always answers the same
                self._sense(self.world.step(t["acts"]))
            if self.turns and ({n: list(p) for n, p in self.world.pos.items()}, self.world.energy) != (
                    self.turns[-1]["pos"], self.turns[-1]["energy"]):
                raise SystemExit("That run does not match its saved turns, so it can't go on.")
            if "farming_from" not in meta:  # begun before there were seeds: they come now
                self.world.farming_from = meta["farming_from"] = self.world.turn
                with open(meta_path, "w", encoding="utf-8") as f:
                    json.dump(meta, f, ensure_ascii=False, indent=1)
            self.history = {}
            done = len(self.turns)
            for n in self.world.born:
                rows = _read(self._p("history", n + ".jsonl"))
                # Each row belongs to a turn; drop rows of a turn that never finished.
                good = [r for r in rows if r["turn"] <= done]
                if len(good) != len(rows):
                    os.remove(self._p("history", n + ".jsonl"))
                    _append(self._p("history", n + ".jsonl"), *good)
                self.history[n] = [r["line"] for r in good]
        else:
            os.makedirs(self._p("history"), exist_ok=True)
            self.world = World(size, agents, seed)
            self.turns = []
            self.start, self.start_ground = dict(self.world.pos), self._ground()
            self.history = {n: [] for n in self.world.pos}
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump({"rules": RULES, "model": brain.model, "effort": brain.effort, "size": size, "agents": agents,
                           "seed": seed, "farming_from": 1, "start": self.world.pos}, f, ensure_ascii=False, indent=1)
        self.money = sum(c["cost"] for c in _read(self._p("calls.jsonl")))

    def _p(self, *parts):
        return os.path.join(self.folder, *parts)

    def _ground(self):
        return [[x, y, what] for (x, y), what in self.world.ground.items()]

    def _sense(self, results):
        self.heard = {n: r["heard"] for n, r in results.items() if r["heard"] and not r["gone"]}
        self.saw = {n: r["saw"] for n, r in results.items() if r["saw"] and not r["gone"]}

    def now(self, name):
        news = [NEWS] if self.world.turn == self.world.farming_from > 1 else []
        return self.world.observe(name, self.heard.get(name, ()), [*self.saw.get(name, ()), *news])

    def prompt(self, name):
        parents = self.world.parents.get(name)
        return build_prompt(name, self.history[name], self.now(name),
                            f" You are the child of {' and '.join(parents)}." if parents else "")

    async def _decide(self, name):
        message, usage = await self.brain.think(self.prompt(name), name)
        self.money += usage["cost"]
        _append(self._p("calls.jsonl"), {"turn": self.world.turn, "agent": name, "time": time.time(), **usage, "answer": message})
        self.pending[name] = message

    async def step(self):
        """One turn. Those asleep are not asked. If some call fails, the paid answers are kept and only the rest is asked again."""
        if not self.world.pos:
            raise AgentError("Everyone is gone.")
        todo = [n for n in self.world.pos if n not in self.pending and n not in self.world.asleep]
        await asyncio.sleep(0 if todo else .3)  # a night when everyone sleeps still takes a moment to watch
        results = await asyncio.gather(*(self._decide(n) for n in todo), return_exceptions=True)
        faults = [(n, r) for n, r in zip(todo, results) if isinstance(r, BaseException)]
        if faults:
            for _, r in faults:
                if not isinstance(r, AgentError):
                    raise r
            raise AgentError(f"{len(faults)} of {len(self.world.pos) - len(self.world.asleep)} agents got no answer. "
                             f"{faults[0][0]}: {faults[0][1]}")
        turn, answers = self.world.turn, self.pending
        actions = {n: parse_action(m) for n, m in answers.items()}
        lines = {n: history_line(self.now(n), actions[n]) for n in answers}
        before = dict(self.world.ground)
        results, world = self.world.step(actions), self.world
        self._sense(results)
        for n in world.pos:
            self.history.setdefault(n, [])  # a newborn starts with nothing
        for n, line in lines.items():
            self.history[n].append(line)
            _append(self._p("history", n + ".jsonl"), {"turn": turn, "line": line})
        row = {"turn": turn, "pos": dict(self.world.pos), "money": self.money,
               "energy": dict(world.energy), "heard": self.heard,
               "age": {n: world.age(n) for n in world.pos}, "asleep": sorted(world.asleep),
               "events": [e["text"].format(*e["who"]) for e in world.events],
               "hit": sorted({e["who"][1] for e in world.events if " hit " in e["text"]}),
               "bag": {n: dict(b) for n, b in self.world.bag.items()}, "changes": [
                   [*p, self.world.ground.get(p, "dirt")] for p in sorted(before.keys() | self.world.ground.keys())
                   if before.get(p) != self.world.ground.get(p)],
               "gone": [n for n in results if results[n]["gone"]], "acts": {
            n: {**actions[n], "ok": results[n]["ok"], "done": results[n]["done"], "heard_by": 0,
                "thought": answers[n].get("reasoning") or answers[n].get("content") or ""} for n in answers}}
        for n in results:
            for h in results[n]["heard"]:
                row["acts"][h["from"]]["heard_by"] += 1
        self.pending = {}
        self.turns.append(row)
        _append(self._p("turns.jsonl"), row)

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
        return {"size": self.world.size, "model": self.brain.model, "status": self.brain.status(),
                "decided": sorted(self.pending), "turn": self.world.turn,
                "money": self.money, "limit": self.limit, "running": self.running, "error": self.error,
                "days": {"day": DAY, "night": NIGHT, "see_day": SEE_DAY, "see_night": SEE_NIGHT}, "night": self.world.is_night(), "asleep": sorted(self.world.asleep), "stack": STACK, "start": self.start,
                **({} if since else {"ground": self.start_ground}), "turns": self.turns[since:since + 200]}
