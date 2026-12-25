# Magical Athlete Simulations

A simulation of the board game Magical Athlete, built to test our own racer designs
against the standard racers.

| File | What it holds |
| --- | --- |
| `Basics.py` | `Game` (turn loop, movement, finishing) and `Track` |
| `Events.py` | The event bus and event types that powers hook into |
| `Powers.py` | Every racer's power and its in-race decision logic |
| `Racers.py` | Racer classes (one per power) |
| `Twists.py` | The Twist cards drawn on Twisty Twirl |
| `sim/` | Batch simulator: parallel, reproducible runs with saved results |
| `web/` | Results viewer: a React app for browsing and comparing saved runs |
| `rl/` | Training environment for reinforcement learning, on the same engine |

The simulator needs Python 3.10+ and the standard library only. The results viewer
also needs Node.js 22.12 or newer, and training agents needs PyTorch.

## Running simulations

```bash
python -m sim run -n 100000 --seed 538
```

That runs 100,000 seven-racer games on Wild Wilds across all CPU cores, prints a
per-racer table, and saves results to `results/<timestamp>_<label>/`. Every game is
determined by `(seed, game number)`, so the same seed gives the same results on any
machine and with any number of workers, as long as the Python version is the same.
If you leave out `--seed`, a random one is picked and recorded.

| Option | Default | |
| --- | --- | --- |
| `-n, --games` | 10000 | games to simulate |
| `--track` | `wild` | a track key from `tracks/`, or a path to a track file |
| `--players` | 7 | racers per game |
| `--places` | 2 | finishers before the race ends (5 and 3 point chips) |
| `--focus NAME` | | seat this racer in every game (repeatable) |
| `--include NAME` | | add an opt-in design, a variant or `second-wind` to the pool |
| `--exclude NAME` | | remove a racer from the pool |
| `--only NAME,...` | | use exactly these racers as the pool |
| `--set RACER.SETTING=VALUE` | | change a power setting for this run, e.g. `Sisyphus.STARTING_POINTS=3` (repeatable) |
| `-j, --workers` | all cores | worker processes |
| `--label` | | name used in the results folder |
| `--save-games` | off | also write every game to `games.jsonl` |
| `--no-save` | off | print the table only |
| `--sort` | `pts` | `pts`, `win`, `place` or `name` |

Racer names ignore case and punctuation, so `--focus mouth` finds M.O.U.T.H.
`python -m sim list` shows every racer and track.

### Second Wind expansion

34 of the 36 *Magical Athlete: Second Wind* racers are in, and so are its two tracks,
Whirly World (`whirly`) and Twisty Twirl (`twisty`). The racers are opt-in, so runs
without them still match your earlier results:

```bash
python -m sim run -n 50000 --track whirly --include second-wind
```

`--include second-wind` adds them to the standard pool, and `--only second-wind`
races them alone. In the viewer's New run form, use **Add Second Wind**.

| Left out | Why |
| --- | --- |
| Swap Meet | a Twist card about a player's other racers |
| Re-Runner, Switcharoo | only matter across several races or players |

Things to know when reading results:

- Card effects and Whirly World's whirl positions come from the fan project
  [magsim](https://github.com/pschonev/magsim), not an official source. The whirl
  positions have been checked against the printed board.
- A race starts everyone on 0 points. That undersells Speed Demon and Hotel, who
  use points from earlier races. Set `SpeedDemon.CARRIED_POINTS` to see the effect.
- Cheatah and the player guessing its number both play the best mixed strategy.
- Soulmate picks at random, avoiding racers that are dangerous to stand with.
- The hog stays in play when Hog Knight is out of the race.
- Critic's player decides whether a racer ahead rerolls. They judge the first roll,
  before the racer's own rerolls (Magician, Show-Off) and before anyone reacts to it.
- Each of Mr. Dice Guy's six dice counts as a roll, so two 1s move Inchworm twice.
- Penguin gets up as soon as its main move stops. A trip space or Banana at the end
  of that move trips it again, so its next roll is doubled too.
- A race Spoilsport cancels has no winner, unless someone had already finished. So
  win rates in runs with Spoilsport add up to a little under 100%.
- Understudy copies whichever racer earned it the most points in test races, from the
  list in `UnderstudyPower.FAVORITES`. It ends up strong because it copies the best.
- Mush draws from the racers in the pool that aren't in the race. If the pool has none
  to spare, it draws from all of Second Wind. A power that acts before the race, such
  as Nepo Baby's, does nothing once drawn.
- If Mush has several powers that take the place of a roll, only the first it uses in a
  turn counts.
- Doppelgangster's power works once per race. The next racer to finish is 1st as usual.
- Null works from where everyone stands, so powers go and come back as soon as anyone
  moves. If Null passes Banana, Banana has its power back in time to trip Null. The
  built-in play doesn't plan around Null.
- Ahead of Null, whoever rides the hog keeps the +2, as it's a separate piece. Rocket
  Scientist still trips if it doubled its roll before passing Null. Gloth gets no points
  for a slow race if it's ahead of Null at the end.
- Next to Stunner, Skipper and Genius could take extra turns forever. After 10 that
  leave everyone exactly where they were, play passes on.
- About 1 race in 6,000 with the expansion still stalls, because nobody next to
  Stunner can move (with Gunk and The Hose, say), or because the only racer left has
  Hare's power, which never moves alone in the lead. They're reported as stalled.

On Twisty Twirl, the first move from space 13 to 14 draws one of 12 Twist cards. The
layout comes from magsim and hasn't been checked against a printed board. Where the
cards leave room, the simulator plays them like this:

- The card comes after the move stops and before any racer's power reacts to it. A
  racer who finishes in that same move leaves the card for the next one across.
- Racers a card moves or warps together don't count as stopping on a space together.
- **Conveyor Belt:** the +3 goes on after a roll is multiplied, and also on moves that
  replace the roll, such as Legs's 5.
- **Scrying Pool:** what counts is the distance after powers, even if the finish is
  closer. Racers with a choice play around it.
- **Randomness Ceased:** Stunner still makes a roll a 1. Party Pooper complains once
  about a 6, which then stands.
- **Bonkbugs and Piñata chips** work on racers who move there, not on ones who warp.
- **Mirror World** turns the race around at the end of the turn that drew it. Everything
  on the track keeps its place, and spaces are numbered from the new Start from then on,
  also in replays. The Fans' other card, if it's drawn second, comes after the turn.
- **Alchemy Lab:** the W.E.R.E.M.O.U.T.H. passes racers it runs over, not ones on the
  space it stops on. A Bite Mark who has already transformed goes back to the Start and
  gets its extra moves instead. One who transforms later does so as usual.
- **Curse Wands:** racers who are out also roll, but no racer's power changes those rolls.
  An extra turn, such as Genius's, comes before the wand. When the wands keep coming
  back to the same racers and nobody moves, play passes on.
- **Season Finale:** when the race ends, 1st and 2nd place race again from the second
  corner. The winner gets both trophies (8 points) and counts as the winner in the
  results, and the loser is 2nd. Everyone else keeps their place and points.
  - It's a new race, so powers start fresh. Mush loses the ones it gained, Sisyphus takes
    4 new chips and Nepo Baby starts on the first corner.
  - The track is cleared, so the Fans' other card ends with the first race.
  - There's no finale if fewer than two racers get a place or Spoilsport cancels the
    race. If Spoilsport cancels the finale, nobody gets the trophies.
  - A finalist who's eliminated in the finale places 2nd, but counts as eliminated and not
    as a top-2 finish.
- **When only one racer is left,** the race ends and they get the next place, as the
  Second Wind rulebook says. That's only on tracks with a twist, so that results on the
  others stay the same.
- About 1 race in 1,000 with the expansion's racers ends in a deadlock, mostly because
  Randomness Ceased repeats the same lap forever. The places left score nothing.

### Investigating one game

```bash
python -m sim replay --from results/<run folder> --game 1234
```

This re-runs game 1234 of that batch and prints its full turn-by-turn log. It
warns you if the engine or roster has changed since the run. To watch the same
game on an animated board, open the run in the [results viewer](#results-viewer)
and choose **Watch a game**.

### Comparing two runs

```bash
python -m sim compare results/<baseline> results/<candidate>
```

This prints each racer's points and win rate side by side, with the change and a
z-score. A `*` marks win-rate changes that are significant at 95%.

## Results viewer

Build the viewer once (and again after pulling UI changes), then serve it:

```bash
cd web && npm install && npm run build
```

```bash
python -m sim serve
```

Then open the address it prints (`http://127.0.0.1:8000`; pass `--port` to change
it). The server only listens on your own machine. It reads `results/`, and writes
there only when you start a run from the viewer. You get:

- **Runs:** every saved run with its track, size, focus racers and seed. Tick two
  runs to compare them.
- **Leaderboard:** points per game and win rate with 95% intervals drawn inline,
  against the field average and parity. Every column sorts, and there's a filter.
- **Head-to-head:** a heatmap of how often each racer finished ahead of each
  other racer. Hover for the numbers, click to open a racer.
- **Turn order:** win rate by seat.
- **Racer:** headline stats, finishing-place distribution, every matchup, and a
  list of games that racer was in.
- **Game replay:** watch any game from a run, turn by turn. Racers move around an
  animated board (arrows, trip spaces, point spaces, Mad Bomber's bombs and the
  Crossing Guard's crosswalk included) with the game log alongside. Step a line or
  a turn at a time, play at up to 8× speed, scrub, or click a log line to jump
  there. Keys: ←/→ step, Shift+←/→ jump a turn, Space plays. Games that crashed
  are linked from their run, so you can watch them fail.
- **Compare:** racer-by-racer changes between two runs, flagging the significant
  ones and pairing each variant with its base racer.
- **New run:** start a batch from the browser. Pick the track, games, seed, focus
  racers, pool and any power settings to change, and see the equivalent
  `python -m sim run` command as you go.
- **Jobs:** live progress for runs started from the viewer, with cancel, and links
  to the results when they finish.
- **Sweeps:** each sweep's win rate and points per game against the setting's
  value, which value comes closest to balanced, and every value compared with the
  current one game by game. The runs a sweep made are tucked away on the Runs page
  until you ask to see them.

Every chart has a table view or CSV download, and the viewer follows your
light/dark setting.

### Testing a variant without the command line

1. Open the run you want as the baseline (for example a `--focus Pendulum` run)
   and choose **New run from this**. The form copies its settings, including the
   seed.
2. Swap the focus racer for your variant and choose **Start run**.
3. When the job finishes, choose **Compare with the original**.

Runs started this way go through the same code as `python -m sim run`, so the same
settings and seed give identical results either way. Runs execute one at a time,
each using every core. Cancelling a run stops it within a second or so and keeps
nothing.

To work on the UI with hot reload, run `python -m sim serve` in one terminal and
`npm run dev` in `web/` in another. Vite forwards `/api` requests to port 8000; set
`SIM_API=http://127.0.0.1:<port>` if the server is somewhere else. `npm test` runs
the unit tests, and `npm run typecheck` checks types.

## Testing a new design

1. Write the power in `Powers.py` as usual. A matching class in `Racers.py` is
   optional.
2. Register it at the bottom of `sim/roster.py`:
   ```python
   register("Comet", Powers.CometPower)
   ```
3. Race it against the standard field:
   ```bash
   python -m sim run -n 50000 --focus Comet --seed 1
   ```
   `--focus` puts the racer in every game, so you get many more games for it than
   if it rotated in with everyone else.

### Tuning a variant of an existing racer

Register the variant with `variant_of`:

```python
register("PendulumV2", Powers.PendulumPowerV2, variant_of="Pendulum")
```

A variant always replaces its base racer, so the two never share a race. Run each
one as the focus racer with the **same seed**. Both runs then use identical
opponents, seats and starting dice, and only the power differs. Then compare:

```bash
python -m sim run -n 50000 --seed 7 --focus Pendulum   --label pendulum
python -m sim run -n 50000 --seed 7 --focus PendulumV2 --label pendulum-v2
python -m sim compare results/*_pendulum results/*_pendulum-v2
```

Tip: subclass the base power (`class PendulumPowerV2(PendulumPower)`) unless the
variant should look like a different racer. Other racers' decision logic checks
for specific powers (Hypnotist targets Scoocher and Romantic; many powers hold
back when a Scoocher is near the finish). `ScoocherPowerWeakened` doesn't subclass
`ScoocherPower`, so those checks don't see it as a Scoocher.

### Tuning a number with a sweep

When a power has a number you're unsure about, sweep it instead of writing a
variant:

```bash
python -m sim sweep -n 20000 --seed 7 --set RubberBand.MIN_GAIN=1..8
```

That runs the same 20,000 games once for each value. RubberBand is added as a
focus racer so it's in every game. The current value (4) is included even if you
leave it out. It prints, and the viewer's Sweeps page charts:

- win rate and points per game at each value, with 95% intervals
- each value compared with the current one **game by game**. Every value uses the
  same seed, so game N has the same lineup at every value, and the comparison
  picks up changes far too small to see by comparing two separate runs
- which value comes closest to parity, and which comes closest to the field's
  average points
- a warning if the setting made no difference at all, which usually means the
  power never reads it

Values can be lists or ranges: `2,4,6`, `1..8`, `0..20:5` (every 5) or
`0.5..1.5:0.25`. Repeat `--set` to sweep two settings together (every
combination, up to 50). `python -m sim sweep --list` shows what's tunable:

| Setting | Now |
| --- | --- |
| `Gambler.MAX_SAVED` | 5 |
| `MadBomber.NUM_BOMBS` | 3 (not read by the code yet, so a sweep shows no effect) |
| `RubberBand.MIN_GAIN` | 4 |
| `Sisyphus.STARTING_POINTS` | 4 |
| `Suckerfish.MIN_RIDE_DISTANCE` | 4 |
| Second Wind | 19 more, such as `Kraken.GRAB_DISTANCE` and `SpeedDemon.CARRIED_POINTS` |

To make another number tunable, move it into a class attribute in capitals and
read it as `self.NAME` in the power:

```python
class PendulumPower(Power):
    AHEAD_DIVISOR = 2

    def before_main(self, game, event):
        ...
        modifier = ahead // self.AHEAD_DIVISOR - behind // 4
```

Every sweep value is saved as a normal run. You can open it, replay its games, or
start a **New run from this**, which keeps the changed setting. Use
`python -m sim run --set Racer.SETTING=VALUE` for a single run with one value.

## Training agents

`rl/` turns the simulator into a multi-agent reinforcement learning environment.
An agent makes the choices the cards give players during a race: whether to reroll,
who to swap with, where to move a bomb, and so on (26 kinds, about 19 per race).
Everything else plays by the same rules and dice as `python -m sim run`.

```python
import numpy as np
from rl import make

if __name__ == "__main__":  # needed, because workers are separate processes
    with make(num_envs=4096, track="whirly", include=["second-wind"]) as env:
        features = np.asarray(env.features)   # live views: every step updates them
        mask = np.asarray(env.mask)           # 1 for each legal action
        env.reset()
        for _ in range(1000):
            env.step(policy(features, mask))  # one action number per environment
            env.rewards, env.done, env.seat   # points gained by each seat, race over, who's next to choose
```

- **Who learns.** By default every seat asks for its choices (self-play). With
  `learners="focus", focus=["Magician"]` only that racer does, and the built-in
  logic plays the rest.
- **Baselines.** Send `HEURISTIC` instead of an action to get the built-in logic's
  pick, or `RANDOM` for any legal one.
- **What an agent sees.** `env.encoding.feature_names()` lists every feature. Seats
  are relative to the player choosing, and `racer_ids` says who's racing, for an
  embedding. A racer who gained a power shows as the racer it came from. Hidden information stays hidden: whoever guesses BiteMark's die isn't
  told the number.
- **Rewards** are the race's points, as they're scored.
- **Reproducible.** Results depend on the seed and the actions, never on the number
  of workers.
- **One race at a time**, for search or debugging: `rl.Race`.

The environment itself needs only the standard library. The arrays use Python's buffer
protocol, which is how numpy and torch can read them without copying.

```bash
python -m rl.example --racer Magician
```

trains a small dependency-free policy against the built-in logic, in under a minute
on a laptop. `python -m rl.benchmark` measures simulation speed. On an 18-core Apple
M5 Pro it's about 20,000 choices a second per worker, and 200,000 with 17 workers.

To give a new racer a choice, ask for it with `game.decide(...)` in its power, and add
any new kind of choice to the end of `KINDS` in `rl/encoding.py`.

### Training an agent

One network learns to play every standard racer on Wild Wilds, mostly by playing
against itself. This needs Python 3.11 or newer and PyTorch, which is best kept in an
environment of its own:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r rl/requirements.txt
```

Then train an agent, and score it:

```bash
.venv/bin/python -m rl.train agents/wild.pt --minutes 10
.venv/bin/python -m rl.evaluate agents/wild.pt
```

Ten minutes on an 18-core Apple M5 Pro (77 million choices) gave an agent that scores 0.20
points a race more than the built-in logic, ±0.01.

- **Saving and resuming.** It saves once a minute and when it stops, and Ctrl-C stops it
  early. `--resume` trains the same agent further, on new races.
- **Is it getting better?** In a quarter of the practice races, the built-in logic plays
  every other seat. `Gap` is how many more points a race the agent scores than the
  built-in logic there. It covers all 54 racers and the agent is still trying things out,
  so use the scorecard to judge it.
- **What holds it back.** Simulating and learning happen at the same time. The last lines
  say which one the other waits for.
- **When racers change.** An agent only plays with the racers, track and inputs it was
  trained with, and anything else is refused with a message. A racer whose power changes
  but keeps its name isn't noticed, so train again after changing one.

`rl/agent.py` holds the network and saved agents, and `rl/trainer.py` the learning method
(PPO) and its settings.

### Scoring a player

```bash
python -m rl.evaluate random
```

shows how many points a race a player gains or loses against the built-in logic. For
each racer, both play it in the same 20,000 races on Wild Wilds, with the built-in logic
playing everyone else. A player is `random`, `built-in` or a saved agent's file.
`built-in` ties with itself, which is a quick check that the comparison is fair.

- **Which racers.** By default, the 17 standard racers whose own power gives them several
  choices a race. The other 37 mostly choose only when a Dicemonger offers a reroll.
  Pick your own with `--racers Magician Legs`.
- **How sure it is.** Random play averages 0.60 points a race less than the built-in
  logic, ±0.01. One racer's gap is good to about ±0.03. That takes about 2 minutes on an
  18-core Apple M5 Pro. `--races 5000` takes about 40 seconds and doubles the margins.
- **Which races.** Always the same ones, from `TEST_SEED` in `rl/evaluate.py`. The trainer
  refuses that seed, so an agent is never scored on races it has practised.
- Races where the racer has nothing to choose are left out, so points differ a little from
  `python -m sim run`.

## Results files

| File | Contents |
| --- | --- |
| `summary.json` | Everything below, plus a `manifest` with the exact config, seed, roster, git commit and duration |
| `racers.csv` | One row per racer: games, wins, rates with 95% confidence intervals, points, placing |
| `head_to_head.csv` | How often the row racer placed ahead of the column racer when both raced |
| `errors.jsonl` | Games that raised an exception, with lineups (replay them to debug) |
| `games.jsonl` | Every game's lineup and outcome (only with `--save-games`, about 150 MB per million games) |

### Reading the table

- **Pts/G**: average point chips per game (5 for first, 3 for second, plus track
  and power chips), with its 95% margin. This is the main ranking.
- **Win%**: share of games the racer finished first, with a 95% Wilson interval.
  If two racers' intervals overlap, run more games before ranking them.
- **TopN%**: finished in a scoring place.
- **AvgPl**: average final placing. Finishers come first in finish order, then
  the others by position, then eliminated racers.
- **Elim%**: share of games the racer was eliminated (M.O.U.T.H.).
- **Turns**: average game length when this racer is in the race. A high number
  means the racer drags games out.
- **Win% by seat**: turn-order advantage across all games.

## Comparing with numbers from the old `MultiSim.py`

`MultiSim.py` has been retired; `python -m sim run` replaces it. If you have
numbers from it, they differ from today's for these reasons:

- **Eliminated racers now count.** MultiSim skipped a racer's game entirely when
  it was eliminated, which slightly inflated win rates for racers that are often
  eliminated.
- **Its `avg` column was track progress, not placing** (`min(position, 30)`).
  That's `avg_progress` in `racers.csv`; AvgPl is the true placing.
- **Its seeds weren't reproducible.** Duelist, Flip Flop and Genius drew from
  Python's global `random`. They now use the game's own seeded dice, so a seed
  fully determines every game.

## Designing your own tracks

Tracks are JSON files in `tracks/`. The file name is the track's key, so
`tracks/sprint.json` is raced with `--track sprint`, and it also appears in the
viewer's New run form and on its **Tracks** page:

```json
{
  "name": "Sprint",
  "length": 40,
  "spaces": {
    "3": { "points": 1 },
    "9": { "trip": true },
    "14": { "move": 4 },
    "22": { "move": -3 },
    "31": { "trip": true, "points": 1 },
    "33": { "warp": 36 }
  }
}
```

- Spaces run from 1 to `length − 1`. Start is 0 and the finish line is `length`.
- A space can give a point chip (`points`), trip (`trip`), or be an arrow
  (`move`, negative to go back), or a whirl (`warp`, the space it leads to). It
  can combine these, except an arrow with a whirl. A whirl works one way; for a
  two-way whirl, give both spaces a `warp`.
- `"twist": {"after": 13}` next to `spaces` adds a twist. To pick its deck, add
  `"cards": ["time-imp", "pinata"]`; the names are at the end of `Twists.py`.
- Lengths from 10 to 200 work. Arrows can't point off the track.
- Mistakes get a plain explanation, in `python -m sim list` and on the Tracks
  page. Files are re-read when they change, so edit and reload.
- `--track path/to/file.json` races a track file that lives anywhere.
- Every run saves its track's layout, so a run still replays correctly after
  the file changes or is deleted.

Racers that care about the board use positions relative to the track. On the
30-space tracks they behave exactly as before (52,000 reference games came out
identical):

| Racer | On a 30-space track | On any track |
| --- | --- | --- |
| Crossing Guard | crosswalk on 27 | 3 before the finish, or the nearest unmarked space before that |
| Mad Bomber | bombs on 8, 20, 29 | the same fractions of the track, moved off marked spaces |
| High Five | spaces 5–25 | every multiple of 5 before the finish |
| Blimp | +3 below space 15 | +3 below the halfway point |
| Nepo Baby | starts on 12, the first corner | the same fraction of the track |
| Gloth | scores on 15 or less, the second corner | the same fraction of the track |

## Tests

```bash
python -m unittest discover tests
```

`tests/test_second_wind.py` checks each Second Wind racer's rules with scripted
dice, and `tests/test_twists.py` does the same for the Twist cards. The rest cover
the harness, not racer mechanics:

- determinism across seeds, worker counts and hash seeds
- focus and variant lineups
- consistent stats and error capture
- the viewer's API: rejecting paths outside `results/`, and requests a web page
  could forge
- runs started from the viewer: validation, cancelling, and results that match
  the CLI
- game replays: the same placings and points as the batch, one frame per log line
- setting overrides and sweeps: parsing, applying and restoring settings, worker
  processes, replays, the game-by-game comparison, and spotting settings with no
  effect
- the training environment: the same races as the batch, turns that pause and replay
  without changing anything, the same results with any number of workers, and an
  agent that learns to beat random play
- the scorecard: the same races for every player, points that match the batch, margins of
  error, and that its racers are still the ones with choices to make
- the trainer: points credited to the right choices, legal moves only, saved agents that
  play the same and can train further, and a short run that beats random play (runs once
  PyTorch is installed)
- an end-to-end test of `python -m sim serve` (runs once `web/dist` is built)

The viewer's own tests run with `npm test` in `web/`.

## Continuous integration

`.github/workflows/ci.yml` runs on every pull request and every push to `main`:

| Job | Checks |
| --- | --- |
| Python 3.10 / 3.12 / 3.14 | the unit tests, plus a CLI smoke run of `run`, `replay` and `compare` |
| Training | the trainer's tests, with PyTorch |
| Web app | `npm ci`, typecheck, unit tests and production build. The built viewer is uploaded as the `results-viewer` artifact (kept 14 days). |
| End-to-end | the real `python -m sim serve` with that build: load the app, start a run through the API, read its results back |

### Branch protection

`main` only accepts changes through pull requests whose five CI checks pass:
Python 3.10, 3.12 and 3.14, Web app, and End-to-end. Force-pushes and deleting
`main` are blocked. Reviews aren't required, so you can merge your own PRs. As
the repo admin you can still tick GitHub's "bypass" box in an emergency.

The settings live in `.github/branch-protection.json`. If CI's job names
change, update the file and re-apply it:

```bash
gh api -X PUT repos/haydn-s/magical-athlete-simulations/branches/main/protection --input .github/branch-protection.json
```

### Dependency updates

Dependabot (`.github/dependabot.yml`) opens a grouped PR each Monday for web app
packages, PyTorch and GitHub Actions versions. CI runs on each one, so a green PR is
safe to merge. Major version bumps get their own PRs. `@types/node` stays on
Node 24's major version to match CI. PyTorch, for training agents, is the only Python
dependency.

### Releases

Push a version tag to publish a release:

```bash
git tag v1.0.0
git push origin v1.0.0
```

`.github/workflows/release.yml` runs the full CI suite, then creates a GitHub
Release with notes generated from the merged PRs. It attaches
`magical-athlete-viewer-<tag>.zip`, the exact viewer build CI tested. To use the
viewer without installing Node, unzip that file in the repo folder (it creates
`web/dist/`) and run `python -m sim serve`. Tags with a hyphen, like
`v1.1.0-rc1`, become pre-releases. Pull requests that change the release
workflow run all of it except the publish step.
