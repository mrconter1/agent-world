"""The world itself. No LLM, no I/O. The same seed, the same things and the same actions always give the same world.

The land is endless and made in chunks when somebody comes near. What things, recipes and animals there are is data
(things.json), which may change between two turns while the world runs."""

import math
import random

from names import make_names

DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
REACH = {"here": (0, 0), **DIRECTIONS}
SPEECH_M = {"whisper": 1, "say": 10, "shout": 30}  # how far each carries, in meters
SEE_DAY, SEE_NIGHT = (30, 10), (5, 2)  # how far people, animals and water, and everything else, are visible
SEE_BY_FIRE, FIRE_M = (15, 6), 6  # at night, this close to a fire; wild animals keep this far away from it
DAY, NIGHT = 80, 20  # turns
MAX_ENERGY = MAX_WATER = 100
START = 60, 100  # the first people start with energy and water somewhere between these
HEARD = 8  # in a crowd only this many voices, the nearest ones, can be made out
PLANTS = ("small_food", "half_grown_food", "ripe_food")
HARVEST_FOOD, HARVEST_SEEDS = 2, (1, 2)  # what a ripe plant gives; an unripe one gives nothing at all
HALF_GROWN_AT, RIPE_AT = 30, 60  # a plant's age in turns; half of that on tilled soil
SOIL_HARVESTS, SOIL_RESTS = 2, 200  # a square's soil is worn out after so many harvests, and for so many turns
SEED_EVERY, SEEDS, SEED_M = 40, 3, 2  # a ripe plant's seeds; it withers with the last one
TAKES_ROOT = .5  # the share of seeds that can grow at all; without it food would cover the world
SLOTS, STACK = 8, 10  # each slot holds a stack of one kind
ENERGY = {"move": 2, "use": 1, "pick_up": 1, "drop": 1, "place": 2, "eat": 1, "drink": 1, "craft": 1, "give": 1, "trade": 1,
          "put_in": 1, "take_out": 1, "hit": 4, "have_child": 25, "sleep": 0, "wait": 1}
HIT_DAMAGE = 15  # with bare hands
SLEEP_GIVES = 1  # per turn
OFFER_TURNS = 3  # how many turns later an offer can still be accepted
CHILD_ENERGY, PARENT_NEEDS, MAX_PEOPLE = 50, 50, 200
MAX_AGE, START_AGES = 250, 100  # the first people start at different ages, from 0 to this
CLUSTERS, LONE = 6, 60  # food plants from the start, per 100 x 100 meters: groups of 8 to 22, and single ones
CROWD = 25  # people per 100 x 100 meters that this is meant for; where more start, there is as much more food
CHUNK, NEAR = 24, 42  # land is made in squares of this size, as soon as somebody is this close
ACTIVE = 45  # animals further than this from everyone stand still
LISTED = 6  # at most this many of each kind of square are listed with position in what a person sees


def check_things(t):
    """Raises ValueError if things.json can't be used, so a slip while the world runs never breaks it."""
    items, squares = t["items"], t["squares"]

    def known(names, where, among):
        for name in names:
            if name not in among:
                raise ValueError(f"{where}: {name} does not exist")
    for name, i in items.items():
        if i.get("place") and i["place"] not in PLANTS:
            known([i["place"]], name, squares)
    for name, s in squares.items():
        known(s.get("gives", {}), name, items)
        known(s.get("with", {}), name, items)
        known(s.get("leaves", {}), name, items)
    for r in t["recipes"]:
        known([r["makes"], *r["from"]], f"recipe for {r['makes']}", items)
        known([r["near"]] if "near" in r else [], f"recipe for {r['makes']}", squares)
        if not r["from"] or not all(isinstance(n, int) and 1 <= n <= STACK for n in r["from"].values()):
            raise ValueError(f"recipe for {r['makes']}: amounts must be whole numbers from 1 to {STACK}")
    same = [sorted(r["from"].items()) for r in t["recipes"]]
    if any(same.count(s) > 1 for s in same):
        raise ValueError("two recipes use the same things")
    for name, a in t["animals"].items():
        known(a["drops"], name, items)
        if a["way"] not in ("shy", "defends", "hunts", "swims"):
            raise ValueError(f"{name}: unknown way {a['way']}")
        for key in ("health", "speed", "group", "per_100m", "breed", "most"):
            a[key]
    for need in ("water", "rock", "tree", "tall_grass", "clay_bank", "tilled_soil"):
        known([need], "the land", squares)
    known(["ripe_food", "seed"], "plants", items)
    return t


def _hash(*v):
    """A quick fixed random number from 0 to 1 for whole numbers."""
    n = 2166136261
    for x in v:
        n = ((n ^ (x & 0xffffffff)) * 16777619) & 0xffffffff
        n ^= n >> 13
    n = (n * 1274126177) & 0xffffffff
    return ((n ^ (n >> 16)) & 0xffffffff) / 4294967296


def _noise(seed, x, y, size):
    """Smooth hills from 0 to 1, about size meters across."""
    fx, fy = x / size, y / size
    ix, iy = math.floor(fx), math.floor(fy)
    u, v = fx - ix, fy - iy
    u, v = u * u * (3 - 2 * u), v * v * (3 - 2 * v)
    a, b = _hash(seed, ix, iy), _hash(seed, ix + 1, iy)
    c, d = _hash(seed, ix, iy + 1), _hash(seed, ix + 1, iy + 1)
    return (a + (b - a) * u) * (1 - v) + (c + (d - c) * u) * v


_AROUND, _HIDING = {}, {}


def around(r):
    """Every square within r meters as (dx, dy), nearest first."""
    if r not in _AROUND:
        _AROUND[r] = sorted(((dx, dy) for dx in range(-r, r + 1) for dy in range(-r, r + 1) if math.hypot(dx, dy) <= r),
                            key=lambda d: (math.hypot(*d), d))
    return _AROUND[r]


# ---- stacks: a list of [item, count, left], where left is what remains of a tool, or drinks in a jug; None = empty slot

def count(slots, item):
    return sum(s[1] for s in slots if s and s[0] == item)


def words(slots):
    return ", ".join(f"{s[1]} {s[0]}" for s in slots if s)


class World:
    def __init__(self, things, agents=100, seed=1, area=100):
        self.things, self.seed, self.turn, self.area = things, seed, 1, area
        self.richer = max(1, agents * 10000 / area ** 2 / CROWD)  # how much more food there is where people start
        self.ground = {}  # (x, y) -> the kind of square; everything else is plain dirt
        self.plants = {}  # (x, y) -> the turn it sprouted
        self.tilled, self.piles, self.chests = set(), {}, {}  # piles and chests: (x, y) -> stacks
        self.harvests, self.resting = {}, {}  # how often a square was harvested; when worn out soil is good again
        self.fires, self.regrow, self.worn = {}, {}, {}  # when it goes out; (when, what); share already broken
        self.chunks, self.animals, self.next_animal = set(), {}, 1
        names = make_names(agents)
        rng = random.Random(seed)
        self.pos = {}
        for name in names:
            for _ in range(10000):
                p = rng.randrange(area), rng.randrange(area)
                self._make_land([p], 0)
                if p not in self.pos.values() and p not in self.ground:
                    break
            else:
                raise ValueError("no room for everyone")
            self.pos[name] = p
        luck = random.Random(f"start:{seed}")
        self.energy, self.water = {n: luck.randint(*START) for n in names}, {n: luck.randint(*START) for n in names}
        self.bag = {n: [None] * SLOTS for n in names}
        self.hand = {n: 0 for n in names}  # which slot
        self.knows = {n: [] for n in names}  # the things whose use they have been told
        ages = [round(i * START_AGES / max(1, agents - 1)) for i in range(agents)]
        rng.shuffle(ages)
        self.born = {n: 1 - age for n, age in zip(names, ages)}  # the turn they were born
        self.parents, self.offers, self.asleep, self.named = {}, {}, set(), agents
        self.events = []
        self._make_land(self.pos.values(), NEAR)

    # ---- saving

    SQUARES = ("ground", "plants", "piles", "chests", "fires", "regrow", "worn", "harvests", "resting")
    PLAIN = ("seed", "turn", "area", "richer", "next_animal", "energy", "water", "bag", "hand", "knows", "born", "parents", "offers", "named")

    def save(self):
        return {**{k: getattr(self, k) for k in self.PLAIN}, **{k: [[*p, v] for p, v in getattr(self, k).items()] for k in self.SQUARES},
                "pos": self.pos, "tilled": sorted(self.tilled), "chunks": sorted(self.chunks), "asleep": sorted(self.asleep),
                "animals": self.animals}

    @classmethod
    def load(cls, state, things):
        w = cls.__new__(cls)
        w.things, w.events = things, []
        for k in cls.PLAIN:
            setattr(w, k, state.get(k, 1))
        for k in cls.SQUARES:
            setattr(w, k, {(x, y): v for x, y, v in state.get(k, ())})
        w.pos = {n: tuple(p) for n, p in state["pos"].items()}
        w.tilled, w.chunks = {tuple(p) for p in state["tilled"]}, {tuple(c) for c in state["chunks"]}
        w.asleep, w.animals = set(state["asleep"]), {int(i): {**a, "p": tuple(a["p"])} for i, a in state["animals"].items()}
        return w

    # ---- the land

    def _make_land(self, places, reach):
        want = {(cx, cy) for x, y in places for cx in range((x - reach) // CHUNK, (x + reach) // CHUNK + 1)
                for cy in range((y - reach) // CHUNK, (y + reach) // CHUNK + 1)}
        for c in sorted(want - self.chunks):
            self.chunks.add(c)
            self._make_chunk(*c)

    def _make_chunk(self, cx, cy):
        s, rng = self.seed * 101, random.Random(f"land:{self.seed}:{cx}:{cy}")
        x0, y0 = cx * CHUNK, cy * CHUNK
        water = lambda x, y: _noise(s, x, y, 38) * .75 + _noise(s + 1, x, y, 11) * .25 < .25 or \
            abs(_noise(s + 2, x, y, 70) - .5) < .012 and _noise(s + 3, x, y, 45) > .45
        free = []
        for y in range(y0, y0 + CHUNK):
            for x in range(x0, x0 + CHUNK):
                wood, r = _noise(s + 5, x, y, 32), rng.random()
                if water(x, y):
                    kind = "water"
                elif abs(_noise(s + 4, x, y, 26) - .5) < .022 and _noise(s + 6, x, y, 9) > .35 or r < .004:
                    kind = "rock"
                elif r < (.3 * min(1, (wood - .6) * 5) if wood > .6 else .012):
                    kind = "tree"
                elif r > .985:
                    kind = "tall_grass"
                elif r > .8 and any(water(x + dx, y + dy) for dx, dy in DIRECTIONS.values()):
                    kind = "clay_bank"
                else:
                    free.append((x, y))
                    continue
                self.ground[x, y] = kind
        for _ in range(3):  # some grass grows in tufts
            gx, gy = rng.randrange(x0 + 2, x0 + CHUNK - 2), rng.randrange(y0 + 2, y0 + CHUNK - 2)
            for dx, dy in around(2):
                if rng.random() < .3:
                    self.ground.setdefault((gx + dx, gy + dy), "tall_grass")

        def often(per_100m):
            many = per_100m * CHUNK * CHUNK / 10000
            return int(many) + (rng.random() < many % 1)

        def plant(p):
            if p not in self.ground:
                self.plants[p] = self.turn - rng.randrange(RIPE_AT + SEED_EVERY * SEEDS)
                self.ground[p] = self._stage(p)
        richer = self.richer if 0 <= x0 + CHUNK // 2 < self.area + CHUNK // 2 and 0 <= y0 + CHUNK // 2 < self.area + CHUNK // 2 else 1
        for _ in range(often(CLUSTERS * richer)):
            mx, my = rng.randrange(x0 + 5, x0 + CHUNK - 5), rng.randrange(y0 + 5, y0 + CHUNK - 5)
            for dx, dy in around(4)[:rng.randint(8, 22)]:
                plant((mx + dx, my + dy))
        for _ in range(often(LONE * richer)):
            plant(rng.choice(free) if free else (x0, y0))
        for kind, a in self.things["animals"].items():
            for _ in range(often(a["per_100m"])):
                swims = a["way"] == "swims"
                spots = [(x, y) for y in range(y0, y0 + CHUNK) for x in range(x0, x0 + CHUNK) if self.ground.get((x, y)) == "water"] if swims else \
                    [p for p in free if p not in self.ground]
                if spots:
                    p = rng.choice(spots)
                    spots.sort(key=lambda q: (math.dist(p, q), q))
                    for q in spots[:rng.randint(*a["group"])]:
                        self._animal(kind, q, rng)

    def _animal(self, kind, p, rng):
        self.animals[self.next_animal] = {"kind": kind, "p": p, "health": self.things["animals"][kind]["health"], "tired": 0,
                                          "fed": self.turn - rng.randrange(60), "angry": None}
        self.next_animal += 1

    def _stage(self, p):
        age = (self.turn - self.plants[p]) * (2 if p in self.tilled else 1)
        return PLANTS[2] if age >= RIPE_AT else PLANTS[1] if age >= HALF_GROWN_AT else PLANTS[0]

    def _square(self, p):
        return self.things["squares"].get(self.ground.get(p), {})

    def blocked(self, p, animal=False):
        s = self._square(p)
        return bool(s.get("blocks") or animal and s.get("people_only"))

    def _swim(self, p):
        """The energy it takes to swim to that square, or None where nobody swims."""
        return self._square(p).get("swim")

    def _clear(self, p):
        """The square goes back to what it was before something stood there."""
        self.worn.pop(p, None)
        if p in self.tilled:
            self.ground[p] = "tilled_soil"
        else:
            self.ground.pop(p, None)

    # ---- time and sight

    def is_night(self):
        return (self.turn - 1) % (DAY + NIGHT) >= DAY

    def by_fire(self, p):
        return any(math.dist(p, f) <= FIRE_M for f in self.fires)

    def sight(self, p=None):
        return SEE_DAY if not self.is_night() else SEE_BY_FIRE if p and self.by_fire(p) else SEE_NIGHT

    def age(self, name):
        return self.turn - self.born[name]

    @staticmethod
    def carries(how, a, b):
        if how == "whisper":  # the eight squares around you
            return max(abs(a[0] - b[0]), abs(a[1] - b[1])) <= 1
        return math.dist(a, b) <= SPEECH_M[how]

    def visible(self, a, b, hiding=None):
        """True when nothing that hides lies on the straight line between a and b. The same in both directions."""
        (x0, y0), (x1, y1) = sorted((a, b))
        steps, hides = max(abs(x1 - x0), abs(y1 - y0)), self._hiding()
        ground = self.ground if hiding is None else hiding
        for i in range(1, steps):
            if ground.get((math.floor(x0 + (x1 - x0) * i / steps + .5), math.floor(y0 + (y1 - y0) * i / steps + .5))) in hides:
                return False
        return True

    def _hiding(self):
        """The kinds of squares nobody sees through, worked out again only when the things change."""
        if _HIDING.get("things") is not self.things:
            _HIDING.update(things=self.things, kinds={k for k, s in self.things["squares"].items() if s.get("hides")})
        return _HIDING["kinds"]

    # ---- stacks

    def _most(self, item):
        return self.things["items"].get(item, {}).get("stack", STACK)

    def _add(self, slots, item, n, left=None):
        """Puts in as many as fit and returns how many did not."""
        most = self._most(item)
        if most > 1:
            for s in slots:
                if s and s[0] == item and n:
                    k = min(n, most - s[1])
                    s[1], n = s[1] + k, n - k
        for i, s in enumerate(slots):
            if s is None and n:
                k = min(n, most)
                slots[i], n = [item, k, left], n - k
        return n

    @staticmethod
    def _take(slots, item, n, first=None):
        """Removes n of the item, from slot first before the others. Returns [(item, count, left)], or None if there are too few."""
        if count(slots, item) < n:
            return None
        out = []
        for i in sorted(range(len(slots)), key=lambda i: (i != first, i)):
            s = slots[i]
            if n and s and s[0] == item:
                k = min(n, s[1])
                s[1], n = s[1] - k, n - k
                out.append((item, k, s[2]))
                if not s[1]:
                    slots[i] = None
        return out

    def _new(self, item):
        i = self.things["items"].get(item, {})
        return i["uses"] if "uses" in i else 0 if "holds" in i else None

    def _pile(self, p, item, n, left=None):
        pile = self.piles.setdefault(p, [])
        for s in pile:
            if s[0] == item and s[2] == left and self._most(item) > 1:
                s[1] += n
                return
        pile.append([item, n, left])

    def _get(self, n, item, k, left=None):
        """Into the inventory; what doesn't fit lands on the square where they stand."""
        rest = self._add(self.bag[n], item, k, left)
        if rest:
            self._pile(self.pos[n], item, rest, left)

    def held(self, n):
        return self.bag[n][self.hand[n]]

    def _wear(self, n):
        s = self.held(n)
        if s and "uses" in self.things["items"].get(s[0], {}):
            s[2] = (s[2] or 1) - 1
            if s[2] <= 0:
                self.bag[n][self.hand[n]] = None
                return f"Your {s[0]} broke"

    def _swap(self, a, b, gives, gets):
        """a hands over gives and receives gets, each (item, amount) or None. All or nothing."""
        x, y = [s and list(s) for s in self.bag[a]], [s and list(s) for s in self.bag[b]]
        out = self._take(x, *gives, first=self.hand[a]) if gives else []
        back = self._take(y, *gets, first=self.hand[b]) if gets else []
        if out is None or back is None or any([self._add(y, *t) for t in out] + [self._add(x, *t) for t in back]):
            return False
        self.bag[a], self.bag[b] = x, y
        return True

    # ---- crafting

    def _craft(self, n, things, rng):
        """Returns (worked, what they notice). Things are only used up when something is made."""
        want = {}
        for t in things:
            want[t["item"]] = want.get(t["item"], 0) + t["amount"]
        short = [i for i, k in want.items() if count(self.bag[n], i) < k]
        if short:
            return False, f"You don't have that much {short[0]}"
        near = False
        for r in self.things["recipes"]:
            place = "near" not in r or any(self.ground.get((self.pos[n][0] + dx, self.pos[n][1] + dy)) == r["near"] for dx, dy in around(1))
            wrong = [i for i in want.keys() | r["from"].keys() if want.get(i, 0) != r["from"].get(i, 0)]
            if not wrong and place:
                for i, k in want.items():
                    self._take(self.bag[n], i, k)
                self._get(n, r["makes"], r.get("count", 1), self._new(r["makes"]))
                return True, f"You made {r.get('count', 1)} {r['makes']}." + self._tell(n, r["makes"])
            one = len(wrong) == 1 or len(wrong) == 2 and min(want.get(i, 0) for i in wrong) == 0 == min(r["from"].get(i, 0) for i in wrong) \
                and max(want.get(i, 0) for i in wrong) == max(r["from"].get(i, 0) for i in wrong)
            near = near or len(r["from"]) > 1 and len(want) > 1 and (one or not wrong)
        return False, "It almost holds together, but it falls apart. You keep the things" if near else "Nothing happens. You keep the things"

    def _tell(self, n, item):
        """What a thing is good for, once per person."""
        about = self.things["items"].get(item, {}).get("about")
        if not about or item in self.knows[n]:
            return ""
        self.knows[n].append(item)
        return f" {item}: {about}"

    # ---- one turn

    def step(self, actions):
        """Resolve one turn. actions: name -> {"body": {"tool": ..., other input}, "voice": {"tool", "text"} or None,
        "slot": 1-8 or None}. Those asleep need no action. Returns name -> {"ok", "done", "heard", "saw", "gone"}, where
        done means that an offer was accepted, and keeps this turn's events in self.events.
        Everything happens at once, resolved in this order: choosing what to hold, speech (from where people stood), using,
        eating and drinking, crafting, giving, trading, chests, dropping, hitting, moving, picking up, having children,
        placing, animals, energy and death, plants and fires.
        When several want the same thing, one of them gets it at random. A failed action costs the same."""
        start, at, before = dict(self.pos), {p: n for n, p in self.pos.items()}, dict(self.ground)
        rng = random.Random(f"{self.seed}:{self.turn}")
        order = sorted(self.pos)
        rng.shuffle(order)
        idle, sleep = {"body": {"tool": "wait"}, "voice": None}, {"body": {"tool": "sleep"}, "voice": None}
        acts = {n: sleep if n in self.asleep else actions.get(n) or idle for n in order}
        ok, done, notes = dict.fromkeys(order, False), dict.fromkeys(order, False), {n: [] for n in order}
        cost = {n: ENERGY[acts[n]["body"]["tool"]] for n in order}
        gained = dict.fromkeys(order, 0)
        night, items, kinds = self.is_night(), self.things["items"], self.things["animals"]
        self.events = []  # {"text": with {0} and {1} for the people in who, "who", "at"}
        beasts = {a["p"]: i for i, a in self.animals.items()}
        for n in order:
            if acts[n].get("slot"):
                self.hand[n] = acts[n]["slot"] - 1

        def target(n, far=1):
            dx, dy = REACH[acts[n]["body"].get("direction", "here")]
            return start[n][0] + dx * far, start[n][1] + dy * far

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
            ok[n] = night and not self._swim(start[n])
            if not ok[n]:
                cost[n] = ENERGY["wait"]
                notes[n] += ["You can't sleep in water"] if night else []
        for n in using("use"):
            ok[n], cost[n], note = self._use(n, target(n), rng)
            notes[n] += [note] if note else []
        for n in using("eat"):
            s = self.held(n)
            if s and items.get(s[0], {}).get("food"):
                self._take(self.bag[n], s[0], 1, first=self.hand[n])
                gained[n], ok[n] = items[s[0]]["food"], True
            else:
                notes[n].append("There is nothing to eat in your hand")
        for n in using("drink"):
            s = self.held(n)
            if any(self.ground.get((start[n][0] + dx, start[n][1] + dy)) == "water" for dx, dy in REACH.values()):
                ok[n] = True
            elif s and "holds" in items.get(s[0], {}) and s[2]:
                s[2] -= 1
                ok[n] = True
            else:
                notes[n].append("There is no water right next to you or in your hand")
            if ok[n]:
                self.water[n] = MAX_WATER + 1  # one is used this turn
        for n in using("craft"):
            ok[n], note = self._craft(n, acts[n]["body"]["things"], rng)
            notes[n].append(note)
        for n in using("give"):
            to, s, k = at.get(target(n)), self.held(n), acts[n]["body"]["amount"]
            if to and s and self._swap(n, to, (s[0], k), None):
                ok[n] = True
                event(f"{{0}} gave {{1}} {k} {s[0]}", n, to)
        for n in using("trade"):
            to, b = at.get(target(n)), acts[n]["body"]
            gives, gets = [b["give_item"], b["give_amount"]], [b["get_item"], b["get_amount"]]
            if to and count(self.bag[n], gives[0]) >= gives[1]:
                ok[n] = True
                if accepts(n, to, {"kind": "trade", "gives": gives, "gets": gets}):
                    ok[n] = done[n] = self._swap(n, to, gives, gets)
                    if done[n]:
                        del self.offers[to]
                        self.offers.pop(n, None)
                        event(f"{{0}} traded {gives[1]} {gives[0]} for {gets[1]} {gets[0]} with {{1}}", n, to)
        for n in using("put_in", "take_out"):
            chest, b, s = self.chests.get(target(n)), acts[n]["body"], self.held(n)
            if chest is None:
                notes[n].append("There is nothing there to keep things in")
                continue
            a, z = (self.bag[n], chest) if b["tool"] == "put_in" else (chest, self.bag[n])
            item = (s and s[0]) if b["tool"] == "put_in" else b["item"]
            k = min(b["amount"], count(a, item)) if item else 0
            for it, c, left in self._take(a, item, k, first=self.hand[n] if a is self.bag[n] else None) if k else ():
                rest = self._add(z, it, c, left)
                ok[n] = ok[n] or rest < c
                if rest:
                    self._add(a, it, rest, left)
            if ok[n]:
                event(f"{{0}} {'put' if b['tool'] == 'put_in' else 'took'} {item} {'into' if b['tool'] == 'put_in' else 'out of'} a {self.ground[target(n)]}", n)
        for n in using("drop"):
            s = self.held(n)
            if s:
                for t in self._take(self.bag[n], s[0], min(acts[n]["body"]["amount"], count(self.bag[n], s[0])), first=self.hand[n]):
                    self._pile(start[n], *t)
                ok[n] = True
        hurt, killed = {}, []  # hurt: name -> [(energy, by whom)]
        for n in using("hit"):
            s = self.held(n)
            tool = items.get(s[0], {}) if s else {}
            strength = tool.get("damage", HIT_DAMAGE)
            for far in range(1, tool.get("reach", 1) + 1):
                p = target(n, far)
                if at.get(p) or p in beasts or self._square(p).get("hides"):
                    break
            if at.get(p):
                ok[n] = True
                hurt.setdefault(at[p], []).append((strength, "from being hit"))
                event("{0} hit {1}" + (f" with a {s[0]}" if tool.get("damage") else ""), n, at[p])
            elif p in beasts and beasts[p] in self.animals:
                a = self.animals[beasts[p]]
                luck = kinds.get(a["kind"], {}).get("catch")
                ok[n] = not luck or rng.random() < luck.get(s[0] if s else "hand", luck.get("hand", 0))
                if ok[n]:
                    a["health"] -= strength
                    a["angry"], a["since"] = n, self.turn
                    if a["health"] <= 0:
                        self._kill(beasts[p], rng)
                        killed.append(p)
                        event(f"{{0}} killed a {a['kind']}", n)
                    else:
                        event(f"{{0}} hit a {a['kind']}", n)
                else:
                    notes[n].append(f"The {a['kind']} got away")
            if ok[n] and tool.get("damage"):
                notes[n] += [x for x in [self._wear(n)] if x]
        stopped = {p for p in (target(n) for n in using("move")) if self.blocked(p) and not self._swim(p) or p in beasts and p not in killed}
        for n in self._move({n: target(n) for n in using("move")}, start, at, stopped):
            ok[n], cost[n] = True, self._swim(self.pos[n]) or cost[n]
        for n in using("pick_up"):
            pile, b = self.piles.get(start[n], []), acts[n]["body"]
            want = b["amount"]
            for s in list(pile):
                if s[0] == b["item"] and want:
                    k = min(want, s[1])
                    got = k - self._add(self.bag[n], s[0], k, s[2])
                    s[1], want = s[1] - got, want - got
                    ok[n] = ok[n] or got > 0
            self._tidy(start[n])
            if not ok[n]:
                notes[n].append(f"You could not pick up {b['item']} here")
        for n in using("have_child"):
            cost[n], to = ENERGY["wait"], at.get(target(n))
            if not to or self.energy[n] < PARENT_NEEDS:
                continue
            ok[n] = True
            if accepts(n, to, {"kind": "have_child", "gives": None, "gets": None}):
                spot = self._free(start[n], 2)
                ok[n] = done[n] = bool(spot) and self.energy[to] >= PARENT_NEEDS and len(self.pos) < MAX_PEOPLE
                if done[n]:
                    del self.offers[to]
                    self.offers.pop(n, None)
                    cost[n] = ENERGY["have_child"]
                    cost[to] += ENERGY["have_child"]
                    self.named += 1
                    child = make_names(self.named)[-1]
                    self.pos[child], self.energy[child], self.born[child] = spot, CHILD_ENERGY, self.turn + 1
                    self.water[child], self.bag[child], self.hand[child], self.knows[child] = MAX_WATER, [None] * SLOTS, 0, []
                    self.parents[child] = [n, to]
                    event(f"{child} was born, child of {{0}} and {{1}}", n, to)
        standing = set(self.pos.values()) | {a["p"] for a in self.animals.values()}
        for n in using("place"):
            p, s = target(n), self.held(n)
            what = items.get(s[0], {}).get("place") if s else None
            bare = p not in self.ground or self.ground[p] == "tilled_soil"
            if what and bare and p not in standing and (p not in self.piles or what in PLANTS):
                kind = self.things["squares"].get(what, {})
                self._take(self.bag[n], s[0], 1, first=self.hand[n])
                self.ground[p] = what
                if what in PLANTS:
                    self.plants[p] = self.turn + 1
                else:
                    self.tilled.discard(p)
                if "keeps" in kind:
                    self.chests[p] = [None] * kind["keeps"]
                if "burns" in kind:
                    self.fires[p] = self.turn + kind["burns"]
                ok[n] = True
            else:
                notes[n].append("You could not place that there")

        self._live(rng, hurt, event)
        gone = {}
        for n in order:
            on = self._square(self.pos[n]).get("sleep", SLEEP_GIVES)
            left = min(MAX_ENERGY + cost[n], self.energy[n] + gained[n]) - cost[n] + (on if acts[n]["body"]["tool"] == "sleep" and ok[n] else 0)
            after = left - sum(d for d, _ in hurt.get(n, ()))
            self.energy[n], self.water[n] = min(MAX_ENERGY, max(0, after)), max(0, self.water[n] - 1)
            if after <= 0:
                gone[n] = ("of exhaustion in the water" if self._swim(self.pos[n]) else "of hunger") if left <= 0 else hurt[n][-1][1]
            elif not self.water[n]:
                gone[n] = "of thirst"
            elif self.age(n) + 1 >= MAX_AGE:
                gone[n] = "of old age"
        dozing = {n for n in using("sleep") if ok[n]}
        self.asleep = {n for n in dozing if n not in hurt and n not in gone}
        for n in sorted(gone):
            event(f"{{0}} died {gone[n]}", n, at=start[n])
            p = self.pos.pop(n)
            self.offers.pop(n, None)
            for s in self.bag[n]:  # what they carried lands where they stood
                if s:
                    self._pile(p, *s)
            self.bag[n] = [None] * SLOTS
        for n in order:
            s = self.held(n)
            if s and n not in gone and (told := self._tell(n, s[0])):
                notes[n].append(told.strip())

        said = [(n, acts[n]["voice"]["tool"], acts[n]["voice"]["text"]) for n in sorted(order) if acts[n].get("voice")]
        out = {}
        for n in order:
            blind, (far, _) = n in dozing, self.sight(start[n])
            voices = sorted((v for v in said if not blind and v[0] != n and self.carries(v[1], start[v[0]], start[n])),
                            key=lambda v: (math.dist(start[v[0]], start[n]), v[0]))[:HEARD]
            out[n] = {"ok": ok[n], "done": done[n], "gone": n in gone, "heard": [
                {"from": s, "how": how, "text": t} for s, how, t in voices], "saw": notes[n] + [
                e["text"].format(*("you" if w == n else w for w in e["who"])) for e in self.events
                if (n in e["who"] and (not blind or n in hurt)) or (not blind and any(
                    math.dist(start[n], p) <= far and self.visible(start[n], p, before) for p in e["at"]))]}
        self._grow(rng)
        self.turn += 1
        for p in self.plants:
            self.ground[p] = self._stage(p)
        if not self.is_night():
            self.asleep = set()
        self._make_land(self.pos.values(), NEAR)
        return out

    def _tidy(self, p):
        if p in self.piles:
            self.piles[p] = [s for s in self.piles[p] if s[1] > 0]
            if not self.piles[p]:
                del self.piles[p]

    def _use(self, n, p, rng):
        """Works on a square with what is in the hand. Returns (worked, energy it cost, what they notice)."""
        kind, s = self.ground.get(p), self.held(n)
        tool, name = self.things["items"].get(s[0], {}) if s else {}, s[0] if s else None
        if kind in PLANTS:
            ripe = kind == PLANTS[2]
            del self.plants[p]
            self._clear(p)
            if not ripe:
                return True, 1, "It was not ripe. The plant is gone and gave nothing"
            self._get(n, "ripe_food", HARVEST_FOOD)
            self._get(n, "seed", rng.choice(HARVEST_SEEDS))
            self.harvests[p] = self.harvests.get(p, 0) + 1
            if self.harvests[p] >= SOIL_HARVESTS and "worn_out_soil" in self.things["squares"]:
                del self.harvests[p]
                self.tilled.discard(p)
                self.ground[p], self.resting[p] = "worn_out_soil", self.turn + SOIL_RESTS
                return True, 1, "The soil there is worn out now"
            return True, 1, None
        if kind == "water" and "holds" in tool:
            s[2] = tool["holds"]
            return True, 1, f"Your {name} is full"
        if kind in (None, "worn_out_soil") and tool.get("tills") and p not in self.piles:
            self.resting.pop(p, None)
            self.harvests.pop(p, None)
            self.tilled.add(p)
            self.ground[p] = "tilled_soil"
            return True, 2, self._wear(n)
        q = self._square(p)
        if not q.get("hits"):
            return False, 1, "Nothing happens"
        helps = name in q.get("with", {})
        hits = q["with"][name] if helps else q["hits"]
        broke = self._wear(n) if helps else None
        done = self.worn.get(p, 0) + 1 / hits
        if done < .999:
            self.worn[p] = done
            return True, q["energy"], broke or f"The {kind} is {done:.0%} broken"
        self._clear(p)
        for item, (low, high) in q["gives"].items():
            k = rng.randint(low, high)
            if k:
                self._get(n, item, k, self._new(item))
        for t in self.chests.pop(p, ()):
            if t:
                self._pile(p, *t)
        if q.get("regrow"):
            self.regrow[p] = [self.turn + q["regrow"], kind]
        return True, q["energy"], broke

    # ---- animals

    def _kill(self, i, rng, share=1):
        a = self.animals.pop(i)
        for item, (low, high) in self.things["animals"].get(a["kind"], {}).get("drops", {}).items():
            k = int(rng.randint(low, high) * share)
            if k:
                self._pile(a["p"], item, k)

    def _live(self, rng, hurt, event):
        """Every animal near people does what its kind does: grazes, flees until it is tired, defends itself or hunts."""
        people, night = dict(self.pos), self.is_night()
        near = {}  # people by coarse square, to find those close by quickly
        for n, p in people.items():
            near.setdefault((p[0] // ACTIVE, p[1] // ACTIVE), []).append((n, p))

        def humans(p, r):
            cx, cy = p[0] // ACTIVE, p[1] // ACTIVE
            return sorted((d, n) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for n, q in near.get((cx + dx, cy + dy), ()) if (d := math.dist(p, q)) <= r)

        def beasts(p, r, kinds):
            return sorted((d, i) for i in active if i in self.animals and self.animals[i]["kind"] in kinds
                          and (d := math.dist(p, self.animals[i]["p"])) <= r)

        active = [i for i in sorted(self.animals) if humans(self.animals[i]["p"], ACTIVE)]
        rng.shuffle(active)
        taken = {a["p"] for a in self.animals.values()} | set(people.values())
        fires, all_kinds = list(self.fires), self.things["animals"]
        hunters = {k for k, a in all_kinds.items() if a["way"] == "hunts"} | {k for k, a in all_kinds.items() if a.get("damage", 0) >= 20}

        def go(a, goal, away=False):
            """One step towards the goal, or away from it, or anywhere when there is no goal."""
            x, y = a["p"]
            swims = all_kinds[a["kind"]]["way"] == "swims"
            ways = [(x + dx, y + dy) for dx, dy in DIRECTIONS.values()]
            ways = [q for q in ways if q not in taken and ((self.ground.get(q) == "water") if swims else not self.blocked(q, animal=True))
                    and (swims or not any(math.dist(q, f) <= FIRE_M and math.dist(q, f) < math.dist(a["p"], f) for f in fires))]
            if not ways:
                return False
            rng.shuffle(ways)
            if goal:
                q = (max if away else min)(ways, key=lambda q: math.dist(q, goal))
                if (math.dist(q, goal) <= math.dist(a["p"], goal)) == away:
                    return False
            else:
                q = ways[0]
            taken.discard(a["p"])
            taken.add(q)
            a["p"] = q
            return True

        def bite(a, k, n):
            hurt.setdefault(n, []).append((k["damage"], f"from a {a['kind']}'s attack"))
            event(f"a {a['kind']} attacked {{0}}", n)

        def chase(a, k, n):
            for _ in range(k["speed"]):
                if math.dist(a["p"], people[n]) <= 1:
                    break
                if not go(a, people[n]):
                    break
            if math.dist(a["p"], people[n]) <= 1:
                bite(a, k, n)

        for i in active:
            a = self.animals.get(i)
            k = a and all_kinds.get(a["kind"])
            if not k:
                continue
            p, way = a["p"], k["way"]
            if a["angry"] not in people or self.turn - a.get("since", 0) > 12 or math.dist(p, people[a["angry"]]) > 8:
                a["angry"] = None
            if way == "shy":
                scared = humans(p, k["fear"] * (.5 if night else 1)) or ([(0, a["angry"])] if a["angry"] else [])
                foes = [self.animals[j]["p"] for _, j in beasts(p, k["fear"], hunters)] + [people[n] for _, n in scared]
                if foes:
                    foe = min(foes, key=lambda q: math.dist(p, q))
                    if a["tired"] < k["stamina"]:
                        a["tired"] += 1
                        for _ in range(k["speed"]):
                            go(a, foe, away=True)
                    elif self.turn % 2:  # worn out: it only gets away slowly
                        go(a, foe, away=True)
                    continue
                a["tired"] = max(0, a["tired"] - 1)
            elif way == "defends":
                close = humans(p, k["anger"])
                if not a["angry"] and close and len(humans(people[close[0][1]], 5)) < 3 and not self.by_fire(people[close[0][1]]):
                    a["angry"], a["since"] = close[0][1], self.turn
                if a["angry"]:
                    chase(a, k, a["angry"])
                    continue
            elif way == "hunts":
                weak = a["health"] < k["health"] * .5
                hungry = self.turn - a["fed"] > k["hungry_after"]
                close = humans(p, k["sight"])
                alone = [n for _, n in close if len(humans(people[n], 6)) < 3 and not self.by_fire(people[n])]
                prey = beasts(p, k["sight"], k["prey"]) if hungry and not weak else []
                if a["angry"] and not weak:
                    chase(a, k, a["angry"])
                    continue
                if prey:
                    food = self.animals[prey[0][1]]
                    for _ in range(k["speed"] + 1):
                        if math.dist(a["p"], food["p"]) > 1:
                            go(a, food["p"])
                    if math.dist(a["p"], food["p"]) <= 1:
                        food["health"] -= k["damage"] * 2
                        if food["health"] <= 0:
                            self._kill(prey[0][1], rng, share=.5)
                            for _, j in beasts(a["p"], 10, [a["kind"]]):
                                self.animals[j]["fed"] = self.turn
                    continue
                if hungry and night and alone and not weak:
                    chase(a, k, alone[0])
                    continue
                if close and close[0][0] < 10:  # otherwise wolves keep away from people
                    for _ in range(k["speed"]):
                        go(a, people[close[0][1]], away=True)
                    continue
            if rng.random() < (.1 if night and way == "shy" else .3):
                kin = beasts(p, 12, [a["kind"]])
                far = kin[-1] if kin else (0, i)
                go(a, self.animals[far[1]]["p"] if far[0] > 6 else None)
        # New ones are born where there are at least two, up to what the land can feed.
        homes = {}
        for i in active:
            if i in self.animals:
                a = self.animals[i]
                homes.setdefault((a["kind"], a["p"][0] // CHUNK, a["p"][1] // CHUNK), []).append(a["p"])
        for (kind, _, _), spots in sorted(homes.items()):
            k = all_kinds.get(kind)
            if k and 2 <= len(spots) < k["most"] and rng.random() < k["breed"] * len(spots):
                x, y = spots[0]
                for dx, dy in around(2):
                    q = x + dx, y + dy
                    if q not in taken and (self.ground.get(q) == "water" if k["way"] == "swims" else not self.blocked(q, animal=True)):
                        self._animal(kind, q, rng)
                        break

    # ---- the rest

    def _free(self, near, reach):
        """The closest square where a new person can stand."""
        standing = set(self.pos.values()) | {a["p"] for a in self.animals.values()}
        for dx, dy in around(reach):
            p = near[0] + dx, near[1] + dy
            if p not in standing and not self.blocked(p):
                return p

    def _grow(self, rng):
        """Ripe plants drop seeds nearby. Half of those that land on plain dirt grow. The last seed ends the plant.
        Trees, grass and clay come back, and fires go out."""
        standing = set(self.pos.values())
        for p in sorted(self.plants):
            ripe = self.turn + 1 - self.plants[p] - RIPE_AT // (2 if p in self.tilled else 1)
            if ripe <= 0 or ripe % SEED_EVERY:
                continue
            q = p[0] + rng.randint(-SEED_M, SEED_M), p[1] + rng.randint(-SEED_M, SEED_M)
            if rng.random() < TAKES_ROOT and self.ground.get(q, "tilled_soil") == "tilled_soil" and q not in standing:
                self.plants[q] = self.turn + 1
                self.ground[q] = PLANTS[0]
            if ripe >= SEED_EVERY * SEEDS:
                del self.plants[p]
                self._clear(p)
        for p, (when, kind) in list(self.regrow.items()):
            if self.turn >= when:
                if p not in self.ground and p not in standing and p not in self.piles and all(a["p"] != p for a in self.animals.values()):
                    self.ground[p] = kind
                    del self.regrow[p]
                elif p in self.ground:
                    del self.regrow[p]
        for p, until in list(self.resting.items()):
            if self.turn >= until:
                del self.resting[p]
                self._clear(p)
        for p, until in list(self.fires.items()):
            if self.turn >= until or self.ground.get(p) is None:
                for item, (low, high) in self._square(p).get("leaves", {}).items():
                    self._pile(p, item, rng.randint(low, high))
                del self.fires[p]
                self._clear(p)

    def _move(self, moving, start, at, stopped):
        """Moves everyone who can move and returns them. moving is in random order: the first one
        to want a square wins it."""
        first = {}
        for n, p in moving.items():
            if p not in stopped:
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

    # ---- what one person gets to see

    def _left(self, s):
        i = self.things["items"].get(s[0], {})
        return f" ({s[2]} uses left)" if "uses" in i else f" ({s[2]} drinks in it)" if "holds" in i else ""

    def observe(self, name, heard=(), saw=()):
        """People, animals and squares in view, nearest first."""
        me, (far, r) = self.pos[name], self.sight(self.pos[name])
        x, y = me
        people = sorted((math.dist(me, p), n, p) for n, p in self.pos.items()
                        if n != name and math.dist(me, p) <= far and self.visible(me, p))
        animals = sorted((math.dist(me, a["p"]), i, a) for i, a in self.animals.items()
                         if abs(a["p"][0] - x) <= far and abs(a["p"][1] - y) <= far and math.dist(me, a["p"]) <= far and self.visible(me, a["p"]))
        seen, piles, water = {}, [], []
        for dx, dy in around(r):
            p = x + dx, y + dy
            kind = self.ground.get(p)
            if (kind and kind != "water" or p in self.piles) and self.visible(me, p):
                if kind:
                    seen.setdefault(kind, []).append(list(p))
                if p in self.piles:
                    piles.append({"x": p[0], "y": p[1], "things": words(self.piles[p])})
        for dx, dy in around(far):
            if self.ground.get((x + dx, y + dy)) == "water" and self.visible(me, (x + dx, y + dy)):
                water.append([x + dx, y + dy])
                if len(water) == 2:
                    break
        listed = {k: v if len(v) <= LISTED else [*v[:LISTED], f"and {len(v) - LISTED} more"]
                  for k, v in sorted(seen.items(), key=lambda kv: (kv[0] not in PLANTS, kv[0]))}
        energy, cycle, slot = self.energy[name], (self.turn - 1) % (DAY + NIGHT), self.held(name)
        offers = [{"from": n, "offer": o["kind"], **({"you_get": f"{o['gives'][1]} {o['gives'][0]}",
                                                     "you_give": f"{o['gets'][1]} {o['gets'][0]}"} if o["gives"] else {}),
                   "open_for_turns": left} for n, o in sorted(self.offers.items())
                  if o["to"] == name and (left := o["turn"] + OFFER_TURNS + 1 - self.turn) > 0 and n in self.pos
                  and math.dist(me, self.pos[n]) == 1]
        chests = [{"x": x + dx, "y": y + dy, "holds": words(self.chests[x + dx, y + dy]) or "nothing"}
                  for dx, dy in DIRECTIONS.values() if (x + dx, y + dy) in self.chests]
        return {"turn": self.turn, **({"time": "night", "morning_in": DAY + NIGHT - cycle} if self.is_night() else
                                      {"time": "day", "night_in": DAY - cycle}),
                "age": self.age(name), "turns_left_to_live": MAX_AGE - self.age(name),
                "energy": energy, "water": self.water[name], "position": [x, y],
                "slots": {str(i + 1): f"{s[1]} {s[0]}{self._left(s)}" for i, s in enumerate(self.bag[name]) if s},
                "in_your_hand": f"slot {self.hand[name] + 1}: {slot[0] if slot else 'nothing'}",
                "you_see": {"people": [{"name": n, "x": p[0], "y": p[1], **({"holding": s[0]} if (s := self.held(n)) else {}),
                                        **({"asleep": True} if n in self.asleep else {})} for _, n, p in people[:12]],
                            **({"more_people": len(people) - 12} if len(people) > 12 else {}),
                            **({"animals": [[a["kind"], *a["p"]] for _, _, a in animals[:8]]} if animals else {}),
                            **({"things_on_the_ground": piles[:8]} if piles else {}),
                            **({"nearest_water": water} if water else {}), **listed, **({"next_to_you": chests} if chests else {})},
                "you_saw": list(saw), "heard": list(heard), **({"offers_to_you": offers} if offers else {})}
