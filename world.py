"""The world itself: positions, simultaneous moves, sight and hearing. No LLM, no I/O."""

import math
import random

DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
REACH = {"here": (0, 0), **DIRECTIONS}
SPEECH_M = {"whisper": 1, "say": 10, "shout": 30}  # how far each carries, in meters
SEE_PEOPLE_M, SEE_GROUND_M = 30, 10  # how far people, and food and stone, are visible; stone blocks the view
MAX_ENERGY = 100  # also what everyone starts with
FOOD_ENERGY = 20
SLOTS, STACK = 5, 10  # each slot holds a stack of one kind
ENERGY = {"move": 2, "pick_up": 1, "break": 5, "eat": 1, "place": 2, "give": 1, "wait": .5,
          "whisper": 0, "say": 0, "shout": 0}
START_AREA = 100  # everyone starts inside this many meters around the middle
# How much lies on every 100 x 100 meters
FOOD_CLUSTERS, FOOD_ALONE, STONE_RIDGES, STONE_CLUSTERS, STONE_ALONE = 5, 40, 7, 3, 60


NAMES = ["Anna", "Erik", "Maja", "Oskar", "Lina", "Hugo", "Sara", "Viktor", "Elsa", "Nils",
         "Ida", "Johan", "Freja", "Gustav", "Klara", "Axel", "Tove", "Björn", "Wilma", "Simon",
         "Dagny", "Ylva", "Pontus", "Zelda", "Urban"]


def make_names(n):
    return [NAMES[i] if i < len(NAMES) else f"{NAMES[i % len(NAMES)]}{i // len(NAMES) + 1}"
            for i in range(n)]


class World:
    def __init__(self, size=250, agents=25, seed=1):
        self.size, self.seed, self.turn = size, seed, 1
        self.pos = {}
        names = make_names(agents)
        # Spread out: one person per cell of a coarse grid, at a random spot inside its cell.
        side = math.ceil(math.sqrt(agents))
        area = min(size, max(START_AREA, side))
        cell, edge = area / side, (size - area) // 2
        if cell < 1:
            raise ValueError("more agents than the world has room for")
        rng = random.Random(seed)
        cells = [(cx, cy) for cy in range(side) for cx in range(side)]
        rng.shuffle(cells)
        for name, (cx, cy) in zip(names, cells):
            x0, x1 = math.ceil(cx * cell), math.ceil((cx + 1) * cell) - 1
            y0, y1 = math.ceil(cy * cell), math.ceil((cy + 1) * cell) - 1
            self.pos[name] = (edge + rng.randint(x0, x1), edge + rng.randint(y0, y1))
        self.energy = {n: MAX_ENERGY for n in names}
        self.bag = {n: {"food": 0, "stone": 0} for n in names}
        self.ground = {}  # (x, y) -> "food" or "stone"; everything else is dirt
        self._scatter(random.Random(f"ground:{seed}"))

    def _scatter(self, rng):
        people = set(self.pos.values())

        def put(p, what):
            if self.inside(p) and p not in people:
                self.ground.setdefault(p, what)

        def spot():
            return rng.randrange(self.size), rng.randrange(self.size)

        def cluster(what, count):
            cx, cy = spot()
            near = [(x, y) for x in range(cx - 4, cx + 5) for y in range(cy - 4, cy + 5)]
            near.sort(key=lambda p: math.dist(p, (cx, cy)) + rng.random() * 2)
            for p in near[:count]:
                put(p, what)

        def times(per_area):
            return range(max(1, round(per_area * self.size ** 2 / 10000)))

        for _ in times(FOOD_CLUSTERS):
            cluster("food", rng.randint(8, 22))
        for _ in times(FOOD_ALONE):
            put(spot(), "food")
        for _ in times(STONE_RIDGES):  # a winding wall with openings
            (x, y), way = spot(), rng.random() * math.tau
            for i in range(rng.randint(15, 45)):
                if i % 12 < 10:
                    put((round(x), round(y)), "stone")
                    put((round(x) + 1, round(y)), "stone")
                way += rng.uniform(-.3, .3)
                x, y = x + math.cos(way), y + math.sin(way)
        for _ in times(STONE_CLUSTERS):
            cluster("stone", rng.randint(6, 20))
        for _ in times(STONE_ALONE):
            put(spot(), "stone")

    def inside(self, p):
        return 0 <= p[0] < self.size and 0 <= p[1] < self.size

    def has_room(self, name, item):
        bag = {**self.bag[name], item: self.bag[name][item] + 1}
        return sum(math.ceil(count / STACK) for count in bag.values()) <= SLOTS

    def step(self, actions):
        """Resolve one turn. actions: name -> {"body": {"tool": ..., "direction"?, "item"?},
        "voice": {"tool": "whisper"|"say"|"shout", "text": ...} or None}.
        Returns name -> {"ok", "heard", "gone"}. Everything happens at once, resolved in this order:
        speech (from where people stood), picking up and breaking, eating, giving, moving, placing.
        When several want the same thing, one of them gets it at random. A failed action costs the same.
        Whoever reaches 0 energy is removed, with what they carried."""
        start, at = dict(self.pos), {p: n for n, p in self.pos.items()}
        rng = random.Random(f"{self.seed}:{self.turn}")
        order = sorted(self.pos)
        rng.shuffle(order)
        idle = {"body": {"tool": "wait"}, "voice": None}
        acts = {n: actions.get(n) or idle for n in order}
        ok = dict.fromkeys(order, False)
        stones = {p for p, what in self.ground.items() if what == "stone"}  # what blocks this turn

        def target(n):
            dx, dy = REACH[acts[n]["body"]["direction"]]
            return start[n][0] + dx, start[n][1] + dy

        def using(*tools):
            return [n for n in order if acts[n]["body"]["tool"] in tools]

        for n in using("wait"):
            ok[n] = True
        for n in using("pick_up", "break"):
            what = "food" if acts[n]["body"]["tool"] == "pick_up" else "stone"
            if self.ground.get(target(n)) == what and self.has_room(n, what):
                del self.ground[target(n)]
                self.bag[n][what] += 1
                ok[n] = True
        for n in using("eat"):
            if self.bag[n]["food"]:
                self.bag[n]["food"] -= 1
                ok[n] = True
        for n in using("give"):
            to, item = at.get(target(n)), acts[n]["body"]["item"]
            if to and self.bag[n][item] and self.has_room(to, item):
                self.bag[n][item] -= 1
                self.bag[to][item] += 1
                ok[n] = True
        for n in self._move({n: target(n) for n in using("move")}, start, at, stones):
            ok[n] = True
        standing = set(self.pos.values())
        for n in using("place"):
            p = target(n)
            if self.bag[n]["stone"] and self.inside(p) and p not in self.ground and p not in standing:
                self.bag[n]["stone"] -= 1
                self.ground[p] = "stone"
                ok[n] = True

        said = [(n, acts[n]["voice"]["tool"], acts[n]["voice"]["text"]) for n in sorted(order) if acts[n].get("voice")]
        out = {}
        for n in order:
            body, voice = acts[n]["body"]["tool"], acts[n].get("voice")
            left = self.energy[n] - ENERGY[body] - (ENERGY[voice["tool"]] if voice else 0)
            if body == "eat" and ok[n]:
                left += FOOD_ENERGY
            self.energy[n] = min(MAX_ENERGY, max(0, left))
            out[n] = {"ok": ok[n], "gone": self.energy[n] == 0, "heard": [
                {"from": s, "how": how, "text": t} for s, how, t in said
                if s != n and self.carries(how, start[s], start[n])]}
        for n, r in out.items():
            if r["gone"]:
                del self.pos[n]
        self.turn += 1
        return out

    def _move(self, moving, start, at, stones):
        """Moves everyone who can move and returns them. moving is in random order: the first one
        to want a square wins it."""
        first = {}
        for n, p in moving.items():
            if self.inside(p) and p not in stones:
                first.setdefault(p, n)
        moving = {n: p for p, n in first.items()}
        for n in list(moving):  # two people can't walk through each other
            other = at.get(moving.get(n))
            if other in moving and moving[other] == start[n]:
                del moving[n], moving[other]
        changed = True
        while changed:  # a square is free only if whoever stands there really leaves
            changed = False
            for n in list(moving):
                other = at.get(moving[n])
                if other is not None and other not in moving:
                    del moving[n]
                    changed = True
        self.pos.update(moving)
        return moving

    @staticmethod
    def carries(how, a, b):
        if how == "whisper":  # the eight squares around you
            return max(abs(a[0] - b[0]), abs(a[1] - b[1])) <= 1
        return math.dist(a, b) <= SPEECH_M[how]

    def visible(self, a, b):
        """True when no stone lies on the straight line between a and b. The same in both directions."""
        (x0, y0), (x1, y1) = sorted((a, b))
        steps = max(abs(x1 - x0), abs(y1 - y0))
        return all(self.ground.get((math.floor(x0 + (x1 - x0) * i / steps + .5),
                                    math.floor(y0 + (y1 - y0) * i / steps + .5))) != "stone" for i in range(1, steps))

    def observe(self, name, heard=()):
        """What one person gets to see: people, food and stone in view, nearest first."""
        me = x, y = self.pos[name]
        people = sorted((math.dist(me, p), n, p) for n, p in self.pos.items()
                        if n != name and math.dist(me, p) <= SEE_PEOPLE_M and self.visible(me, p))
        r, ground = SEE_GROUND_M, {"food": [], "stone": []}
        for p in sorted(((x + dx, y + dy) for dy in range(-r, r + 1) for dx in range(-r, r + 1)
                         if math.hypot(dx, dy) <= r), key=lambda p: (math.dist(me, p), p)):
            if p in self.ground and self.visible(me, p):
                ground[self.ground[p]].append(list(p))
        last = self.size - 1
        ends = [f"{axis}={end}" for axis, c in (("x", x), ("y", y)) for end in (0, last) if abs(c - end) <= r]
        energy = self.energy[name]
        return {"turn": self.turn, "energy": int(energy) if energy == int(energy) else energy,
                "max_energy": MAX_ENERGY, "position": {"x": x, "y": y}, "inventory": dict(self.bag[name]),
                "you_see": {"people": [{"name": n, "x": p[0], "y": p[1]} for _, n, p in people],
                            "food": ground["food"], "stone": ground["stone"],
                            **({"world_ends_at": ends} if ends else {})}, "heard": list(heard)}
