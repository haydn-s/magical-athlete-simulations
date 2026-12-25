"""
The trainer: points credited to the right choices, legal moves only, agents that survive saving,
and a short run that learns something. Skipped without PyTorch, unless REQUIRE_TORCH=1 (set in CI).
"""
import contextlib
import importlib.util
import io
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if importlib.util.find_spec("torch") is None and os.environ.get("REQUIRE_TORCH") != "1":
    raise unittest.SkipTest("PyTorch isn't installed")

from rl.agent import Agent, Network, Views  # first, as it quiets a warning from torch

import torch

from rl import make
from rl.evaluate import PLAYERS, TEST_SEED, average, score_racers
from rl.train import train
from rl.trainer import Batch, Learner, Player, Settings, Trainer

CHOOSERS = ["Legs", "FlipFlop", "Hypnotist", "RocketScientist", "Magician", "Tracker", "Suckerfish"]
SMALL = Settings(num_envs=64, steps=16, width=32, batch_size=256)


class Numbered:
    """Stands in for the network: picks evenly, and "expects" a different whole number of points at every choice."""

    def __init__(self):
        self.next = 1

    def __call__(self, features, racer_ids, mask):
        values = torch.arange(self.next, self.next + len(mask), dtype=torch.float32)
        self.next += len(mask)
        return torch.zeros(mask.shape).masked_fill(~mask, -1e9).log_softmax(1), values


def play_and_record(settings, stretches):
    """(batches, progress, each environment's races), a race being a list of [seat, value, points by seat]."""
    batches, reports = [], []
    with make(settings.num_envs, 0, seed=5) as env:
        player = Player(env, Numbered(), settings, torch.Generator().manual_seed(0))
        races = [[[]] for _ in range(settings.num_envs)]
        step, seats = env.step, env.seat.tolist()

        def recorded_step():
            nonlocal seats
            first = player.network.next - env.num_envs
            step()
            for row, race in enumerate(races):
                race[-1].append((seats[row], first + row, env.rewards.tolist()[row]))
                if env.done[row]:
                    race.append([])
            seats = env.seat.tolist()

        env.step = recorded_step
        for _ in range(stretches):
            batch, progress = player.play()
            batches.append(batch)
            reports.append(progress)
        return batches, reports, races, player.is_built_in.tolist()


def judged(batches):
    """{value: advantage} of every choice in the batches. The value says which choice it is."""
    result = {}
    for batch in batches:
        for target, advantage in zip(batch.target.tolist(), batch.advantage.tolist()):
            value = round(target - advantage)
            assert value not in result, "learned from the same choice twice"
            result[value] = advantage
    return result


def expected(races, is_built_in, trace):
    """The same worked out race by race, looking forward from each choice. None if it isn't known yet."""
    result = {}
    for row, row_races in enumerate(races):
        for number, race in enumerate(row_races):
            finished = number < len(row_races) - 1
            for seat in range(7):
                if is_built_in[row][seat]:
                    continue
                own = [i for i, (chooser, _, _) in enumerate(race) if chooser == seat]
                advantage = 0.0
                for i, following in reversed(list(zip(own, own[1:] + [None]))):
                    points = sum(rewards[seat] for _, _, rewards in race[i:following])
                    if following is None:
                        advantage = points - race[i][1] if finished else None
                    else:
                        surprise = points + race[following][1] - race[i][1]
                        advantage = surprise + trace * (advantage or 0.0)
                    result[race[i][1]] = advantage
    return result


class PlayerTest(unittest.TestCase):
    def test_every_choice_is_credited_with_its_own_points(self):
        # With trace=0, a choice's outcome doesn't depend on where one stretch ends and the next begins.
        settings = Settings(num_envs=24, steps=8, trace=0.0, built_in_share=0.5)
        batches, _, races, is_built_in = play_and_record(settings, stretches=25)
        outcomes = expected(races, is_built_in, trace=0.0)
        waiting = {value for value, advantage in outcomes.items() if advantage is None}
        self.assertEqual(judged(batches), {value: a for value, a in outcomes.items() if value not in waiting})
        self.assertGreater(len(outcomes), 3000)
        self.assertLess(len(waiting), 24 * 7)

    def test_later_surprises_count_for_less(self):
        batches, _, races, is_built_in = play_and_record(Settings(num_envs=8, steps=200, trace=0.5), stretches=1)
        outcomes, found = expected(races, is_built_in, trace=0.5), judged(batches)
        self.assertGreater(len(found), 1000)
        for value, advantage in found.items():
            self.assertAlmostEqual(advantage, outcomes[value], delta=0.01)

    def test_the_gap_compares_seats_in_the_races_both_sides_share(self):
        settings = Settings(num_envs=20, steps=60, built_in_share=0.5)
        _, reports, races, is_built_in = play_and_record(settings, stretches=2)
        gaps = []
        for row in range(10):
            for race in races[row][:-1]:
                sides = defaultdict(list)
                for seat in range(7):
                    sides[is_built_in[row][seat]].append(sum(rewards[seat] for _, _, rewards in race))
                gaps.append(sum(sides[False]) / len(sides[False]) - sum(sides[True]) / len(sides[True]))
        self.assertFalse(any(map(any, is_built_in[10:])), "the other races are all self-play")
        self.assertEqual(sum(report.mixed_races for report in reports), len(gaps))
        self.assertAlmostEqual(sum(report.gap for report in reports), sum(gaps), places=2)


class NetworkTest(unittest.TestCase):
    def test_illegal_moves_are_never_picked(self):
        torch.manual_seed(0)
        with make(256, 0, seed=5) as env:
            env.reset()
            network, views = Network(env.num_features, 7, env.num_racer_ids, env.num_actions, width=32), Views(env)
            torch.nn.init.normal_(network.policy.weight, std=50.0)  # as sure of its picks as can be, right or wrong
            for _ in range(20):
                features, racer_ids, mask = views.choices()
                chances = network(features, racer_ids, mask)[0].exp()
                self.assertEqual(chances[~mask].abs().max().item(), 0.0)
                self.assertTrue(torch.allclose(chances.sum(1), torch.ones(len(mask))))
                picks = chances.multinomial(1).squeeze(1)
                self.assertTrue(mask[torch.arange(len(mask)), picks].all())
                env.step(picks.tolist())  # raises if one isn't legal


class LearnerTest(unittest.TestCase):
    def test_what_went_well_becomes_more_likely(self):
        torch.manual_seed(0)
        network, count = Network(4, 3, 10, 5, width=16), 600
        mask = torch.tensor([True, True, False, True, False]).repeat(count, 1)
        action = torch.tensor([0, 1, 3]).repeat(count // 3)
        advantage = torch.tensor([-1.0, 1.0, 0.0]).repeat(count // 3)
        batch = Batch(torch.zeros(count, 4), torch.ones(count, 3, dtype=torch.int32), mask, action,
                      log_prob=torch.full((count,), 1 / 3).log(), advantage=advantage, target=torch.full((count,), 2.0))
        learner = Learner(network, Settings(batch_size=100, learning_rate=0.003), torch.Generator().manual_seed(0), "cpu")
        choice = batch.features[:1], batch.racer_ids[:1], mask[:1]
        for _ in range(10):
            learner.learn(batch)
        log_probs, value = learner.network(*choice)
        worse, better, _, same, _ = log_probs.exp()[0].tolist()
        self.assertGreater(better, 0.36)
        self.assertLess(worse, 0.31)
        self.assertTrue(worse < same < better)
        self.assertAlmostEqual(value.item(), 2.0, delta=0.2)  # and it expects the points that were scored


class TrainerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "agents" / "small.pt"

    def trained(self, stretches=3, num_workers=0, **how):
        with Trainer(**(how or {"settings": SMALL}), num_workers=num_workers, device="cpu") as trainer:
            for _ in range(stretches):
                trainer.run()
            trainer.save(self.path)
            return trainer

    def assertSameWeights(self, one, other):
        for (name, weight), (_, same) in zip(one.state_dict().items(), other.state_dict().items(), strict=True):
            self.assertTrue(torch.equal(weight, same), name)

    def test_a_short_run_clearly_beats_random_play_and_fixed_habits(self):
        settings = Settings(num_envs=256, steps=32, width=64, batch_size=1024, learning_rate=1e-3, built_in_share=0.5)
        with Trainer(settings, num_workers=2, device="cpu", only=CHOOSERS) as trainer:
            while trainer.total.simulated < 250_000:
                trainer.run()
            trainer.save(self.path)

        def habit(pick):
            return lambda env: [pick(action for action, legal in enumerate(row) if legal) for row in env.mask.tolist()]

        def score(player):  # with a racer that no habit suits: whether to double a roll depends on the roll
            return next(score_racers(player, ["RocketScientist"], races=2000, num_workers=2, only=CHOOSERS))

        learned = score(Agent.load(self.path))
        for name, player in {"random": PLAYERS["random"], "never": habit(min), "always": habit(max)}.items():
            other = score(player)
            self.assertGreater(learned.gap - learned.margin, other.gap + other.margin, name)

    def test_a_saved_agent_plays_exactly_the_same(self):
        agent = self.trained().agent
        loaded = Agent.load(self.path)
        self.assertSameWeights(agent.network, loaded.network)
        with make(200, 0, "focus", focus=["Magician"], seed=9) as env:
            env.reset()
            for _ in range(15):
                picks = agent(env)
                self.assertEqual(picks, loaded(env))
                env.step(picks)

    def test_training_is_reproducible_with_any_number_of_workers(self):
        self.assertSameWeights(self.trained().agent.network, self.trained(num_workers=3).agent.network)

    def test_resuming_carries_on_with_new_races(self):
        first = self.trained()
        second = self.trained(stretches=0, agent=Agent.load(self.path))
        self.assertEqual((first.agent.seeds, second.agent.seeds), ([1], [1, 2]))
        self.assertEqual(second.env.config.seed, 2)
        self.assertEqual((second.settings, second.total), (first.settings, first.total))
        self.assertSameWeights(first.learner.network, second.learner.network)
        before, after = (t.learner.optimizer.state_dict()["state"] for t in (first, second))
        self.assertGreater(len(before), 0)
        for key, state in before.items():
            for name, value in state.items():
                self.assertTrue(torch.equal(value, after[key][name]), name)

        third = self.trained(agent=Agent.load(self.path))
        self.assertEqual(third.agent.seeds, [1, 2, 3])
        self.assertEqual(third.total.simulated, 2 * first.total.simulated)

    def test_the_scoring_races_are_off_limits(self):
        with self.assertRaisesRegex(ValueError, "kept for scoring"):
            Trainer(Settings(seed=TEST_SEED), num_workers=0)
        agent = self.trained(settings=Settings(**{**vars(SMALL), "seed": TEST_SEED - 1})).agent
        with self.assertRaisesRegex(ValueError, "kept for scoring"):  # where resuming would have got to
            Trainer(agent=agent, num_workers=0)

    def test_an_agent_is_not_scored_on_races_it_practised(self):
        with make(10, 0, "focus", focus=["Legs"], seed=1) as env:
            env.reset()
            with self.assertRaisesRegex(ValueError, "practised on the races of seed 1"):
                self.trained().agent(env)

    def test_an_agent_that_does_not_fit_is_refused(self):
        agent = self.trained().agent

        def refusal(**setup):
            with make(4, 0, seed=9, **setup) as env:
                env.reset()
                with self.assertRaises(ValueError) as caught:
                    agent(env)
            return str(caught.exception)

        self.assertIn("track = Wild Wilds", refusal(track="mild"))
        self.assertIn("players = 7", refusal(players=5))
        self.assertIn("places = 2", refusal(places=3))
        self.assertIn("wasn't trained with these racers: ", refusal(include=["second-wind"]))
        with mock.patch("rl.encoding.LOOKAHEAD", 11):
            self.assertIn("What agents see or can do has changed", refusal())
        agent.trained_for["racers"] = {i: f"Old {name}" for i, name in agent.trained_for["racers"].items()}
        self.assertIn("Magician", refusal())

    def test_a_file_that_is_not_an_agent_is_refused(self):
        self.path.parent.mkdir()
        good = self.path.with_name("good.pt")
        self.trained(stretches=1)
        self.path.rename(good)
        for content in (b"", b"not an agent", good.read_bytes()[:5000]):
            self.path.write_bytes(content)
            with self.assertRaisesRegex(ValueError, "isn't a saved agent"):
                Agent.load(self.path)
        torch.save({"format": 999}, self.path)
        with self.assertRaisesRegex(ValueError, "Train a new one"):
            Agent.load(self.path)
        with self.assertRaisesRegex(ValueError, "no saved agent"):
            Agent.load(self.path.with_name("missing.pt"))

    def test_a_failed_save_leaves_the_last_one_alone(self):
        agent = self.trained().agent
        self.path.write_bytes(b"the last save")
        for step in ("os.replace", "torch.save"):
            with mock.patch(step, side_effect=OSError("disk full")), self.assertRaises(OSError):
                agent.save(self.path)
            self.assertEqual(self.path.read_bytes(), b"the last save")

    def test_reports_say_what_is_holding_training_back(self):
        output = io.StringIO()
        with Trainer(SMALL, num_workers=0, device="cpu") as trainer, contextlib.redirect_stdout(output):
            session = train(trainer, self.path, seconds=1, report_every=0.3)
        self.assertGreaterEqual(len(output.getvalue().splitlines()), 3)
        self.assertEqual(session.simulated % (SMALL.num_envs * SMALL.steps), 0)
        self.assertTrue(0 < session.simulator_share < 1 and 0 < session.learner_share < 1)
        session.playing, session.learning = 3.0, 2.0
        self.assertEqual(session.limit, "simulator")
        session.learning = 4.0
        self.assertEqual(session.limit, "learner")


class CommandLineTest(unittest.TestCase):
    def test_train_stop_resume_and_score(self):
        def run(*args, **options):
            return subprocess.run([sys.executable, "-m", *map(str, args)], cwd=ROOT, capture_output=True, text=True, **options)

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "agent.pt"
            command = [sys.executable, "-m", "rl.train", str(path), "--minutes", "10", "--workers", "2", "--device", "cpu"]
            training = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, text=True, stderr=subprocess.PIPE,
                                        env={**os.environ, "PYTHONUNBUFFERED": "1"}, start_new_session=True)
            try:
                self.assertIn("seed 1", training.stdout.readline())
                os.killpg(training.pid, signal.SIGINT)  # Ctrl-C reaches the workers as well
                output, errors = training.communicate(timeout=120)
            finally:
                training.kill()
            self.assertEqual(training.returncode, 0, errors)
            self.assertIn("is the limit", output)
            self.assertEqual(Agent.load(path).seeds, [1])

            again = run("rl.train", path)
            self.assertEqual((again.returncode, "already exists" in again.stderr), (1, True))
            resumed = run("rl.train", path, "--resume", "--minutes", "0.001", "--workers", "2", "--device", "cpu")
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            self.assertIn("with seed 2", resumed.stdout)

            scored = run("rl.evaluate", path, "--racers", "Legs", "--races", "100", "--workers", "1")
            self.assertEqual(scored.returncode, 0, scored.stderr)
            self.assertIn("Average", scored.stdout)
            practised = run("rl.evaluate", path, "--racers", "Legs", "--races", "100", "--workers", "1", "--seed", "2")
            self.assertIn("error: This agent practised", practised.stderr)


if __name__ == "__main__":
    unittest.main()
