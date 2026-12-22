"""The world itself. No LLM, no I/O. The same seed and the same actions always give the same world."""

import math
import random

DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
REACH = {"here": (0, 0), **DIRECTIONS}
SPEECH_M = {"whisper": 1, "say": 10, "shout": 30}  # how far each carries, in meters
SEE_DAY, SEE_NIGHT = (30, 10), (5, 2)  # how far people, and food and stone, are visible; stone blocks the view
DAY, NIGHT = 80, 20  # turns
MAX_ENERGY = 100  # also what everyone starts with
FOOD = {"small_food": 5, "half_grown_food": 10, "ripe_food": 20}  # energy when eaten; unripe only before farming
ITEMS = ["ripe_food", "seed", "stone"]  # what can be carried
HARVEST_FOOD = 2  # a picked ripe plant gives this many ripe_food
HARVEST_SEEDS = (1, 2)  # a picked ripe plant gives one of these numbers of seeds; an unripe one gives nothing at all
HALF_GROWN_AT, RIPE_AT = 30, 60  # a plant's age in turns
SEED_EVERY, SEEDS, SEED_M = 40, 3, 2  # a ripe plant's seeds; it withers with the last one
TAKES_ROOT = .5  # the share of seeds that can grow at all; without it food would cover the world
SLOTS, STACK = 5, 10  # each slot holds a stack of one kind
ENERGY = {"move": 2, "pick_up": 1, "break": 5, "eat": 1, "place": 2, "plant": 2, "give": 1, "trade": 1, "hit": 4,
          "have_child": 25, "sleep": 0, "wait": 1, "whisper": 0, "say": 0, "shout": 0}
HIT_DAMAGE = 15
SLEEP_GIVES = 1  # per turn
OFFER_TURNS = 3  # how many turns later an offer can still be accepted
CHILD_ENERGY, PARENT_NEEDS, MAX_PEOPLE = 50, 50, 50
MAX_AGE, START_AGES = 250, 100  # the first people start at different ages, from 0 to this
START_AREA = 100  # everyone starts inside this many meters around the middle
# How much lies on every 100 x 100 meters
FOOD_CLUSTERS, FOOD_ALONE, STONE_RIDGES, STONE_CLUSTERS, STONE_ALONE = 2.5, 20, 7, 3, 60


NAMES = ["Anna", "Erik", "Maja", "Oskar", "Lina", "Hugo", "Sara", "Viktor", "Elsa", "Nils",
         "Ida", "Johan", "Freja", "Gustav", "Klara", "Axel", "Tove", "Björn", "Wilma", "Simon",
         "Dagny", "Ylva", "Pontus", "Zelda", "Urban",
         "Alva", "Birk", "Cornelia", "Didrik", "Ebba", "Folke", "Greta", "Harald", "Iris", "Jonas",
         "Kerstin", "Loke", "Märta", "Noel", "Olivia", "Per", "Rut", "Sixten", "Tilde", "Ulf",
         "Vera", "William", "Agnes", "Bertil", "Cecilia", "David", "Edith", "Fabian", "Gunilla", "Henrik",
         "Inga", "Jakob", "Karin", "Ludvig", "Moa", "Nora", "Otto", "Petra", "Ragnar", "Signe",
         "Ture", "Una", "Vide", "Astrid", "Bo"]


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
        self.bag = {n: dict.fromkeys(ITEMS, 0) for n in names}
        ages = [round(i * START_AGES / max(1, agents - 1)) for i in range(agents)]
        rng.shuffle(ages)
        self.born = {n: 1 - age for n, age in zip(names, ages)}  # the turn they were born
        self.parents, self.offers, self.asleep, self.named = {}, {}, set(), agents
        self.farming_from = 1  # the turn when seeds and planting came; a world that began without them gets them later
        self.ground = {}  # (x, y) -> a plant or a thing; everything else is dirt
        self.plants = {}  # (x, y) -> the turn it sprouted, for food that is still growing there
        self._scatter(random.Random(f"ground:{seed}"))

    def _scatter(self, rng):
        people = set(self.pos.values())

        def put(p, what):
            if self.inside(p) and p not in people:
                self.ground.setdefault(p, what)
                if self.ground[p] == "food":
                    self.plants[p] = 1 - rng.randrange(RIPE_AT + SEED_EVERY * SEEDS)
                    self.ground[p] = self._stage(p)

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

    def _stage(self, p):
        age = self.turn - self.plants[p]
        return "ripe_food" if age >= RIPE_AT else "half_grown_food" if age >= HALF_GROWN_AT else "small_food"

    def is_night(self):
        return (self.turn - 1) % (DAY + NIGHT) >= DAY

    def sight(self):
        return SEE_NIGHT if self.is_night() else SEE_DAY

    def age(self, name):
        return self.turn - self.born[name]

    @staticmethod
    def fits(bag):
        return sum(math.ceil(count / STACK) for count in bag.values()) <= SLOTS

    def _swap(self, a, b, gives, gets):
        """a hands over gives and receives gets, each (item, amount) or None. All or nothing."""
        x, y = dict(self.bag[a]), dict(self.bag[b])
        for part, giver, taker in ((gives, x, y), (gets, y, x)):
            if part:
                giver[part[0]] -= part[1]
                taker[part[0]] += part[1]
        if min(*x.values(), *y.values()) < 0 or not self.fits(x) or not self.fits(y):
            return False
        self.bag[a], self.bag[b] = x, y
        return True

    def step(self, actions):
        """Resolve one turn. actions: name -> {"body": {"tool": ..., other input}, "voice": {"tool", "text"} or None}.
        Those asleep need no action. Returns name -> {"ok", "done", "heard", "saw", "gone"}, where done means that
        an offer was accepted, and keeps this turn's events in self.events.
        Everything happens at once, resolved in this order: speech (from where people stood), picking up and
        breaking, eating, giving, trading, moving, having children, placing and planting, hitting, energy and death, plants.
        When several want the same thing, one of them gets it at random. A failed action costs the same."""
        start, at, before = dict(self.pos), {p: n for n, p in self.pos.items()}, dict(self.ground)
        rng = random.Random(f"{self.seed}:{self.turn}")
        order = sorted(self.pos)
        rng.shuffle(order)
        idle, sleep = {"body": {"tool": "wait"}, "voice": None}, {"body": {"tool": "sleep"}, "voice": None}
        farming, seeds = self.turn >= self.farming_from, random.Random(f"seeds:{self.seed}:{self.turn}")
        slept = set(self.asleep)
        acts = {n: sleep if n in slept else actions.get(n) or idle for n in order}
        ok, done = dict.fromkeys(order, False), dict.fromkeys(order, False)
        cost = {n: ENERGY[acts[n]["body"]["tool"]] for n in order}
        stones = {p for p, what in self.ground.items() if what == "stone"}  # what blocks this turn
        night, (far, _) = self.is_night(), self.sight()
        self.events = []  # {"text": with {0} and {1} for the people in who, "who", "at"}

        def target(n):
            dx, dy = REACH[acts[n]["body"]["direction"]]
            return start[n][0] + dx, start[n][1] + dy

        def using(*tools):
            return [n for n in order if acts[n]["body"]["tool"] in tools]

        def event(text, *who, at=None):
            self.events.append({"text": text, "who": list(who), "at": [at] if at else [start[n] for n in who]})

        def accepts(n, to, offer):
            """True if to has offered n the same thing. Otherwise n's offer is left standing."""
            theirs = self.offers.get(to)
            if theirs and theirs["to"] == n and theirs["kind"] == offer["kind"] and \
                    self.turn - theirs["turn"] <= OFFER_TURNS and theirs["gives"] == offer["gets"] and \
                    theirs["gets"] == offer["gives"]:
                return True
            self.offers[n] = {**offer, "to": to, "turn": self.turn}
            return False

        for n in using("wait"):
            ok[n] = True
        for n in using("sleep"):
            ok[n] = night
            if not night:
                cost[n] = ENERGY["wait"]
        for n in using("pick_up", "break"):
            p = target(n)
            what = self.ground.get(p)
            right = what in FOOD or what == "seed" if acts[n]["body"]["tool"] == "pick_up" else what == "stone"
            if right and farming and p in self.plants and what != "ripe_food":  # unripe: destroyed for nothing
                del self.ground[p], self.plants[p]
                ok[n] = True
            elif right and self.fits({**self.bag[n], what: self.bag[n].get(what, 0) + 1}):
                del self.ground[p]
                self.bag[n][what] = self.bag[n].get(what, 0) + 1
                if self.plants.pop(p, None) is not None and farming:
                    for _ in range(HARVEST_FOOD - 1):
                        if self.fits({**self.bag[n], what: self.bag[n][what] + 1}):  # otherwise lost
                            self.bag[n][what] += 1
                    for _ in range(seeds.choice(HARVEST_SEEDS)):
                        if self.fits({**self.bag[n], "seed": self.bag[n]["seed"] + 1}):  # otherwise lost
                            self.bag[n]["seed"] += 1
                ok[n] = True
        for n in using("eat"):
            item = acts[n]["body"].get("item", "ripe_food")
            if self.bag[n].get(item):
                self.bag[n][item] -= 1
                cost[n] -= FOOD[item]
                ok[n] = True
        for n in using("give"):
            to, b = at.get(target(n)), acts[n]["body"]
            if to and self._swap(n, to, (b["item"], b["amount"]), None):
                ok[n] = True
                event(f"{{0}} gave {{1}} {b['amount']} {b['item']}", n, to)
        for n in using("trade"):
            to, b = at.get(target(n)), acts[n]["body"]
            gives, gets = (b["give_item"], b["give_amount"]), (b["get_item"], b["get_amount"])
            if to and self.bag[n][gives[0]] >= gives[1]:
                ok[n] = True
                if accepts(n, to, {"kind": "trade", "gives": gives, "gets": gets}):
                    ok[n] = done[n] = self._swap(n, to, gives, gets)
                    if done[n]:
                        del self.offers[to]
                        self.offers.pop(n, None)
                        event(f"{{0}} traded {gives[1]} {gives[0]} for {gets[1]} {gets[0]} with {{1}}", n, to)
        for n in self._move({n: target(n) for n in using("move")}, start, at, stones):
            ok[n] = True
        babies = []
        for n in using("have_child"):
            cost[n], to = ENERGY["wait"], at.get(target(n))
            if not to or self.energy[n] < PARENT_NEEDS:
                continue
            ok[n] = True
            if accepts(n, to, {"kind": "have_child", "gives": None, "gets": None}):
                spot = self._free(start[n], 2, people=False)
                ok[n] = done[n] = bool(spot) and self.energy[to] >= PARENT_NEEDS and len(self.pos) < MAX_PEOPLE
                if done[n]:
                    del self.offers[to]
                    self.offers.pop(n, None)
                    cost[n] = ENERGY["have_child"]
                    cost[to] += ENERGY["have_child"]
                    self.named += 1
                    child = make_names(self.named)[-1]
                    self.pos[child], self.energy[child], self.born[child] = spot, CHILD_ENERGY, self.turn + 1
                    self.bag[child], self.parents[child] = dict.fromkeys(ITEMS, 0), [n, to]
                    babies.append(child)
                    event(f"{child} was born, child of {{0}} and {{1}}", n, to)
        standing = set(self.pos.values())
        for n in using("place", "plant"):
            p, item = target(n), "stone" if acts[n]["body"]["tool"] == "place" else "seed"
            if self.bag[n][item] and self.inside(p) and p not in self.ground and p not in standing:
                self.bag[n][item] -= 1
                self.ground[p] = "stone" if item == "stone" else "small_food"
                if item == "seed":
                    self.plants[p] = self.turn + 1
                ok[n] = True
        hit_by = {}
        for n in using("hit"):
            to = at.get(target(n))
            if to:
                ok[n] = True
                hit_by.setdefault(to, []).append(n)
                event("{0} hit {1}", n, to)

        gone = {}
        for n in order:
            left = self.energy[n] - cost[n] + (SLEEP_GIVES if acts[n]["body"]["tool"] == "sleep" and ok[n] else 0)
            after = left - HIT_DAMAGE * len(hit_by.get(n, ()))
            self.energy[n] = min(MAX_ENERGY, max(0, after))
            if after <= 0:
                gone[n] = "of hunger" if left <= 0 else "from being hit"
            elif self.age(n) + 1 >= MAX_AGE:
                gone[n] = "of old age"
        asleep = {n for n in using("sleep") if ok[n]}
        self.asleep = {n for n in asleep if n not in hit_by and n not in gone}
        for n in sorted(gone):
            event(f"{{0}} died {gone[n]}", n, at=start[n])
            p = self.pos.pop(n)
            self.offers.pop(n, None)
            for item, count in self.bag[n].items():  # what they carried lands on the ground
                for _ in range(count):
                    spot = self._free(p, 8, people=item != "stone", ground=False)
                    if spot:
                        self.ground[spot] = item
            self.bag[n] = dict.fromkeys(ITEMS, 0)

        said = [(n, acts[n]["voice"]["tool"], acts[n]["voice"]["text"]) for n in sorted(order) if acts[n].get("voice")]
        out = {}
        for n in order:
            blind = n in asleep
            out[n] = {"ok": ok[n], "done": done[n], "gone": n in gone, "heard": [
                {"from": s, "how": how, "text": t} for s, how, t in said
                if not blind and s != n and self.carries(how, start[s], start[n])], "saw": [
                e["text"].format(*("you" if w == n else w for w in e["who"])) for e in self.events
                if (n in e["who"] and (not blind or n in hit_by)) or (not blind and any(
                    math.dist(start[n], p) <= far and self.visible(start[n], p, before) for p in e["at"]))]}
        self._grow(rng)
        self.turn += 1
        for p in self.plants:
            self.ground[p] = self._stage(p)
        if not self.is_night():
            self.asleep = set()
        return out

    def _free(self, near, reach, people, ground=True):
        """The closest square without stone. people: may someone stand there; ground: may food lie there."""
        standing = () if people else set(self.pos.values())
        x, y = near
        for p in sorted(((x + dx, y + dy) for dx in range(-reach, reach + 1) for dy in range(-reach, reach + 1)),
                        key=lambda p: (math.dist(near, p), p)):
            if self.inside(p) and p not in standing and self.ground.get(p) != "stone" and (ground or p not in self.ground):
                return p

    def _grow(self, rng):
        """Ripe plants drop seeds nearby. Half of those that land on plain dirt grow. The last seed ends the plant."""
        standing = set(self.pos.values())
        for p in sorted(self.plants):
            ripe = self.turn + 1 - self.plants[p] - RIPE_AT
            if ripe <= 0 or ripe % SEED_EVERY:
                continue
            q = p[0] + rng.randint(-SEED_M, SEED_M), p[1] + rng.randint(-SEED_M, SEED_M)
            if rng.random() < TAKES_ROOT and self.inside(q) and q not in self.ground and q not in standing:
                self.plants[q] = self.turn + 1
                self.ground[q] = "small_food"
            if ripe >= SEED_EVERY * SEEDS:
                del self.plants[p], self.ground[p]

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

    def visible(self, a, b, ground=None):
        """True when no stone lies on the straight line between a and b. The same in both directions."""
        (x0, y0), (x1, y1) = sorted((a, b))
        steps = max(abs(x1 - x0), abs(y1 - y0))
        ground = self.ground if ground is None else ground
        return all(ground.get((math.floor(x0 + (x1 - x0) * i / steps + .5),
                                    math.floor(y0 + (y1 - y0) * i / steps + .5))) != "stone" for i in range(1, steps))

    def observe(self, name, heard=(), saw=()):
        """What one person gets to see: people, food and stone in view, nearest first."""
        me, (far, r) = self.pos[name], self.sight()
        x, y = me
        people = sorted((math.dist(me, p), n, p) for n, p in self.pos.items()
                        if n != name and math.dist(me, p) <= far and self.visible(me, p))
        ground = {item: [] for item in (*reversed(FOOD), "seed", "stone")}
        for p in sorted(((x + dx, y + dy) for dy in range(-r, r + 1) for dx in range(-r, r + 1)
                         if math.hypot(dx, dy) <= r), key=lambda p: (math.dist(me, p), p)):
            if p in self.ground and self.visible(me, p):
                ground[self.ground[p]].append(list(p))
        last = self.size - 1
        ends = [f"{axis}={end}" for axis, c in (("x", x), ("y", y)) for end in (0, last) if abs(c - end) <= r]
        energy, cycle = self.energy[name], (self.turn - 1) % (DAY + NIGHT)
        offers = [{"from": n, "offer": o["kind"], **({"you_get": f"{o['gives'][1]} {o['gives'][0]}",
                                                     "you_give": f"{o['gets'][1]} {o['gets'][0]}"} if o["gives"] else {}),
                   "open_for_turns": left} for n, o in sorted(self.offers.items())
                  if o["to"] == name and (left := o["turn"] + OFFER_TURNS + 1 - self.turn) > 0 and n in self.pos
                  and math.dist(me, self.pos[n]) == 1]
        return {"turn": self.turn, **({"time": "night", "morning_in": DAY + NIGHT - cycle} if self.is_night() else
                                      {"time": "day", "night_in": DAY - cycle}),
                "age": self.age(name), "turns_left_to_live": MAX_AGE - self.age(name),
                "energy": int(energy) if energy == int(energy) else energy, "position": {"x": x, "y": y},
                "inventory": {k: v for k, v in self.bag[name].items() if v},
                "you_see": {"people": [{"name": n, "x": p[0], "y": p[1], **({"asleep": True} if n in self.asleep else {})}
                                       for _, n, p in people],
                            **{k: v for k, v in ground.items() if v}, **({"world_ends_at": ends} if ends else {})},
                "you_saw": list(saw), "heard": list(heard), **({"offers_to_you": offers} if offers else {})}
