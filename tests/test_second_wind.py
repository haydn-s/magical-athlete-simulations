"""Rule tests for the Second Wind racers, whirl spaces and Whirly World, with scripted dice."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Basics import Game, Track, TrackSpace
from Events import BeforeRaceEvent
from Powers import CheatahPower
from sim import batch, roster, tracks
from sim.roster import SECOND_WIND
from sim.runner import run_batch
from sim.tracks import TrackError, track_from_spec


class ScriptedDice(random.Random):
    """Rolls the given numbers in order; choices between equals take the first."""

    def __new__(cls, rolls):
        return super().__new__(cls)  # before Python 3.11, Random tries to hash what it's given

    def __init__(self, rolls):
        super().__init__(0)
        self.rolls = list(rolls)

    def randint(self, low, high):
        return self.rolls.pop(0)

    def choice(self, options):
        return options[0]


def race(names, positions=None, rolls=(), track=None, start=False, places=2):
    """A game with these racers seated in order. start=True fires the before-race powers."""
    racers = [roster.lookup(name).make() for name in names]
    game = Game(racers, track or Track(name="Plain", length=30), rng=ScriptedDice(rolls), places_to_award=places)
    if start:
        game.emit(BeforeRaceEvent())
    for racer, position in zip(racers, positions or []):
        racer.position = position
    return game, racers


def positions(racers):
    return [racer.position for racer in racers]


class WhirlTest(unittest.TestCase):
    TRACK = Track(name="Whirl", length=30, spaces={4: TrackSpace(warp=9), 9: TrackSpace(warp=4)})

    def test_stopping_on_a_whirl_warps_once(self):
        for start, roll, end in ((1, 3, 9), (6, 3, 4), (3, 3, 6)):  # forward, back, and running over one
            with self.subTest(start=start):
                game, racers = race(["Powerless", "Powerless"], [start, 0], [roll], self.TRACK)
                game.take_turn()
                self.assertEqual(racers[0].position, end)

    def test_a_whirl_does_not_pass_anyone(self):
        game, racers = race(["Powerless", "Banana"], [1, 6], [3], self.TRACK)
        game.take_turn()
        self.assertEqual((racers[0].position, racers[0].is_tripped), (9, False))
        game, racers = race(["Powerless", "Banana"], [1, 2], [3], self.TRACK)
        game.take_turn()
        self.assertEqual((racers[0].position, racers[0].is_tripped), (9, True))

    def test_track_file_rules(self):
        def spec(spaces):
            return {"name": "T", "length": 30, "spaces": spaces}
        track = track_from_spec(spec({"4": {"warp": 9}}))
        self.assertEqual(track_from_spec(tracks.track_to_json(track)), track)
        for message, spaces in (
            ("must lead to another space", {"4": {"warp": 4}}),
            ("must lead to another space", {"4": {"warp": 30}}),
            ("must be the number", {"4": {"warp": "9"}}),
            ("both move and warp", {"4": {"warp": 9, "move": 2}}),
        ):
            with self.subTest(spaces=spaces), self.assertRaisesRegex(TrackError, message):
                track_from_spec(spec(spaces))

    def test_whirly_world_whirls_come_in_pairs(self):
        track = tracks.lookup("whirly")
        pairs = {p: s.warp for p, s in track.spaces.items()}
        self.assertEqual(len(pairs), 12)
        for position, other in pairs.items():
            self.assertEqual(pairs[other], position)

    def test_corners(self):
        track = tracks.lookup("whirly")
        self.assertEqual((track.first_corner, track.second_corner), (12, 15))


class RacerRulesTest(unittest.TestCase):
    def test_bite_mark_transforms_on_a_low_roll_and_eliminates_as_it_passes(self):
        game, racers = race(["BiteMark", "Powerless", "Powerless", "Powerless"], [0, 1, 2, 9], [2])
        game.take_turn()
        self.assertEqual([r.eliminated for r in racers], [False, True, False, False])  # 2 is stopped on, not passed

        game, racers = race(["BiteMark", "Powerless"], [0, 1], [3])
        game.take_turn()
        self.assertFalse(racers[1].eliminated)

    def test_bite_mark_eliminates_while_finishing(self):
        game, racers = race(["BiteMark", "Powerless", "Powerless"], [28, 29, 0], [2])
        game.take_turn()
        self.assertTrue(racers[0].finished and racers[1].eliminated)

    def test_blunderdog(self):
        for spots, roll, end in (([3, 9], 4, 15), ([9, 3], 4, 5), ([3, 3], 2, 9)):  # last, ahead, tied for last
            with self.subTest(spots=spots):
                game, racers = race(["Blunderdog", "Powerless"], spots, [roll])
                game.take_turn()
                self.assertEqual(racers[0].position, end)

    def test_blunderdog_goes_back_by_the_modified_distance(self):
        game, racers = race(["Blunderdog", "Powerless", "Gunk"], [9, 3, 3], [4])
        game.take_turn()
        self.assertEqual(racers[0].position, 6)

    def test_cheatah_moves_its_number_unless_guessed(self):
        for picked, guessed, end in ((5, 4, 5), (5, 5, 0)):
            with self.subTest(guessed=guessed):
                game, racers = race(["Cheatah", "Powerless"])
                power = racers[0].powers[0]
                power.pick_number, power.guess_number = lambda game: picked, lambda game: guessed
                game.take_turn()
                self.assertEqual(racers[0].position, end)

    def test_cheatah_and_the_guesser_play_the_balanced_mix(self):
        racer = roster.lookup("Cheatah").make()
        game = Game([racer, roster.lookup("Powerless").make()], Track(name="Plain"), rng=random.Random(1))
        power = racer.powers[0]
        draws = [(power.pick_number(game), power.guess_number(game)) for _ in range(40000)]
        average = sum(0 if n == g else n for n, g in draws) / len(draws)
        self.assertAlmostEqual(average, 3.24, delta=0.05)
        self.assertEqual({n for n, _ in draws}, set(CheatahPower.BLUFFS))

    def test_diva(self):
        game, racers = race(["Diva", "Powerless", "Powerless"], [2, 5, 9], [1])  # last: swaps with the lead
        game.take_turn()
        self.assertEqual(positions(racers), [10, 5, 2])
        game, racers = race(["Diva", "Powerless", "Powerless"], [5, 2, 9], [1])  # otherwise: with last place
        game.take_turn()
        self.assertEqual(positions(racers), [3, 5, 9])

    def test_gloth(self):
        for spot, points in ((15, 3), (16, 0)):
            with self.subTest(spot=spot):
                game, racers = race(["Powerless", "Gloth"], [29, spot], [1], places=1)
                game.run_race()
                self.assertEqual(racers[1].points, points)
        game, racers = race(["Gloth", "Powerless"], [0, 0], [4])
        game.take_turn()
        self.assertEqual(racers[0].position, 3)

    def test_hog_knight_loses_the_hog_to_whoever_stops_there(self):
        game, racers = race(["Powerless", "HogKnight"], [0, 3], [3, 1, 1])
        game.take_turn()  # stops on the hog's space and takes it
        game.take_turn()  # Hog Knight has no bonus now
        self.assertEqual(positions(racers), [3, 4])
        game.take_turn()  # 1 + 2 for the hog
        self.assertEqual(racers[0].position, 6)

    def test_hog_knight_rides_at_the_start(self):
        game, racers = race(["HogKnight", "Powerless"], rolls=[1])
        game.take_turn()
        self.assertEqual(racers[0].position, 3)

    def test_hopfrog(self):
        for roll, goes_again in ((3, True), (4, False)):
            with self.subTest(roll=roll):
                game, racers = race(["Hopfrog", "Powerless"], [0, 4], [roll])
                game.take_turn()
                self.assertIs(game.current_racer() is racers[0], goes_again)

    def test_hopfrog_does_not_loop_forever(self):
        # Needs exactly 2, but Stepdad makes every move at least 3.
        game, racers = race(["Stepdad", "Hopfrog", "Lackey", "Stickler"], [12, 28, 29, 5], [])
        game.rng = random.Random(3)
        game.turn_index = 1
        for _ in range(12):
            game.take_turn()
            if game.current_racer() is not racers[1]:
                break
        self.assertIsNot(game.current_racer(), racers[1])

    def test_hotel(self):
        for wallet, after, tripped in ((2, 1, False), (0, 0, True)):
            with self.subTest(wallet=wallet):
                game, racers = race(["Powerless", "Hotel"], [0, 3], [3])
                racers[0].points = wallet
                game.take_turn()
                self.assertEqual((racers[0].points, racers[1].points, racers[0].is_tripped),
                                 (after, wallet - after, tripped))

    def test_icarus(self):
        game, racers = race(["Icarus", "Powerless"], rolls=[2])
        game.take_turn()
        self.assertEqual(racers[0].position, 5)
        game, racers = race(["Icarus", "Powerless"], rolls=[6])
        game.take_turn()
        self.assertEqual((racers[0].position, racers[0].eliminated), (0, True))

    def test_kingtripper_trips_the_leader_but_never_itself(self):
        game, racers = race(["Kingtripper", "Powerless", "Powerless"], [2, 5, 9], [1])
        game.take_turn()
        self.assertEqual([r.is_tripped for r in racers], [False, False, True])
        game, racers = race(["Kingtripper", "Powerless"], [9, 5], [1])
        game.take_turn()
        self.assertEqual([r.is_tripped for r in racers], [False, False])

    def test_kraken_grabs_once(self):
        game, racers = race(["Kraken", "Powerless", "Powerless"], [4, 25, 10], [1])
        game.take_turn()
        self.assertEqual(positions(racers), [5, 4, 4])
        self.assertEqual([r.is_tripped for r in racers], [False, True, True])
        racers[1].position, game.turn_index, game.rng.rolls = 25, 0, [1]
        game.take_turn()
        self.assertEqual(racers[1].position, 25)

    def test_magical_athlete_faces(self):
        # roll -> positions, tripped, whether they go again. Starts at 10, 12, 20, 3.
        cases = {
            1: ([17, 12, 20, 3], [0, 0, 0, 0], False),
            2: ([10, 12, 20, 10], [0, 0, 0, 0], False),
            3: ([20, 12, 20, 3], [0, 0, 1, 0], False),
            4: ([14, 12, 20, 3], [0, 0, 0, 0], True),
            5: ([10, 12, 15, 3], [0, 0, 0, 0], False),
            6: ([16, 12, 20, 3], [0, 1, 0, 0], False),
        }
        for roll, (spots, tripped, again) in cases.items():
            with self.subTest(roll=roll):
                game, racers = race(["MagicalAthlete"] + ["Powerless"] * 3, [10, 12, 20, 3], [roll])
                game.take_turn()
                self.assertEqual(positions(racers), spots)
                self.assertEqual([int(r.is_tripped) for r in racers], tripped)
                self.assertIs(game.current_racer() is racers[0], again)

    def test_mole(self):
        game, racers = race(["Mole", "Powerless"], [5, 8])
        game.take_turn()
        self.assertEqual(racers[0].position, 11)
        game, racers = race(["Mole", "Powerless"], [5, 6], [2])  # someone within 1 space
        game.take_turn()
        self.assertEqual(racers[0].position, 7)

    def test_nemesis_moves_after_a_match(self):
        for reply, end in ((4, 4), (3, 0)):
            with self.subTest(reply=reply):
                game, racers = race(["Powerless", "Nemesis"], rolls=[4, reply])
                game.take_turn()
                self.assertEqual(positions(racers), [4, end])

    def test_nepo_baby_starts_on_the_first_corner(self):
        _, racers = race(["NepoBaby", "Powerless"], start=True)
        self.assertEqual(positions(racers), [12, 0])

    def test_overtaker_ignores_finished_and_eliminated_racers(self):
        game, racers = race(["Overtaker"] + ["Powerless"] * 5, [5, 6, 9, 5, 30, 8], [1])
        racers[4].finished = racers[5].eliminated = True
        game.take_turn()
        self.assertEqual(racers[0].position, 8)

    def test_show_off(self):
        game, racers = race(["ShowOff", "Powerless"], rolls=[2, 5])  # keeps 7
        game.take_turn()
        self.assertEqual(racers[0].position, 7)
        game, racers = race(["ShowOff", "Powerless"], rolls=[3, 3])  # a tie is a miss
        game.take_turn()
        self.assertEqual(racers[0].position, 0)
        game, racers = race(["ShowOff", "Powerless"], [28, 0], rolls=[2])  # already wins, so stops
        game.take_turn()
        self.assertTrue(racers[0].finished)

    def test_soulmate(self):
        for spot, end in ((10, 11), (0, 1), (11, 6)):  # 5 ahead, 5 behind, out of range; then rolls a 1
            with self.subTest(spot=spot):
                game, racers = race(["Soulmate", "Powerless"], [5, spot], [1], start=True)
                racers[0].position, racers[1].position = 5, spot
                game.take_turn()
                self.assertEqual(racers[0].position, end)

    def test_speed_demon(self):
        game, racers = race(["SpeedDemon", "Powerless"], [5, 2], [1])
        racers[0].points = 3
        game.take_turn()
        self.assertEqual((racers[0].position, racers[0].eliminated), (9, False))
        game, racers = race(["SpeedDemon", "Powerless"], [9, 5], [])  # out before rolling
        game.take_turn()
        self.assertTrue(racers[0].eliminated)

    def test_stepdad(self):
        game, racers = race(["Stepdad", "Powerless", "Powerless"], [0, 27, 0], [1, 1])
        game.take_turn()
        game.take_turn()  # 1 + 2 finishes first
        self.assertEqual((racers[1].finished, racers[0].points), (True, 3))

        game, racers = race(["Stepdad", "Powerless", "Powerless"], rolls=[1, 1])
        racers[1].eliminated = True  # the next racer round becomes the stepkid
        game.take_turn(), game.take_turn(), game.take_turn()
        self.assertEqual(racers[2].position, 3)

    def test_streaker_scores_once_per_main_move(self):
        game, racers = race(["Streaker", "Powerless", "Powerless", "Powerless"], [0, 1, 2, 5], [5])
        game.take_turn()
        self.assertEqual(racers[0].points, 1)
        game, racers = race(["Streaker", "Powerless", "Powerless"], [28, 29, 0], [2])  # while finishing: 5 + 1
        game.take_turn()
        self.assertEqual(racers[0].points, 6)

    def test_tail_warps_then_still_moves(self):
        game, racers = race(["Tail", "Powerless", "Powerless"], [2, 9, 15], [3])
        game.take_turn()
        self.assertEqual(racers[0].position, 11)

    def test_the_hose_trips_only_racers_in_range_ahead(self):
        game, racers = race(["TheHose"] + ["Powerless"] * 4, [0, 1, 2, 4, 5], [1, 3])
        game.take_turn()
        self.assertEqual([r.is_tripped for r in racers], [False, False, True, True, False])


class RosterTest(unittest.TestCase):
    def test_expansion_is_opt_in(self):
        default = {e.name for e in roster.default_pool()}
        second_wind = {e.name for e in roster.ROSTER.values() if e.expansion == SECOND_WIND}
        self.assertEqual(len(second_wind), 23)
        self.assertFalse(default & second_wind)
        self.assertEqual(len(default), 54)

    def test_expansion_name_selects_all_its_racers(self):
        everyone, _, _ = roster.build_pool(include=["second-wind"])
        self.assertEqual(len(everyone), 77)
        only, _, _ = roster.build_pool(only=["Second Wind"], exclude=["Diva"])
        self.assertEqual(len(only), 22)


class SoakTest(unittest.TestCase):
    def test_mixed_races_never_crash_or_stall(self):
        for track in ("whirly", "wild"):
            with self.subTest(track=track):
                config, _ = batch.build_config(games=1500, seed=11, track=track, include=["second-wind"])
                for _, _, records in run_batch(config, workers=2, keep_records=True):
                    for record in records:
                        self.assertIsNone(record["error"])
                        self.assertFalse(record["stalled"])


if __name__ == "__main__":
    unittest.main()
