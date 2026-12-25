"""
Train an agent that plays every racer on Wild Wilds.

    python -m rl.train agents/wild.pt --minutes 10
    python -m rl.train agents/wild.pt --minutes 60 --resume
    python -m rl.evaluate agents/wild.pt

It saves once a minute and when it stops. Ctrl-C stops it early.
"""
# Nothing here may import torch at the top: every simulation worker loads this file too.
import argparse
import signal
import sys
import time
from pathlib import Path

REPORT_EVERY = 60  # seconds, for saving as well


def train(trainer, path, seconds, stopping=lambda: False, report_every=REPORT_EVERY):
    """Train for this long, saving and printing a line now and then. Returns the session's Progress."""
    from rl.trainer import Progress

    print(f"{'Minutes':>7s} {'Choices':>14s} {'Per second':>11s}  {'Gap':>7s} {'±95%':>6s}  {'Simulating':>10s} {'Learning':>8s}")
    started = reported = time.perf_counter()
    session, recent = Progress(), Progress()
    while True:
        progress = trainer.run()
        session.add(progress)
        recent.add(progress)
        now = time.perf_counter()
        last = now - started >= seconds or stopping()
        if last or now - reported >= report_every:
            trainer.save(path)
            gap, margin = recent.versus_built_in()
            print(f"{(now - started) / 60:7.1f} {session.simulated:14,d} {recent.simulated / recent.seconds:11,.0f}  "
                  f"{gap:+7.3f} {margin:6.3f}  {recent.simulator_share:10.0%} {recent.learner_share:8.0%}", flush=True)
            reported, recent = now, Progress()
        if last:
            return session


def main():
    parser = argparse.ArgumentParser(prog="python -m rl.train", description="Train an agent that plays every racer")
    parser.add_argument("path", type=Path, help="file to save the agent in, such as agents/wild.pt")
    parser.add_argument("--minutes", type=float, default=10, help="how long to train (default: 10)")
    parser.add_argument("--resume", action="store_true", help="train the agent in this file further")
    parser.add_argument("--seed", type=int, help="which races to practise on, for a new agent (default: 1)")
    parser.add_argument("--workers", type=int, help="worker processes (default: all cores but one)")
    parser.add_argument("--device", choices=("cpu", "mps", "cuda"), help="where to learn (default: the fastest there is)")
    args = parser.parse_args()

    # Simulation workers inherit this, so Ctrl-C leaves them running until the last save is done.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        if args.minutes <= 0:
            raise ValueError("Train for more than 0 minutes.")
        if args.resume and args.seed is not None:
            raise ValueError("--seed is only for new agents. A resumed one moves on to new races by itself.")
        if args.path.exists() and not args.resume:
            raise ValueError(f"{args.path} already exists. Add --resume to train it further, or pick another name.")
        try:
            from rl.agent import Agent
            from rl.trainer import Settings, Trainer
        except ModuleNotFoundError as exc:
            if exc.name != "torch":
                raise
            raise ValueError('Training needs PyTorch. See "Training an agent" in README.md.') from None
        if args.resume:
            how = {"agent": Agent.load(args.path)}
        else:
            how = {"settings": Settings() if args.seed is None else Settings(seed=args.seed)}
        trainer = Trainer(**how, num_workers=args.workers, device=args.device)
    except (KeyError, ValueError) as exc:
        sys.exit(f"error: {exc.args[0]}")

    interrupted = []

    def stop(*_):
        if not interrupted:
            print("Stopping after this stretch...", file=sys.stderr)
        interrupted.append(True)

    signal.signal(signal.SIGINT, stop)
    with trainer:
        before = trainer.total.choices
        print(f"Training on Wild Wilds with seed {trainer.agent.seeds[-1]}, learning on {trainer.learner.device}, "
              f"with {trainer.env.num_workers} simulation workers."
              + (f" It has learned from {before:,} choices so far." if before else ""))
        print("Gap: points per race compared with the built-in logic, in the practice races they share.\n")
        session = train(trainer, args.path, args.minutes * 60, stopping=lambda: bool(interrupted))

    print(f"\nThe {session.limit} is the limit: the simulator was busy {session.simulator_share:.0%} of the time, "
          f"and the learner {session.learner_share:.0%}.")
    print(f"Saved to {args.path}. Score it with: python -m rl.evaluate {args.path}")


if __name__ == "__main__":
    main()
