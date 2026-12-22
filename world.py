"""The world itself: positions, simultaneous moves, sight and hearing. No LLM, no I/O."""

import math
import random

DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
HEARING_M = 10
NAMES = ["Anna", "Erik", "Maja", "Oskar", "Lina", "Hugo", "Sara", "Viktor", "Elsa", "Nils",
         "Ida", "Johan", "Freja", "Gustav", "Klara", "Axel", "Tove", "Björn", "Wilma", "Simon",
         "Dagny", "Ylva", "Pontus", "Zelda", "Urban"]


def make_names(n):
    return [NAMES[i] if i < len(NAMES) else f"{NAMES[i % len(NAMES)]}{i // len(NAMES) + 1}"
            for i in range(n)]


class World:
    def __init__(self, size=100, agents=25, seed=1):
        self.size, self.seed, self.turn = size, seed, 1
        self.pos = {}
        names = make_names(agents)
        # Spread out: one agent per cell of a coarse grid, at a random spot inside its cell.
        side = math.ceil(math.sqrt(agents))
        cell = size / side
        if cell < 1:
            raise ValueError("more agents than the world has room for")
        rng = random.Random(seed)
        cells = [(cx, cy) for cy in range(side) for cx in range(side)]
        rng.shuffle(cells)
        for name, (cx, cy) in zip(names, cells):
            x0, x1 = math.ceil(cx * cell), math.ceil((cx + 1) * cell) - 1
            y0, y1 = math.ceil(cy * cell), math.ceil((cy + 1) * cell) - 1
            self.pos[name] = (rng.randint(x0, x1), rng.randint(y0, y1))

    def inside(self, p):
        return 0 <= p[0] < self.size and 0 <= p[1] < self.size

    def step(self, actions):
        """Resolve one turn. actions: name -> {"tool": "move"|"say"|None, ...}.
        Returns name -> {"ok": bool, "heard": [...]}. Everything happens at once:
        speech carries from where people stood when the turn began."""
        start = dict(self.pos)
        rng = random.Random(f"{self.seed}:{self.turn}")
        moving = {}
        for name, a in actions.items():
            if a.get("tool") == "move":
                dx, dy = DIRECTIONS[a["direction"]]
                target = (start[name][0] + dx, start[name][1] + dy)
                if self.inside(target):
                    moving[name] = target
        # Two or more onto one square: one of them wins at random.
        wanted = {}
        for name in sorted(moving):
            wanted.setdefault(moving[name], []).append(name)
        for names in wanted.values():
            if len(names) > 1:
                winner = rng.choice(names)
                for n in names:
                    if n != winner:
                        del moving[n]
        at = {p: n for n, p in start.items()}
        # Two people can't walk through each other.
        for n in list(moving):
            other = at.get(moving.get(n))
            if other in moving and moving[other] == start[n]:
                del moving[n], moving[other]
        # A square is free only if whoever stands there really leaves.
        changed = True
        while changed:
            changed = False
            for n in list(moving):
                other = at.get(moving[n])
                if other is not None and other not in moving:
                    del moving[n]
                    changed = True
        self.pos.update(moving)
        said = [(n, a["text"]) for n, a in sorted(actions.items()) if a.get("tool") == "say"]
        out = {}
        for name in self.pos:
            a = actions.get(name, {})
            ok = name in moving if a.get("tool") == "move" else a.get("tool") == "say"
            heard = [{"from": s, "text": t} for s, t in said
                     if s != name and math.dist(start[s], start[name]) <= HEARING_M]
            out[name] = {"ok": ok, "heard": heard}
        self.turn += 1
        return out

    def observe(self, name, result=None):
        """What one agent gets to see. `ok` is left out on the first turn."""
        x, y = self.pos[name]
        at = {p: n for n, p in self.pos.items()}
        grid = [[at.get((x + dx, y + dy), "dirt") if self.inside((x + dx, y + dy)) else "edge"
                 for dx in (-1, 0, 1)] for dy in (-1, 0, 1)]
        obs = {"turn": self.turn}
        if result is not None:
            obs["ok"] = result["ok"]
        obs.update(position={"x": x, "y": y}, grid=grid, heard=result["heard"] if result else [])
        return obs
