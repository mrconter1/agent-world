# Agent world

A turn-based sandbox where every person is its own Claude Sonnet 5.6, called through OpenRouter.
Version 2 (version 1, without food and with Opus 5.6, is git tag `v1`): 25 people spread out on a flat 100 x 100 grid of dirt, one square = one meter.

- **Tools:** `move`, `whisper` (the 8 squares around), `say` (10 m), `shout` (30 m), `wait`. One call per turn, all at once.
- **What an agent gets:** a short system prompt, then its own conversation. Each tool result is JSON with
  turn, ok, food, position, the 3 x 3 grid around it and what it heard. Nothing is ever removed or rewritten.
- **Food:** everyone starts with 100. Moving or shouting costs 2, anything else (a blocked move too) costs 1.
  A food square gives 20, lies in one of 10 clusters and never comes back. At 0 the person is gone for good.
- **No goal is given.**

## Run

`start.cmd` opens a new world, paused, at http://127.0.0.1:8797. Press Start.
It pauses by itself at the money limit (5 dollars unless changed in the page or with `--limit`).

    start.cmd --plan                       the agents as Claude Code on the Claude plan, no OpenRouter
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
- The money shown is the cost OpenRouter reports for each call. With `--plan` it is what the same tokens would
  have cost through the API; the real price is a share of the weekly limit, shown under it.
- `--plan` runs 3 Claude Code processes at a time (`--parallel`) and pauses at 80 % of the weekly limit
  (`--week-stop`). Claude Code adds a little text of its own to the prompt: folder, system, date, model, account e-mail.
