# Agent world

A turn-based sandbox where every person is its own Claude, half of them Sonnet 5.6 and half Haiku 5.5.
Version 11 (earlier rules are git tags `v1` to `v10`): 100 people spread at random over 100 x 100 meters of an endless land, one square = one meter.

- **The rules** are the wiki that everyone gets in their prompt: `WIKI` in `agents.py`, with numbers from the top of `world.py`.
  In short: eat, drink, farm, gather, combine things, hunt, give, trade, hit, sleep at night, have children, and die at 0 energy, 0 water or 250 turns of age.
- **New in version 11:** people start closer together with varied energy and water (as much food per person as before), can swim, hear only the 8 nearest
  voices, soil wears out after 2 harvests and rests 200 turns unless a hoe mends it, meat gives more, and the prompt says that a people without children dies out.
- **The land** is made from the seed when somebody comes near: lakes, rivers, ridges, forests, grass, clay, food plants and animals.
- **Things, recipes and animals** are data in `things.json`. Everyone is told all recipes in their first turn.
  Each world has its own copy, `runs/<folder>/things.json`. Change it while the world runs and it is used from the next turn;
  every version is kept in `things.jsonl` with its first turn. A file with a mistake is refused, and the page says why.
  With `"everyone_knows_recipes": false` people have to find the recipes out by themselves (then also change the Craft part of `WIKI`).
- **Changed code** works too: pause, stop, change, and resume. The whole world is saved in `state.json` after every turn.
- **Animals** cost nothing, they are plain rules in `_live` in `world.py`: shy ones flee until they tire, boars and bears defend
  themselves, wolves hunt animals and, at night when hungry, people with fewer than two others near them and no fire.
- **The prompt**, in this order: the tools, the wiki, who they are, the whole history
  (what they saw and did, turn by turn), and now (time, age, energy, water, position, slots, what they see, saw and heard, offers to them). `build_prompt` in `agents.py`.
- **No goal is given.**
- **Replay:** the slider at the bottom of the page goes back to any turn. Resume a saved world without pressing Start to watch it.

## Run

`start.cmd` opens a new world, paused, at http://127.0.0.1:8797. Press Start.
It pauses by itself at the money limit (5 dollars unless changed in the page or with `--limit`).

    start.cmd --plan                       the agents as Claude Code on the Claude plan, no OpenRouter
    start.cmd --test                       free random agents
    start.cmd --resume runs\<folder>       continue a saved world
    start.cmd --agents 50 --area 150 --seed 7 --effort medium --limit 20
    python -m unittest test_world

The key is `OPENROUTER_API_KEY`, from the environment, `.env` here, or `Repos\realtime-game-bench\.env`.

## Rules worth knowing

- Two people onto one square: one of them wins at random. Swapping places is blocked, following is fine.
- Those asleep are not asked, so they cost nothing.
- An answer without a usable tool call counts as standing still.
- If a call fails after retries the world pauses. Answers already paid for are kept, only the rest is asked again.
- Everything is saved under `runs/`: `turns.jsonl`, `calls.jsonl` (cost and raw answer of each call), `history/<name>.jsonl`.
- The money shown is the cost OpenRouter reports for each call. With `--plan` it is what the same tokens would
  have cost through the API; the real price is a share of the weekly limit, shown under it.
- `--plan` runs up to 24 Claude Code processes at a time (`--parallel`), fewer when memory is short, and pauses at 80 % of the weekly limit
  (`--week-stop`). Claude Code adds a little text of its own to the prompt: folder, system, date, model, account e-mail.
