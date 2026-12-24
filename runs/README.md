# Recorded runs

Everything the worlds have produced, one folder per run. Money is what the calls would have cost at API prices.
Runs ending in `-test` use free random agents and no model.

| Run | Version | Agents | Turns | Money | What happened |
|---|---|---|---|---|---|
| 20261222-135222 | 1 | 25 Opus 5.6 | 56 | $5.58 | First world: a plain dirt grid, moving and talking only |
| 20261222-140602 | 2 | 25 Sonnet 5.6 | 0 | $0 | Stopped before the first turn |
| 20261222-141002 | 2 | 25 Sonnet 5.6 | 16 | $0.73 | First run on the Claude plan |
| 20261222-142704 | 3 | 25 Sonnet 5.6 | 20 | $3.96 | Eating as an action, energy |
| 20261222-143939 | 4 | 25 Sonnet 5.6 | 66 | $15.15 | Stone, inventory, giving; 21 left at the end |
| 20261222-153324 | 6 | 25 Sonnet 5.6 | 48 | $19.28 | Farming, children, trade; 31 alive at the end |
| 20261222-160756 | 7 | 25 Sonnet 5.6 | 458 | $83.25 | Scarcer food; everyone died |
| 20261222-213103 | 8 | 25 Sonnet 5.6 | 703 | $99.82 | Cheaper children, better plants; everyone died |
| 20261223-151127 | 9 | 50 Sonnet 5.6 + 50 Haiku 5.5 | 96 | $69.10 | Endless land, water, crafting, animals; stopped for version 10 |
| 20261223-164939 | 10 | 50 Sonnet 5.6 + 50 Haiku 5.5 | 616 | $203.63 | All recipes known; 13 births, everyone died |
| 20261224-132855 | 11 | 50 Sonnet 5.6 + 50 Haiku 5.5 | still running when saved | | Swimming, soil that wears out, children matter; a baby boom, then hunger |

## Files in a run

- `turns.jsonl`: one line per turn, with where everyone is, what they did, said and thought, events and deaths. All conversations are here.
- `calls.jsonl`: one line per model call, with the raw answer, tokens and cost.
- `history/<name>.jsonl`: what each person saw and did, as given back to them in their prompt.
- `meta.json`: settings. `things.json` and `things.jsonl`: items, recipes and animals, and their changes.
- `start.json` and `state.json`: the world at the start and now. A run continues with `main.py --resume`.

The rules and the fixed prompt of each version are in the code at the git tags `v1` to `v10`; version 11 is the commit after `v10`.
