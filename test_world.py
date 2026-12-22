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
        w.pos, w.energy, w.squares = dict(pos), {n: 100 for n in pos}, set()
        return w

    def test_start_is_spread_out_and_unique(self):
        w = World(50, 25)
        self.assertEqual(len({(x // 10, y // 10) for x, y in w.pos.values()}), 25)
        self.assertEqual(len(set(World(100, 2000).pos.values())), 2000)

    def test_edge_standing_person_and_swap_block(self):
        w = self.world(A=(0, 0), B=(5, 5), C=(6, 5), D=(20, 20), E=(21, 20))
        r = w.step({"A": mv("left"), "B": mv("right"), "C": do(), "D": mv("right"), "E": mv("left")})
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

    def test_grid_has_coordinates_ground_and_people(self):
        w = self.world(A=(0, 0), B=(1, 0))
        w.squares = {(0, 0)}
        g = w.observe("A")["grid"]
        self.assertEqual(len(g), 9)
        self.assertEqual(g[0], {"x": -1, "y": -1, "ground": "edge"})
        self.assertEqual(g[4:6], [{"x": 0, "y": 0, "ground": "food", "person": "A"},
                                  {"x": 1, "y": 0, "ground": "dirt", "person": "B"}])

    def test_whisper_say_shout_ranges(self):
        for how, heard in (("whisper", "B"), ("say", "BC"), ("shout", "BCD")):
            w = self.world(A=(0, 0), B=(1, 1), C=(0, 5), D=(10, 0), E=(11, 0))
            r = w.step({"A": do(voice=(how, "x"))})
            self.assertEqual("".join(n for n in "BCDE" if r[n]["heard"]), heard)

    def test_energy_eating_and_death(self):
        w = self.world(A=(0, 0), B=(5, 5), C=(9, 9), D=(20, 20), E=(30, 30), F=(40, 40))
        w.squares = {(0, 0), (30, 30), (6, 5)}
        w.energy.update(D=2, E=50)
        r = w.step({"A": do("eat"), "B": do("move", ("say", "hi"), direction="right"), "C": do(),
                    "D": mv("up"), "E": do("eat", ("shout", "mine")), "F": do("eat")})
        self.assertEqual(w.energy, {"A": 100, "B": 97, "C": 99.5, "D": 0, "E": 67.5, "F": 99})
        self.assertEqual(w.squares, {(6, 5)})  # walking onto food does not eat it
        self.assertTrue(r["D"]["gone"] and "D" not in w.pos)
        self.assertFalse(r["F"]["ok"])

    def test_food_lies_in_clusters_off_people(self):
        w = World(50, 25)
        self.assertEqual(len(w.squares), 250)
        self.assertFalse(w.squares & set(w.pos.values()))


class SimTest(unittest.IsolatedAsyncioTestCase):
    async def test_history_only_grows_and_run_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            s = Sim(FakeBrain(), d)
            await s.step()
            before = build_prompt("Anna", s.history["Anna"], s.now("Anna"))[:-1]
            await s.step()
            after = build_prompt("Anna", s.history["Anna"], s.now("Anna"))
            strip = lambda bs: [b["text"] for b in bs]
            self.assertEqual(strip(after)[:len(before)], strip(before))
            self.assertEqual([i for i, b in enumerate(after) if "cache_control" in b], [len(after) - 2])
            r = Sim(FakeBrain(), d)
            self.assertEqual((r.history, r.world.pos, r.world.turn, r.heard), (s.history, s.world.pos, 3, s.heard))
            self.assertEqual((r.world.energy, r.world.squares), (s.world.energy, s.world.squares))

    async def test_world_runs_until_everyone_is_gone_and_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            s = Sim(FakeBrain(delay=0), d, size=20, agents=4)
            for f in s.world.energy:
                s.world.energy[f] = 6
            s.world.squares = set(list(s.world.squares)[:2])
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
        a = parse_action(m)
        self.assertEqual(a, do("move", ("say", "hi"), direction="up"))
        self.assertTrue(history_line({"turn": 1}, a).endswith('\n-> move up, say "hi"'))
        self.assertEqual(parse_action({"content": "hm"}), do())


if __name__ == "__main__":
    unittest.main()
