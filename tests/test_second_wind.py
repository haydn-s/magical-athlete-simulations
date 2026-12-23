"""Rule tests for the Second Wind racers, whirl spaces and Whirly World, with scripted dice."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Basics import Game, Track, TrackSpace
from Events import RaceEndEvent, RollEvent
from Powers import CheatahPower, UnderstudyPower
from rl.encoding import HEURISTIC, Encoding
from rl.race import Race
from sim import batch, roster, tracks
from sim.roster import SECOND_WIND
from sim.runner import deck_for, play_game, run_batch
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


def race(names, positions=None, rolls=(), track=None, start=False, places=2, deck=()):
    """
    A game with these racers seated in order. start=True fires the before-race powers.
    `deck` names the racer cards to draw, first one first.
    """
    racers = [roster.lookup(name).make() for name in names]
    game = Game(racers, track or Track(name="Plain", length=30), rng=ScriptedDice(rolls), places_to_award=places,
                deck=tuple(roster.lookup(name) for name in deck))
    if start:
        game.start_race()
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


def choose(game, picks):
    """Answer these kinds of choice in place of the built-in play, e.g. {"pick die": 2}."""
    game.decider = lambda game, racer, kind, options, default, value: picks[kind] if kind in picks else default()


class DiceRacersTest(unittest.TestCase):
    """Racers that change how dice work, and how the rest get on with them."""

    def test_stunner_makes_racers_within_1_space_roll_1s(self):
        for spot, end in ((4, 5), (5, 6), (6, 7), (3, 8), (7, 12)):
            with self.subTest(spot=spot):
                game, racers = race(["Powerless", "Stunner"], [spot, 5], [5])
                game.take_turn()
                self.assertEqual(racers[0].position, end)

    def test_stunner_is_immune_and_stops_when_out_of_the_race(self):
        game, racers = race(["Stunner", "Powerless"], [5, 5], [4])
        game.take_turn()
        self.assertEqual(racers[0].position, 9)
        game, racers = race(["Powerless", "Stunner"], [5, 5], [4])
        racers[1].eliminated = True
        game.take_turn()
        self.assertEqual(racers[0].position, 9)

    def test_stunner_affects_every_kind_of_roll(self):
        game, racers = race(["TheHose", "Stunner", "Powerless"], [0, 6, 7], [5])  # stops next to Stunner
        game.take_turn()  # so the hose reaches 1
        self.assertEqual([r.is_tripped for r in racers], [False, True, False])

        # The duel is 1 against 1, a tie the Duelist wins. That moves it out of reach, so its main roll is normal.
        game, racers = race(["Duelist", "Powerless", "Stunner"], [5, 5, 4], [5])
        game.take_turn()
        self.assertEqual(positions(racers), [12, 5, 4])

    def test_party_pooper_rerolls_sixes_and_moves(self):
        game, racers = race(["Powerless", "PartyPooper", "Lackey"], [0, 10, 20], [6, 6, 2])
        game.take_turn()
        self.assertEqual(positions(racers), [2, 12, 20])  # Lackey never sees a 6

    def test_party_pooper_rerolls_its_own_sixes_and_ones_outside_main_moves(self):
        game, racers = race(["PartyPooper", "Powerless"], [0, 0], [6, 3])
        game.take_turn()
        self.assertEqual(racers[0].position, 4)
        game, racers = race(["TheHose", "PartyPooper", "Powerless"], [0, 20, 5], [1, 6, 4])
        game.take_turn()
        self.assertEqual((racers[1].position, racers[2].is_tripped), (21, True))

    def test_party_pooper_stops_when_out_of_the_race(self):
        game, racers = race(["Powerless", "PartyPooper"], [0, 10], [6])
        racers[1].eliminated = True
        game.take_turn()
        self.assertEqual(positions(racers), [6, 10])

    def test_le_saboteur_turns_threes_around(self):
        for roll, end in ((3, 7), (2, 12), (4, 14)):
            with self.subTest(roll=roll):
                game, racers = race(["Powerless", "LeSaboteur"], [10, 0], [roll])
                game.take_turn()
                self.assertEqual(racers[0].position, end)
        game, racers = race(["LeSaboteur", "Powerless"], [10, 0], [3])  # not its own
        game.take_turn()
        self.assertEqual(racers[0].position, 13)

    def test_le_saboteur_reverses_the_modified_distance(self):
        game, racers = race(["Powerless", "LeSaboteur", "Gunk"], [10, 0, 0], [3])
        game.take_turn()
        self.assertEqual(racers[0].position, 8)

    def test_two_reversals_make_a_forward_move(self):
        game, racers = race(["Blunderdog", "LeSaboteur"], [10, 0], [3])
        game.take_turn()
        self.assertEqual(racers[0].position, 13)

    def test_le_saboteur_only_looks_at_dice_that_stand(self):
        game, racers = race(["Magician", "LeSaboteur"], [10, 0], [3, 5])  # rerolled away
        game.take_turn()
        self.assertEqual(racers[0].position, 15)
        game, racers = race(["Powerless", "LeSaboteur", "Dicemonger"], [10, 0, 0], [3, 5])
        game.take_turn()
        self.assertEqual(racers[0].position, 15)
        game, racers = race(["Oddball", "LeSaboteur"], [10, 0], [1])  # moves 3, but didn't roll it
        game.take_turn()
        self.assertEqual(racers[0].position, 13)

    def test_le_saboteur_sees_a_three_anywhere_in_a_show_off_roll(self):
        game, racers = race(["ShowOff", "LeSaboteur"], [15, 0], [1, 3, 4])
        rolls_left = iter([True, True, False])
        game.decider = lambda *args: next(rolls_left)
        game.take_turn()
        self.assertEqual(racers[0].position, 7)
        game, racers = race(["ShowOff", "LeSaboteur"], [15, 0], [3, 5, 6, 2])  # left alone, it rolls until it misses
        game.take_turn()
        self.assertEqual(racers[0].position, 15)

    def test_le_saboteur_leaves_a_special_three_alone(self):
        game, racers = race(["MagicalAthlete", "LeSaboteur"], [10, 20], [3])
        game.take_turn()
        self.assertEqual((racers[0].position, racers[1].is_tripped), (20, True))

    def test_mr_dice_guy_picks_a_number_rolled_twice(self):
        game, racers = race(["MrDiceGuy", "Powerless"], rolls=[2, 5, 6, 2, 5, 1])
        game.take_turn()
        self.assertEqual(racers[0].position, 5)
        game, racers = race(["MrDiceGuy", "Powerless"], rolls=[2, 5, 6, 2, 5, 1])
        choose(game, {"pick die": 2})
        game.take_turn()
        self.assertEqual(racers[0].position, 2)

    def test_mr_dice_guy_does_not_move_without_a_pair(self):
        game, racers = race(["MrDiceGuy", "Coach"], rolls=[1, 2, 3, 4, 5, 6])  # not even by a bonus
        game.take_turn()
        self.assertEqual(racers[0].position, 0)

    def test_mr_dice_guy_avoids_a_bad_landing_and_takes_the_win(self):
        track = Track(name="Trap", length=30, spaces={15: TrackSpace(trip=True)})
        game, racers = race(["MrDiceGuy", "Powerless"], [10, 0], [2, 5, 6, 2, 5, 1], track)
        game.take_turn()
        self.assertEqual(racers[0].position, 12)
        game, racers = race(["MrDiceGuy", "Stickler"], [28, 0], [2, 5, 6, 2, 5, 1])  # needs exactly 2
        game.take_turn()
        self.assertTrue(racers[0].finished)

    def test_all_six_dice_count_as_rolled(self):
        dice = [4, 4, 1, 1, 6, 2]
        game, racers = race(["MrDiceGuy", "Lackey", "Powerless"], [0, 10, 20], dice)
        game.take_turn()
        self.assertEqual(positions(racers), [4, 12, 20])
        game, racers = race(["MrDiceGuy", "Inchworm"], [0, 10], dice)  # once for each 1
        game.take_turn()
        self.assertEqual(positions(racers), [0, 12])
        game, racers = race(["MrDiceGuy", "Powerless", "Skipper"], [0, 10, 10], dice)
        game.take_turn()
        self.assertIs(game.current_racer(), racers[2])
        game, racers = race(["MrDiceGuy", "Nemesis"], [0, 10], dice + [2])  # matches a die that wasn't picked
        game.take_turn()
        self.assertEqual(positions(racers), [4, 12])
        game, racers = race(["MrDiceGuy", "LeSaboteur"], [10, 0], [5, 5, 3, 2, 2, 1])  # backward, so picks the 2
        game.take_turn()
        self.assertEqual(racers[0].position, 8)

    def test_mr_dice_guy_rerolls_all_six(self):
        game, racers = race(["MrDiceGuy", "Dicemonger"], [0, 10], [1, 2, 3, 4, 5, 6] + [5, 5, 1, 2, 3, 4])
        game.take_turn()
        self.assertEqual(positions(racers), [5, 11])

    def test_mr_dice_guy_with_stunner_and_party_pooper(self):
        game, racers = race(["MrDiceGuy", "Stunner"], [5, 5])
        game.take_turn()
        self.assertEqual(racers[0].position, 6)
        game, racers = race(["MrDiceGuy", "PartyPooper"], [0, 10], [6, 1, 6, 6, 2, 3, 4, 5, 5])  # three sixes go
        game.take_turn()
        self.assertEqual(positions(racers), [5, 13])

    def test_a_roll_without_a_pair_gives_nothing_to_copy(self):
        game, racers = race(["MrDiceGuy", "Tracker", "Gambler"], [0, 10, 10], [1, 2, 3, 4, 5, 6])
        game.take_turn()
        self.assertIsNone(racers[1].powers[0].previous_roll)
        self.assertEqual(racers[2].powers[0].saved_values, [])

    def test_critic_makes_racers_ahead_reroll_good_rolls(self):
        for spot, rolls, end in (
            (10, [5, 2], 12),  # a good roll
            (10, [2], 12),     # a poor one stands
            (5, [5], 10),      # level with Critic, so not ahead
            (4, [5], 9),       # behind
        ):
            with self.subTest(spot=spot, rolls=rolls):
                game, racers = race(["Powerless", "Critic"], [spot, 5], rolls)
                game.take_turn()
                self.assertEqual(racers[0].position, end)

    def test_critic_rerolls_once_a_turn_and_only_while_racing(self):
        game, racers = race(["Powerless", "Critic"], [10, 5], [5, 6])  # the second roll stands, however good
        game.take_turn()
        self.assertEqual(racers[0].position, 16)
        game, racers = race(["Powerless", "Critic"], [10, 5], [5])
        racers[1].eliminated = True
        game.take_turn()
        self.assertEqual(racers[0].position, 15)

    def test_the_critics_player_decides(self):
        asked = []
        game, racers = race(["Powerless", "Critic"], [10, 5], [2, 6])
        game.decider = lambda game, racer, kind, *rest: asked.append((racer.name, kind)) or True
        game.take_turn()
        self.assertEqual((asked, racers[0].position), ([("Critic", "make reroll")], 16))

    def test_nobody_reacts_to_a_roll_critic_takes_back(self):
        game, racers = race(["Powerless", "Critic", "Lackey"], [10, 5, 20], [6, 2])
        game.take_turn()
        self.assertEqual(positions(racers), [12, 5, 20])
        game, racers = race(["Powerless", "Critic", "LeSaboteur"], [10, 5, 0], [5, 3])  # the new roll does count
        game.take_turn()
        self.assertEqual(racers[0].position, 7)

    def test_critic_knows_what_a_roll_does_for_its_racer(self):
        # Rolls that are bad for these racers stand, and ones that are good for them don't.
        for name, bad, good in (
            ("Icarus", 6, 5), ("Sisyphus", 6, 5), ("EvenSteven", 5, 4), ("OddTodd", 6, 5), ("Blunderdog", 6, 1),
            ("Alchemist", 3, 5), ("MagicalAthlete", 5, 1),
        ):
            with self.subTest(name=name):
                game, racers = race([name, "Critic"], [10, 5])
                critic = racers[1].powers[0]
                for roll, reroll in ((bad, False), (good, True)):
                    event = RollEvent(racer=racers[0], value=roll, dice=(roll,))
                    self.assertIs(critic.should_criticize(game, event), reroll)

    def test_critic_weighs_the_landing_and_the_finish(self):
        track = Track(name="Mixed", length=30, spaces={15: TrackSpace(trip=True), 12: TrackSpace(move=4)})
        for spot, roll, reroll in ((10, 5, False), (10, 2, True), (28, 2, True), (29, 1, False)):
            with self.subTest(spot=spot, roll=roll):  # onto a trip, onto an arrow, wins, wins whatever happens
                game, racers = race(["Powerless", "Critic"], [spot, 5], track=track)
                event = RollEvent(racer=racers[0], value=roll, dice=(roll,))
                self.assertIs(racers[1].powers[0].should_criticize(game, event), reroll)

    def test_critic_with_the_other_dice_racers(self):
        game, racers = race(["MrDiceGuy", "Critic"], [10, 5], [6, 6, 1, 2, 3, 4] + [2, 2, 1, 3, 4, 5])  # all six again
        game.take_turn()
        self.assertEqual(racers[0].position, 12)
        game, racers = race(["Powerless", "Critic", "Stunner"], [10, 5, 10])  # nothing to gain: it's always a 1
        game.take_turn()
        self.assertEqual(racers[0].position, 11)
        game, racers = race(["Powerless", "Critic", "Dicemonger"], [10, 5, 0], [5, 2, 4])  # the roller can still answer
        game.take_turn()
        self.assertEqual(racers[0].position, 14)

    def test_critic_leaves_moves_without_a_roll_alone(self):
        game, racers = race(["Legs", "Critic"], [10, 5])
        game.take_turn()
        self.assertEqual(racers[0].position, 15)

    def test_scoocher_moves_when_the_dice_powers_happen(self):
        for name, spot, rolls, times in (
            ("Stunner", 5, [], 1), ("PartyPooper", 9, [6, 6, 2], 2), ("LeSaboteur", 9, [3], 1),
            ("Critic", 0, [5, 2], 1),
        ):
            with self.subTest(name=name):
                game, racers = race(["Powerless", name, "Scoocher"], [5, spot, 20], rolls)
                game.take_turn()
                self.assertEqual(racers[2].position, 20 + times)
        for rolls in ([4, 4, 1, 1, 6, 2], [1, 2, 3, 4, 5, 6]):  # with a pair and without
            game, racers = race(["MrDiceGuy", "Scoocher"], [0, 20], rolls)
            game.take_turn()
            self.assertEqual(racers[1].position, 21)

    def test_genius_only_guesses_what_it_can_roll(self):
        for rival, highest in (("Stunner", 1), ("PartyPooper", 5), ("Powerless", 6)):
            with self.subTest(rival=rival):
                game, racers = race(["Genius", rival], [5, 5])
                self.assertEqual(max(game.possible_rolls(racers[0])), highest)
        game, racers = race(["Genius", "Stunner"], [5, 5], [1])  # guesses 1, and that's what it is
        game.take_turn()
        self.assertIs(game.current_racer(), racers[0])

    def test_built_in_play_does_not_waste_rolls_next_to_stunner(self):
        for name in ("Daredevil", "ShowOff"):
            with self.subTest(name=name):
                game, racers = race([name, "Stunner"], [5, 5])
                game.take_turn()
                self.assertEqual((racers[0].position, racers[0].is_tripped), (6, False))
        game, racers = race(["Powerless", "Stunner", "Dicemonger"], [5, 5, 20])
        game.take_turn()
        self.assertEqual(racers[2].position, 20)

    def test_extra_turns_that_change_nothing_run_out(self):
        # Every roll is a 1, which gives Skipper the next turn, and Gunk turns it into no move.
        game, racers = race(["Skipper", "Stunner", "Gunk"], [5, 5, 5], [4])
        for turns in range(1, 40):
            game.take_turn()
            if game.current_racer() is racers[1]:
                break
        self.assertEqual(turns, Game.MAX_REPEATED_EXTRA_TURNS + 1)
        game.take_turn()
        self.assertEqual(racers[1].position, 8)  # Stunner moves on, and the race with it


class RosterTest(unittest.TestCase):
    def test_expansion_is_opt_in(self):
        default = {e.name for e in roster.default_pool()}
        second_wind = {e.name for e in roster.ROSTER.values() if e.expansion == SECOND_WIND}
        self.assertEqual(len(second_wind), 34)
        self.assertFalse(default & second_wind)
        self.assertEqual(len(default), 54)

    def test_expansion_name_selects_all_its_racers(self):
        everyone, _, _ = roster.build_pool(include=["second-wind"])
        self.assertEqual(len(everyone), 88)
        only, _, _ = roster.build_pool(only=["Second Wind"], exclude=["Diva"])
        self.assertEqual(len(only), 33)


class PenguinTest(unittest.TestCase):
    def tripped(self, others=(), spots=(), rolls=(), at=5, track=None):
        """Penguin, tripped and about to move, with these racers seated after it."""
        game, racers = race(["Penguin", *others], [at, *spots], rolls, track=track)
        racers[0].is_tripped = True
        return game, racers

    def test_trips_when_a_racer_passes(self):
        for start, roll, tripped in ((3, 4, True), (3, 2, False), (5, 4, False), (6, 4, False), (0, 4, False)):
            with self.subTest(start=start, roll=roll):  # past, onto, from the same space, from ahead, short of
                game, racers = race(["Powerless", "Penguin"], [start, 5], [roll])
                game.take_turn()
                self.assertEqual((racers[1].is_tripped, racers[1].position), (tripped, 5))

    def test_trips_whatever_way_it_is_passed(self):
        game, racers = race(["Powerless", "Penguin", "Powerless"], [27, 29, 0], [6])  # over the finish line
        game.take_turn()
        self.assertTrue(racers[0].finished and racers[1].is_tripped)
        game, racers = race(["Leaptoad", "Penguin"], [4, 5], [2])  # jumped over
        game.take_turn()
        self.assertEqual((racers[0].position, racers[1].is_tripped), (7, True))
        game, racers = race(["Powerless", "Penguin"], [3, 5])  # a move that isn't a main move
        game.move_racer(racers[0], 4, source="power")
        self.assertTrue(racers[1].is_tripped)

    def test_going_backward_or_through_a_whirl_is_not_passing(self):
        game, racers = race(["Powerless", "Penguin"], [8, 5])
        game.move_racer(racers[0], -6)
        self.assertFalse(racers[1].is_tripped)
        track = Track(name="Whirl", length=30, spaces={4: TrackSpace(warp=9), 9: TrackSpace(warp=4)})
        game, racers = race(["Powerless", "Penguin"], [1, 6], [3], track)
        game.take_turn()
        self.assertEqual((racers[0].position, racers[1].is_tripped), (9, False))

    def test_a_move_inside_another_still_counts_as_one_pass(self):
        # Streaker scores for passing the racer on 4, Scoocher moves for that, and Streaker runs on past Penguin.
        game, racers = race(["Streaker", "Powerless", "Scoocher", "Penguin"], [3, 4, 20, 5], [4])
        game.take_turn()
        self.assertEqual((racers[0].points, racers[3].is_tripped), (1, True))
        self.assertEqual(racers[2].position, 22)  # once for Streaker, once for Penguin

    def test_scoocher_moves_for_the_trip_and_for_the_doubling(self):
        game, racers = race(["Powerless", "Penguin", "Scoocher"], [3, 5, 15], [4, 1])
        game.take_turn()
        self.assertEqual(racers[2].position, 16)
        game.take_turn()
        self.assertEqual(positions(racers), [7, 7, 17])

    def test_a_tripped_penguin_doubles_its_roll_then_gets_up(self):
        game, racers = self.tripped(rolls=[3, 3])
        game.take_turn()
        self.assertEqual((racers[0].position, racers[0].is_tripped), (11, False))
        game.take_turn()
        self.assertEqual(racers[0].position, 14)

    def test_only_the_roll_is_doubled(self):
        for other, end in (("Gunk", 10), ("LeSaboteur", 4)):  # 3 x 2 - 1, and 3 x 2 backward
            with self.subTest(other=other):
                game, racers = self.tripped([other], [20], [3], at=5 if other == "Gunk" else 10)
                game.take_turn()
                self.assertEqual(racers[0].position, end)

    def test_a_trip_where_the_move_ends_is_a_new_one(self):
        track = Track(name="Trip", length=30, spaces={11: TrackSpace(trip=True)})
        for others, spots in (((), ()), (("Banana",), (8,))):
            with self.subTest(others=others):
                game, racers = self.tripped(others, spots, [3], track=None if others else track)
                game.take_turn()
                self.assertEqual((racers[0].position, racers[0].is_tripped), (11, True))

    def test_gets_up_when_the_main_move_is_not_a_roll_or_is_lost(self):
        game, racers = self.tripped()
        racers[0].virus_skip_main_turn = True
        game.take_turn()
        self.assertEqual((racers[0].position, racers[0].is_tripped), (7, False))
        game, racers = self.tripped(["Inchworm"], [20], [1])
        game.take_turn()
        self.assertEqual((racers[0].position, racers[0].is_tripped), (5, False))

    def test_can_slide_over_the_finish_line(self):
        game, racers = self.tripped(["Powerless"], [0], [4], at=23)
        game.take_turn()
        self.assertEqual((racers[0].finished, racers[0].points), (True, 5))
        self.assertNotIn("Penguin gets back up.", game.log)

    def test_other_racers_still_lose_their_move(self):
        game, racers = race(["Powerless", "Penguin"], [5, 0], [])
        racers[0].is_tripped = True
        game.take_turn()
        self.assertEqual((racers[0].position, racers[0].is_tripped), (5, False))

    def test_rivals_know_not_to_trip_it(self):
        game, racers = race(["Kingtripper", "Penguin"], [0, 9], [1])
        game.take_turn()
        self.assertFalse(racers[1].is_tripped)
        game, racers = race(["Kingtripper", "Penguin", "Powerless"], [0, 9, 9], [1])
        game.take_turn()
        self.assertEqual([r.is_tripped for r in racers], [False, False, True])
        game, racers = race(["Wrangler", "Penguin"], [0, 25], [1])
        game.take_turn()
        self.assertFalse(racers[1].is_tripped)

    def test_critic_counts_the_doubling(self):
        game, racers = race(["Penguin", "Critic"], [22, 5])
        critic, roll = racers[1].powers[0], RollEvent(racer=racers[0], value=4, dice=(4,))
        racers[0].is_tripped = True  # 4 doubled wins
        self.assertGreaterEqual(critic.worth(game, racers[0], 4, roll.dice), 30)
        racers[0].is_tripped = False
        self.assertEqual(critic.worth(game, racers[0], 4, roll.dice), 4)


class SpoilsportTest(unittest.TestCase):
    def test_cancels_when_everyone_is_well_ahead(self):
        for spots, cancelled in (([5, 9], True), ([4, 9], False), ([0, 20], False)):
            with self.subTest(spots=spots):
                game, racers = race(["Spoilsport", "Powerless", "Powerless"], [0, *spots], [3])
                game.take_turn()
                self.assertEqual(game.race_over(), cancelled)
                self.assertEqual([r.points for r in racers], [3 if cancelled else 0, 0, 0])
                self.assertEqual(racers[0].position, 0 if cancelled else 3)

    def test_only_looks_at_racers_still_racing(self):
        game, racers = race(["Spoilsport", "Powerless", "Powerless", "Powerless"], [20, 26, 22, 21])
        racers[2].eliminated = True
        racers[3].finished = True
        game.take_turn()
        self.assertTrue(game.race_cancelled)
        game, racers = race(["Spoilsport", "Powerless"], [0, 9], [3])  # nobody left to be ahead
        racers[1].eliminated = True
        game.take_turn()
        self.assertEqual((game.race_cancelled, racers[0].position), (False, 3))

    def test_cancels_on_its_own_turn_only_and_even_when_tripped(self):
        game, racers = race(["Powerless", "Spoilsport"], [9, 0], [1])
        racers[1].is_tripped = True
        game.take_turn()
        self.assertFalse(game.race_cancelled)
        game.take_turn()
        self.assertTrue(game.race_cancelled)

    def test_a_racer_who_finished_keeps_their_points(self):
        game, racers = race(["Powerless", "Spoilsport", "Powerless"], [29, 3, 20], [1])
        game.run_race()
        self.assertEqual([r.points for r in racers], [5, 3, 0])

    def test_nobody_reacts_to_the_end_except_gloth(self):
        # Heckler and Scoocher would each cross the line if they could still move.
        game, racers = race(["Spoilsport", "Heckler", "Scoocher", "Gloth"], [0, 29, 29, 8])
        results = game.run_race()
        self.assertEqual([r.points for r in racers], [3, 0, 0, 3])
        self.assertEqual(positions(racers), [0, 29, 29, 8])
        self.assertIs(results[-1], racers[0])

    def test_a_cancelled_race_is_recorded_without_a_winner(self):
        config, _ = batch.build_config(
            games=300, seed=5, track="whirly", include=["second-wind"], focus=["Spoilsport", "SpeedDemon"])
        cancelled = 0
        for _, _, records in run_batch(config, workers=1, keep_records=True):
            for record in records:
                self.assertFalse(record["stalled"], record)
                spoilsport = next(r for r in record["racers"] if r["name"] == "Spoilsport")
                finishers = sum(r["finished"] for r in record["racers"])
                if finishers < 2 and spoilsport["points"] >= 3 and not spoilsport["finished"]:
                    cancelled += 1
        self.assertGreater(cancelled, 20)


def powers(racer):
    return [type(power).__name__.removesuffix("Power") for power in racer.powers]


class UnderstudyTest(unittest.TestCase):
    def test_copies_a_racer_in_this_race(self):
        game, racers = race(["Understudy", "Legs", "Gunk"], [0, 9, 9], start=True)  # the best one on its list
        self.assertEqual([powers(r) for r in racers], [["Legs"], ["Legs"], ["Gunk"]])
        game.take_turn()
        self.assertEqual(racers[0].position, 5)
        game, racers = race(["Understudy", "Banana", "Blimp"], start=True)  # none of them on the list
        self.assertEqual(powers(racers[0]), ["Banana"])

    def test_the_player_chooses(self):
        game, racers = race(["Understudy", "Scoocher", "Gunk"])
        asked = []
        game.decider = lambda game, racer, kind, options, *rest: asked.append((racer.name, kind, options)) or options[1]
        game.start_race()
        self.assertEqual(asked, [("Understudy", "copy power", racers[1:])])
        self.assertEqual(powers(racers[0]), ["Gunk"])

    def test_copied_powers_work_before_the_race(self):
        game, racers = race(["Understudy", "NepoBaby"], track=tracks.lookup("whirly"), start=True)
        self.assertEqual(positions(racers), [12, 12])
        game, racers = race(["Understudy", "Sisyphus"], start=True)
        self.assertEqual([r.points for r in racers], [4, 4])

    def test_the_favorites_are_all_different_powers(self):
        favorites = UnderstudyPower.FAVORITES
        self.assertEqual(len(set(favorites)), len(favorites))
        self.assertNotIn(UnderstudyPower, favorites)


class SamePowerTwiceTest(unittest.TestCase):
    """Until Understudy, no two racers in a race could have the same power."""

    def copied(self, name, spots, rolls=(), others=("Powerless",), track=None):
        """[others..., Understudy with that racer's power, the racer]"""
        game, racers = race([*others, "Understudy", name], rolls=rolls, track=track)
        choose(game, {"copy power": racers[-1]})
        game.start_race()
        game.decider = None
        for racer, spot in zip(racers, spots):
            racer.position = spot
        return game, racers

    def test_gunk_slows_twice(self):
        game, racers = self.copied("Gunk", [0, 9, 9], [5])
        game.take_turn()
        self.assertEqual(racers[0].position, 3)

    def test_sticklers_stop_each_other(self):
        game, racers = self.copied("Stickler", [28, 28, 28], [3, 3, 2])
        for _ in range(3):
            game.take_turn()
        self.assertEqual(positions(racers), [28, 28, 30])

    def test_saboteurs_do_not_cancel_out(self):
        game, racers = self.copied("LeSaboteur", [10, 9, 9], [3, 3])
        game.take_turn()
        self.assertEqual(racers[0].position, 7)
        game.take_turn()  # and each is sabotaged by the other
        self.assertEqual(racers[1].position, 6)

    def test_each_dicemonger_deals_once(self):
        game, racers = self.copied("Dicemonger", [0, 9, 12], [1, 2, 5])
        game.take_turn()
        self.assertEqual(positions(racers), [5, 10, 13])
        game, racers = self.copied("Dicemonger", [0, 9, 12], [1, 5])  # only the one who dealt moves
        game.take_turn()
        self.assertEqual(positions(racers), [5, 10, 12])

    def test_dominoes_do_not_topple_each_other_forever(self):
        game, racers = self.copied("Domino", [4, 5, 6])
        game.trip_racer(racers[1])
        self.assertEqual([r.is_tripped for r in racers], [True, False, False])

    def test_stunners_and_party_poopers(self):
        game, racers = self.copied("Stunner", [5, 6, 6])
        game.take_turn()
        game.take_turn()
        self.assertEqual(positions(racers), [6, 7, 6])
        game, racers = self.copied("PartyPooper", [0, 9, 12], [6, 2])
        game.take_turn()
        self.assertEqual(positions(racers), [2, 10, 13])


class MushTest(unittest.TestCase):
    def test_draws_on_a_one_or_two(self):
        for roll, drawn in ((1, True), (2, True), (3, False), (6, False)):
            with self.subTest(roll=roll):
                game, racers = race(["Mush", "Powerless"], rolls=[roll], deck=["Banana"])
                game.take_turn()
                self.assertEqual(powers(racers[0]), ["Mush", "Banana"] if drawn else ["Mush"])
        game, racers = race(["Powerless", "Mush"], rolls=[1], deck=["Banana"])  # someone else's 1
        game.take_turn()
        self.assertEqual(powers(racers[1]), ["Mush"])

    def test_the_new_power_counts_for_this_move(self):
        for card, roll, end in (("Alchemist", 1, 4), ("Gloth", 2, 1), ("Blimp", 2, 5)):
            with self.subTest(card=card):
                game, racers = race(["Mush", "Powerless"], rolls=[roll], deck=[card])
                game.take_turn()
                self.assertEqual(racers[0].position, end)

    def test_powers_add_up_and_cards_run_out(self):
        game, racers = race(["Mush", "Gunk"], [0, 20], [2] * 4, deck=["Gunk", "Coach", "Cheerleader"])
        for _ in range(3):  # Gunk is in the race, so it's never drawn
            game.turn_index = 0
            game.take_turn()
        self.assertEqual(powers(racers[0]), ["Mush", "Coach", "Cheerleader"])

    def test_before_race_powers_come_too_late(self):
        for card in ("NepoBaby", "Sisyphus", "Soulmate", "CrossingGuard", "MadBomber", "Understudy"):
            with self.subTest(card=card):
                game, racers = race(["Mush", "Powerless"], [0, 3], [2, 1, 3, 4], deck=[card])
                for _ in range(4):
                    game.take_turn()
                self.assertEqual((positions(racers), racers[0].points), ([5, 8], 0))

    def test_only_one_power_replaces_a_roll(self):
        game, racers = race(["Mush", "Powerless"], [0, 20], [1, 1, 2], deck=["Legs", "FlipFlop"])
        choose(game, {"skip roll": False, "swap": None})
        game.take_turn()
        game.turn_index = 0
        game.take_turn()
        self.assertEqual(powers(racers[0]), ["Mush", "Legs", "FlipFlop"])
        game.turn_index = 0
        choose(game, {"skip roll": True, "swap": racers[1]})
        start = racers[0].position
        game.take_turn()
        self.assertEqual(positions(racers), [start + 5, 20])  # no swap on top

    def test_hare_alone_in_the_lead_stops_legs(self):
        game, racers = race(["Mush", "Powerless"], [9, 0])
        for card in ("Legs", "Hare"):
            game.gain_power(racers[0], roster.lookup(card).make())
        game.take_turn()
        self.assertEqual(racers[0].position, 9)

    def test_gained_powers_are_not_passed_on(self):
        game, racers = race(["Mush", "Doppelgangster"], [0, 0], [1], deck=["Banana"])
        game.take_turn()
        racers[0].position = 29
        game.move_racer(racers[0], 1)
        self.assertEqual(powers(racers[1]), ["Doppelgangster", "Mush"])

    def test_scoocher_moves_for_the_draw(self):
        game, racers = race(["Mush", "Scoocher"], [0, 9], [1, 1], deck=["Banana"])
        game.take_turn()
        self.assertEqual(racers[1].position, 10)

    def test_draws_from_the_pool_or_else_the_expansion(self):
        config, _ = batch.build_config(games=1, include=["second-wind"], focus=["Mush"])
        self.assertEqual(deck_for(config), config.pool)
        config, _ = batch.build_config(games=1, only=["Mush", "Gunk", "Legs"], players=3)
        self.assertEqual({entry.expansion for entry in deck_for(config)}, {SECOND_WIND})


class DoppelgangsterTest(unittest.TestCase):
    def test_eliminates_the_winner_and_takes_their_power(self):
        game, racers = race(["Legs", "Doppelgangster", "Powerless"], [27, 9, 3])
        game.take_turn()
        winner, doppelgangster, _ = racers
        self.assertEqual((winner.finished, winner.eliminated, winner.points), (False, True, 0))
        self.assertEqual((game.finish_order, game.race_over()), ([], False))
        self.assertEqual(powers(doppelgangster), ["Doppelgangster", "Legs"])
        game.take_turn()
        self.assertEqual(doppelgangster.position, 14)

    def test_only_once(self):
        game, racers = race(["Powerless", "Doppelgangster", "Powerless", "Powerless"], [29, 9, 29, 0], [2, 1, 2])
        for _ in range(3):
            game.take_turn()
        self.assertEqual([r.points for r in racers], [0, 0, 5, 0])
        self.assertEqual(game.finish_order, [racers[2]])

    def test_eliminates_itself(self):
        game, racers = race(["Doppelgangster", "Powerless"], [29, 29], [2, 2])
        game.take_turn()
        self.assertTrue(racers[0].eliminated)
        game.take_turn()
        self.assertEqual([r.points for r in racers], [0, 5])

    def test_leaves_later_places_alone(self):
        game, racers = race(["Powerless", "Doppelgangster", "Powerless"], [29, 9, 0], [2])
        racers[2].finished = True
        game.finish_order.append(racers[2])
        game.take_turn()
        self.assertEqual((racers[0].finished, racers[0].points), (True, 3))
        game, racers = race(["Powerless", "Doppelgangster"], [29, 9], [2])
        racers[1].eliminated = True
        game.take_turn()
        self.assertTrue(racers[0].finished)

    def test_the_power_is_as_new(self):
        game, racers = race(["Kraken", "Doppelgangster", "Powerless"], [29, 0, 9], [2, 1])
        racers[0].powers[0].used = True
        choose(game, {"grab": True})
        game.take_turn()
        game.take_turn()
        self.assertEqual(racers[2].position, 0)  # grabbed, though Kraken had used it up

    def test_riding_along_can_still_win(self):
        game, racers = race(["Powerless", "Suckerfish", "Doppelgangster"], [29, 29, 0], [2])
        choose(game, {"ride": True})
        game.take_turn()
        self.assertTrue(racers[0].eliminated)
        self.assertEqual(racers[1].position, 29)  # the racer it would ride with never arrived

    def test_scoocher_can_win_on_the_dive(self):
        game, racers = race(["Powerless", "Doppelgangster", "Scoocher"], [29, 0, 29], [2])
        game.take_turn()
        self.assertEqual((racers[0].eliminated, racers[2].points), (True, 5))

    def test_understudy_can_make_two_of_them(self):
        game, racers = race(["Powerless", "Understudy", "Doppelgangster", "Powerless"], rolls=[2, 1, 1, 2])
        choose(game, {"copy power": racers[2]})
        game.start_race()
        racers[0].position = racers[3].position = 29
        for _ in range(4):
            game.take_turn()
        self.assertTrue(racers[0].eliminated and racers[3].eliminated)
        self.assertEqual(game.finish_order, [])


class NullTest(unittest.TestCase):
    """Null takes powers from the racers ahead of it, and only while they're ahead."""

    def end(self, names, spots, rolls, turns=1, track=None, **picks):
        """Where everyone is after some turns, starting with the first racer named."""
        game, racers = race(names, spots, rolls, track=track)
        choose(game, picks)
        for _ in range(turns):
            game.take_turn()
        return positions(racers)

    # -- the -1 --

    def test_only_racers_ahead_move_one_less(self):
        self.assertEqual(self.end(["Powerless", "Null"], [6, 5], [4]), [9, 5])
        self.assertEqual(self.end(["Powerless", "Null"], [5, 5], [4]), [9, 5])
        self.assertEqual(self.end(["Powerless", "Null"], [3, 5], [4]), [7, 5])  # passing it costs nothing
        self.assertEqual(self.end(["Null", "Powerless"], [5, 9], [4]), [9, 9])

    def test_scoocher_moves_for_the_minus_one(self):
        self.assertEqual(self.end(["Powerless", "Null", "Scoocher"], [6, 5, 2], [4]), [9, 5, 3])
        self.assertEqual(self.end(["Powerless", "Null", "Scoocher"], [6, 5, 8], [4]), [9, 5, 8])  # it's ahead too

    # -- powers go, and come back --

    def test_powers_depend_on_where_null_is(self):
        self.assertEqual(self.end(["Blimp", "Null"], [6, 5], [2]), [7, 5])
        self.assertEqual(self.end(["Blimp", "Null"], [5, 5], [2]), [10, 5])
        self.assertEqual(self.end(["Null", "Blimp"], [5, 6], [1, 2], turns=2), [6, 11])  # Null caught up

    def test_powers_come_back_when_null_is_out(self):
        for out in ("finished", "eliminated"):
            with self.subTest(out=out):
                game, racers = race(["Blimp", "Null", "Powerless"], [6, 5, 0], [2])
                setattr(racers[1], out, True)
                game.take_turn()
                self.assertEqual(racers[0].position, 11)

    def test_no_choices_without_a_power(self):
        game, racers = race(["Legs", "Null"], [6, 5], [2])
        game.decider = lambda *args: self.fail("Legs was asked")
        game.take_turn()
        self.assertEqual(racers[0].position, 7)

    def test_a_used_power_stays_used(self):
        game, racers = race(["Kraken", "Null", "Powerless"], [6, 5, 9], [1, 3, 1, 1])
        choose(game, {"grab": True})
        racers[0].powers[0].used = True
        for _ in range(4):
            game.take_turn()
        self.assertEqual(positions(racers), [7, 8, 9])

    def test_powers_that_hold_the_racer_back_go_too(self):
        self.assertEqual(self.end(["Hare", "Null"], [6, 5], [4]), [9, 5])  # alone in the lead
        self.assertEqual(self.end(["SpeedDemon", "Null"], [20, 5], [4]), [23, 5])
        self.assertEqual(self.end(["Icarus", "Null"], [6, 5], [6]), [11, 5])
        self.assertEqual(self.end(["Blunderdog", "Null", "Powerless"], [6, 5, 0], [4]), [9, 5, 0])

    # -- passing Null --

    def test_a_transformed_bite_mark_cannot_eliminate_null(self):
        game, racers = race(["BiteMark", "Null", "Powerless", "Powerless"], [3, 5, 4, 6], [5])
        racers[0].powers[0].transformed = True
        game.take_turn()
        self.assertEqual([r.eliminated for r in racers], [False, False, True, False])

    def test_passing_powers_stop_at_null(self):
        self.assertEqual(self.end(["Centaur", "Powerless", "Null"], [1, 2, 3], [3]), [4, 2, 3])
        game, racers = race(["Streaker", "Null"], [3, 5], [5])
        game.take_turn()
        self.assertEqual(racers[0].points, 0)
        game, racers = race(["MagicalAthlete", "Powerless", "Null"], [3, 4, 5], [6])
        game.take_turn()
        self.assertEqual([r.is_tripped for r in racers], [False, True, False])

    def test_landing_beyond_null_does_nothing(self):
        game, racers = race(["M.O.U.T.H.", "Null", "Powerless"], [3, 5, 7], [4])
        game.take_turn()
        self.assertFalse(racers[2].eliminated)
        game, racers = race(["M.O.U.T.H.", "Null", "Powerless"], [3, 7, 9], [4])  # but on Null's space it works
        game.take_turn()
        self.assertTrue(racers[1].eliminated)

    def test_null_passing_a_racer_gives_their_power_back(self):
        game, racers = race(["Null", "Banana"], [3, 5], [4])
        game.take_turn()
        self.assertTrue(racers[0].is_tripped)

    # -- what still counts --

    def test_a_rocket_scientist_who_doubled_still_trips(self):
        game, racers = race(["RocketScientist", "Null"], [3, 5], [4])
        choose(game, {"double": True})
        game.take_turn()
        self.assertEqual((racers[0].position, racers[0].is_tripped), (11, True))

    def test_the_hog_is_not_a_power(self):
        self.assertEqual(self.end(["HogKnight", "Null"], [6, 5], [4]), [11, 5])
        game, racers = race(["Powerless", "HogKnight", "Null"], [6, 9, 5], [4, 1])
        game.take_turn()
        self.assertIs(racers[1].powers[0].rider, racers[0])

    def test_tracker_copies_a_roll_made_while_it_had_no_power(self):
        self.assertEqual(self.end(["Null", "Tracker"], [5, 8], [6], turns=2, **{"skip roll": True}), [11, 14])

    # -- powers the engine asks about itself --

    def test_stickler(self):
        game, racers = race(["Powerless", "Stickler", "Null"], [28, 9, 5], [4])
        game.take_turn()
        self.assertTrue(racers[0].finished)
        game, racers = race(["Powerless", "Stickler", "Null"], [28, 5, 5], [4])
        game.take_turn()
        self.assertFalse(racers[0].finished)

    def test_powers_over_the_dice(self):
        self.assertEqual(self.end(["Powerless", "Stunner", "Null"], [5, 6, 5], [4]), [9, 6, 5])
        self.assertEqual(self.end(["Powerless", "PartyPooper", "Null"], [5, 9, 5], [6]), [11, 9, 5])
        self.assertEqual(self.end(["Powerless", "LeSaboteur", "Null"], [5, 9, 5], [3]), [8, 9, 5])
        self.assertEqual(self.end(["Powerless", "Dicemonger", "Null"], [5, 9, 5], [1], dicemonger=True), [6, 9, 5])
        self.assertEqual(self.end(["MrDiceGuy", "Null"], [6, 5], [4]), [9, 5])  # one die

    def test_a_tripped_penguin_loses_its_move(self):
        game, racers = race(["Penguin", "Null"], [6, 5])
        racers[0].is_tripped = True
        game.take_turn()
        self.assertEqual((racers[0].position, racers[0].is_tripped), (6, False))

    def test_doppelgangster(self):
        game, racers = race(["Powerless", "Doppelgangster", "Null"], [28, 9, 5], [4])
        game.take_turn()
        self.assertTrue(racers[0].finished)

    def test_huge_baby_can_be_pulled(self):
        for null, end in ((9, 6), (5, 5)):  # with its power, it's only tripped
            game, racers = race(["HugeBaby", "BlackHole", "Null"], [3, 5, null], [3])
            game.take_turn()
            self.assertEqual((racers[0].position, racers[0].is_tripped), (end, True))

    def test_gloth_gets_no_consolation(self):
        for spot, points in ((4, 3), (6, 0)):
            game, racers = race(["Null", "Gloth"], [5, spot])
            game.emit(RaceEndEvent())
            self.assertEqual(racers[1].points, points)

    # -- more than one --

    def test_the_hindmost_null_keeps_its_power(self):
        game, racers = race(["Powerless", "Null", "Understudy", "Blimp"], rolls=[4])
        choose(game, {"copy power": racers[1]})
        game.start_race()
        for racer, spot in zip(racers, (9, 5, 7, 8)):
            racer.position = spot
        self.assertEqual([game.powers_are_off(r) for r in racers], [True, False, True, True])
        game.take_turn()
        self.assertEqual(racers[0].position, 12)  # -1 once
        racers[2].position = 5
        self.assertFalse(game.powers_are_off(racers[2]))
        game.turn_index = 0
        game.rng = ScriptedDice([4])
        game.take_turn()
        self.assertEqual(racers[0].position, 14)  # both of them now

    def test_mush_and_doppelgangster_can_gain_it(self):
        game, racers = race(["Mush", "Blimp"], [0, 3], [1, 2], deck=["Null"])
        game.take_turn()
        game.take_turn()
        self.assertEqual(positions(racers), [1, 4])
        game, racers = race(["Null", "Doppelgangster", "Blimp"], [28, 0, 3], [4, 1, 2])
        for _ in range(3):
            game.take_turn()
        self.assertEqual((racers[0].eliminated, positions(racers)[1:]), (True, [1, 4]))

    # -- nothing left over from before --

    def test_powers_forget_the_turn_they_lost(self):
        """What a power remembers for later in a turn mustn't come out in some other turn."""
        for name, field, value, clear in (
            ("Collector", "can_move_this_turn", False, True), ("RocketScientist", "using_power_this_turn", True, False),
            ("TrafficCop", "last_main_roll", 1, None), ("MagicalAthlete", "roll", 6, None),
            ("Genius", "prediction", 4, None), ("Nemesis", "matched", 5, 0), ("Blunderdog", "going_backward", True, False),
            ("Underdog", "waiting_for_next_roll", True, False),
        ):
            with self.subTest(name=name):
                game, racers = race([name, "Null"], [6, 5], [4, 4])
                power = racers[0].powers[0]
                self.assertTrue(hasattr(power, field))
                setattr(power, field, value)
                game.take_turn()
                self.assertEqual(getattr(power, field), clear)
                self.assertEqual((racers[0].position, racers[0].is_tripped), (9, False))

    def test_every_racer_ahead_plays_like_powerless(self):
        """Whatever the racer, ahead of Null their own power changes nothing about anyone's turn."""
        def run(name, seed):
            game, racers = race([name, "Null", "Powerless", "Powerless"], [12, 0, 13, 11])
            game.rng, moves = random.Random(seed), []
            while game.turn_number <= 4:
                game.take_turn()
                moves.append([(r.position, r.is_tripped, r.eliminated, r.finished, r.points) for r in racers])
            return moves

        different = set()
        for entry in roster.ROSTER.values():
            if any(run(entry.name, seed) != run("Powerless", seed) for seed in range(6)):
                different.add(entry.name)
        self.assertEqual(different, {"HogKnight"})  # the hog is a piece of its own


class GainedPowersInBatchesTest(unittest.TestCase):
    FOCUS = ["Doppelgangster", "Mush", "Understudy", "Null"]

    def test_gained_powers_do_not_leak_between_races(self):
        config, _ = batch.build_config(games=40, seed=3, track="whirly", include=["second-wind"], focus=self.FOCUS)
        first = [play_game(config, g) for g in range(40)]
        self.assertEqual([play_game(config, g) for g in reversed(range(40))], first[::-1])
        self.assertFalse([record["error"] for record in first if record["error"]])

    def test_agents_can_take_back_a_turn_that_gained_a_power(self):
        config, _ = batch.build_config(games=300, seed=3, track="wild", include=["second-wind"], focus=self.FOCUS)
        paused = Race(config)
        for number in range(300):
            paused.reset(number)
            while not paused.over:
                paused.step(HEURISTIC)
            expected = [(r["name"], r["points"], r["finished"]) for r in play_game(config, number)["racers"]]
            self.assertEqual([(r.name, r.points, r.finished) for r in paused.game.racers], expected)

    def test_agents_see_where_a_power_came_from(self):
        game, racers = race(["Understudy", "Gunk", "Mush"], deck=["Banana"])
        choose(game, {"copy power": racers[1]})
        game.start_race()
        encoding = Encoding(game.track, 3)
        gunk, mush, banana = (roster.lookup(name).identifier for name in ("Gunk", "Mush", "Banana"))
        self.assertEqual(list(encoding.observe(game, 0, "ride", 0)[1]), [gunk, gunk, mush])
        game.gain_power(racers[2], game.draw_racer())
        self.assertEqual(list(encoding.observe(game, 0, "ride", 0)[1]), [gunk, gunk, banana])


class SoakTest(unittest.TestCase):
    # By the cards, a crowd next to Stunner can be stuck for good: every roll is a 1, and
    # Gunk, The Hose or an arrow undoes it. That's about 1 race in 6,000, so 2 in 1,500
    # would be a surprise. Any other stall is a bug.
    MAX_DEADLOCKS = 2

    def test_mixed_races_never_crash_or_stall(self):
        for track in ("whirly", "wild"):
            with self.subTest(track=track):
                config, _ = batch.build_config(games=1500, seed=11, track=track, include=["second-wind"])
                deadlocks = 0
                for _, _, records in run_batch(config, workers=2, keep_records=True):
                    for record in records:
                        self.assertIsNone(record["error"])
                        if record["stalled"]:
                            stuck = [r["name"] for r in record["racers"] if not (r["finished"] or r["eliminated"])]
                            self.assertIn("Stunner", stuck, record)
                            deadlocks += 1
                self.assertLessEqual(deadlocks, self.MAX_DEADLOCKS)


if __name__ == "__main__":
    unittest.main()
