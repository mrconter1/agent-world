# Agent world

A turn-based sandbox where every person is its own Claude Sonnet 5.6, called through OpenRouter.
Version 6 (earlier rules are git tags `v1` to `v5`): 25 people spread out on a flat 250 x 250 grid of dirt, food and stone, one square = one meter.

- **The rules** are the wiki that everyone gets in their prompt: `WIKI` in `agents.py`, with numbers from the top of `world.py`.
  In short: plants ripen and spread, ripe ones give food and seeds to plant, stone can be moved, people can give, trade, hit, sleep at night, have children,
  and die at 0 energy or 250 turns of age.
- **Start:** everyone in the middle 100 x 100 meters, about 20 meters apart, with 100 energy and ages from 0 to 100.
- **The prompt**, in this order: the tools, the wiki, who they are, the whole history
  (what they saw and did, turn by turn), and now (time, age, energy, position, inventory, what they see, saw and heard, offers to them). `build_prompt` in `agents.py`.
- **No goal is given.**
- **Replay:** the slider at the bottom of the page goes back to any turn. Resume a saved world without pressing Start to watch it.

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
- Those asleep are not asked, so they cost nothing. A saved world is resumed by living through its saved actions again.
- An answer without a usable tool call counts as standing still.
- If a call fails after retries the world pauses. Answers already paid for are kept, only the rest is asked again.
- Everything is saved under `runs/`: `turns.jsonl`, `calls.jsonl` (cost and raw answer of each call), `history/<name>.jsonl`.
- The money shown is the cost OpenRouter reports for each call. With `--plan` it is what the same tokens would
  have cost through the API; the real price is a share of the weekly limit, shown under it.
- `--plan` runs 3 Claude Code processes at a time (`--parallel`) and pauses at 80 % of the weekly limit
  (`--week-stop`). Claude Code adds a little text of its own to the prompt: folder, system, date, model, account e-mail.
