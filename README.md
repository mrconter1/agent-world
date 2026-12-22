# Agent world

A turn-based sandbox where every person is its own Claude Sonnet 5.6, called through OpenRouter.
Version 5 (earlier rules are git tags `v1` to `v4`): 25 people spread out on a flat 250 x 250 grid of dirt, food and stone, one square = one meter.

- **Each turn:** one body tool and, if they want, one voice tool. Energy: `move` 2, `pick_up` food 1, `break` stone 5,
  `eat` 1, `place` stone 2, `give` 1, `wait` 0.5, talking is free: `whisper` (8 squares around), `say` (10 m), `shout` (30 m).
- **Sight:** people within 30 m, food and stone within 10 m, never through stone.
- **Energy:** 100 is the start and the maximum. A food gives 20 and is eaten from the inventory (5 slots, each a stack of up to 10 of one kind).
  Food and stone lie in clusters, ridges and alone, and never come back. At 0 the person is gone for good.
- **Start:** everyone in the middle 100 x 100 meters, about 20 meters apart.
- **The prompt**, in this order: the whole history (what they saw and did, turn by turn), the tools, who they are,
  and now (energy, position, inventory, the people, food and stone in view, what they heard). `build_prompt` in `agents.py`.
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
