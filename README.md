# Agent world

A turn-based sandbox where every person is its own Claude Opus 5.6, called through OpenRouter.
Version 1: 25 people spread out on a flat 100 x 100 grid of dirt, one square = one meter.

- **Tools:** `move` (up, down, left, right) and `say` (heard within 10 m). One call per turn, all at once.
- **What an agent gets:** a short system prompt, then its own conversation. Each tool result is JSON with
  turn, ok, position, the 3 x 3 grid around it and what it heard. Nothing is ever removed or rewritten.
- **No goal is given.**

## Run

`start.cmd` opens a new world, paused, at http://127.0.0.1:8797. Press Start.
It pauses by itself at the money limit (5 dollars unless changed in the page or with `--limit`).

    start.cmd --test                       free random agents
    start.cmd --resume runs\<folder>       continue a saved world
    start.cmd --agents 50 --size 200 --seed 7 --effort medium --limit 20
    python -m unittest test_world

The key is `OPENROUTER_API_KEY`, from the environment, `.env` here, or `Repos\realtime-game-bench\.env`.

## Rules worth knowing

- Two people onto one square: one of them wins at random. Swapping places is blocked, following is fine.
- An answer without a usable tool call counts as standing still.
- If a call fails after retries the world pauses. Answers already paid for are kept, only the rest is asked again.
- Everything is saved under `runs/`: `turns.jsonl`, `calls.jsonl` (cost of each call), `history/<name>.jsonl`.
- The money shown is the cost OpenRouter reports for each call.
