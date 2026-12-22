"""The world itself: positions, simultaneous moves, sight and hearing. No LLM, no I/O."""

import math
import random

DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
SPEECH_M = {"whisper": 1, "say": 5, "shout": 10}  # how far each carries, in meters
MAX_ENERGY = 100  # also what everyone starts with
FOOD_ENERGY = 20
ENERGY = {"move": 2, "eat": 1, "wait": .5, "whisper": 1, "say": 1, "shout": 1.5}
CLUSTERS, CLUSTER_SQUARES = 10, 25  # fewer clusters on a very small map
NAMES = ["Anna", "Erik", "Maja", "Oskar", "Lina", "Hugo", "Sara", "Viktor", "Elsa", "Nils",
         "Ida", "Johan", "Freja", "Gustav", "Klara", "Axel", "Tove", "Björn", "Wilma", "Simon",
         "Dagny", "Ylva", "Pontus", "Zelda", "Urban"]


def make_names(n):
    return [NAMES[i] if i < len(NAMES) else f"{NAMES[i % len(NAMES)]}{i // len(NAMES) + 1}"
            for i in range(n)]


class World:
    def __init__(self, size=50, agents=25, seed=1):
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
        self.energy = {n: MAX_ENERGY for n in names}
        self.squares = self._grow(random.Random(f"food:{seed}"))

    def _grow(self, rng):
        """Food squares in round, slightly ragged clusters. They never grow back."""
        taken, out = set(self.pos.values()), set()
        for _ in range(max(1, min(CLUSTERS, self.size ** 2 // 250))):
            cx, cy = rng.randrange(self.size), rng.randrange(self.size)
            near = [(x, y) for x in range(cx - 5, cx + 6) for y in range(cy - 5, cy + 6)
                    if self.inside((x, y)) and (x, y) not in taken and (x, y) not in out]
            near.sort(key=lambda p: math.dist(p, (cx, cy)) + rng.random() * 2)
            out.update(near[:CLUSTER_SQUARES])
        return out

    def inside(self, p):
        return 0 <= p[0] < self.size and 0 <= p[1] < self.size

    def step(self, actions):
        """Resolve one turn. actions: name -> {"body": {"tool": "move"|"eat"|"wait", ...},
        "voice": {"tool": "whisper"|"say"|"shout", "text": ...} or None}.
        Returns name -> {"ok", "heard", "ate", "gone"}. Everything happens at once: speech carries
        from where people stood when the turn began. Whoever reaches 0 energy is removed."""
        start = dict(self.pos)
        rng = random.Random(f"{self.seed}:{self.turn}")
        moving = {}
        for name, a in actions.items():
            if a["body"]["tool"] == "move":
                dx, dy = DIRECTIONS[a["body"]["direction"]]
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
        said = [(n, a["voice"]["tool"], a["voice"]["text"]) for n, a in sorted(actions.items()) if a.get("voice")]
        out = {}
        for name in list(self.pos):
            a = actions.get(name) or {"body": {"tool": "wait"}, "voice": None}
            body = a["body"]["tool"]
            ate = body == "eat" and self.pos[name] in self.squares
            ok = name in moving if body == "move" else ate if body == "eat" else True
            heard = [{"from": s, "how": how, "text": t} for s, how, t in said
                     if s != name and self.carries(how, start[s], start[name])]
            left = self.energy[name] - ENERGY[body] - (ENERGY[a["voice"]["tool"]] if a.get("voice") else 0)
            if ate:
                self.squares.discard(self.pos[name])
                left += FOOD_ENERGY
            self.energy[name] = min(MAX_ENERGY, max(0, left))
            out[name] = {"ok": ok, "heard": heard, "ate": ate, "gone": self.energy[name] == 0}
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

    def observe(self, name, heard=()):
        """What one person gets to see: the squares around them, with coordinates."""
        x, y = self.pos[name]
        at, grid = {p: n for n, p in self.pos.items()}, []
        for p in ((x + dx, y + dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1)):
            square = {"x": p[0], "y": p[1],
                      "ground": "edge" if not self.inside(p) else "food" if p in self.squares else "dirt"}
            if p in at:
                square["person"] = at[p]
            grid.append(square)
        energy = self.energy[name]
        return {"turn": self.turn, "energy": int(energy) if energy == int(energy) else energy,
                "max_energy": MAX_ENERGY, "position": {"x": x, "y": y}, "grid": grid, "heard": list(heard)}
