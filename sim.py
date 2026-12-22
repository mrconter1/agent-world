"""Runs turns and saves everything. A run folder holds:
  meta.json            settings
  turns.jsonl          one line per finished turn: positions, actions, thoughts
  calls.jsonl          one line per paid model call; the money counter is its sum
  history/<name>.jsonl the agent's exact conversation, append-only
"""

import asyncio
import json
import os
import time

from agents import AgentError, first_messages, next_messages, parse_action
from world import World

RULES = 2  # raise when the tools or rules change: an old conversation can't go on under new ones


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
    def __init__(self, brain, folder, size=100, agents=25, seed=1, limit=5.0):
        self.brain, self.folder, self.limit = brain, folder, limit
        self.running, self.error, self.pending = False, None, {}
        self.wake = asyncio.Event()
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
            self.turns = _read(self._p("turns.jsonl"))
            self.history = {}
            done = len(self.turns)
            for n in list(self.world.pos):
                rows = _read(self._p("history", n + ".jsonl"))
                # Each row belongs to a turn; drop rows of a turn that never finished.
                good = [r for r in rows if r["turn"] <= done]
                if len(good) != len(rows):
                    os.remove(self._p("history", n + ".jsonl"))
                    _append(self._p("history", n + ".jsonl"), *good)
                self.history[n] = [r["message"] for r in good]
            if self.turns:
                self.world.pos = {n: tuple(p) for n, p in self.turns[-1]["pos"].items()}
                self.world.turn = done + 1
                self.world.food.update(self.turns[-1]["food"])
                self.world.squares -= {tuple(p) for t in self.turns for p in t["eaten"]}
        else:
            os.makedirs(self._p("history"), exist_ok=True)
            self.world = World(size, agents, seed)
            self.turns = []
            self.history = {n: first_messages(n, self.world.observe(n)) for n in self.world.pos}
            for n, ms in self.history.items():
                _append(self._p("history", n + ".jsonl"), *({"turn": 0, "message": m} for m in ms))
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump({"rules": RULES, "model": brain.model, "effort": brain.effort, "size": size, "agents": agents,
                           "seed": seed, "start": self.world.pos}, f, ensure_ascii=False, indent=1)
        fresh = World(size, agents, seed)
        self.start, self.start_squares = dict(fresh.pos), sorted(fresh.squares)
        self.money = sum(c["cost"] for c in _read(self._p("calls.jsonl")))

    def _p(self, *parts):
        return os.path.join(self.folder, *parts)

    async def _decide(self, name):
        message, usage = await self.brain.think(self.history[name], name)
        self.money += usage["cost"]
        _append(self._p("calls.jsonl"), {"turn": self.world.turn, "agent": name, "time": time.time(), **usage})
        self.pending[name] = message

    async def step(self):
        """One turn. If some call fails, the paid answers are kept and only the rest is asked again."""
        if not self.world.pos:
            raise AgentError("Everyone is gone.")
        todo = [n for n in self.world.pos if n not in self.pending]
        results = await asyncio.gather(*(self._decide(n) for n in todo), return_exceptions=True)
        faults = [(n, r) for n, r in zip(todo, results) if isinstance(r, BaseException)]
        if faults:
            for _, r in faults:
                if not isinstance(r, AgentError):
                    raise r
            raise AgentError(f"{len(faults)} of {len(self.world.pos)} agents got no answer. "
                             f"{faults[0][0]}: {faults[0][1]}")
        turn, answers = self.world.turn, self.pending
        actions = {n: parse_action(m) for n, m in answers.items()}
        before = set(self.world.squares)
        results = self.world.step(actions)
        for n, m in answers.items():
            obs = ({"turn": self.world.turn, "food": 0} if results[n]["gone"]
                   else self.world.observe(n, results[n]))
            new = next_messages(m, obs)
            self.history[n] += new
            _append(self._p("history", n + ".jsonl"), *({"turn": turn, "message": x} for x in new))
        row = {"turn": turn, "pos": dict(self.world.pos), "money": self.money,
               "food": dict(self.world.food), "eaten": sorted(before - self.world.squares),
               "gone": [n for n in results if results[n]["gone"]], "acts": {
            n: {**actions[n], "ok": results[n]["ok"], "ate": results[n]["ate"], "heard_by": 0,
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
                "start": self.start, "squares": self.start_squares, "turns": self.turns[since:since + 200]}
