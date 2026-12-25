"""
A scorecard: how many more points a player scores than the built-in logic.

    python -m rl.evaluate random
    python -m rl.evaluate agents/wild.pt

For each racer, the player and the built-in logic each play it in the same races, with
the same opponents, seats and dice, and the built-in logic playing everyone else.
Comparing race by race cancels out some of the luck. Races that give the racer nothing
to choose are left out, as they'd come out the same.

A player is a function from a VecEnv to one action for each of its environments.
"""
import argparse
import math
import sys
from array import array
from dataclasses import dataclass
from pathlib import Path

from rl.encoding import HEURISTIC, RANDOM
from rl.vector import make
from sim import roster
from sim.stats import mean_interval

# The standard racers whose own power gives them several choices a race. The others mostly
# choose only when a Dicemonger offers a reroll, so how they're played barely matters.
RACERS = (
    "Cheerleader", "Legs", "RocketScientist", "Duelist", "Hypnotist", "FlipFlop", "Suckerfish", "ThirdWheel",
    "Tracker", "Gambler", "RubberBand", "Wrangler", "Daredevil", "TrafficCop", "MadBomber", "Magician", "Dicemonger",
)
# Agents have to be scored on races they haven't practised, so never train with this seed.
TEST_SEED = 20261224
NUM_ENVS = 1000
MIN_RACES = 100  # with fewer, the margin of error can't be trusted


def always(action):
    """A player that sends the same action every time, such as HEURISTIC or RANDOM."""
    return lambda env: array("h", [action]) * env.num_envs


PLAYERS = {"built-in": always(HEURISTIC), "random": always(RANDOM)}


def find_player(name):
    """One of PLAYERS, or an agent from the file it was saved in."""
    if name in PLAYERS:
        return PLAYERS[name]
    if not Path(name).is_file():
        raise ValueError(f"There's no player called {name!r}. Pick {' or '.join(PLAYERS)}, or a saved agent's file.")
    try:
        from rl.agent import Agent  # here, because only agents need PyTorch
    except ModuleNotFoundError as exc:
        if exc.name != "torch":
            raise
        raise ValueError('Saved agents need PyTorch. See "Training an agent" in README.md.') from None
    return Agent.load(name)


@dataclass(frozen=True)
class Score:
    """Points per race playing one racer, or on average over several."""

    racer: str
    built_in: float
    player: float
    margin: float  # of error for the gap, at 95%
    env_gaps: tuple  # each environment's average gap

    @property
    def gap(self):
        return self.player - self.built_in

    @property
    def is_clear(self):
        return abs(self.gap) > self.margin


def play(env, player, races_each):
    """
    What the focus racer scores in the first `races_each` races of every environment, as one
    list per environment. Everyone gets the same races that way, however long theirs take.
    `env` needs learners="focus" and one focus racer.
    """
    env.reset()
    seats = env.seat.tolist()
    scores = [[] for _ in seats]
    points = [0.0] * env.num_envs
    unfinished = env.num_envs
    while unfinished:
        env.step(player(env))
        for row, seat in enumerate(seats):
            if len(scores[row]) == races_each:
                continue
            points[row] += env.rewards[row, seat]
            if env.done[row]:
                scores[row].append(points[row])
                points[row] = 0.0
                unfinished -= len(scores[row]) == races_each
        seats = env.seat.tolist()
    return scores


def score_racers(player, racers=RACERS, races=20000, seed=TEST_SEED, num_workers=None, **setup):
    """
    Yield a Score for each racer as it's done. `races` is per racer, rounded up to fill every
    environment. `setup` is anything else rl.make() takes, such as the track.
    """
    if races < MIN_RACES:
        raise ValueError(f"Play at least {MIN_RACES} races per racer.")
    racers = [roster.lookup(name).name for name in racers]  # so a typo shows now, not after the others
    num_envs = min(races, NUM_ENVS)
    races_each = math.ceil(races / num_envs)
    for racer in racers:
        with make(num_envs, num_workers, "focus", focus=[racer], seed=seed, **setup) as env:
            built_in = play(env, PLAYERS["built-in"], races_each)
            played = play(env, player, races_each)

        total = num_envs * races_each
        gaps = [ours - theirs for row, base in zip(played, built_in) for ours, theirs in zip(row, base)]
        yield Score(
            racer=racer,
            built_in=sum(map(sum, built_in)) / total,
            player=sum(map(sum, played)) / total,
            margin=_margin(gaps),
            env_gaps=tuple(sum(gaps[i:i + races_each]) / races_each for i in range(0, total, races_each)),
        )


def average(scores):
    """The Score over all the racers, each counting the same."""
    # An environment plays the same game numbers with every racer, so its lineups and dice are
    # alike. Averaging over racers first keeps the margin honest about that.
    env_gaps = tuple(sum(gaps) / len(scores) for gaps in zip(*(score.env_gaps for score in scores)))
    return Score(
        racer="Average",
        built_in=sum(score.built_in for score in scores) / len(scores),
        player=sum(score.player for score in scores) / len(scores),
        margin=_margin(env_gaps),
        env_gaps=env_gaps,
    )


def _margin(gaps):
    mean, _, high = mean_interval(sum(gaps), sum(gap * gap for gap in gaps), len(gaps))
    return high - mean


def _print_row(score):
    print(f"{score.racer:16s} {score.built_in:8.2f} {score.player:8.2f}  {score.gap:+7.3f} {score.margin:6.3f}"
          f"{' *' if score.is_clear else ''}", flush=True)


def main():
    parser = argparse.ArgumentParser(prog="python -m rl.evaluate", description="Score a player against the built-in logic")
    parser.add_argument("player", help=f"{', '.join(PLAYERS)}, or the file of a saved agent")
    parser.add_argument("--racers", nargs="+", default=RACERS, metavar="NAME",
                        help="racers to play (default: the 17 standard ones with several choices a race)")
    parser.add_argument("--races", type=int, default=20000, help="races per racer (default: 20000)")
    parser.add_argument("--seed", type=int, default=TEST_SEED, help="which races to play")
    parser.add_argument("--workers", type=int, help="worker processes (default: all cores but one)")
    args = parser.parse_args()

    scores = []
    try:
        player = find_player(args.player)
        print(f"Points per race on Wild Wilds, playing one racer against the built-in logic. Seed {args.seed}.\n")
        column = args.player.capitalize() if args.player in PLAYERS else "Agent"
        print(f"{'Racer':16s} {'Built-in':>8s} {column:>8s}  {'Gap':>7s} {'±95%':>6s}")
        for score in score_racers(player, args.racers, args.races, args.seed, args.workers):
            scores.append(score)
            _print_row(score)
    except (KeyError, ValueError) as exc:
        sys.exit(f"error: {exc.args[0]}")
    print()
    _print_row(average(scores))
    print("\n* a gap bigger than the margin of error. Luck alone does that for about 1 racer in 20.")


if __name__ == "__main__":
    main()
