"""
Teaches one network to play every racer, by playing against itself (PPO). Needs PyTorch.

Two things happen at the same time, over and over:

    Player    plays the next stretch of thousands of races with the current network, on the CPU
    Learner   improves the network from the stretch before, on the GPU if there is one

Then the new network is handed to the Player. Each choice is judged by the race points its
racer scored between then and the end of the race, compared with what the network expected.
"""
import copy
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass

from rl.agent import Agent, Views  # first, as it quiets a warning from torch

import torch
from torch import nn

from rl.encoding import HEURISTIC
from rl.evaluate import TEST_SEED
from rl.vector import make
from sim.stats import mean_interval


@dataclass(frozen=True)
class Settings:
    """How to train. Saved with the agent, so resumed training carries on the same way."""

    seed: int = 1
    num_envs: int = 4096         # races played side by side
    steps: int = 32              # choices from each of them per stretch
    built_in_share: float = 0.25  # of the races have the built-in logic in every other seat
    width: int = 256             # of the network's layers
    epochs: int = 4              # times each choice is learned from
    batch_size: int = 8192
    learning_rate: float = 3e-4
    clip: float = 0.2            # how far one stretch may move the odds of a choice
    entropy: float = 0.01        # how strongly to keep trying different things
    value_weight: float = 0.5
    trace: float = 0.95          # 1 trusts only the points scored, 0 mostly the network's own expectations
    max_gradient: float = 0.5


@dataclass
class Batch:
    """Choices to learn from, one per row."""

    features: torch.Tensor
    racer_ids: torch.Tensor
    mask: torch.Tensor
    action: torch.Tensor
    log_prob: torch.Tensor
    advantage: torch.Tensor  # how much better it went than expected
    target: torch.Tensor     # the points to expect next time

    def to(self, device):
        return Batch(**{name: tensor.to(device) for name, tensor in vars(self).items()})


@dataclass
class Progress:
    """What happened since the last report."""

    choices: int = 0           # made by the network
    simulated: int = 0         # made by anyone
    races: int = 0
    seconds: float = 0.0
    simulating: float = 0.0    # seconds spent waiting for the simulator
    playing: float = 0.0       # seconds spent on the Player's side in all, simulating included
    learning: float = 0.0      # seconds spent on the Learner's side
    mixed_races: int = 0       # races with both the network and the built-in logic in them
    gap: float = 0.0           # over those races, the network's points per seat minus the built-in logic's
    gap_squares: float = 0.0

    def add(self, other):
        for name, value in vars(other).items():
            setattr(self, name, getattr(self, name) + value)

    def versus_built_in(self):
        """(average gap, margin of error at 95%) in points per race."""
        mean, _, high = mean_interval(self.gap, self.gap_squares, self.mixed_races)
        return mean, high - mean

    @property
    def simulator_share(self):
        return self.simulating / self.seconds if self.seconds else 0.0

    @property
    def learner_share(self):
        return self.learning / self.seconds if self.seconds else 0.0

    @property
    def limit(self):
        """Which side the other one waits for."""
        return "learner" if self.learning > self.playing else "simulator"


class Player:
    """Plays races with a network and works out how well each choice went."""

    def __init__(self, env, network, settings, generator):
        self.env, self.network, self.settings, self.generator = env, network, settings, generator
        self.views = Views(env)
        envs, players = env.num_envs, env.encoding.players
        self.rows = torch.arange(envs)

        # In the first races, the built-in logic has every other seat. Lineups are random, so on
        # average both sides get equally good racers, and their points can be compared.
        seats = torch.arange(players)
        self.mixed = self.rows < round(settings.built_in_share * envs)
        self.is_built_in = self.mixed[:, None] & ((self.rows[:, None] + seats) % 2 == 0)
        self.weights = torch.where(self.is_built_in, -1 / self.is_built_in.sum(1, keepdim=True).clamp(min=1),
                                   1 / (~self.is_built_in).sum(1, keepdim=True))
        self.race_points = torch.zeros(envs, players)

        # One row per step, after one row per seat for choices whose outcome wasn't known in time.
        self.carried = players
        shape = (players + settings.steps, envs)
        self.features = torch.zeros(*shape, env.num_features)
        self.racer_ids = torch.zeros(*shape, players, dtype=torch.int32)
        self.mask = torch.zeros(*shape, env.num_actions, dtype=torch.bool)
        self.seat = torch.zeros(shape, dtype=torch.int64)
        self.action = torch.zeros(shape, dtype=torch.int64)
        self.log_prob = torch.zeros(shape)
        self.value = torch.zeros(shape)
        self.learns = torch.zeros(shape, dtype=torch.bool)  # False where the built-in logic chose
        self.rewards = torch.zeros(*shape, players)
        self.done = torch.zeros(shape, dtype=torch.bool)
        self.seat[:players] = seats[:, None]
        self.kept = (self.features, self.racer_ids, self.mask, self.action, self.log_prob, self.value, self.learns)
        env.reset()

    def play(self):
        """Play the next stretch. Returns (a Batch to learn from, Progress)."""
        started = time.perf_counter()
        progress = Progress()
        for t in range(self.carried, len(self.seat)):
            self._choose(t)
            stepping = time.perf_counter()
            self.env.step()
            progress.simulating += time.perf_counter() - stepping
            self.rewards[t] = self.views.rewards
            self.done[t] = self.views.done.bool()
            self._tally(t, progress)
        batch = self._judge()
        progress.choices = len(batch.action)
        progress.simulated = self.settings.steps * self.env.num_envs
        progress.playing = time.perf_counter() - started
        return batch, progress

    def _choose(self, t):
        features, racer_ids, mask = self.views.choices()
        with torch.inference_mode():
            log_probs, value = self.network(features, racer_ids, mask)
            action = torch.multinomial(log_probs.exp(), 1, generator=self.generator).squeeze(1)
        seat = self.views.seat.long()
        built_in = self.is_built_in[self.rows, seat]
        self.features[t], self.racer_ids[t], self.mask[t], self.seat[t] = features, racer_ids, mask, seat
        self.action[t], self.log_prob[t], self.value[t] = action, log_probs[self.rows, action], value
        self.learns[t] = ~built_in
        self.views.actions.copy_(torch.where(built_in, HEURISTIC, action))

    def _tally(self, t, progress):
        """Compare the network with the built-in logic in the races they share."""
        self.race_points += self.rewards[t]
        over = self.done[t]
        gaps = (self.race_points * self.weights).sum(1)[over & self.mixed]
        progress.races += int(over.sum())
        progress.mixed_races += len(gaps)
        progress.gap += float(gaps.sum())
        progress.gap_squares += float(gaps.square().sum())
        self.race_points[over] = 0.0

    def _judge(self):
        """
        Go back through the stretch, from the last step to the first, to find what each choice led to:
        the points its seat scored before choosing again, plus what the network expected from there.
        """
        rows, trace = self.rows, self.settings.trace
        advantage = torch.zeros_like(self.value)
        judged = torch.zeros_like(self.learns)
        since = torch.zeros_like(self.value)
        # For each environment and seat, looking ahead from the current step:
        points = torch.zeros_like(self.race_points)          # scored before the seat's next choice
        next_value = torch.zeros_like(points)                # expected at that choice, or 0 after the race
        next_advantage = torch.zeros_like(points)
        known = torch.zeros_like(points, dtype=torch.bool)   # is there such a choice, or the end of the race?
        for t in reversed(range(len(self.seat))):
            over = self.done[t]
            for ahead in (points, next_value, next_advantage):
                ahead[over] = 0.0
            known[over] = True
            points += self.rewards[t]

            seat, learns = self.seat[t], self.learns[t]
            since[t] = points[rows, seat]
            judged[t] = learns & known[rows, seat]
            surprise = since[t] + next_value[rows, seat] - self.value[t]
            advantage[t] = torch.where(judged[t], surprise + trace * next_advantage[rows, seat], 0.0)
            here, seat = rows[learns], seat[learns]
            points[here, seat] = 0.0
            next_value[here, seat] = self.value[t][here]
            next_advantage[here, seat] = advantage[t][here]
            known[here, seat] = True

        batch = Batch(self.features[judged], self.racer_ids[judged], self.mask[judged], self.action[judged],
                      self.log_prob[judged], advantage[judged], (advantage + self.value)[judged])
        self._carry_over(self.learns & ~judged, since)
        return batch

    def _carry_over(self, waiting, since):
        """Move each seat's choice that's still waiting for its outcome to the front, for the next stretch."""
        t, row = waiting.nonzero(as_tuple=True)
        seat, points = self.seat[t, row], since[t, row]
        moved = [kept[t, row] for kept in self.kept]
        self.learns[:self.carried] = False
        self.rewards[:self.carried] = 0.0
        for kept, values in zip(self.kept, moved):
            kept[seat, row] = values
        self.rewards[seat, row, seat] = points


class Learner:
    """Improves its own copy of a network, on the fastest device there is."""

    def __init__(self, network, settings, generator, device):
        self.network = copy.deepcopy(network).to(device)
        self.settings, self.generator, self.device = settings, generator, device
        self.optimizer = torch.optim.Adam(self.network.parameters(), settings.learning_rate, eps=1e-5)

    def learn(self, batch):
        """Returns the seconds it took."""
        started = time.perf_counter()
        settings, count = self.settings, len(batch.action)
        batch = batch.to(self.device)
        advantage = (batch.advantage - batch.advantage.mean()) / (batch.advantage.std() + 1e-8)
        for _ in range(settings.epochs):
            order = torch.randperm(count, generator=self.generator).to(self.device)
            for rows in order.chunk(math.ceil(count / settings.batch_size)):
                log_probs, value = self.network(batch.features[rows], batch.racer_ids[rows], batch.mask[rows])
                change = log_probs.gather(1, batch.action[rows, None]).squeeze(1) - batch.log_prob[rows]
                ratio = change.exp()
                gain = torch.minimum(ratio * advantage[rows],
                                     ratio.clamp(1 - settings.clip, 1 + settings.clip) * advantage[rows])
                entropy = -(log_probs.exp() * log_probs).sum(1)
                miss = (value - batch.target[rows]).square()
                loss = (settings.value_weight * miss - gain - settings.entropy * entropy).mean()
                self.optimizer.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(self.network.parameters(), settings.max_gradient)
                self.optimizer.step()
        if not math.isfinite(loss.item()):  # which also waits for the GPU to finish
            raise RuntimeError("Training broke down: the network's numbers are no longer finite. "
                               "The last save is still good.")
        return time.perf_counter() - started

    def hand_over(self, network):
        network.load_state_dict(self.network.state_dict())


def best_device():
    if torch.cuda.is_available():
        return "cuda"
    return "mps" if torch.backends.mps.is_available() else "cpu"


def check_seed(seed):
    if seed == TEST_SEED:
        raise ValueError(f"Seed {seed} is kept for scoring agents. Train with another one.")


class Trainer:
    """
    Trains an agent, new or saved, for as long as you call run().

        with Trainer(Settings()) as trainer:
            trainer.run()
            trainer.save("agents/wild.pt")
    """

    def __init__(self, settings=None, agent=None, num_workers=None, device=None, **setup):
        """`setup` is what rl.make() takes, such as the track. To resume, pass the saved agent instead of settings."""
        if (settings is None) == (agent is None):
            raise ValueError("Pass settings for a new agent, or a saved agent to train further.")
        if agent is not None:
            if not agent.training:
                raise ValueError("This agent was saved without what's needed to train it further.")
            settings = Settings(**agent.training["settings"])
        self.settings = settings
        # Every session gets races of its own, so resuming doesn't practise the first ones again.
        seed = settings.seed + (len(agent.seeds) if agent else 0)
        check_seed(seed)
        torch.manual_seed(seed)
        self.total = Progress(**agent.training["total"]) if agent else Progress()

        self.env = make(settings.num_envs, num_workers, "all", seed=seed, **setup)
        try:
            self.agent = agent or Agent.new(self.env, width=settings.width)
            self.agent.check(self.env)
            self.agent.seeds.append(seed)
            self.player = Player(self.env, self.agent.network, settings, torch.Generator().manual_seed(seed))
            self.learner = Learner(self.agent.network, settings, torch.Generator().manual_seed(seed),
                                   device or best_device())
            if agent:
                self.learner.optimizer.load_state_dict(agent.training["optimizer"])
        except BaseException:
            self.env.close()
            raise
        self._thread = ThreadPoolExecutor(1)
        self._batch = None

    def run(self):
        """Play one stretch while learning from the one before. Returns its Progress."""
        started = time.perf_counter()
        playing = self._thread.submit(self.player.play)
        try:
            learning = self.learner.learn(self._batch) if self._batch else 0.0
        finally:
            self._batch, progress = playing.result()
        self.learner.hand_over(self.agent.network)
        progress.learning = learning
        progress.seconds = time.perf_counter() - started
        self.total.add(progress)
        return progress

    def save(self, path):
        """Save the agent with everything needed to train it further."""
        self.agent.training = {"settings": asdict(self.settings), "total": dict(vars(self.total)),
                               "optimizer": self.learner.optimizer.state_dict()}
        self.agent.save(path)

    def close(self):
        self._thread.shutdown()
        self.env.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()
