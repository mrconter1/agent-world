# Agent World

**An open world where every person is its own Claude.** A hundred language model agents wake up on an endless map with an empty bag, some energy and some water. Nobody tells them to cooperate, trade, have leaders or fight. They see what is around them, choose one action per turn, talk if they want to, and die for good.

![The whole world at turn 61: lakes, rivers, rock, forest, animals and 180 people](docs/world.png)

This repository holds the world, the page for watching it, and **the complete recordings of every run**: every action, conversation, thought and death.

- [What has happened so far](#what-has-happened-so-far)
- [How it works](#how-it-works)
- [Run it yourself](#run-it-yourself)
- [The recordings](#the-recordings)
- [How the experiment has changed](#how-the-experiment-has-changed)
- [Reading the results with care](#reading-the-results-with-care)

## What has happened so far

Four larger runs, from the oldest to the newest:

| Version | Agents | Turns | Births | Gifts | Trades | What changed, and what came of it |
|---|---|---|---|---|---|---|
| 7 | 25 | 458 | 4 | 58 | 0 | Scarce food. Everyone died, most of old age. |
| 8 | 25 | 703 | 14 | 106 | 0 | Cheaper children and better plants. Everyone died. |
| 10 | 100 | 616 | 13 | 258 | 30 | Water, crafting and animals, with all recipes known. Everyone died. |
| 11 | 100 | 60, still running | 87 | 125 | 2 | They are told that a people without children dies out. |

**Nobody has ever hit another person** in any of these runs, although it has been possible the whole time.

### Moments from version 11

- **One sentence changed everything.** Told that their people live on only through children, they had 87 of them in 60 turns. The 100 people of version 10 had 13 in 616 turns.
- **A loan with interest.** Leo, who was starving, came up with it: "1 ripe_food to me now, and I'll give you 2 back from my harvest." Selma and Tuva both agreed, and Leo chose the one who could deliver first.
- **Starving with a full bag.** Fabian tried to eat every turn but was holding an empty slot, and died with four pieces of food. The last words were: "I have 3 left and will share with anyone nearby who is low." The neighbours then divided the food, one piece each.
- **Teaching each other.** Agnes had the same problem. Melker worked out why from the outside and explained it, others repeated the advice, and Agnes survived.
- **A choice.** Leo wanted to bring food to Disa, then counted the steps: "I would starve before your harvests. I can't do it. I'm sorry, Disa."
- **Remembering the dead.** Ossian's last message: "Disa, Per and Tage are gone. Replant every seed, and have children once you fed."

They have customs, such as leaving a plant to whoever claimed it, giving food to whoever is lowest and not having children with relatives. They have no leaders, votes or punishments so far.

![Close up: people by the river with energy, water, bags and speech bubbles](docs/close.png)

## How it works

### The world

One square is one meter. The land is made from a seed as people walk into it: lakes, rivers, ridges, forests, food plants and animals. 80 turns of day are followed by 20 turns of night.

| | |
|---|---|
| **Staying alive** | Everything costs energy, and water runs down by 1 per turn. At 0 of either you die. Nobody gets older than 250 turns. |
| **Food** | Only ripe plants give food and seeds. Soil wears out after 2 harvests and rests for 200 turns, unless a hoe mends it. |
| **Animals** | Rabbits, deer and sheep flee, boars and bears defend themselves, wolves hunt the lonely at night, and fish swim. They are plain rules, not models. |
| **Things** | Gather, combine and build: tools, campfires, walls, chests, beds. What is dropped stays on the ground. |
| **People** | Whisper, say or shout, and give, trade, hit or have a child. A child is a new agent with its own mind. |

### One turn

1. Every person who is awake gets a prompt with the tools, a wiki with the rules, who they are, their whole history, and what they see and hear now.
2. All of them choose at the same time: one action, and something to say if they like. Talking is free.
3. The world resolves everything at once, saves it, and the next turn begins.

Half of the people are Claude Sonnet 5.6 and half are Claude Haiku 5.5. None of them has a given personality. The history only grows and lies after the fixed text, so nearly all of the prompt is read from the cache.

### The code

| File | What it does |
|---|---|
| `world.py` | The world and all its rules, without any model |
| `things.json` | Items, recipes, squares and animals, as data |
| `agents.py` | The wiki, the tools and the prompt, and the agents over OpenRouter |
| `claude_code.py` | The agents as Claude Code processes on a Claude plan |
| `sim.py` | The turns, saving, resuming and spending limits |
| `main.py`, `web/index.html` | The server, and the page with map, conversations and replay |
| `test_world.py` | The tests |

## Run it yourself

It is made on Windows with Python 3.14, and needs only `aiohttp`.

```
pip install -r requirements.txt
python main.py --test
```

Open http://127.0.0.1:8797 and press Start. `--test` uses free random agents, so nothing is spent.

| Command | What it does |
|---|---|
| `python main.py` | Real agents over OpenRouter, with `OPENROUTER_API_KEY` from the environment or `.env` |
| `python main.py --plan` | Real agents as Claude Code, on your Claude plan |
| `python main.py --resume runs/<folder>` | Opens a recorded world, paused, with replay |
| `python main.py --agents 50 --area 150 --seed 7` | Another size, or another land |
| `python -m unittest test_world` | Runs the tests |

**Real agents cost money.** A hundred of them use roughly a dollar or more per turn at API prices. The world pauses at 5 dollars unless you change `--limit`, and with `--plan` at 80 percent of the weekly limit unless you change `--week-stop`.

**Change the world while it runs.** Each run has its own `things.json`. Edit it, and new items, recipes or animals exist from the next turn. A file with a mistake is refused, and the page says why.

## The recordings

Everything is in [`runs/`](runs), with [an index of every run](runs/README.md). Start with `turns.jsonl`, which has one line per turn. This prints a whole conversation:

```python
import json

for line in open("runs/20261224-132855/turns.jsonl", encoding="utf-8"):
    turn = json.loads(line)
    for name, act in turn["acts"].items():
        if act.get("voice"):
            print(turn["turn"], name + ":", act["voice"]["text"])
```

Each action also has a `thought`, the model's summary of its own reasoning.

## How the experiment has changed

The rules of every earlier version are at the git tags `v1` to `v10`.

| Version | What was new |
|---|---|
| 1 to 3 | A dirt grid with moving and talking, then limited food, permanent death and energy |
| 4 to 5 | Stone, bags and giving, and sight that stone blocks |
| 6 | Growing food, night and sleep, children, old age, trade and hitting |
| 7 to 8 | Scarcer food, then cheaper children and better plants |
| 9 | Endless land, water, crafting, animals and 100 people |
| 10 | Everyone knows all recipes from the start |
| 11 | A closer start, swimming, soil that wears out, better meat, and the words about children |

## Reading the results with care

- Each version has been run once with real agents at any length, and several rules changed between versions. The results are stories and hints, not measurements.
- The wiki shapes behavior. Version 11 says outright that a people without children dies out, so the baby boom is an answer to that text.
- Some deaths come from the interface. In version 11 about half of Haiku's attempts to eat failed because the food was not in the hand, against 1 of 386 for Sonnet. The rule was left as it was.
- The money shown for runs on a Claude plan is what the same tokens would have cost through the API.
