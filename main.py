"""python main.py [--plan | --test] [--resume runs/<folder>]   then open http://127.0.0.1:8797"""

import argparse
import asyncio
import os
import time

from aiohttp import web

from agents import MODEL, FakeBrain, OpenRouterBrain
from claude_code import ClaudeCodeBrain, mcp
from sim import Sim

HERE = os.path.dirname(os.path.abspath(__file__))


def build_app(sim):
    async def page(_):
        return web.FileResponse(os.path.join(HERE, "web", "index.html"), headers={"Cache-Control": "no-store"})

    async def state(req):
        return web.json_response(sim.snapshot(max(0, int(req.query.get("since", 0)))))

    async def control(req):
        body = await req.json()  # JSON only, so another web page can't press the buttons
        if req.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        if "limit" in body:
            sim.limit = max(0.0, float(body["limit"]))
        if body.get("do") == "play":
            sim.play()
        elif body.get("do") == "pause":
            sim.pause()
        return web.json_response({"ok": True})

    async def background(_):
        task = asyncio.create_task(sim.loop())
        yield
        task.cancel()
        await sim.brain.close()

    app = web.Application()
    app.add_routes([web.get("/", page), web.get("/api/state", state), web.post("/api/control", control),
                    web.post("/mcp", mcp)])
    app.cleanup_ctx.append(background)
    return app


async def make(args):
    models = None
    folder = args.resume or os.path.join(HERE, "runs", time.strftime("%Y%m%d-%H%M%S") + ("-test" if args.test else ""))
    if args.test:
        brain = FakeBrain()
    elif args.plan:
        models = (args.model or "claude-sonnet-5-6,claude-haiku-5-5").split(",")
        brain = ClaudeCodeBrain(folder, args.port, models[0], args.effort,
                                args.parallel, args.week_stop / 100)
    else:
        brain = OpenRouterBrain(args.model or MODEL, args.effort)
    sim = Sim(brain, folder, args.agents, args.seed, args.limit, args.area, models)
    if args.play:
        sim.play()
    print(f"World: {folder}\nOpen http://127.0.0.1:{args.port}", flush=True)
    return build_app(sim)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--agents", type=int, default=100)
    p.add_argument("--area", type=int, default=200, help="people start on a square this many meters wide")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--model", help="with --plan: one or more, with commas between; people get them in turn")
    p.add_argument("--effort", default="low")
    p.add_argument("--limit", type=float, default=5.0, help="pause when this many dollars are spent")
    p.add_argument("--port", type=int, default=8797)
    p.add_argument("--plan", action="store_true", help="run the agents as Claude Code on the Claude plan")
    p.add_argument("--parallel", type=int, default=24, help="with --plan: at most this many Claude Code processes at once; fewer while memory is short")
    p.add_argument("--week-stop", type=float, default=80, help="with --plan: pause at this percent of the weekly limit")
    p.add_argument("--test", action="store_true", help="free random agents, no model calls")
    p.add_argument("--play", action="store_true", help="start at once instead of waiting for Start")
    p.add_argument("--resume", help="continue a saved run folder")
    a = p.parse_args()
    web.run_app(make(a), host="127.0.0.1", port=a.port, print=None)
