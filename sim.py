"""Runs turns and saves everything. A run folder holds:
  meta.json            settings
  turns.jsonl          one line per finished turn: positions, actions, thoughts
  calls.jsonl          one line per paid model call; the money counter is its sum
  history/<name>.jsonl one line per lived turn, exactly as it stands in that person's prompt
"""

import asyncio
import json
import os
import time

from agents import AgentError, build_prompt, history_line, parse_action
from world import World, SEE_GROUND_M, STACK

RULES = 5  # raise when the tools or rules change: an old conversation can't go on under new ones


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
        self.wake, self.heard = asyncio.Event(), {}  # heard: what reached each person last turn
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
                self.history[n] = [r["line"] for r in good]
            if self.turns:
                self.world.pos = {n: tuple(p) for n, p in self.turns[-1]["pos"].items()}
                self.world.turn = done + 1
                self.world.energy.update(self.turns[-1]["energy"])
                self.heard = self.turns[-1]["heard"]
                self.world.bag.update(self.turns[-1]["bag"])
                for t in self.turns:
                    for x, y, what in t["changes"]:
                        self.world.ground.pop((x, y), None)
                        if what != "dirt":
                            self.world.ground[x, y] = what
        else:
            os.makedirs(self._p("history"), exist_ok=True)
            self.world = World(size, agents, seed)
            self.turns = []
            self.history = {n: [] for n in self.world.pos}
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump({"rules": RULES, "model": brain.model, "effort": brain.effort, "size": size, "agents": agents,
                           "seed": seed, "start": self.world.pos}, f, ensure_ascii=False, indent=1)
        fresh = World(size, agents, seed)
        self.start = dict(fresh.pos)
        self.start_ground = [[x, y, what] for (x, y), what in fresh.ground.items()]
        self.money = sum(c["cost"] for c in _read(self._p("calls.jsonl")))

    def _p(self, *parts):
        return os.path.join(self.folder, *parts)

    def now(self, name):
        return self.world.observe(name, self.heard.get(name, ()))

    async def _decide(self, name):
        message, usage = await self.brain.think(build_prompt(name, self.history[name], self.now(name)), name)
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
        lines = {n: history_line(self.now(n), actions[n]) for n in answers}
        before = dict(self.world.ground)
        results = self.world.step(actions)
        self.heard = {n: r["heard"] for n, r in results.items() if r["heard"] and not r["gone"]}
        for n, line in lines.items():
            self.history[n].append(line)
            _append(self._p("history", n + ".jsonl"), {"turn": turn, "line": line})
        row = {"turn": turn, "pos": dict(self.world.pos), "money": self.money,
               "energy": dict(self.world.energy), "heard": self.heard,
               "bag": {n: dict(b) for n, b in self.world.bag.items()}, "changes": [
                   [*p, self.world.ground.get(p, "dirt")] for p in sorted(before.keys() | self.world.ground.keys())
                   if before.get(p) != self.world.ground.get(p)],
               "gone": [n for n in results if results[n]["gone"]], "acts": {
            n: {**actions[n], "ok": results[n]["ok"], "heard_by": 0,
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
                "sight": SEE_GROUND_M, "stack": STACK, "start": self.start, **({} if since else {"ground": self.start_ground}), "turns": self.turns[since:since + 200]}
