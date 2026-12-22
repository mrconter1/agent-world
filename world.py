"""The world itself: positions, simultaneous moves, sight and hearing. No LLM, no I/O."""

import math
import random

DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
SPEECH_M = {"whisper": 1, "say": 10, "shout": 30}  # how far each carries, in meters
START_FOOD = 100
FOOD_VALUE = 20  # what one food square gives
COST = {"move": 2, "shout": 2}  # everything else, a blocked move included, costs 1
CLUSTERS, CLUSTER_SQUARES = 10, 25  # on a 100 x 100 world; fewer clusters on a smaller one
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
        self.food = {n: START_FOOD for n in names}
        self.squares = self._grow(random.Random(f"food:{seed}"))

    def _grow(self, rng):
        """Food squares in round, slightly ragged clusters. They never grow back."""
        taken, out = set(self.pos.values()), set()
        for _ in range(max(1, round(CLUSTERS * self.size ** 2 / 10000))):
            cx, cy = rng.randrange(self.size), rng.randrange(self.size)
            near = [(x, y) for x in range(cx - 5, cx + 6) for y in range(cy - 5, cy + 6)
                    if self.inside((x, y)) and (x, y) not in taken and (x, y) not in out]
            near.sort(key=lambda p: math.dist(p, (cx, cy)) + rng.random() * 2)
            out.update(near[:CLUSTER_SQUARES])
        return out

    def inside(self, p):
        return 0 <= p[0] < self.size and 0 <= p[1] < self.size

    def step(self, actions):
        """Resolve one turn. actions: name -> {"tool": "move"|"whisper"|"say"|"shout"|"wait"|None, ...}.
        Returns name -> {"ok", "heard", "ate", "gone"}. Everything happens at once: speech
        carries from where people stood when the turn began. Whoever reaches 0 food is removed."""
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
        said = [(n, a["tool"], a["text"]) for n, a in sorted(actions.items()) if a.get("tool") in SPEECH_M]
        out = {}
        for name in list(self.pos):
            a = actions.get(name, {})
            ok = name in moving if a.get("tool") == "move" else a.get("tool") is not None
            heard = [{"from": s, "how": how, "text": t} for s, how, t in said
                     if s != name and self.carries(how, start[s], start[name])]
            ate = self.pos[name] in self.squares
            self.squares.discard(self.pos[name])
            cost = COST.get(a.get("tool"), 1) if ok else 1
            self.food[name] = max(0, self.food[name] - cost + (FOOD_VALUE if ate else 0))
            gone = self.food[name] == 0
            out[name] = {"ok": ok, "heard": heard, "ate": ate, "gone": gone}
        for name, r in out.items():
            if r["gone"]:
                del self.pos[name]
        self.turn += 1
        return out

    @staticmethod
    def carries(how, a, b):
        if how == "whisper":  # the eight squares around you
            return max(abs(a[0] - b[0]), abs(a[1] - b[1])) <= 1
        return math.dist(a, b) <= SPEECH_M[how]

    def observe(self, name, result=None):
        """What one agent gets to see. `ok` is left out on the first turn."""
        x, y = self.pos[name]
        at = {p: n for n, p in self.pos.items()}
        grid = [[at.get((x + dx, y + dy)) or ("food" if (x + dx, y + dy) in self.squares else "dirt") if self.inside((x + dx, y + dy)) else "edge"
                 for dx in (-1, 0, 1)] for dy in (-1, 0, 1)]
        obs = {"turn": self.turn}
        if result is not None:
            obs["ok"] = result["ok"]
        obs.update(food=self.food[name], position={"x": x, "y": y}, grid=grid, heard=result["heard"] if result else [])
        return obs
