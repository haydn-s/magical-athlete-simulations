"""
A complete training loop with no dependencies: policy gradient with a linear policy.

    python -m rl.example --racer Magician

It learns to play one racer against the built-in logic, then compares random
play, the learned policy and the built-in logic. It's here to show how the pieces
fit together and to prove agents can learn; swap in a neural network for real work.
"""
import argparse
import math
import random

from rl.encoding import HEURISTIC, RANDOM
from rl.vector import make


class LinearPolicy:
    """
    One weight per (kind of choice, action, feature), and a linear estimate of the
    points still to come, used as the baseline.
    """

    VALUE_RATE = 0.05

    def __init__(self, num_features, rate):
        self.num_features = num_features
        self.rate = rate
        self.weights = {}
        self.sizes = {}  # running total of each weight's squared gradients (Adagrad)
        self.values = [0.0] * num_features

    def row(self, kind, action):
        return self.weights.setdefault((kind, action), [0.0] * self.num_features)

    def probabilities(self, kind, legal, features):
        scores = []
        for action in legal:
            weights = self.row(kind, action)
            scores.append(sum(weights[i] * x for i, x in features))
        top = max(scores)
        scores = [math.exp(score - top) for score in scores]
        total = sum(scores)
        return [score / total for score in scores]

    def learn(self, choices):
        """One gradient step from [(kind, legal, features, pick, points still to come)]."""
        errors = [
            to_come - sum(self.values[i] * x for i, x in features) for _, _, features, _, to_come in choices
        ]
        # Centred, so that picks are judged against each other. Otherwise, until the
        # baseline is any good, every pick looks good and the policy locks in early.
        middle = sum(errors) / len(errors)
        spread = math.sqrt(sum((e - middle) ** 2 for e in errors) / len(errors)) or 1.0

        gradients = {}
        value_gradient = [0.0] * self.num_features
        for (kind, legal, features, pick, _), error in zip(choices, errors):
            advantage = (error - middle) / spread
            chances = self.probabilities(kind, legal, features)
            for action, chance in zip(legal, chances):
                gradient = gradients.setdefault((kind, action), [0.0] * self.num_features)
                push = ((action == pick) - chance) * advantage / len(choices)
                for i, x in features:
                    gradient[i] += push * x
            for i, x in features:
                value_gradient[i] += error * x / len(choices)

        for i, g in enumerate(value_gradient):
            self.values[i] += self.VALUE_RATE * g
        # Each weight gets its own step size, so rarely-used features still learn.
        for key, gradient in gradients.items():
            weights = self.row(*key)
            sizes = self.sizes.setdefault(key, [1e-8] * self.num_features)
            for i, g in enumerate(gradient):
                if g:
                    sizes[i] += g * g
                    weights[i] += self.rate * g / math.sqrt(sizes[i])


def read_choice(env, row, feature_rows, mask_rows):
    width, actions = env.num_features, env.num_actions
    features = [(i, x) for i, x in enumerate(feature_rows[row * width:(row + 1) * width]) if x]
    legal = [a for a, ok in enumerate(mask_rows[row * actions:(row + 1) * actions]) if ok]
    return env.kind[row], legal, features


def train(env, policy, races, rng, batch_size=1024):
    """Play and learn until this many races have finished."""
    env.reset()
    unfinished = [[] for _ in range(env.num_envs)]  # each race's choices so far, with the points before them
    points = [0.0] * env.num_envs
    batch, finished = [], 0
    while finished < races:
        feature_rows = env.features.cast("B").cast("f").tolist()
        mask_rows = env.mask.cast("B").tolist()
        seats = env.seat.tolist()
        picks = []
        for row in range(env.num_envs):
            kind, legal, features = read_choice(env, row, feature_rows, mask_rows)
            pick = rng.choices(legal, weights=policy.probabilities(kind, legal, features))[0]
            unfinished[row].append((kind, legal, features, pick, points[row]))
            picks.append(pick)

        env.step(picks)
        for row, seat in enumerate(seats):
            points[row] += env.rewards[row, seat]
            if env.done[row]:
                batch += [(*choice, points[row] - before) for *choice, before in unfinished[row]]
                unfinished[row], points[row] = [], 0.0
                finished += 1
        if len(batch) >= batch_size:
            policy.learn(batch)
            batch = []


def evaluate(env, races, choose):
    """Average points per race. `choose(row, feature_rows, mask_rows)` returns an action."""
    env.reset()
    seats = env.seat.tolist()
    quota = [max(1, races // env.num_envs)] * env.num_envs  # the same races for everyone, whatever their length
    total = finished = 0
    while any(quota):
        feature_rows = env.features.cast("B").cast("f").tolist()
        mask_rows = env.mask.cast("B").tolist()
        env.step([choose(row, feature_rows, mask_rows) for row in range(env.num_envs)])
        for row, left in enumerate(quota):
            if left:
                total += env.rewards[row, seats[row]]
                if env.done[row]:
                    quota[row] -= 1
                    finished += 1
        seats = env.seat.tolist()
    return total / finished


def run(racer="Magician", races=30000, num_envs=512, num_workers=None, track="wild", rate=0.1, test_races=20480):
    """Points per race for random play, the learned policy and the built-in logic."""
    scores = {}
    with make(num_envs, num_workers, "focus", track=track, focus=[racer], seed=1) as env:
        policy = LinearPolicy(env.num_features, rate)
        train(env, policy, races, random.Random(0))

    def best(row, feature_rows, mask_rows):
        kind, legal, features = read_choice(env, row, feature_rows, mask_rows)
        chances = policy.probabilities(kind, legal, features)
        return legal[chances.index(max(chances))]

    # New races, not the ones it trained on, and the same ones for each player.
    with make(num_envs, num_workers, "focus", track=track, focus=[racer], seed=2) as env:
        for name, fixed in (("random", RANDOM), ("built-in", HEURISTIC)):
            scores[name] = evaluate(env, test_races, lambda row, f, m, fixed=fixed: fixed)
        scores["learned"] = evaluate(env, test_races, best)
    return scores


def main():
    parser = argparse.ArgumentParser(prog="python -m rl.example", description="Learn to play one racer")
    parser.add_argument("--racer", default="Magician")
    parser.add_argument("--track", default="wild")
    parser.add_argument("--races", type=int, default=30000, help="races to learn from (default: 30000)")
    parser.add_argument("--envs", type=int, default=512)
    parser.add_argument("--workers", type=int, help="worker processes (default: all cores but one)")
    args = parser.parse_args()

    scores = run(args.racer, args.races, args.envs, args.workers, args.track)
    print(f"{args.racer}, after learning from {args.races:,} races. Points per race:")
    for name in ("random", "learned", "built-in"):
        print(f"  {name:9s} {scores[name]:.2f}")


if __name__ == "__main__":
    main()
