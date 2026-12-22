"""
Reinforcement learning on Magical Athlete.

    Race     one race as a multi-agent environment (rl/race.py)
    VecEnv   thousands of races at once across processes (rl/vector.py)

Both run the same engine as `python -m sim run`. See "Training agents" in README.md.
"""
from rl.encoding import HEURISTIC, KINDS, RANDOM, Encoding
from rl.race import Race
from rl.vector import VecEnv, make

__all__ = ["HEURISTIC", "KINDS", "RANDOM", "Encoding", "Race", "VecEnv", "make"]
