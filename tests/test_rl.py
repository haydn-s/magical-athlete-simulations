"""The training environment: same game as the simulator, honest observations, reproducible at any scale."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rl import HEURISTIC, KINDS, RANDOM, Race, VecEnv, make
from rl.example import run
from sim import batch
from sim.runner import play_game, setup_game


def config(**setup):
    setup = {"track": "whirly", "include": ["second-wind"], "seed": 11, **setup}
    return batch.build_config(games=1, **setup)[0]


def outcome(game):
    return game.turn_number, [
        (r.name, r.points, r.position, r.finished, r.eliminated, r.is_tripped) for r in game.racers
    ]


class RaceTest(unittest.TestCase):
    def test_the_heuristic_plays_the_same_race_as_the_batch_simulator(self):
        setup = config()
        race = Race(setup)
        for number in range(400):
            race.reset(number)
            while not race.over:
                race.step(HEURISTIC)
            expected = [(r["name"], r["points"], r["finished"], r["eliminated"])
                        for r in play_game(setup, number)["racers"]]
            self.assertEqual([(r.name, r.points, r.finished, r.eliminated) for r in race.game.racers], expected)

    def test_pausing_and_replaying_a_turn_changes_nothing(self):
        # The same picks, answered inside the engine without ever pausing.
        setup = config()
        race = Race(setup)
        seen = set()
        for number in range(400):
            straight, picks, views = setup_game(setup, number, keep_log=False), random.Random(number), []

            def decide(game, racer, kind, options, default, value):
                seat = game.racers.index(racer)
                legal = race.encoding.actions(game, seat, kind, options)
                views.append((kind, seat, race.encoding.observe(game, seat, kind, value)))
                return legal[picks.choice(list(legal))]

            straight.decider = decide
            straight.run_race()

            picks, paused_views = random.Random(number), []
            race.reset(number)
            while not race.over:
                seen.add(race.kind)
                paused_views.append((race.kind, race.seat, (race.features, race.racer_ids)))
                race.step(picks.choice(list(race.legal)))
            self.assertEqual(outcome(race.game), outcome(straight), f"race {number}")
            self.assertEqual(paused_views, views, f"race {number}")
        self.assertEqual(seen, set(KINDS), "every kind of choice should have come up")

    def test_observations_and_actions_have_a_fixed_size(self):
        for players in (3, 7):
            race = Race(config(players=players))
            names = race.encoding.feature_names()
            self.assertEqual(len(names), race.encoding.num_features)
            self.assertEqual(len(set(names)), len(names))
            for number in range(60):
                race.reset(number)
                while not race.over:
                    self.assertEqual(len(race.features), len(names))
                    self.assertEqual(len(race.racer_ids), players)
                    self.assertGreaterEqual(len(race.legal), 2)
                    self.assertTrue(all(0 <= action < race.encoding.num_actions for action in race.legal))
                    race.step(RANDOM)

    def test_the_guesser_is_not_shown_the_hidden_die(self):
        race = Race(config(focus=["BiteMark"]))
        for number in range(200):
            views = []
            for action in range(2, 8):
                race.reset(number)
                while not race.over and race.kind != "set die":
                    race.step(HEURISTIC)
                if race.over:
                    break
                race.step(action)
                self.assertEqual(race.kind, "guess die")
                views.append((race.features, race.racer_ids))
            if views:
                self.assertTrue(all(view == views[0] for view in views))
                return
        self.fail("no race reached the hidden die")

    def test_focus_learners_are_the_only_ones_asked(self):
        race = Race(config(focus=["Magician"]), learners="focus")
        for number in range(30):
            race.reset(number)
            while not race.over:
                self.assertEqual(race.game.racers[race.seat].name, "Magician")
                race.step(RANDOM)

    def test_bad_input_is_refused(self):
        with self.assertRaisesRegex(ValueError, "focus racer"):
            Race(config(), learners="focus")
        with self.assertRaisesRegex(ValueError, "learners must be"):
            Race(config(), learners="everyone")
        race = Race(config())
        with self.assertRaisesRegex(RuntimeError, "reset"):
            race.step(0)
        race.reset(0)
        illegal = next(a for a in range(race.encoding.num_actions) if a not in race.legal)
        with self.assertRaisesRegex(ValueError, "isn't legal"):
            race.step(illegal)


class VecEnvTest(unittest.TestCase):
    ARRAYS = ("features", "racer_ids", "mask", "seat", "kind", "rewards", "done")

    def play(self, workers, steps=60):
        with VecEnv(config(), 24, num_workers=workers) as env:
            env.reset()
            history = []
            for _ in range(steps):
                env.step([RANDOM] * 24)
                history.append([getattr(env, name).tobytes() for name in self.ARRAYS])
        return history

    def test_results_do_not_depend_on_the_number_of_workers(self):
        self.assertEqual(self.play(0), self.play(3))

    def test_rewards_add_up_to_the_points_scored(self):
        setup = config()
        with VecEnv(setup, 4, num_workers=0) as env:
            env.reset()
            totals, checked = [[0] * 7 for _ in range(4)], 0
            for _ in range(400):
                numbers = [race.game_number for race in env._slots.races]
                env.step([HEURISTIC] * 4)
                for row in range(4):
                    for seat in range(7):
                        totals[row][seat] += env.rewards[row, seat]
                    if env.done[row]:
                        expected = [r["points"] for r in play_game(setup, numbers[row])["racers"]]
                        self.assertEqual(totals[row], expected)
                        totals[row] = [0] * 7
                        checked += 1
        self.assertGreater(checked, 20)

    def test_the_mask_marks_the_legal_actions(self):
        with VecEnv(config(), 8, num_workers=0) as env:
            env.reset()
            for _ in range(50):
                for row, race in enumerate(env._slots.races):
                    marked = {a for a in range(env.num_actions) if env.mask[row, a]}
                    self.assertEqual(marked, set(race.legal))
                    self.assertEqual(KINDS[env.kind[row]], race.kind)
                env.step([RANDOM] * 8)

    def test_a_worker_failure_is_reported(self):
        env = VecEnv(config(), 4, num_workers=2)
        self.addCleanup(env.close)
        env.reset()
        with self.assertRaisesRegex(RuntimeError, "isn't legal"):
            env.step([env.num_actions + 5] * 4)

    def test_misuse_is_refused(self):
        with make(4, 2, track="whirly") as env:
            env.reset()
            with self.assertRaisesRegex(ValueError, "Expected 4 actions"):
                env.send([0, 1])
            env.send([RANDOM] * 4)
            with self.assertRaisesRegex(RuntimeError, "receive"):
                env.send([RANDOM] * 4)
            env.receive()

    def test_setting_overrides_reach_the_workers(self):
        def first_points(**setup):
            with make(6, 2, track="wild", focus=["Sisyphus"], include=["Magician"], seed=4, **setup) as env:
                env.reset()
                env.step([HEURISTIC] * 6)
                return [max(env.rewards[row, seat] for seat in range(7)) for row in range(6)]

        self.assertNotEqual(first_points(), first_points(overrides=[("SisyphusPower", "STARTING_POINTS", 9)]))


class LearningTest(unittest.TestCase):
    def test_the_example_learns_to_beat_random_play(self):
        scores = run("Legs", races=3000, num_envs=128, num_workers=2, test_races=2048)
        self.assertGreater(scores["learned"], scores["random"] + 0.5)


if __name__ == "__main__":
    unittest.main()
