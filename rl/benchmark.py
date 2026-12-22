"""
How fast this machine can simulate choices for training.

    python -m rl.benchmark --track whirly --include second-wind
"""
import argparse
import os
import time

from rl.encoding import RANDOM
from rl.vector import make


def measure(num_envs, num_workers, seconds, **setup):
    """(choices per second, races per second) under random play."""
    with make(num_envs, num_workers, **setup) as env:
        env.reset()
        env.step([RANDOM] * num_envs)  # the workers have warmed up by the end of this
        steps = races = 0
        start = time.perf_counter()
        while time.perf_counter() - start < seconds:
            env.step()  # with nothing passed, the last actions are sent again
            races += sum(env.done.tolist())
            steps += 1
        elapsed = time.perf_counter() - start
    return steps * num_envs / elapsed, races / elapsed


def main():
    parser = argparse.ArgumentParser(prog="python -m rl.benchmark", description="Measure simulation speed")
    parser.add_argument("--track", default="wild")
    parser.add_argument("--include", nargs="*", default=[], help="opt-in racers or groups, such as second-wind")
    parser.add_argument("--envs-per-worker", type=int, default=256)
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    parser.add_argument("--seconds", type=float, default=5)
    args = parser.parse_args()

    for workers in sorted({1, args.workers}):
        choices, races = measure(
            args.envs_per_worker * workers, workers, args.seconds, track=args.track, include=args.include
        )
        print(f"{workers:3d} worker{'s' if workers > 1 else ' '}  {choices:10,.0f} choices/s  {races:8,.0f} races/s")


if __name__ == "__main__":
    main()
