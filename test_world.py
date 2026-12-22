import asyncio
import json
import math
import tempfile
import unittest

from agents import AgentError, FakeBrain, next_messages, parse_action
from claude_code import parse_output
from sim import Sim
from world import World


def mv(d):
    return {"tool": "move", "direction": d}


class WorldTest(unittest.TestCase):
    def world(self, **pos):
        w = World(100, 1)
        w.pos, w.food, w.squares = dict(pos), {n: 100 for n in pos}, set()
        return w

    def test_start_is_spread_out_and_unique(self):
        w = World(100, 25)
        self.assertEqual(len(set(w.pos.values())), 25)
        self.assertEqual(len({(x // 20, y // 20) for x, y in w.pos.values()}), 25)
        self.assertEqual(len(set(World(100, 2000).pos.values())), 2000)

    def test_edge_standing_person_and_swap_block(self):
        w = self.world(A=(0, 0), B=(5, 5), C=(6, 5), D=(20, 20), E=(21, 20))
        r = w.step({"A": mv("left"), "B": mv("right"), "C": {"tool": "say", "text": "hi"},
                    "D": mv("right"), "E": mv("left")})
        self.assertEqual([r[n]["ok"] for n in "ABCDE"], [False, False, True, False, False])

    def test_following_works_and_blocked_chain_stays(self):
        w = self.world(A=(5, 5), B=(6, 5))
        w.step({"A": mv("right"), "B": mv("right")})
        self.assertEqual(w.pos, {"A": (6, 5), "B": (7, 5)})
        w = self.world(A=(98, 5), B=(99, 5))
        w.step({"A": mv("right"), "B": mv("right")})
        self.assertEqual(w.pos, {"A": (98, 5), "B": (99, 5)})

    def test_same_square_has_one_winner(self):
        w = self.world(A=(5, 5), B=(7, 5))
        r = w.step({"A": mv("right"), "B": mv("left")})
        self.assertEqual(sorted([r["A"]["ok"], r["B"]["ok"]]), [False, True])

    def test_hearing_and_grid(self):
        w = self.world(A=(0, 0), B=(1, 0), C=(10, 0), D=(11, 0))
        r = w.step({"A": {"tool": "say", "text": "hello"}})
        self.assertEqual([len(r[n]["heard"]) for n in "ABCD"], [0, 1, 1, 0])
        self.assertEqual(w.observe("A")["grid"],
                         [["edge"] * 3, ["edge", "A", "B"], ["edge", "dirt", "dirt"]])


    def test_whisper_say_shout_ranges(self):
        for how, heard in (("whisper", "B"), ("say", "BC"), ("shout", "BCD")):
            w = self.world(A=(0, 0), B=(1, 1), C=(0, 10), D=(30, 0), E=(31, 0))
            r = w.step({"A": {"tool": how, "text": "x"}})
            self.assertEqual("".join(n for n in "BCDE" if r[n]["heard"]), heard)

    def test_food_costs_eating_and_death(self):
        w = self.world(A=(0, 0), B=(5, 5), C=(9, 9), D=(20, 20), E=(30, 30))
        w.squares = {(1, 0), (31, 30)}
        w.food.update(D=2, E=1)
        r = w.step({"A": mv("right"), "B": mv("right"), "C": {"tool": "wait"}, "D": mv("up"), "E": mv("right")})
        self.assertEqual(w.food, {"A": 118, "B": 98, "C": 99, "D": 0, "E": 19})
        self.assertTrue(r["D"]["gone"] and "D" not in w.pos and "E" in w.pos and not w.squares)
        self.assertFalse(self.world(A=(0, 0)).step({"A": mv("up")})["A"]["ok"])

    def test_food_lies_in_clusters_off_people(self):
        w = World(100, 25)
        self.assertGreater(len(w.squares), 150)
        self.assertFalse(w.squares & set(w.pos.values()))


class SimTest(unittest.IsolatedAsyncioTestCase):
    async def test_history_only_grows_and_run_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            s = Sim(FakeBrain(), d)
            await s.step()
            before = json.dumps(s.history["Anna"])
            await s.step()
            self.assertEqual(json.dumps(s.history["Anna"])[:len(before) - 1], before[:-1])
            r = Sim(FakeBrain(), d)
            self.assertEqual((r.history, r.world.pos, r.world.turn), (s.history, s.world.pos, 3))
            self.assertEqual((r.world.food, r.world.squares), (s.world.food, s.world.squares))

    async def test_world_runs_until_everyone_is_gone_and_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            s = Sim(FakeBrain(delay=0), d, size=20, agents=4)
            for f in s.world.food:
                s.world.food[f] = 6
            s.world.squares = set(list(s.world.squares)[:2])
            with self.assertRaisesRegex(AgentError, "Everyone is gone"):
                for _ in range(200):
                    await s.step()
            self.assertEqual(sum(len(t["gone"]) for t in s.turns), 4)
            self.assertEqual(Sim(FakeBrain(), d).world.pos, {})

    async def test_failed_call_keeps_paid_answers(self):
        class Flaky(FakeBrain):
            calls = 0

            async def think(self, messages, name):
                self.calls += 1
                if self.calls == 3:
                    raise AgentError("down")
                m, u = await super().think(messages, name)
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
        self.assertEqual((parse_action(m), m["reasoning"], week, error), ({"tool": "shout", "text": "hej"}, "hm", .5, None))
        self.assertAlmostEqual(u["cost"], 1.1)
        self.assertIsNotNone(parse_output([], "x")[3])

    def test_text_only_answer_stands_still(self):
        m = {"role": "assistant", "content": "hm"}
        self.assertEqual(parse_action(m), {"tool": None})
        self.assertEqual([x["role"] for x in next_messages(m, {})], ["assistant", "user"])
        self.assertEqual([x["role"] for x in next_messages({"role": "assistant"}, {})], ["user"])


if __name__ == "__main__":
    unittest.main()
