import asyncio
import json
import math
import tempfile
import unittest
from unittest import mock

from agents import AgentError, FakeBrain, history_line, parse_action
from claude_code import parse_output
from sim import Sim
from world import World


def do(body="wait", voice=None, **kw):
    return {"body": {"tool": body, **kw}, "voice": {"tool": voice[0], "text": voice[1]} if voice else None}


def bag(ripe=0, stone=0, seed=0):
    return {"ripe_food": ripe, "seed": seed, "stone": stone}


def mv(d):
    return do("move", direction=d)


class WorldTest(unittest.TestCase):
    def world(self, **pos):
        w = World(100, 1)
        w.pos, w.energy, w.ground, w.plants = dict(pos), {n: 100 for n in pos}, {}, {}
        w.bag, w.born = {n: bag() for n in pos}, {n: 1 for n in pos}
        return w

    def test_start_is_spread_out_in_the_middle(self):
        w = World(250, 25)
        self.assertEqual(len({((x - 75) // 20, (y - 75) // 20) for x, y in w.pos.values()}), 25)
        self.assertTrue(all(75 <= c < 175 for p in w.pos.values() for c in p))
        self.assertEqual(len(set(World(100, 2000).pos.values())), 2000)

    def test_edge_stone_standing_person_and_swap_block(self):
        w = self.world(A=(0, 0), B=(5, 5), C=(6, 5), D=(20, 20), E=(21, 20), F=(30, 30))
        w.ground = {(31, 30): "stone"}
        r = w.step({"A": mv("left"), "B": mv("right"), "C": do(), "D": mv("right"), "E": mv("left"), "F": mv("right")})
        self.assertEqual([r[n]["ok"] for n in "ABCDEF"], [False, False, True, False, False, False])

    def test_following_works_and_blocked_chain_stays(self):
        w = self.world(A=(5, 5), B=(6, 5))
        w.step({"A": mv("right"), "B": mv("right")})
        self.assertEqual(w.pos, {"A": (6, 5), "B": (7, 5)})
        w = self.world(A=(98, 5), B=(99, 5))
        w.step({"A": mv("right"), "B": mv("right")})
        self.assertEqual(w.pos, {"A": (98, 5), "B": (99, 5)})

    def test_same_square_and_same_food_have_one_winner(self):
        w = self.world(A=(5, 5), B=(7, 5))
        r = w.step({"A": mv("right"), "B": mv("left")})
        self.assertEqual(sorted([r["A"]["ok"], r["B"]["ok"]]), [False, True])
        w = self.world(A=(5, 5), B=(7, 5))
        w.ground = {(6, 5): "ripe_food"}
        r = w.step({"A": do("pick_up", direction="right"), "B": do("pick_up", direction="left")})
        self.assertEqual(sorted([r["A"]["ok"], r["B"]["ok"]]), [False, True])
        self.assertEqual((w.bag["A"]["ripe_food"] + w.bag["B"]["ripe_food"], w.ground), (1, {}))

    def test_seeing_distances_and_stone_blocks_the_view(self):
        w = self.world(A=(50, 50), B=(80, 50), C=(50, 81), D=(50, 40), E=(53, 47))
        w.ground = {(50, 45): "stone", (50, 43): "ripe_food", (50, 60): "ripe_food", (61, 50): "ripe_food", (50, 50): "ripe_food"}
        see = w.observe("A")["you_see"]
        self.assertEqual(see, {"people": [{"name": "E", "x": 53, "y": 47}, {"name": "B", "x": 80, "y": 50}],
                               "ripe_food": [[50, 50], [50, 60]], "stone": [[50, 45]]})

    def test_seeing_is_mutual(self):
        w = World(100, 60, seed=4)
        sees = {(a, p["name"]) for a in w.pos for p in w.observe(a)["you_see"]["people"]}
        self.assertTrue(len(sees) > 100)
        self.assertEqual(sees, {(b, a) for a, b in sees})

    def test_end_of_the_world_is_seen(self):
        w = self.world(A=(3, 95), B=(50, 50))
        self.assertEqual(w.observe("A")["you_see"]["world_ends_at"], ["x=0", "y=99"])
        self.assertNotIn("world_ends_at", w.observe("B")["you_see"])

    def test_talking_is_free(self):
        w = self.world(A=(5, 5))
        w.step({"A": do(voice=("shout", "x"))})
        self.assertEqual(w.energy["A"], 99)

    def test_whisper_say_shout_ranges(self):
        for how, heard in (("whisper", "B"), ("say", "BC"), ("shout", "BCD")):
            w = self.world(A=(0, 0), B=(1, 1), C=(0, 10), D=(30, 0), E=(31, 0))
            r = w.step({"A": do(voice=(how, "x"))})
            self.assertEqual("".join(n for n in "BCDE" if r[n]["heard"]), heard)

    def test_carrying_eating_breaking_placing(self):
        w = self.world(A=(5, 5))
        w.ground = {(5, 5): "ripe_food", (6, 5): "stone"}
        w.energy["A"] = 50
        eat = do("eat", item="ripe_food")
        for act, energy, carried in ((do("pick_up", direction="here"), 49, bag(1)), (do("break", direction="right"), 44, bag(1, 1)),
                                     (eat, 63, bag(0, 1)), (eat, 62, bag(0, 1)), (do("place", direction="up"), 60, bag())):
            w.step({"A": act})
            self.assertEqual((w.energy["A"], w.bag["A"]), (energy, carried))
        self.assertEqual(w.ground, {(5, 4): "stone"})

    def test_inventory_limit_giving_and_placing_on_people(self):
        w = self.world(A=(5, 5), B=(6, 5))
        w.ground, w.bag["A"], w.bag["B"] = {(5, 4): "ripe_food"}, bag(20, 21), bag(48)
        give = do("give", direction="right", item="ripe_food", amount=2)
        for act, ok in ((do("pick_up", direction="up"), False), (do("place", direction="right"), False),
                        (do("place", direction="up"), False), (give, True), (give, False)):
            self.assertEqual(w.step({"A": act})["A"]["ok"], ok)
        self.assertEqual((w.bag["A"], w.bag["B"]), (bag(18, 21), bag(50)))

    def test_plants_ripen_spread_and_wither(self):
        w = self.world(A=(5, 5))
        w.ground, w.plants, stages = {(50, 50): "small_food"}, {(50, 50): 1}, {}
        for _ in range(185):
            w.energy["A"] = 100
            stages.setdefault(w.ground.get((50, 50)), w.turn)
            w.step({})
        self.assertEqual(stages, {"small_food": 1, "half_grown_food": 31, "ripe_food": 61, None: 181})
        w = self.world(A=(5, 5))
        w.plants = {(x, y): 1 for x in range(20, 99, 6) for y in range(20, 99, 6)}
        w.ground = dict.fromkeys(w.plants, "small_food")
        first = len(w.plants)
        for _ in range(101):
            w.step({})
        self.assertTrue(.3 < len(w.plants) / first - 1 < .7)
        self.assertEqual(w.ground.keys(), w.plants.keys())

    def test_harvest_seeds_planting_and_unripe(self):
        got = set()
        for turn in range(1, 30):
            w = self.world(A=(5, 5))
            w.turn, w.ground, w.plants = turn, {(6, 5): "ripe_food", (4, 5): "half_grown_food", (5, 6): "ripe_food"}, {(6, 5): turn - 70, (4, 5): turn - 40}
            w.step({"A": do("pick_up", direction="right")})
            got.add(w.bag["A"]["seed"])
            before = dict(w.bag["A"])
            self.assertEqual(before["ripe_food"], 2)
            self.assertTrue(w.step({"A": do("pick_up", direction="left")})["A"]["ok"])  # unripe: gone, nothing gained
            self.assertEqual((w.bag["A"], w.ground.get((4, 5)), (4, 5) in w.plants), (before, None, False))
            w.step({"A": do("pick_up", direction="down")})  # loose food has no seeds
            self.assertEqual(w.bag["A"], {**before, "ripe_food": 3})
        self.assertEqual(got, {1, 2})
        w.step({"A": do("plant", direction="right")})
        self.assertEqual((w.ground, w.bag["A"]["seed"]), ({(6, 5): "small_food"}, before["seed"] - 1))
        self.assertFalse(w.step({"A": do("plant", direction="right")})["A"]["ok"])
        for _ in range(60):
            w.step({})
        self.assertEqual(w.ground, {(6, 5): "ripe_food"})
        w.bag["A"], w.energy["A"] = bag(49, 0, 0), 100
        w.step({"A": do("pick_up", direction="right")})  # room for one food, no slot for the seeds
        self.assertEqual(w.bag["A"], bag(50))

    def test_trade_needs_both_and_is_all_or_nothing(self):
        def trade(way, a, b):
            return do("trade", direction=way, give_item=a[0], give_amount=a[1], get_item=b[0], get_amount=b[1])
        food, stone = ("ripe_food", 2), ("stone", 3)
        w = self.world(A=(5, 5), B=(6, 5), C=(7, 5))
        w.bag["A"], w.bag["B"] = bag(4), bag(0, 6)
        self.assertFalse(w.step({"A": trade("right", food, stone)})["A"]["done"])
        self.assertEqual(w.observe("B")["offers_to_you"], [{"from": "A", "offer": "trade", "you_get": "2 ripe_food",
                                                             "you_give": "3 stone", "open_for_turns": 3}])
        self.assertNotIn("offers_to_you", w.observe("C"))
        self.assertFalse(w.step({"B": trade("left", ("stone", 2), food)})["B"]["done"])  # other terms
        r = w.step({"B": trade("left", stone, food)})
        self.assertTrue(r["B"]["done"])
        self.assertEqual((w.bag["A"], w.bag["B"]), (bag(2, 3), bag(2, 3)))
        self.assertEqual((r["A"]["saw"], r["C"]["saw"]), (["B traded 3 stone for 2 ripe_food with you"], ["B traded 3 stone for 2 ripe_food with A"]))
        self.assertFalse(w.step({"B": trade("left", stone, food)})["B"]["done"])  # the offer is used up
        w.offers = {}
        r = w.step({"A": trade("right", food, stone), "B": trade("left", stone, food)})  # both at once
        self.assertEqual((r["A"]["done"] + r["B"]["done"], w.bag["A"], w.bag["B"]), (1, bag(0, 6), bag(4)))
        w.step({"A": trade("right", ("stone", 1), ("ripe_food", 1))})
        for _ in range(3):
            w.step({})
        self.assertNotIn("offers_to_you", w.observe("B"))
        self.assertFalse(w.step({"B": trade("left", ("ripe_food", 1), ("stone", 1))})["B"]["done"])  # too late

    def test_hitting_kills_and_drops_everything(self):
        w = self.world(A=(5, 5), B=(6, 5), C=(20, 5), D=(60, 5))
        w.energy["B"], w.bag["B"] = 16, bag(3, 2)
        r = w.step({"A": do("hit", direction="right"), "B": mv("right")})  # stepping away doesn't help
        self.assertEqual((r["C"]["saw"], r["D"]["saw"]), (["A hit B", "B died from being hit"], []))
        self.assertEqual((w.energy["A"], sorted(w.pos)), (96, ["A", "C", "D"]))
        self.assertEqual(sorted(w.ground.values()), ["ripe_food"] * 3 + ["stone"] * 2)
        self.assertNotIn(w.ground.get((5, 5)), ["stone"])
        self.assertEqual(w.plants, {})

    def test_night_sleep_and_waking(self):
        w = self.world(A=(50, 50), B=(51, 50), C=(57, 50))
        w.energy["A"], w.ground = 50, {(50, 53): "ripe_food"}
        self.assertFalse(w.step({"A": do("sleep")})["A"]["ok"])
        self.assertEqual(w.energy["A"], 49)
        w.turn = 81
        self.assertEqual((w.observe("A")["morning_in"], [p["name"] for p in w.observe("A")["you_see"]["people"]],
                          "ripe_food" in w.observe("A")["you_see"]), (20, ["B"], False))
        w.step({"A": do("sleep"), "B": do("sleep")})
        r = w.step({"A": mv("up"), "C": do(voice=("shout", "x"))})  # asleep: doesn't move, doesn't hear
        self.assertEqual((w.pos["A"], w.energy["A"], r["A"]["heard"], w.asleep), ((50, 50), 51, [], {"A", "B"}))
        w.asleep.discard("B")
        r = w.step({"B": do("hit", direction="left")})
        self.assertEqual((r["A"]["saw"], w.asleep, w.energy["A"]), (["B hit you"], set(), 37))
        w.step({"A": do("sleep")})
        while w.turn < 101:
            self.assertEqual(w.asleep, {"A"})
            w.step({})
        self.assertEqual(w.asleep, set())

    def test_children(self):
        w = self.world(A=(5, 5), B=(6, 5))
        w.named = 25
        w.step({"A": do("have_child", direction="right")})
        r = w.step({"B": do("have_child", direction="left")})
        self.assertEqual((w.energy["A"], w.energy["B"], w.energy["Alva"]), (73, 74, 50))
        self.assertEqual((w.parents, w.age("Alva"), r["A"]["saw"]), ({"Alva": ["B", "A"]}, 0, ["Alva was born, child of B and you"]))
        self.assertEqual(len(set(w.pos.values())), 3)
        w.energy["A"] = 49
        w.step({"B": do("have_child", direction="left")})
        self.assertFalse(w.step({"A": do("have_child", direction="right")})["A"]["ok"])

    def test_old_age(self):
        w = self.world(A=(5, 5), B=(50, 50))
        w.turn, w.born["B"] = 249, 100
        self.assertEqual((w.observe("A")["age"], w.observe("A")["turns_left_to_live"]), (248, 2))
        self.assertFalse(w.step({})["A"]["gone"])
        self.assertTrue(w.step({})["A"]["gone"])
        self.assertEqual(w.events[0]["text"], "{0} died of old age")
        ages = sorted(World().age(n) for n in World().pos)
        self.assertEqual((ages[0], ages[-1], len(set(ages))), (0, 100, 25))

    def test_death(self):
        w = self.world(A=(5, 5), B=(9, 9))
        w.energy["A"] = 2
        self.assertTrue(w.step({"A": mv("up")})["A"]["gone"])
        self.assertEqual(list(w.pos), ["B"])

    def test_ground_is_mixed_and_off_people(self):
        w = World()
        kinds = list(w.ground.values())
        self.assertTrue(250 < len(kinds) - kinds.count("stone") < 450 and 1200 < kinds.count("stone") < 4500, (kinds.count("ripe_food"), kinds.count("stone")))
        self.assertFalse(w.ground.keys() & set(w.pos.values()))


class SimTest(unittest.IsolatedAsyncioTestCase):
    async def test_history_only_grows_and_run_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            s = Sim(FakeBrain(), d)
            await s.step()
            before = s.prompt("Anna")[:-1]
            self.assertIn("# Wiki", before[0]["text"])
            for _ in range(6):
                await s.step()
            after = s.prompt("Anna")
            strip = lambda bs: [b["text"] for b in bs]
            self.assertEqual(strip(after)[:len(before)], strip(before))
            self.assertEqual([i for i, b in enumerate(after) if "cache_control" in b], [len(after) - 2])
            r = Sim(FakeBrain(), d)
            self.assertEqual((r.history, r.world.pos, r.world.turn, r.heard), (s.history, s.world.pos, 8, s.heard))
            self.assertEqual(vars(r.world), vars(s.world))

    async def test_world_runs_until_everyone_is_gone_and_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            s = Sim(FakeBrain(delay=0), d, size=20, agents=4)
            with self.assertRaisesRegex(AgentError, "Everyone is gone"):
                for _ in range(1000):
                    await s.step()
            self.assertEqual(sum(len(t["gone"]) for t in s.turns), len(s.world.born))
            self.assertEqual(Sim(FakeBrain(), d).world.pos, {})

    @mock.patch.dict("world.ENERGY", wait=.5)  # nobody eats here, and they must live until the night
    async def test_family_at_night_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            class Parents(FakeBrain):
                async def think(self, blocks, name):
                    a, b = list(s.world.pos)[:2]
                    (ax, ay), (bx, by) = s.world.pos[a], s.world.pos[b]
                    way = lambda x, y, u, v: "right" if u > x else "left" if u < x else "down" if v > y else "up"
                    near = abs(ax - bx) + abs(ay - by) == 1
                    tool, args = "wait", {}
                    if s.world.is_night():
                        tool = "sleep"
                    elif name in (a, b) and not s.world.parents and (near or name == a):
                        tool = "have_child" if near else "move"
                        args = {"direction": way(ax, ay, bx, by) if name == a else way(bx, by, ax, ay)}
                    return {"tool_calls": [{"function": {"name": tool, "arguments": json.dumps(args)}}]}, {"cost": 1}
            s = Sim(Parents(delay=0), d, size=12, agents=3, seed=1)
            for _ in range(90):
                await s.step()
            self.assertEqual(len(s.world.pos), 4)
            child = list(s.world.parents)[0]
            self.assertIn("You are the child of", s.prompt(child)[0]["text"])
            self.assertEqual((s.turns[-1]["asleep"], s.turns[-1]["acts"]), (sorted(s.world.pos), {}))
            self.assertEqual(vars(Sim(Parents(), d).world), vars(s.world))

    async def test_old_run_gets_farming_from_now_on(self):
        with tempfile.TemporaryDirectory() as d:
            s = Sim(FakeBrain(seed=3, delay=0), d, size=30)
            s.world.farming_from = math.inf
            for _ in range(12):
                await s.step()
            meta = json.load(open(d + "/meta.json", encoding="utf-8"))
            del meta["farming_from"]
            json.dump(meta, open(d + "/meta.json", "w", encoding="utf-8"))
            r = Sim(FakeBrain(seed=3, delay=0), d)
            self.assertEqual((r.world.farming_from, r.world.pos, r.world.ground), (13, s.world.pos, s.world.ground))
            self.assertIn("News", r.now("Anna")["you_saw"][-1])
            for _ in range(12):
                await r.step()
            self.assertNotIn("News", str(r.now("Anna")))
            self.assertIn("News", r.history["Anna"][12])
            self.assertEqual(vars(Sim(FakeBrain(), d).world), vars(r.world))

    async def test_failed_call_keeps_paid_answers(self):
        class Flaky(FakeBrain):
            calls = 0

            async def think(self, blocks, name):
                self.calls += 1
                if self.calls == 3:
                    raise AgentError("down")
                m, u = await super().think(blocks, name)
                return m, {**u, "cost": 1}
        with tempfile.TemporaryDirectory() as d:
            b = Flaky(delay=0)
            s = Sim(b, d)
            with self.assertRaises(AgentError):
                await s.step()
            self.assertEqual((s.world.turn, s.money), (1, 24))
            await s.step()
            self.assertEqual((s.world.turn, s.money, b.calls), (2, 25, 26))
            self.assertEqual(Sim(FakeBrain(), d).money, 25)

    def test_claude_code_output(self):
        lines = [json.dumps(e) for e in (
            {"type": "assistant", "message": {"content": [{"type": "thinking", "thinking": "hm"}]}},
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "mcp__world__shout", "input": {"text": "hej"}}]}},
            {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {"seven_day": {"utilization": .5}}}},
            {"type": "result", "subtype": "error_max_turns", "is_error": True, "usage": {
                "input_tokens": 0, "cache_read_input_tokens": 1000000, "output_tokens": 100000}})]
        m, u, week, error = parse_output(lines, "claude-sonnet-5-6")
        self.assertEqual((parse_action(m), m["reasoning"], week, error), (do(voice=("shout", "hej")), "hm", .5, None))
        self.assertAlmostEqual(u["cost"], 1.1)
        self.assertIsNotNone(parse_output([], "x")[3])

    def test_one_body_and_one_voice_tool_count(self):
        call = lambda n, **a: {"function": {"name": n, "arguments": json.dumps(a)}}
        m = {"tool_calls": [call("say", text="hi"), call("move", direction="up"), call("wait"), call("shout", text="no")]}
        self.assertEqual(parse_action({"tool_calls": [call("give", direction="up", item="gold", amount=1), call("give", direction="up", item="ripe_food", amount="2")]}),
                         do("give", direction="up", item="ripe_food", amount=2))
        a = parse_action(m)
        self.assertEqual(a, do("move", ("say", "hi"), direction="up"))
        self.assertTrue(history_line({"turn": 1}, a).endswith('\n-> move up, say "hi"'))
        self.assertEqual(parse_action({"content": "hm"}), do())


if __name__ == "__main__":
    unittest.main()
