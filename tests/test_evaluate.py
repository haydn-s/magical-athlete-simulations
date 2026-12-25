"""The scorecard: the same races for every player, honest margins of error, and the right racers."""
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rl import HEURISTIC, Race, make
from rl.evaluate import PLAYERS, RACERS, Score, average, play, score_racers
from sim import batch, roster
from sim.runner import play_game


def score(player, racers, **options):
    return list(score_racers(PLAYERS[player], racers, **{"races": 200, "num_workers": 0, **options}))


class PlayTest(unittest.TestCase):
    def test_points_match_the_batch_simulator(self):
        envs, each = 5, 4
        config = batch.build_config(games=1, focus=["MadBomber"], seed=3)[0]
        race = Race(config, learners="focus")
        expected = []
        for row in range(envs):
            points, game = [], row
            while len(points) < each:
                race.reset(game)
                if not race.over:  # else there was nothing to choose, so it's left out
                    points += [r["points"] for r in play_game(config, game)["racers"] if r["name"] == "MadBomber"]
                game += envs
            expected.append(points)

        with make(envs, 0, "focus", focus=["MadBomber"], seed=3) as env:
            self.assertEqual(play(env, PLAYERS["built-in"], each), expected)
            play(env, PLAYERS["random"], each)
            self.assertEqual(play(env, PLAYERS["built-in"], each), expected, "every player should get the same races")


class ScoreTest(unittest.TestCase):
    def test_the_built_in_logic_ties_with_itself(self):
        scores = score("built-in", ["Magician", "Gambler"])
        for result in (*scores, average(scores)):
            self.assertEqual((result.gap, result.margin, result.is_clear), (0, 0, False))
            self.assertGreater(result.built_in, 0)

    def test_random_play_is_clearly_worse(self):
        scores = score("random", ["Legs", "FlipFlop"], races=400)
        for result in (*scores, average(scores)):
            self.assertLess(result.gap, -0.5)
            self.assertTrue(result.is_clear)

    def test_scores_do_not_depend_on_the_number_of_workers(self):
        self.assertEqual(score("random", ["Magician"]), score("random", ["Magician"], num_workers=3))

    def test_the_average_is_no_surer_when_racers_share_their_luck(self):
        gaps = (1.0, -1.0, 2.0, 0.0) * 25
        alike = [Score(name, 1.0, 1.5, 0.2, gaps) for name in ("Legs", "Magician")]
        opposite = [alike[0], Score("Magician", 1.0, 0.5, 0.2, tuple(-gap for gap in gaps))]
        self.assertEqual(average(alike).margin, average(alike[:1]).margin)
        self.assertAlmostEqual(average(alike).gap, 0.5)
        self.assertEqual((average(opposite).gap, average(opposite).margin), (0, 0))

    def test_bad_input_is_refused_before_any_racing(self):
        with self.assertRaisesRegex(KeyError, "Did you mean: Magician"):
            next(score_racers(PLAYERS["random"], ["Legs", "Magican"]))
        with self.assertRaisesRegex(ValueError, "at least 100"):
            next(score_racers(PLAYERS["random"], ["Legs"], races=99))

    def test_the_default_racers_are_the_ones_with_choices_of_their_own(self):
        race = Race(batch.build_config(games=1, seed=1)[0])
        races, choices = Counter(), Counter()
        for game in range(1500):
            race.reset(game)
            names = [racer.name for racer in race.game.seats]
            races.update(names)
            while not race.over:
                choices[names[race.seat]] += 1
                race.step(HEURISTIC)
        self.assertEqual(len(races), len(roster.default_pool()))
        self.assertEqual({name for name in races if choices[name] / races[name] > 2}, set(RACERS))


class CommandLineTest(unittest.TestCase):
    def run_scorecard(self, *args):
        return subprocess.run([sys.executable, "-m", "rl.evaluate", *args], cwd=ROOT, capture_output=True, text=True)

    def test_it_prints_every_racer_and_the_average(self):
        result = self.run_scorecard("built-in", "--racers", "legs", "Magician", "--races", "100", "--workers", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = {line.split()[0]: line.split()[3:] for line in result.stdout.splitlines() if "+0.000" in line}
        self.assertEqual(rows, {name: ["+0.000", "0.000"] for name in ("Legs", "Magician", "Average")})

    def test_mistakes_get_a_readable_message(self):
        result = self.run_scorecard("best")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "error: There's no player called 'best'. Pick built-in or random, or a saved agent's file.\n")
        result = self.run_scorecard("random", "--racers", "Magican")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "error: Unknown racer 'Magican'. Did you mean: Magician?\n")

    def test_only_agents_need_pytorch(self):
        without = "import sys, runpy; sys.modules['torch'] = None; sys.argv = sys.argv[1:]; runpy.run_module(sys.argv[0], run_name='__main__')"
        for args in (["rl.train", "agents/new.pt"], ["rl.evaluate", __file__]):
            result = subprocess.run([sys.executable, "-c", without, *args], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertRegex(result.stderr, r'\Aerror: .* PyTorch\. See "Training an agent" in README\.md\.\n\Z')

    def test_simulation_workers_never_load_pytorch(self):
        # Each one loads the file that was run. PyTorch would take a second and 200 MB in every worker.
        check = "import sys, rl.train, rl.evaluate; sys.exit('torch' in sys.modules)"
        self.assertEqual(subprocess.run([sys.executable, "-c", check], cwd=ROOT).returncode, 0)


if __name__ == "__main__":
    unittest.main()
