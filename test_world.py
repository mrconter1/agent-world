import asyncio
import json
import math
import tempfile
import unittest

from agents import AgentError, FakeBrain, build_prompt, history_line, parse_action
from claude_code import parse_output
from sim import Sim
from world import World


def do(body="wait", voice=None, **kw):
    return {"body": {"tool": body, **kw}, "voice": {"tool": voice[0], "text": voice[1]} if voice else None}


def mv(d):
    return do("move", direction=d)


class WorldTest(unittest.TestCase):
    def world(self, **pos):
        w = World(100, 1)
        w.pos, w.energy, w.ground = dict(pos), {n: 100 for n in pos}, {}
        w.bag = {n: {"food": 0, "stone": 0} for n in pos}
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
        w.ground = {(6, 5): "food"}
        r = w.step({"A": do("pick_up", direction="right"), "B": do("pick_up", direction="left")})
        self.assertEqual(sorted([r["A"]["ok"], r["B"]["ok"]]), [False, True])
        self.assertEqual((w.bag["A"]["food"] + w.bag["B"]["food"], w.ground), (1, {}))

    def test_seeing_distances_and_stone_blocks_the_view(self):
        w = self.world(A=(50, 50), B=(80, 50), C=(50, 81), D=(50, 40), E=(53, 47))
        w.ground = {(50, 45): "stone", (50, 43): "food", (50, 60): "food", (61, 50): "food", (50, 50): "food"}
        see = w.observe("A")["you_see"]
        self.assertEqual(see, {"people": [{"name": "E", "x": 53, "y": 47}, {"name": "B", "x": 80, "y": 50}],
                               "food": [[50, 50], [50, 60]], "stone": [[50, 45]]})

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
        self.assertEqual(w.energy["A"], 99.5)

    def test_whisper_say_shout_ranges(self):
        for how, heard in (("whisper", "B"), ("say", "BC"), ("shout", "BCD")):
            w = self.world(A=(0, 0), B=(1, 1), C=(0, 10), D=(30, 0), E=(31, 0))
            r = w.step({"A": do(voice=(how, "x"))})
            self.assertEqual("".join(n for n in "BCDE" if r[n]["heard"]), heard)

    def test_carrying_eating_breaking_placing(self):
        w = self.world(A=(5, 5))
        w.ground = {(5, 5): "food", (6, 5): "stone"}
        w.energy["A"] = 50
        for act, energy, bag in ((do("pick_up", direction="here"), 49, (1, 0)), (do("break", direction="right"), 44, (1, 1)),
                                 (do("eat"), 63, (0, 1)), (do("eat"), 62, (0, 1)), (do("place", direction="up"), 60, (0, 0))):
            w.step({"A": act})
            self.assertEqual((w.energy["A"], tuple(w.bag["A"].values())), (energy, bag))
        self.assertEqual(w.ground, {(5, 4): "stone"})

    def test_inventory_limit_giving_and_placing_on_people(self):
        w = self.world(A=(5, 5), B=(6, 5))
        w.ground, w.bag["A"], w.bag["B"] = {(5, 4): "food"}, {"food": 20, "stone": 21}, {"food": 49, "stone": 0}
        self.assertFalse(w.step({"A": do("pick_up", direction="up")})["A"]["ok"])
        self.assertFalse(w.step({"A": do("place", direction="right")})["A"]["ok"])
        self.assertFalse(w.step({"A": do("place", direction="up")})["A"]["ok"])
        self.assertTrue(w.step({"A": do("give", direction="right", item="food")})["A"]["ok"])
        self.assertFalse(w.step({"A": do("give", direction="right", item="food")})["A"]["ok"])
        self.assertEqual((w.bag["A"], w.bag["B"]), ({"food": 19, "stone": 21}, {"food": 50, "stone": 0}))

    def test_death(self):
        w = self.world(A=(5, 5), B=(9, 9))
        w.energy["A"] = 2
        self.assertTrue(w.step({"A": mv("up")})["A"]["gone"])
        self.assertEqual(list(w.pos), ["B"])

    def test_ground_is_mixed_and_off_people(self):
        w = World()
        kinds = list(w.ground.values())
        self.assertTrue(500 < kinds.count("food") < 900 and 1200 < kinds.count("stone") < 4500, (kinds.count("food"), kinds.count("stone")))
        self.assertFalse(w.ground.keys() & set(w.pos.values()))


class SimTest(unittest.IsolatedAsyncioTestCase):
    async def test_history_only_grows_and_run_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            s = Sim(FakeBrain(), d)
            await s.step()
            before = build_prompt("Anna", s.history["Anna"], s.now("Anna"))[:-1]
            for _ in range(6):
                await s.step()
            after = build_prompt("Anna", s.history["Anna"], s.now("Anna"))
            strip = lambda bs: [b["text"] for b in bs]
            self.assertEqual(strip(after)[:len(before)], strip(before))
            self.assertEqual([i for i, b in enumerate(after) if "cache_control" in b], [len(after) - 2])
            r = Sim(FakeBrain(), d)
            self.assertEqual((r.history, r.world.pos, r.world.turn, r.heard), (s.history, s.world.pos, 8, s.heard))
            self.assertEqual((r.world.energy, r.world.ground, r.world.bag), (s.world.energy, s.world.ground, s.world.bag))

    async def test_world_runs_until_everyone_is_gone_and_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            s = Sim(FakeBrain(delay=0), d, size=20, agents=4)
            for f in s.world.energy:
                s.world.energy[f] = 6
            s.world.ground = {}
            with self.assertRaisesRegex(AgentError, "Everyone is gone"):
                for _ in range(200):
                    await s.step()
            self.assertEqual(sum(len(t["gone"]) for t in s.turns), 4)
            self.assertEqual(Sim(FakeBrain(), d).world.pos, {})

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
        m = {"tool_calls": [call("say", text="hi"), call("move", direction="up"), call("eat"), call("shout", text="no")]}
        self.assertEqual(parse_action({"tool_calls": [call("give", direction="up", item="gold"), call("give", direction="up", item="food")]}),
                         do("give", direction="up", item="food"))
        a = parse_action(m)
        self.assertEqual(a, do("move", ("say", "hi"), direction="up"))
        self.assertTrue(history_line({"turn": 1}, a).endswith('\n-> move up, say "hi"'))
        self.assertEqual(parse_action({"content": "hm"}), do())


if __name__ == "__main__":
    unittest.main()
