"""
The neural network that plays every racer, and agents saved to a file. Needs PyTorch.

    agent = Agent.load("agents/wild.pt")
    env.step(agent(env))

One network plays all the racers. It's told who is racing, so what it learns about the
track and the dice with one racer helps with the others.
"""
import io
import os
import warnings
from array import array
from pathlib import Path

warnings.filterwarnings("ignore", message="Failed to initialize NumPy")  # it isn't needed here

import torch
from torch import nn

from sim.runner import deck_for

FORMAT = 1  # of the file; raise it when older files can't be read any more
NEVER = -1e9  # the score of an illegal action, which makes its probability exactly 0


class Network(nn.Module):
    """From what a player sees to how likely it is to pick each action, and the points it expects from here on."""

    def __init__(self, num_features, players, num_racer_ids, num_actions, width=256, racer_size=16):
        super().__init__()
        self.shape = dict(num_features=num_features, players=players, num_racer_ids=num_racer_ids,
                          num_actions=num_actions, width=width, racer_size=racer_size)
        self.racers = nn.Embedding(num_racer_ids, racer_size)
        self.body = nn.Sequential(
            nn.Linear(num_features + players * racer_size, width), nn.ReLU(),
            nn.Linear(width, width), nn.ReLU(),
        )
        self.policy = nn.Linear(width, num_actions)
        self.value = nn.Linear(width, 1)
        nn.init.normal_(self.racers.weight, std=0.5)
        nn.init.zeros_(self.policy.weight)  # so it starts by picking evenly among the legal actions
        nn.init.zeros_(self.policy.bias)

    def forward(self, features, racer_ids, mask):
        """(log of each action's probability, expected points) for a batch of choices."""
        hidden = self.body(torch.cat((features, self.racers(racer_ids).flatten(1)), dim=1))
        scores = self.policy(hidden).masked_fill(~mask, NEVER)
        return scores.log_softmax(dim=1), self.value(hidden).squeeze(1)


class Views:
    """A VecEnv's arrays as tensors that share its memory, so every step updates them."""

    TYPES = {"f": torch.float32, "h": torch.int16, "B": torch.uint8}

    def __init__(self, env):
        for name in ("features", "racer_ids", "mask", "seat", "rewards", "done", "actions"):
            view = getattr(env, name)
            setattr(self, name, torch.frombuffer(view, dtype=self.TYPES[view.format]).view(view.shape))

    def choices(self):
        """What the network needs to know about every environment's choice."""
        return self.features, self.racer_ids.int(), self.mask.bool()


def describe(env):
    """What has to match for an agent trained in one environment to make sense of another."""
    config = env.config
    entries = {*config.pool, *config.focus, *deck_for(config)}
    return {
        "track": config.track.name,
        "places": config.places_to_award,
        "players": config.racers_per_game,
        "actions": env.num_actions,
        "features": env.encoding.feature_names(),
        "racers": {entry.identifier: entry.name for entry in entries},
    }


class Agent:
    """A network, what it was trained for, and how far its training got. Calling it plays its best moves."""

    def __init__(self, network, trained_for, seeds=(), training=None):
        self.network = network
        self.trained_for = trained_for
        self.seeds = list(seeds)  # whose races it has practised
        self.training = training or {}  # what the trainer needs to carry on; see rl/trainer.py
        self._env = self._views = None

    @classmethod
    def new(cls, env, **options):
        return cls(Network(env.num_features, env.config.racers_per_game, env.num_racer_ids, env.num_actions, **options),
                   describe(env))

    def __call__(self, env):
        if env is not self._env:
            self.check(env)
            if env.config.seed in self.seeds:
                raise ValueError(f"This agent practised on the races of seed {env.config.seed}. Use another seed.")
            self._env, self._views = env, Views(env)
        with torch.inference_mode():
            log_probs, _ = self.network(*self._views.choices())
        return array("h", log_probs.argmax(dim=1).tolist())

    def check(self, env):
        """Raise a ValueError if this agent wasn't trained for these races."""
        ours, theirs = self.trained_for, describe(env)
        for name in ("track", "players", "places"):
            if ours[name] != theirs[name]:
                raise ValueError(f"This agent was trained with {name} = {ours[name]}, but these races have {theirs[name]}.")
        if (ours["features"], ours["actions"]) != (theirs["features"], theirs["actions"]):
            raise ValueError("What agents see or can do has changed since this agent was trained. Train a new one.")
        unknown = [name for identifier, name in theirs["racers"].items() if ours["racers"].get(identifier) != name]
        if unknown:
            raise ValueError(f"This agent wasn't trained with these racers: {', '.join(sorted(unknown))}. Train a new one.")

    def save(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Written next to it and then swapped in, so stopping halfway can't spoil an earlier save.
        partial = path.with_name(path.name + ".partial")
        torch.save({
            "format": FORMAT,
            "shape": self.network.shape,
            "weights": {name: weight.cpu() for name, weight in self.network.state_dict().items()},
            "trained_for": self.trained_for,
            "seeds": self.seeds,
            "training": self.training,
        }, partial)
        os.replace(partial, path)

    @classmethod
    def load(cls, path):
        try:
            contents = Path(path).read_bytes()
        except FileNotFoundError:
            raise ValueError(f"There's no saved agent at {path}.") from None
        try:
            # weights_only: read data and nothing else, as other pickle files can run code.
            saved = torch.load(io.BytesIO(contents), map_location="cpu", weights_only=True)
        except Exception as exc:  # damaged files fail in many ways
            raise ValueError(f"{path} isn't a saved agent, or it's damaged.") from exc
        if not isinstance(saved, dict) or saved.get("format") != FORMAT:
            raise ValueError(f"{path} isn't an agent this version can read. Train a new one.")
        network = Network(**saved["shape"])
        network.load_state_dict(saved["weights"])
        return cls(network, saved["trained_for"], saved["seeds"], saved["training"])
