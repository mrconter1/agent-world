import asyncio
import json
import math
import os
import tempfile
import unittest

from agents import FakeBrain, build_prompt, parse_action
from claude_code import parse_output
from names import make_names
from sim import Sim
from world import (CHILD_ENERGY, DAY, HARVEST_FOOD, HEARD, MAX_AGE, MAX_ENERGY, MAX_WATER, NIGHT, RIPE_AT, SLOTS, SOIL_HARVESTS, SOIL_RESTS, START, World, check_things, count)

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "things.json"), encoding="utf-8") as f:
    THINGS = check_things(json.load(f))


def do(tool, slot=None, voice=None, **more):
    return {"body": {"tool": tool, **more}, "voice": voice, "slot": slot}


def mv(d):
    return do("move", direction=d)


def world(**pos):
    """An empty endless plain with these people on it."""
    w = World(THINGS, len(pos), 1, area=60)
    for k in ("ground", "plants", "piles", "chests", "fires", "regrow", "worn", "harvests", "resting", "animals"):
        getattr(w, k).clear()
    w._make_land = lambda *_: None
    for old, (new, p) in zip(list(w.pos), pos.items()):
        for d in (w.pos, w.energy, w.water, w.bag, w.hand, w.knows, w.born):
            d[new] = d.pop(old)
        w.pos[new], w.born[new], w.energy[new], w.water[new] = p, 1, MAX_ENERGY, MAX_WATER
    return w


def bag(w, n, **things):
    w.bag[n] = [[k, v, w._new(k)] for k, v in things.items()] + [None] * (SLOTS - len(things))


def beast(w, kind, p, **more):
    i = w.next_animal
    w.animals[i] = {"kind": kind, "p": p, "health": THINGS["animals"][kind]["health"], "tired": 0, "fed": 0, "angry": None, **more}
    w.next_animal += 1
    return i


class WorldTest(unittest.TestCase):
    def test_same_seed_same_world(self):
        a, b = World(THINGS, 10, 5), World(THINGS, 10, 5)
        for _ in range(5):
            a.step({n: mv("up") for n in a.pos})
            b.step({n: mv("up") for n in b.pos})
        self.assertEqual(json.dumps(a.save()), json.dumps(b.save()))

    def test_land_does_not_depend_on_who_comes_first(self):
        a, b = World(THINGS, 1, 5), World(THINGS, 1, 5)
        for w, places in (a, [(500, 500), (560, 500)]), (b, [(560, 500), (500, 500)]):
            for p in places:
                w._make_land([p], 10)
        self.assertEqual({p: k for p, k in a.ground.items() if p[0] > 480}, {p: k for p, k in b.ground.items() if p[0] > 480})

    def test_land_grows_where_people_go(self):
        w = World(THINGS, 1, 1)
        n = next(iter(w.pos))
        w.pos[n] = (-3000, 4000)
        w.step({})
        self.assertTrue(any(math.dist(p, w.pos[n]) < 60 for p in w.ground))

    def test_saved_world_goes_on_the_same(self):
        a = World(THINGS, 20, 3)
        for _ in range(3):
            a.step({n: mv("left") for n in a.pos})
        b = World.load(json.loads(json.dumps(a.save())), THINGS)
        for _ in range(5):
            a.step({n: mv("down") for n in a.pos})
            b.step({n: mv("down") for n in b.pos})
        self.assertEqual(json.dumps(a.save()), json.dumps(b.save()))

    def test_moving(self):
        w = world(A=(0, 0), B=(1, 0), C=(5, 5), D=(7, 5), E=(0, 9))
        w.ground[0, 8] = "rock"
        r = w.step({"A": mv("right"), "B": mv("right"), "C": mv("right"), "D": mv("left"), "E": mv("up")})
        self.assertEqual((w.pos["A"], w.pos["B"], w.pos["E"]), ((1, 0), (2, 0), (0, 9)))
        self.assertEqual(r["C"]["ok"] + r["D"]["ok"], 1)
        r = w.step({"A": mv("right"), "B": mv("left")})
        self.assertFalse(r["A"]["ok"] or r["B"]["ok"])

    def test_thirst_and_drinking(self):
        w = world(A=(0, 0), B=(9, 9))
        w.water["A"], w.water["B"] = 5, 1
        w.ground[1, 0] = "water"
        r = w.step({"A": do("drink"), "B": do("wait")})
        self.assertEqual(w.water["A"], MAX_WATER)
        self.assertTrue(r["B"]["gone"])
        self.assertIn("you died of thirst", r["B"]["saw"])

    def test_jug_carries_water(self):
        w = world(A=(0, 0))
        bag(w, "A", jug=1)
        self.assertFalse(w.step({"A": do("drink")})["A"]["ok"])
        w.ground[1, 0] = "water"
        w.step({"A": do("use", direction="right")})
        w.ground.clear()
        for left in (2, 1, 0):
            self.assertTrue(w.step({"A": do("drink")})["A"]["ok"])
            self.assertEqual(w.held("A")[2], left)
        self.assertFalse(w.step({"A": do("drink")})["A"]["ok"])

    def test_harvest_plant_and_grow(self):
        w = world(A=(0, 0))
        w.ground[1, 0], w.plants[1, 0] = "ripe_food", 1 - RIPE_AT
        w.ground[0, 1], w.plants[0, 1] = "small_food", 1
        w.step({"A": do("use", direction="right")})
        self.assertEqual(count(w.bag["A"], "ripe_food"), HARVEST_FOOD)
        seeds = count(w.bag["A"], "seed")
        self.assertIn(seeds, (1, 2))
        w.step({"A": do("use", direction="down")})
        self.assertEqual((count(w.bag["A"], "ripe_food"), count(w.bag["A"], "seed")), (HARVEST_FOOD, seeds))
        w.step({"A": do("place", slot=2, direction="left")})
        self.assertEqual(w.ground[-1, 0], "small_food")

    def test_tilled_soil_ripens_faster(self):
        w = world(A=(0, 0))
        bag(w, "A", hoe=1, seed=2)
        w.step({"A": do("use", direction="right")})
        w.step({"A": do("place", slot=2, direction="right")})
        w.step({"A": do("place", direction="left")})
        for _ in range(RIPE_AT // 2):
            w.energy["A"] = 100
            w.step({})
        self.assertEqual((w.ground[1, 0], w.ground[-1, 0]), ("ripe_food", "half_grown_food"))
        w.step({"A": do("use", direction="right")})
        self.assertEqual(w.ground[1, 0], "tilled_soil")

    def test_swimming(self):
        w = world(A=(0, 0), B=(0, 5))
        w.ground.update({(1, 0): "water", (2, 0): "water", (1, 5): "water"})
        w.energy["B"], w.water["A"] = 6, 50
        r = w.step({"A": mv("right"), "B": mv("right")})
        self.assertEqual((w.pos["A"], w.energy["A"]), ((1, 0), MAX_ENERGY - 6))
        self.assertIn("you died of exhaustion in the water", r["B"]["saw"])
        w.step({"A": mv("right")})
        w.step({"A": mv("right")})
        self.assertEqual((w.pos["A"], w.energy["A"]), ((3, 0), MAX_ENERGY - 14))
        w.pos["A"], w.turn = (1, 0), DAY + 1
        self.assertTrue(w.step({"A": do("drink")})["A"]["ok"])
        self.assertEqual(w.water["A"], MAX_WATER)
        self.assertFalse(w.step({"A": do("sleep")})["A"]["ok"])

    def test_soil_wears_out_rests_and_a_hoe_mends_it(self):
        for hoe in False, True:
            w = world(A=(0, 0))
            for i in range(SOIL_HARVESTS):
                w.ground[1, 0], w.plants[1, 0] = "ripe_food", w.turn - RIPE_AT
                w.step({"A": do("use", direction="right")})
            self.assertEqual(w.ground[1, 0], "worn_out_soil")
            bag(w, "A", seed=2, hoe=1)
            self.assertFalse(w.step({"A": do("place", direction="right")})["A"]["ok"])
            if hoe:
                w.step({"A": do("use", slot=2, direction="right")})
                self.assertEqual(w.ground[1, 0], "tilled_soil")
            else:
                w.turn += SOIL_RESTS
                w.born["A"] = w.turn
                w.step({})
            self.assertTrue(w.step({"A": do("place", slot=1, direction="right")})["A"]["ok"])

    def test_plants_never_lock_anyone_in(self):
        w = world(A=(0, 0))
        w.ground[1, 0], w.plants[1, 0] = "small_food", 1
        self.assertTrue(w.step({"A": mv("right")})["A"]["ok"])
        self.assertEqual(w.ground[1, 0], "small_food")

    def test_start_differs_and_a_crowd_gets_more_food(self):
        w = World(THINGS, 100, 1, 100)
        for have in w.energy, w.water:
            self.assertTrue(all(START[0] <= v <= START[1] for v in have.values()) and len(set(have.values())) > 20)
        food = sum(0 <= x < 100 and 0 <= y < 100 for x, y in w.plants)
        wide = World(THINGS, 100, 1, 200)
        self.assertGreater(food, .6 * sum(0 <= x < 200 and 0 <= y < 200 for x, y in wide.plants))

    def test_only_the_nearest_voices_are_heard_in_a_crowd(self):
        w = world(**{f"P{i}": (i, 0) for i in range(12)})
        r = w.step({n: do("wait", voice={"tool": "shout", "text": "Hi"}) for n in w.pos})
        self.assertEqual([h["from"] for h in r["P0"]["heard"]], [f"P{i}" for i in range(1, HEARD + 1)])

    def test_tools_break_things_faster_and_wear_out(self):
        for tool, turns in (None, 6), ("axe", 2):
            w = world(A=(0, 0))
            w.ground[1, 0] = "tree"
            if tool:
                bag(w, "A", **{tool: 1})
            for i in range(turns):
                self.assertEqual(w.ground.get((1, 0)), "tree", (tool, i))
                w.step({"A": do("use", direction="right")})
            self.assertNotIn((1, 0), w.ground)
            self.assertGreaterEqual(count(w.bag["A"], "wood"), 2)
        self.assertEqual(w.held("A")[2], THINGS["items"]["axe"]["uses"] - 2)
        w.held("A")[2], w.ground[1, 0] = 1, "tree"
        self.assertIn("Your axe broke", w.step({"A": do("use", direction="right")})["A"]["saw"])
        self.assertIsNone(w.held("A"))

    def test_crafting(self):
        w = world(A=(0, 0))
        bag(w, "A", stone=5, fibre=5, resin=2)
        t = lambda **k: do("craft", things=[{"item": i, "amount": n} for i, n in k.items()])
        for things, says in (dict(stone=1, resin=1), "Nothing"), (dict(stone=2, fibre=2, resin=1), "almost"), (dict(stone=9), "don't have"):
            r = w.step({"A": t(**things)})["A"]
            self.assertFalse(r["ok"])
            self.assertIn(says, r["saw"][0])
            self.assertEqual(count(w.bag["A"], "stone"), 5)
        r = w.step({"A": t(stone=2, fibre=3, resin=1)})["A"]
        self.assertTrue(r["ok"])
        self.assertIn("You made 1 axe. axe: Fells", r["saw"][0])
        self.assertEqual((count(w.bag["A"], "stone"), count(w.bag["A"], "axe")), (3, 1))

    def test_no_recipe_or_thing_is_given_away_in_the_prompt(self):
        text = build_prompt("A", [], {})[0]["text"].lower()
        for r in THINGS["recipes"]:
            self.assertNotIn(r["makes"], text)

    def test_holding_a_thing_tells_what_it_does_once(self):
        w = world(A=(0, 0), B=(1, 0))
        bag(w, "A", spear=1)
        self.assertTrue(any("spear: A hit" in s for s in w.step({"A": do("give", direction="right", amount=1)})["B"]["saw"]))
        self.assertFalse(any("spear: A hit" in s for s in w.step({})["B"]["saw"]))

    def test_piles_are_picked_up_on_their_own_square(self):
        w = world(A=(0, 0))
        w._pile((1, 0), "wood", 7)
        self.assertEqual(w.observe("A")["you_see"]["things_on_the_ground"], [{"x": 1, "y": 0, "things": "7 wood"}])
        pick = do("pick_up", item="wood", amount=5)
        self.assertFalse(w.step({"A": pick})["A"]["ok"])
        w.step({"A": mv("right")})
        self.assertTrue(w.step({"A": pick})["A"]["ok"])
        self.assertEqual((count(w.bag["A"], "wood"), w.piles[1, 0]), (5, [["wood", 2, None]]))
        w.step({"A": do("drop", amount=5)})
        self.assertEqual(w.piles[1, 0], [["wood", 7, None]])

    def test_full_slots_spill_on_the_ground(self):
        w = world(A=(0, 0))
        w.bag["A"] = [["stone", 10, None] for _ in range(SLOTS)]
        w.ground[1, 0], w.plants[1, 0] = "ripe_food", -RIPE_AT
        w.step({"A": do("use", direction="right")})
        self.assertEqual(count(w.piles[0, 0], "ripe_food"), HARVEST_FOOD)

    def test_chest_and_theft(self):
        w = world(A=(0, 0), B=(2, 0))
        bag(w, "A", chest=1, ripe_food=3)
        w.step({"A": do("place", direction="right")})
        w.step({"A": do("put_in", slot=2, direction="right", amount=3)})
        self.assertEqual(w.observe("B")["you_see"]["next_to_you"], [{"x": 1, "y": 0, "holds": "3 ripe_food"}])
        w.step({"B": do("take_out", direction="left", item="ripe_food", amount=2)})
        self.assertEqual((count(w.bag["B"], "ripe_food"), count(w.chests[1, 0], "ripe_food")), (2, 1))
        for _ in range(3):
            w.step({"A": do("use", direction="right")})
        self.assertEqual((w.chests, w.piles[1, 0], count(w.bag["A"], "chest")), ({}, [["ripe_food", 1, None]], 1))

    def test_door_lets_people_through_but_not_animals(self):
        w = world(A=(0, 0))
        w.ground[1, 0] = "door"
        self.assertTrue(w.blocked((1, 0), animal=True))
        self.assertFalse(w.visible((0, 0), (2, 0)))
        self.assertTrue(w.step({"A": mv("right")})["A"]["ok"])

    def test_bed_and_fire(self):
        w = world(A=(0, 0), B=(20, 0))
        w.turn, w.ground[0, 0] = DAY + 1, "bed"
        w.energy.update(A=50, B=50)
        w.step({n: do("sleep") for n in w.pos})
        self.assertEqual(w.energy, {"A": 53, "B": 51})
        bag(w, "A", campfire=1, raw_meat=1)
        w.asleep = set()
        w.step({"A": do("place", direction="right")})
        self.assertGreater(w.sight((0, 0)), w.sight((20, 0)))
        w.step({"A": do("craft", things=[{"item": "raw_meat", "amount": 1}])})
        self.assertEqual(count(w.bag["A"], "cooked_meat"), 1)
        w.energy["A"], w.turn = 100, w.fires[1, 0]
        w.step({})
        self.assertNotIn((1, 0), w.ground)
        self.assertGreaterEqual(count(w.piles[1, 0], "ash"), 1)

    def test_give_and_trade(self):
        w = world(A=(0, 0), B=(1, 0))
        bag(w, "A", wood=4)
        bag(w, "B", stone=3)
        w.step({"A": do("give", direction="right", amount=1)})
        self.assertEqual(count(w.bag["B"], "wood"), 1)
        w.step({"A": do("trade", direction="right", give_item="wood", give_amount=2, get_item="stone", get_amount=3)})
        self.assertEqual(w.observe("B")["offers_to_you"][0]["you_get"], "2 wood")
        r = w.step({"B": do("trade", direction="left", give_item="stone", give_amount=3, get_item="wood", get_amount=2)})
        self.assertTrue(r["B"]["done"])
        self.assertEqual((count(w.bag["A"], "stone"), count(w.bag["B"], "wood"), count(w.bag["B"], "stone")), (3, 3, 0))

    def test_hitting_people_and_reach(self):
        w = world(A=(0, 0), B=(2, 0))
        self.assertFalse(w.step({"A": do("hit", direction="right")})["A"]["ok"])
        bag(w, "A", spear=1)
        w.energy["B"] = 25
        bag(w, "B", stone=2)
        self.assertEqual(w.observe("B")["you_see"]["people"][0]["holding"], "spear")
        r = w.step({"A": do("hit", direction="right")})
        self.assertTrue(r["B"]["gone"])
        self.assertEqual(w.piles[2, 0], [["stone", 2, None]])

    def test_killed_animals_drop_things(self):
        w = world(A=(0, 0))
        i = beast(w, "sheep", (1, 0), health=10)
        w.step({"A": do("hit", direction="right")})
        self.assertNotIn(i, w.animals)
        self.assertGreaterEqual(count(w.piles[1, 0], "raw_meat"), 2)

    def test_deer_flees_and_boar_strikes_back(self):
        w = world(A=(0, 0))
        deer = beast(w, "deer", (4, 0))
        w.step({})
        self.assertGreater(math.dist(w.animals[deer]["p"], (0, 0)), 4)
        w.animals.clear()
        w.energy["A"] = MAX_ENERGY
        beast(w, "boar", (1, 0))
        r = w.step({"A": do("hit", direction="right")})
        self.assertIn("a boar attacked you", r["A"]["saw"])
        self.assertEqual(w.energy["A"], MAX_ENERGY - 4 - THINGS["animals"]["boar"]["damage"])

    def test_wolves_hunt_the_lonely_at_night_but_shun_fire_and_groups(self):
        def energy_lost(fire=False, others=0, night=True):
            pos = {"A": (0, 0), **{f"P{i}": (0, 1 + i) for i in range(others)}}
            w = world(**pos)
            w.turn = (DAY if night else 0) + 1 + 1000
            w.born = {n: w.turn for n in w.pos}
            if fire:
                w.ground[1, 0], w.fires[1, 0] = "campfire", 9999
            for x in (7, 8, 9):
                beast(w, "wolf", (x, 0))
            for _ in range(6):
                w.step({})
            return 100 - w.energy.get("A", 0) - 6
        self.assertGreater(energy_lost(), 0)
        self.assertEqual((energy_lost(fire=True), energy_lost(others=3), energy_lost(night=False)), (0, 0, 0))

    def test_child(self):
        w = world(A=(0, 0), B=(1, 0))
        w.step({"A": do("have_child", direction="right")})
        r = w.step({"B": do("have_child", direction="left")})
        self.assertTrue(r["B"]["done"])
        child = next(n for n in w.pos if n not in "AB")
        self.assertEqual((w.energy[child], w.water[child], w.parents[child]), (CHILD_ENERGY, MAX_WATER, ["B", "A"]))
        self.assertEqual(w.energy["B"], 100 - 1 - 25)

    def test_old_age(self):
        w = world(A=(0, 0))
        w.born["A"] = 1 - (MAX_AGE - 1)
        self.assertIn("you died of old age", w.step({})["A"]["saw"])

    def test_trees_grow_back(self):
        w = world(A=(0, 0))
        w.regrow[3, 3] = [2, "tree"]
        w.step({})
        self.assertNotIn((3, 3), w.ground)
        w.step({})
        self.assertEqual(w.ground[3, 3], "tree")

    def test_sight_is_the_same_both_ways(self):
        w = World(THINGS, 30, 2)
        people = list(w.pos.values())
        self.assertTrue(all(w.visible(a, b) == w.visible(b, a) for a in people for b in people))

    def test_names_are_unique(self):
        self.assertEqual(len(set(make_names(400))), 400)

    def test_bad_things_are_refused(self):
        for change in (lambda t: t["recipes"].append({"makes": "rocket", "from": {"wood": 1}}),
                       lambda t: t["recipes"].append({"makes": "axe", "from": {"wood": 0}}),
                       lambda t: t["recipes"].append(t["recipes"][0]), lambda t: t["animals"]["wolf"].pop("speed"),
                       lambda t: t["squares"].pop("water")):
            t = json.loads(json.dumps(THINGS))
            change(t)
            with self.assertRaises((ValueError, KeyError)):
                check_things(t)

    def test_parsing_answers(self):
        def msg(*calls):
            return {"tool_calls": [{"function": {"name": n, "arguments": json.dumps(a)}} for n, a in calls]}
        a = parse_action(msg(("select_slot", {"slot": "3"}), ("give", {"direction": "up", "amount": "2"}), ("say", {"text": "Hi"})))
        self.assertEqual((a["slot"], a["body"], a["voice"]), (3, {"tool": "give", "direction": "up", "amount": 2}, {"tool": "say", "text": "Hi"}))
        a = parse_action(msg(("craft", {"things": '[{"item": "wood", "amount": 2}]'})))
        self.assertEqual(a["body"]["things"], [{"item": "wood", "amount": 2}])
        for bad in ("move", {"direction": "north"}), ("craft", {"things": []}), ("craft", {"things": [{"item": "wood"}]}), ("give", {"direction": "up", "amount": 99}):
            self.assertEqual(parse_action(msg(bad))["body"]["tool"], "wait")


class SimTest(unittest.TestCase):
    def test_run_resume_and_live_change(self):
        with tempfile.TemporaryDirectory() as d:
            def sim():
                return Sim(FakeBrain(1, 0), d, agents=12, seed=2, area=60, models=["one", "two"])

            async def go(s, turns):
                for _ in range(turns):
                    await s.step()
            a = sim()
            self.assertEqual(sorted(a.models.values()), ["one"] * 6 + ["two"] * 6)
            asyncio.run(go(a, 4))
            path = os.path.join(d, "things.json")
            t = json.loads(json.dumps(THINGS))
            t["items"]["rope"] = {"about": "Strong."}
            t["recipes"].append({"makes": "rope", "from": {"fibre": 5}})
            with open(path, "w", encoding="utf-8") as f:
                json.dump(t, f)
            before = a.prompt(next(iter(a.world.pos)))[0]
            asyncio.run(go(a, 1))
            self.assertEqual([v["turn"] for v in a.versions], [1, 5])
            self.assertIn("rope", a.world.things["items"])
            self.assertEqual(before, a.prompt(next(iter(a.world.pos)))[0])
            with open(path, "w", encoding="utf-8") as f:
                f.write("{ broken")
            asyncio.run(go(a, 1))
            self.assertIn("not taken in", a.snapshot()["error"])
            with open(os.path.join(d, "turns.jsonl"), "a") as f:  # a turn that never finished
                f.write(json.dumps({"turn": 7}) + "\n")
            b = sim()
            self.assertEqual((b.world.turn, len(b.turns), b.history, b.models), (7, 6, a.history, a.models))
            self.assertEqual(json.dumps(b.world.save()), json.dumps(a.world.save()))
            b.world.step({})
            asyncio.run(go(sim(), 1))
            json.dumps(b.snapshot())

    def test_recipes_are_told_once_and_again_when_they_change(self):
        with tempfile.TemporaryDirectory() as d:
            def sim():
                return Sim(FakeBrain(1, 0), d, agents=3, seed=2, area=60)
            s = sim()
            asyncio.run(s.step())
            s = sim()
            asyncio.run(s.step())
            fixed = s.prompt(next(iter(s.world.pos)))[0]["text"]
            t = json.loads(json.dumps(THINGS))
            t["recipes"].pop()
            with open(os.path.join(d, "things.json"), "w", encoding="utf-8") as f:
                json.dump(t, f)
            asyncio.run(s.step())
            for n in s.world.pos:
                many = len(THINGS["recipes"])
                self.assertEqual([line.count('"makes"') for line in s.history[n]], [many, 0, many - 1])
                self.assertIn("2 wood, 2 fibre, 1 stone", s.history[n][0])
            self.assertEqual(fixed, s.prompt(next(iter(s.world.pos)))[0]["text"])

    def test_children_get_a_model_and_a_prompt(self):
        with tempfile.TemporaryDirectory() as d:
            s = Sim(FakeBrain(1, 0), d, agents=2, seed=2, area=60, models=["one", "two"])
            a, b = s.world.pos
            s.world.pos = {a: (500, 500), b: (501, 500)}
            s.world._make_land(s.world.pos.values(), 42)
            for p in [(x, y) for x in range(495, 506) for y in range(495, 506)]:
                s.world.ground.pop(p, None)
                s.world.plants.pop(p, None)
            s.pending = {n: {"tool_calls": [{"function": {"name": "have_child", "arguments": json.dumps({"direction": way})}}]}
                         for n, way in ((a, "right"), (b, "left"))}
            asyncio.run(s.step())
            child = next(iter(s.world.parents))
            self.assertIn(s.models[child], ("one", "two"))
            self.assertIn("You are the child of", s.prompt(child)[0]["text"])


if __name__ == "__main__":
    unittest.main()
