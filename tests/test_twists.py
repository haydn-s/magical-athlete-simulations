"""Rule tests for the Twist cards and Twisty Twirl, with scripted dice."""
import dataclasses
import os
import random
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Basics import Game, Track, TrackSpace
from Events import PowerActivatedEvent, StartTurnEvent
from Twists import CARDS, Twist
from rl.encoding import HEURISTIC, Encoding
from rl.race import Race
from sim import batch, roster, tracks
from sim.replay import record_game
from sim.runner import play_game, run_batch, setup_game
from sim.tracks import TrackError, track_from_spec
from tests.test_second_wind import positions, race


def twist_race(cards, names, spots, rolls=(), spaces=None, **options):
    """A race on a plain track with its twist after 13. The first card is the one that gets drawn."""
    cards = (cards,) if isinstance(cards, str) else tuple(cards)
    track = Track(name="Twist", length=30, spaces=spaces or {}, twist=Twist(after=13, cards=cards))
    return race(names, spots, rolls, track, **options)


def play(game, turns):
    for _ in range(turns):
        game.take_turn()


class DrawTest(unittest.TestCase):
    def test_the_first_move_across_the_line_draws(self):
        for start, roll, drawn in ((10, 3, False), (10, 4, True), (13, 1, True), (14, 2, False)):
            with self.subTest(start=start, roll=roll):
                game, _ = twist_race("time-imp", ["Powerless", "Powerless"], [start, 0], [roll])
                game.take_turn()
                self.assertEqual(game.twist.drawn, ("time-imp",) if drawn else ())

    def test_only_one_card_is_drawn(self):
        game, racers = twist_race("time-imp", ["Powerless"] * 3, [12, 12, 0], [3, 3])
        play(game, 2)
        self.assertEqual([r.eliminated for r in racers], [True, False, False])

    def test_a_warp_across_the_line_does_not_draw(self):
        # Flip Flop swaps past the line, then the next racer to move across draws.
        game, racers = twist_race("time-imp", ["Diva", "Powerless", "Powerless"], [2, 20, 12], [1, 1, 3])
        play(game, 2)
        self.assertEqual((positions(racers), game.twist.drawn), ([21, 3, 12], ()))
        game.take_turn()
        self.assertTrue(racers[2].eliminated)

    def test_a_move_by_a_power_draws_for_the_racer_who_moved(self):
        game, racers = twist_race("time-imp", ["Powerless", "Heckler"], [0, 12], [1])
        game.take_turn()
        self.assertEqual([r.eliminated for r in racers], [False, True])

    def test_a_racer_who_finishes_in_the_same_move_leaves_the_card(self):
        game, racers = twist_race("time-imp", ["Blunderdog", "Powerless", "Powerless"], [12, 13, 20], [6, 1])
        game.take_turn()
        self.assertEqual((racers[0].finished, game.twist.drawn), (True, ()))
        game.take_turn()
        self.assertTrue(racers[1].eliminated)

    def test_cards_do_not_count_as_powers(self):
        for card in CARDS:
            with self.subTest(card=card):
                game, racers = twist_race([card], ["Powerless", "Scoocher"], [12, 20], [3, 1, 1])
                heard = []
                game.event_bus.on(PowerActivatedEvent, lambda game, event: heard.append(event), always=True)
                game.take_turn()
                self.assertEqual(heard, [])

    def test_the_track_is_shared_so_cards_leave_it_alone(self):
        track = tracks.lookup("twisty")
        before = tracks.track_to_json(track)
        config, _ = batch.build_config(games=60, seed=4, track="twisty", include=["second-wind"])
        for number in range(60):
            play_game(config, number)
        self.assertEqual(tracks.track_to_json(track), before)
        self.assertEqual((track.twist.drawn, track.spaces), ((), {}))


class RoastChickenTest(unittest.TestCase):
    def test_last_place_moves_7(self):
        game, racers = twist_race("roast-chicken", ["Powerless"] * 3, [12, 5, 2], [3])
        game.take_turn()
        self.assertEqual(positions(racers), [15, 5, 9])

    def test_racers_out_of_the_race_are_not_last(self):
        game, racers = twist_race("roast-chicken", ["Powerless"] * 3, [12, 5, 2], [3])
        racers[2].eliminated = True
        game.take_turn()
        self.assertEqual(positions(racers), [15, 12, 2])

    def test_the_racer_who_drew_can_be_last(self):
        game, racers = twist_race("roast-chicken", ["Powerless", "Powerless"], [12, 20], [3])
        game.take_turn()
        self.assertEqual(positions(racers), [22, 20])

    def test_tied_racers_move_at_the_same_time(self):
        # Arriving together isn't stopping with someone, and Suckerfish doesn't also get a ride.
        for name in ("MOUTH", "Romantic", "Hotel", "Suckerfish", "BlackHole", "HugeBaby", "HogKnight", "BabaYaga"):
            for pair in ([name, "Powerless"], ["Powerless", name]):
                with self.subTest(pair=pair):
                    game, racers = twist_race("roast-chicken", ["Powerless", *pair], [12, 2, 2], [3])
                    racers[1].points = racers[2].points = 1
                    game.take_turn()
                    self.assertEqual(positions(racers), [15, 9, 9])
                    self.assertEqual([(r.eliminated, r.is_tripped, r.points) for r in racers[1:]], [(False, False, 1)] * 2)

    def test_a_racer_already_there_still_counts(self):
        game, racers = twist_race("roast-chicken", ["Powerless", "MOUTH", "Powerless"], [12, 2, 9], [3])
        game.take_turn()
        self.assertEqual([r.eliminated for r in racers], [False, False, True])


class TimeImpTest(unittest.TestCase):
    def test_eliminates_whoever_drew_it(self):
        game, racers = twist_race("time-imp", ["Powerless"] * 3, [12, 20, 2], [3])
        game.take_turn()
        self.assertEqual([r.eliminated for r in racers], [True, False, False])
        self.assertIs(game.current_racer(), racers[1])

    def test_it_comes_before_racers_powers(self):
        game, racers = twist_race("time-imp", ["MOUTH", "Powerless"], [12, 15], [3])
        game.take_turn()
        self.assertEqual([r.eliminated for r in racers], [True, False])


class BonkbugTest(unittest.TestCase):
    def test_the_last_two_spaces_send_racers_back_5(self):
        for start, roll, end in ((25, 2, 27), (25, 3, 23), (25, 4, 24), (25, 5, 30)):
            with self.subTest(end=end):
                game, racers = twist_race("bonkbug-infestation", ["Powerless", "Powerless"], [12, start], [3, roll])
                play(game, 2)
                self.assertEqual((racers[1].position, racers[1].finished), (end, end == 30))

    def test_it_takes_the_place_of_an_arrow_or_whirl(self):
        game, racers = twist_race("bonkbug-infestation", ["Powerless", "Powerless"], [12, 25], [3, 3],
                                  {28: TrackSpace(warp=4, points=1)})
        play(game, 2)
        self.assertEqual((racers[1].position, racers[1].points), (23, 1))

    def test_racers_see_it_coming(self):
        game, racers = twist_race("bonkbug-infestation", ["Powerless", "Legs"], [12, 23], [3, 1])
        play(game, 2)
        self.assertEqual(racers[1].position, 24)  # rolled, as 5 more is a bonkbug


class PinataTest(unittest.TestCase):
    def chips(self, game):
        return [position for position, space in game.track.spaces.items() if space.points]

    def test_fills_the_empty_spaces_after_the_first_corner(self):
        game, _ = twist_race("pinata", ["Powerless", "Powerless"], [12, 20], [3], {17: TrackSpace(trip=True)})
        game.take_turn()
        self.assertEqual(self.chips(game), [p for p in range(13, 30) if p not in (15, 17, 20)])

    def test_bombs_and_the_crosswalk_take_up_their_space(self):
        game, _ = twist_race("pinata", ["Powerless", "MadBomber", "CrossingGuard"], [12, 2, 1], [3], start=True)
        self.assertEqual(sorted(game.bombs), [8, 20, 29])
        game.take_turn()
        self.assertEqual(self.chips(game), [p for p in range(13, 30) if p not in (15, 20, 27, 29)])

    def test_the_first_to_stop_there_takes_the_chip(self):
        game, racers = twist_race("pinata", ["Powerless"] * 3, [12, 14, 13], [3, 4, 5])
        play(game, 3)
        self.assertEqual([r.points for r in racers], [0, 1, 0])
        self.assertNotIn(18, game.track.spaces)
        self.assertIn(16, game.track.spaces)  # run over, so still there


class ConveyorBeltTest(unittest.TestCase):
    def test_warps_everyone_and_adds_3_to_later_main_moves(self):
        game, racers = twist_race("conveyor-belt", ["Powerless"] * 3, [12, 20, 5], [3, 2, 1])
        racers[2].is_tripped = True
        game.take_turn()
        self.assertEqual(positions(racers), [1, 1, 1])
        self.assertTrue(racers[2].is_tripped)
        play(game, 1)
        self.assertEqual(positions(racers), [1, 6, 1])

    def test_racers_who_are_out_stay_out(self):
        game, racers = twist_race("conveyor-belt", ["Powerless"] * 3, [12, 30, 5], [3])
        racers[1].finished, racers[2].eliminated = True, True
        game.take_turn()
        self.assertEqual(positions(racers), [1, 30, 5])

    def test_arriving_together_sets_nobody_off(self):
        for name in ("MOUTH", "Romantic", "Hotel", "Suckerfish", "BlackHole", "HugeBaby", "HogKnight", "BabaYaga"):
            for names, spots in (([name, "Powerless"], [12, 2]), (["Powerless", name], [12, 2])):
                with self.subTest(names=names):
                    game, racers = twist_race("conveyor-belt", names, spots, [3])
                    racers[0].points = racers[1].points = 1
                    game.take_turn()
                    self.assertEqual(positions(racers), [1, 1])
                    self.assertEqual([(r.eliminated, r.is_tripped, r.points) for r in racers], [(False, False, 1)] * 2)

    def test_a_card_drawn_by_somebody_else_during_a_move(self):
        # The first racer stops with one other, so Romantic crosses the line before their move is over.
        def after(name, spots, **options):
            game, racers = twist_race("conveyor-belt", ["Powerless", "Powerless", "Romantic", name], spots, [4], **options)
            for racer in racers:
                racer.points = 1
            game.take_turn()
            self.assertEqual(game.twist.drawn, ("conveyor-belt",))
            return racers

        for name in ("MOUTH", "Hotel", "BlackHole", "HugeBaby", "HogKnight", "BabaYaga"):
            with self.subTest(name=name):
                racers = after(name, [2, 6, 12, 20])
                self.assertEqual(positions(racers), [1, 1, 1, 1])
                self.assertEqual([(r.eliminated, r.is_tripped, r.points) for r in racers], [(False, False, 1)] * 4)
        self.assertEqual(positions(after("Suckerfish", [1, 5, 12, 1])), [1, 1, 1, 1])  # no ride to 5
        self.assertTrue(after("Banana", [2, 6, 12, 4])[0].is_tripped)    # they had run past it
        self.assertFalse(after("Banana", [2, 6, 12, 8])[0].is_tripped)

    def test_the_space_they_stopped_on_does_nothing(self):
        game, racers = twist_race("conveyor-belt", ["Powerless", "Powerless"], [12, 2], [3], {15: TrackSpace(trip=True)})
        game.take_turn()
        self.assertEqual((racers[0].position, racers[0].is_tripped), (1, False))

    def test_running_past_someone_first_still_counts(self):
        for spot, trips in ((14, True), (15, False), (2, False)):
            with self.subTest(spot=spot):
                game, racers = twist_race("conveyor-belt", ["Powerless", "Banana"], [12, spot], [3])
                game.take_turn()
                self.assertEqual((racers[0].position, racers[0].is_tripped), (1, trips))
        game, racers = twist_race("conveyor-belt", ["Centaur", "Powerless"], [12, 14], [3])
        game.take_turn()
        self.assertEqual(positions(racers), [1, 0])

    def test_the_bonus_goes_on_after_the_roll_is_multiplied(self):
        # Blunderdog in last place: 3 x 2 + 3. Not in last place: -(2 + 3).
        for spot, end in ((4, 13), (10, 5)):
            with self.subTest(spot=spot):
                game, racers = twist_race("conveyor-belt", ["Powerless", "Blunderdog"], [12, 5], [3, 2])
                game.take_turn()
                racers[0].position, racers[1].position = 7, spot
                game.take_turn()
                self.assertEqual(racers[1].position, end)

    def test_moves_that_replace_the_roll_get_the_bonus_too(self):
        game, racers = twist_race("conveyor-belt", ["Powerless", "Legs"], [12, 5], [3])
        play(game, 2)
        self.assertEqual(racers[1].position, 9)

    def test_it_works_next_to_null(self):
        game, racers = twist_race("conveyor-belt", ["Powerless", "Null"], [12, 0], [3, 2, 4])
        play(game, 2)
        self.assertEqual(racers[1].position, 6)
        racers[1].position = 0
        game.take_turn()
        self.assertEqual(racers[0].position, 7)  # 4 + 3 - 1


class ScryingPoolTest(unittest.TestCase):
    def after(self, name, spot, rolls, cards="scrying-pool", others=()):
        """Draw the card (with a 4, which nobody rerolls), then give this racer a turn."""
        game, racers = twist_race(cards, ["Powerless", name, *others], [12, spot] + [0] * len(others), [4, *rolls])
        play(game, 2)
        return racers[1]

    def test_a_main_move_of_6_or_more_eliminates(self):
        for roll, position, out in ((5, 7, False), (6, 2, True)):
            with self.subTest(roll=roll):
                racer = self.after("Powerless", 2, [roll])
                self.assertEqual((racer.position, racer.eliminated), (position, out))
        self.assertTrue(self.after("Hare", 2, [5]).eliminated)  # and so does a longer one

    def test_what_counts_is_the_distance_after_powers(self):
        self.assertTrue(self.after("Hare", 2, [4]).eliminated)
        self.assertFalse(self.after("Hare", 2, [3]).eliminated)
        self.assertTrue(self.after("Blunderdog", 13, [6]).eliminated)  # backward counts as well

    def test_other_moves_are_safe(self):
        game, racers = twist_race("scrying-pool", ["Powerless", "Powerless"], [12, 2], [3])
        game.take_turn()
        game.move_racer(racers[1], 7, source="power")
        self.assertEqual((racers[1].position, racers[1].eliminated), (9, False))

    def test_a_move_stickler_stops_is_no_move(self):
        racer = self.after("Powerless", 27, [6], others=["Stickler"])
        self.assertEqual((racer.position, racer.eliminated), (27, False))

    def test_a_racer_who_is_already_home_is_safe(self):
        # Cheerleader's own power takes it over the line, before the main move it had rolled a 6 for.
        game, racers = twist_race("scrying-pool", ["Cheerleader", "Powerless", "Powerless"], [29, 5, 6], [6])
        game.twist = Twist(after=13, drawn=("scrying-pool",), deadly_distance=6)
        game.take_turn()
        self.assertEqual((racers[0].finished, racers[0].eliminated, game.finish_order), (True, False, [racers[0]]))

    def test_racers_steer_clear_of_it(self):
        self.assertEqual(self.after("Magician", 2, [6, 4]).position, 6)      # rerolls a 6
        self.assertEqual(self.after("Magician", 2, [2, 1]).position, 3)      # but doesn't push its luck
        self.assertEqual(self.after("Mole", 5, [2]).position, 7)             # rolls, as tunneling is 6
        self.assertEqual(self.after("RocketScientist", 5, [4]).position, 9)  # doesn't double
        self.assertEqual(self.after("Daredevil", 5, [2]).position, 7)        # doesn't roll on
        self.assertEqual(self.after("ShowOff", 5, [6, 2]).position, 5)       # loses the move instead

    def test_dicemonger_rerolls_a_6_only(self):
        self.assertEqual(self.after("Powerless", 2, [6, 4], others=["Dicemonger"]).position, 6)
        self.assertEqual(self.after("Powerless", 2, [1, 6], others=["Dicemonger"]).position, 3)

    def test_cheatah_never_sets_a_deadly_number(self):
        game, racers = twist_race("scrying-pool", ["Powerless", "Cheatah"], [12, 2], [3])
        game.take_turn()
        power = racers[1].powers[0]
        self.assertEqual(power.bluffs(game), [4, 5])
        racers[1].position = 26
        self.assertEqual(power.winning_numbers(game), [4, 5])


class RandomnessCeasedTest(unittest.TestCase):
    def test_everyone_keeps_rolling_the_same_number(self):
        game, racers = twist_race("randomness-ceased", ["Powerless"] * 3, [12, 2, 3], [3, 2, 4, 1])
        play(game, 7)
        self.assertEqual(positions(racers), [15 + 2 * 2, 2 + 2 * 4, 3 + 2 * 1])

    def test_stunner_still_makes_it_a_1(self):
        game, racers = twist_race("randomness-ceased", ["Powerless", "Powerless", "Stunner"], [12, 5, 5], [3, 2, 4, 6])
        play(game, 2)
        self.assertEqual(racers[1].position, 6)
        self.assertEqual(list(game.possible_rolls(racers[1])), [1])
        self.assertEqual(list(game.possible_rolls(racers[0])), [2])

    def test_party_pooper_complains_once_about_a_6(self):
        game, racers = twist_race("randomness-ceased", ["Powerless", "Powerless", "PartyPooper"], [12, 2, 20], [3, 2, 6, 1])
        game.take_turn()
        before = racers[2].position
        game.take_turn()
        self.assertEqual((racers[1].position, racers[2].position - before), (8, racers[2].powers[0].STEPS))

    def test_genius_knows_its_roll(self):
        game, racers = twist_race("randomness-ceased", ["Powerless", "Genius"], [12, 2], [3, 2, 4, 1])
        play(game, 2)
        self.assertEqual(racers[1].position, 6)
        self.assertIs(game.current_racer(), racers[1])

    def test_nobody_rerolls_for_nothing(self):
        game, racers = twist_race("randomness-ceased", ["Powerless", "Powerless", "Dicemonger"], [12, 2, 0], [4, 2, 1, 5])
        play(game, 2)
        self.assertEqual(positions(racers)[1:], [3, 0])


class FansDemandChaosTest(unittest.TestCase):
    def test_does_two_cards_in_order(self):
        for cards, spots in ((("conveyor-belt", "roast-chicken"), [8, 8]), (("roast-chicken", "conveyor-belt"), [1, 1])):
            with self.subTest(cards=cards):
                game, racers = twist_race(("fans-demand-chaos", *cards), ["Powerless", "Powerless"], [12, 2], [3])
                game.take_turn()
                self.assertEqual((positions(racers), game.twist.drawn), (spots, ("fans-demand-chaos", *cards)))

    def test_their_effects_add_up(self):
        game, racers = twist_race(("fans-demand-chaos", "conveyor-belt", "scrying-pool"),
                                  ["Powerless", "Legs"], [12, 2], [3, 2])
        play(game, 2)
        self.assertEqual((racers[1].position, racers[1].eliminated), (6, False))  # 5 + 3 would be deadly, so it rolls
        racers[0].position = 1
        game.rng.rolls = [3]
        game.take_turn()
        self.assertTrue(racers[0].eliminated)

    def test_the_second_card_waits_for_nobody(self):
        game, racers = twist_race(("fans-demand-chaos", "time-imp", "conveyor-belt"), ["Powerless"], [12], [3])
        game.take_turn()
        self.assertTrue(game.race_over())
        self.assertEqual(racers[0].position, 15)

    def test_a_chip_on_a_bonkbug_is_still_taken(self):
        game, racers = twist_race(("fans-demand-chaos", "pinata", "bonkbug-infestation"),
                                  ["Powerless", "Powerless"], [12, 25], [3, 3])
        play(game, 2)
        self.assertEqual((racers[1].position, racers[1].points), (23, 2))  # one on 28 and one on 23
        self.assertEqual(game.track.spaces[28], TrackSpace(move=-5))

    def test_a_small_deck_gives_what_it_has(self):
        for cards in (("fans-demand-chaos",), ("fans-demand-chaos", "time-imp")):
            with self.subTest(cards=cards):
                game, _ = twist_race(cards, ["Powerless", "Powerless"], [12, 2], [3])
                game.take_turn()
                self.assertEqual(game.twist.drawn, cards)


class LoneSurvivorTest(unittest.TestCase):
    """The Second Wind rule that a racer left alone gets the next place, where the race has a twist."""

    def test_the_last_racer_left_wins(self):
        game, racers = twist_race("time-imp", ["Powerless", "Powerless"], [12, 5], [3])
        game.take_turn()
        self.assertTrue(game.race_over())
        self.assertEqual((game.finish_order, racers[1].position, racers[1].points), ([racers[1]], 5, 5))

    def test_or_comes_second(self):
        game, racers = twist_race("time-imp", ["Powerless"] * 3, [12, 28, 5], [3, 2])
        play(game, 2)
        self.assertTrue(game.race_over())
        self.assertEqual((game.finish_order, racers[2].points), ([racers[1], racers[2]], 3))

    def test_doppelgangster_can_be_the_last_one(self):
        # Nobody ran over the finish line, so there's nobody to eliminate, itself included.
        game, racers = twist_race("time-imp", ["Powerless", "Doppelgangster"], [12, 5], [3])
        game.take_turn()
        self.assertEqual((racers[1].finished, racers[1].eliminated, racers[1].points), (True, False, 5))

    def test_other_tracks_race_on_as_before(self):
        game, racers = race(["MOUTH", "Powerless"], [5, 8], [3, 2])
        play(game, 2)
        self.assertEqual((racers[1].eliminated, racers[0].finished, game.race_over()), (True, False, False))


class CurseWandsTest(unittest.TestCase):
    def test_each_turn_ends_with_a_roll_to_skip(self):
        game, racers = twist_race("curse-wands", ["Powerless"] * 4, [12, 0, 0, 0], [3, 2, 1, 4])
        game.take_turn()
        self.assertIs(game.current_racer(), racers[3])
        game.take_turn()  # moves 1, then the wand's 4 comes round to the same racer
        self.assertIs(game.current_racer(), racers[0])
        self.assertEqual(positions(racers), [15, 0, 0, 1])

    def test_racers_who_are_out_count_and_roll_too(self):
        game, racers = twist_race("curse-wands", ["Powerless"] * 5, [12, 0, 0, 0, 0], [3, 1, 2])
        racers[1].eliminated = racers[2].eliminated = True
        game.take_turn()  # 1 lands on racer 2, whose 2 then lands on racer 0
        self.assertIs(game.current_racer(), racers[0])
        self.assertEqual((game.rng.rolls, game.turn_number), ([], 2))

    def test_an_extra_turn_comes_first_but_the_wand_is_still_rolled(self):
        game, racers = twist_race("curse-wands", ["Powerless", "Powerless", "Powerless"], [12, 0, 0], [3, 1])
        game.next_racer_override = racers[1]
        game.take_turn()
        self.assertIs(game.current_racer(), racers[1])
        self.assertEqual(game.rng.rolls, [])

    def test_powers_change_the_roll(self):
        game, racers = twist_race("curse-wands", ["Powerless", "Stunner", "Powerless", "Powerless"], [12, 16, 0, 0], [3])
        game.take_turn()  # a 3 to move, then next to Stunner the wand can only show a 1
        self.assertIs(game.current_racer(), racers[2])

        game, racers = twist_race("curse-wands", ["Powerless", "PartyPooper", "Powerless"], [12, 5, 0], [3, 6, 1])
        game.take_turn()
        self.assertEqual((game.current_racer(), racers[1].position), (racers[2], 6))

    def test_powers_do_not_reach_racers_who_are_out(self):
        game, racers = twist_race("curse-wands", ["Powerless", "Powerless", "Powerless", "Stunner"], [12, 5, 0, 5], [3, 4, 2])
        racers[1].eliminated = True
        game.take_turn()  # the 4 lands on racer 1, who rolls a 2 next to Stunner all the same
        self.assertIs(game.current_racer(), racers[0])
        self.assertEqual(game.rng.rolls, [])

    def test_no_roll_once_the_race_is_over(self):
        game, racers = twist_race("curse-wands", ["Powerless"] * 3, [24, 5, 5], [6], places=1)
        game.twist = Twist(after=13, drawn=("curse-wands",), wands=True)
        game.take_turn()  # rolling again would run out of dice
        self.assertEqual(game.finish_order, [racers[0]])

    def test_going_round_in_circles_among_racers_who_are_out(self):
        # Everyone's number is fixed: racer 0's 1 leads to racer 2, whose 3 leads back to racer 2.
        game, racers = twist_race(["fans-demand-chaos", "randomness-ceased", "curse-wands"],
                                  ["Powerless"] * 4, [12, 0, 0, 0], [3, 1, 2, 3, 4])
        game.take_turn()
        self.assertIs(game.current_racer(), racers[2])
        racers[2].eliminated = True
        game.turn_index = 0
        game.advance_turn_order()
        self.assertIs(game.current_racer(), racers[3])
        self.assertIn("The curse wands go round in circles, so play passes on.", game.log)


    def test_coming_back_to_a_racer_who_cannot_move(self):
        # With 6s for ever, Odd Todd never moves and its wand always comes back to it.
        game, racers = twist_race("curse-wands", ["OddTodd", "Powerless", "Powerless", "Powerless", "Powerless", "Powerless",
                                                  "Powerless"], [3] * 7, [6] * 40)
        game.twist = Twist(after=13, drawn=("curse-wands",), wands=True)
        turns = 0
        while game.current_racer() is racers[0]:
            game.take_turn()
            turns += 1
        self.assertEqual((turns, game.current_racer()), (game.MAX_REPEATED_EXTRA_TURNS + 1, racers[1]))


class AlchemyLabTest(unittest.TestCase):
    def test_moves_after_every_turn_and_eliminates_who_it_passes(self):
        game, racers = twist_race("alchemy-lab", ["Powerless"] * 5, [12, 0, 3, 4, 5], [3, 4, 1, 2])
        game.take_turn()
        self.assertEqual(game.twist.weremouth, 4)
        self.assertEqual([r.eliminated for r in racers], [False, False, True, False, False])
        game.take_turn()
        self.assertEqual(game.twist.weremouth, 6)
        self.assertEqual([r.eliminated for r in racers], [False, False, True, False, True])

    def test_a_skipped_move_is_a_turn_too(self):
        game, racers = twist_race("alchemy-lab", ["Powerless", "Powerless", "Powerless"], [12, 20, 20], [3, 2, 5])
        racers[1].is_tripped = True
        play(game, 2)
        self.assertEqual((racers[1].position, game.twist.weremouth), (20, 7))

    def test_leaves_over_the_finish_line_without_a_place(self):
        game, racers = twist_race("alchemy-lab", ["Powerless"] * 3, [20, 28, 5], [1, 5])
        game.twist = Twist(after=13, drawn=("alchemy-lab",), weremouth=27)
        game.take_turn()
        self.assertEqual((game.twist.weremouth, racers[1].eliminated, game.finish_order), (None, True, []))

    def test_the_race_ends_when_it_leaves_one_racer(self):
        # It passes the one in the back first, so the one in front is alone and out of danger.
        game, racers = twist_race("alchemy-lab", ["Powerless", "Powerless"], [3, 4], [2, 6])
        game.twist = Twist(after=13, drawn=("alchemy-lab",), weremouth=0)
        game.take_turn()
        self.assertEqual((positions(racers), [r.eliminated for r in racers]), ([5, 4], [False, True]))
        self.assertEqual(game.finish_order, [racers[0]])

    def test_racers_on_one_space_are_passed_together(self):
        game, racers = twist_race("alchemy-lab", ["Powerless", "Powerless"], [1, 4], [3, 6])
        game.twist = Twist(after=13, drawn=("alchemy-lab",), weremouth=0)
        game.take_turn()
        self.assertEqual(([r.eliminated for r in racers], game.finish_order), ([True, True], []))

    def test_a_loose_bite_mark_is_the_weremouth(self):
        game, racers = twist_race("alchemy-lab", ["BiteMark", "Powerless", "Powerless"], [12, 3, 20], [2, 4])
        game.take_turn()  # the 2 turns Bite Mark loose, and the 4 is its move after the turn
        self.assertEqual((positions(racers), game.twist.weremouth), ([4, 3, 20], None))
        self.assertEqual([r.eliminated for r in racers], [False, True, False])
        game.rng.rolls = [1, 5]
        game.turn_index = 2
        game.take_turn()
        self.assertEqual(positions(racers), [9, 3, 21])

    def test_running_past_it_before_it_warped_still_counts(self):
        # Centaur kicks who it passed. Bite Mark can't go below the Start, but Scoocher sees the power.
        game, racers = twist_race("alchemy-lab", ["Centaur", "BiteMark", "Scoocher"], [12, 14, 20], [4, 1])
        racers[1].powers[0].transformed = True
        game.take_turn()
        self.assertEqual(positions(racers), [16, 1, 21])

    def test_a_bite_mark_who_has_not_changed_is_a_racer_like_any_other(self):
        game, racers = twist_race("alchemy-lab", ["BiteMark", "Powerless"], [12, 20], [3, 4])
        game.take_turn()
        self.assertEqual((racers[0].position, game.twist.weremouth, game.twist.loose), (15, 4, ()))

    def test_a_warp_to_the_start_is_not_a_move(self):
        # Whoever stands where Bite Mark was, or passed it, sees nothing happen.
        for name in ("Banana", "MOUTH", "Romantic", "BabaYaga"):
            with self.subTest(name=name):
                game, racers = twist_race("alchemy-lab", ["BiteMark", name, "Powerless"], [12, 14, 5], [2, 1])
                game.take_turn()
                self.assertEqual((positions(racers), [r.eliminated for r in racers]), ([1, 14, 5], [False] * 3))


class MirrorWorldTest(unittest.TestCase):
    def test_the_race_turns_around_at_the_end_of_the_turn(self):
        game, racers = twist_race("mirror-world", ["Powerless"] * 3, [12, 20, 2], [3, 4])
        game.take_turn()
        self.assertEqual(positions(racers), [15, 10, 28])
        game.take_turn()
        self.assertEqual(positions(racers), [15, 14, 28])

    def test_powers_react_to_the_move_that_drew_it_first(self):
        game, racers = twist_race("mirror-world", ["Powerless", "Banana", "MOUTH"], [12, 14, 1], [3])
        game.take_turn()
        self.assertEqual((positions(racers), racers[0].is_tripped), ([15, 16, 29], True))

    def test_racers_on_the_start_finish_closest_in_turn_order_first(self):
        game, racers = twist_race("mirror-world", ["Powerless"] * 5, [0, 0, 12, 0, 20], [3])
        game.turn_index = 2
        game.take_turn()
        self.assertTrue(game.race_over())
        self.assertEqual(game.finish_order, [racers[3], racers[0]])
        self.assertEqual([r.points for r in racers], [3, 0, 0, 5, 0])

    def test_doppelgangster_eliminates_the_first_of_them(self):
        game, racers = twist_race("mirror-world", ["Powerless", "Powerless", "Doppelgangster"], [12, 0, 5], [3])
        game.take_turn()
        self.assertEqual((racers[1].eliminated, game.finish_order), (True, []))

    def test_racers_who_are_out_keep_the_number_they_had(self):
        game, racers = twist_race("mirror-world", ["Powerless"] * 3, [12, 20, 2], [3])
        racers[2].eliminated = True
        game.take_turn()
        self.assertEqual(positions(racers), [15, 10, 2])

    def test_everything_on_the_track_stays_where_it_is(self):
        spaces = {4: TrackSpace(warp=9), 9: TrackSpace(warp=4), 25: TrackSpace(move=3, points=1), 1: TrackSpace(trip=True)}
        game, racers = twist_race("mirror-world", ["Powerless", "MadBomber", "CrossingGuard"], [12, 20, 2], [3], spaces, start=True)
        guard = racers[2].powers[0]
        bombs, crosswalk = sorted(game.bombs), guard.crosswalk_position
        self.assertEqual(len(bombs), 3)
        game.take_turn()
        self.assertEqual(sorted(30 - position for position in game.bombs), bombs)
        self.assertEqual(set(game.bombs.values()), {racers[1]})
        self.assertEqual(guard.crosswalk_position, 30 - crosswalk)
        self.assertEqual(game.track.spaces, {
            26: TrackSpace(warp=21), 21: TrackSpace(warp=26), 5: TrackSpace(move=3, points=1), 29: TrackSpace(trip=True)})
        self.assertEqual((game.track.first_corner, game.track.second_corner), (15, 18))

    def test_turning_a_track_twice_changes_nothing(self):
        for name, track in tracks.available().items():
            with self.subTest(track=name):
                self.assertEqual(track.turned_around().turned_around(), track)

    def test_null_now_has_the_others_ahead(self):
        game, racers = twist_race("mirror-world", ["Powerless", "Null", "Legs"], [12, 25, 5], [3])
        self.assertFalse(game.powers_are_off(racers[2]))
        game.take_turn()
        self.assertTrue(game.powers_are_off(racers[2]))

    def test_the_fans_other_card_waits_for_it(self):
        def after(*cards, spots=(12, 20, 2), rolls=(3,)):
            game, racers = twist_race(["fans-demand-chaos", *cards], ["Powerless"] * 3, list(spots), rolls)
            game.take_turn()
            return game, racers

        game, racers = after("mirror-world", "bonkbug-infestation")
        self.assertEqual((sorted(game.track.spaces), game.twist.drawn[1:]), ([28, 29], ("mirror-world", "bonkbug-infestation")))
        game, racers = after("bonkbug-infestation", "mirror-world")
        self.assertEqual(sorted(game.track.spaces), [1, 2])
        game, racers = after("mirror-world", "roast-chicken")
        self.assertEqual(positions(racers), [15, 17, 28])
        game, racers = after("roast-chicken", "mirror-world")
        self.assertEqual(positions(racers), [15, 10, 21])
        game, racers = after("mirror-world", "time-imp")
        self.assertEqual([r.eliminated for r in racers], [True, False, False])
        game, racers = after("mirror-world", "pinata")
        self.assertEqual(sorted(game.track.spaces), [p for p in range(16, 30) if p != 28])

    def test_with_the_weremouth(self):
        game, _ = twist_race(["fans-demand-chaos", "mirror-world", "alchemy-lab"], ["Powerless"] * 3, [12, 20, 2], [3, 4])
        game.take_turn()
        self.assertEqual(game.twist.weremouth, 4)  # put on the new Start, and it moves right away
        game, racers = twist_race(["fans-demand-chaos", "alchemy-lab", "mirror-world"], ["Powerless"] * 3, [12, 20, 2], [3])
        game.take_turn()
        self.assertIsNone(game.twist.weremouth)  # it was on the old one, which is the finish line now
        game, racers = twist_race("mirror-world", ["Powerless"] * 3, [12, 20, 2], [3, 1])
        game.twist = Twist(after=13, cards=("mirror-world",), weremouth=8)
        game.take_turn()
        self.assertEqual(game.twist.weremouth, 23)


def into_finale(names, spots, rolls, cards="season-finale", **options):
    """A race with these cards already drawn, but not played, up to the start of Season Finale's second race."""
    game, racers = twist_race(cards, names, spots, rolls, **options)
    game.twist = dataclasses.replace(game.twist, drawn=game.twist.cards, printed=game.track)
    while game.twist.seats is None:
        game.take_turn()
    return game, racers


def finale_deck(config, *cards):
    """The same batch, but these are the only Twist cards, and the twist comes early."""
    return dataclasses.replace(config, track=dataclasses.replace(
        config.track, twist=Twist(after=3, cards=("season-finale", *cards))))


class SeasonFinaleTest(unittest.TestCase):
    def test_first_and_second_race_again_from_the_second_corner(self):
        game, racers = twist_race("season-finale", ["Powerless"] * 3, [12, 26, 27], [2, 4, 3])
        play(game, 3)
        self.assertEqual((game.racers, positions(racers)), (racers[1:], [14, 15, 15]))
        self.assertEqual([(r.finished, r.points) for r in racers], [(False, 0)] * 3)  # the trophies are up for grabs again
        self.assertIs(game.current_racer(), racers[1])
        self.assertFalse(game.race_over())

    def test_first_place_goes_first_whatever_their_seat(self):
        game, racers = into_finale(["Powerless"] * 3, [27, 0, 28], [1, 1, 2, 2])
        self.assertEqual((game.racers, game.current_racer()), ([racers[0], racers[2]], racers[2]))

    def test_the_winner_takes_both_trophies(self):
        game, racers = into_finale(["Powerless"] * 3, [14, 26, 27], [1, 4, 3, 1, 6, 1, 6, 1, 3])
        racers[0].points = 2
        play(game, 6)
        self.assertTrue(game.race_over())
        self.assertEqual([r.points for r in racers], [2, 0, 8])
        self.assertEqual(game.get_results(), [racers[2], racers[1], racers[0]])
        self.assertTrue(racers[1].finished)

    def test_the_others_keep_the_places_they_had(self):
        game, racers = into_finale(["Powerless"] * 5, [20, 24, 26, 27, 9], [1, 1, 4, 3])
        self.assertEqual(game.get_results()[2:], [racers[1], racers[0], racers[4]])
        # With more than two places to award, 3rd place is kept too.
        game, racers = into_finale(["Powerless"] * 4, [27, 26, 25, 1], [3, 4, 5, 1], places=3)
        self.assertEqual((game.racers, racers[2].finished), (racers[:2], True))
        self.assertEqual(game.get_results()[2:], [racers[2], racers[3]])

    def test_no_finale_without_a_1st_and_a_2nd_place(self):
        game, racers = twist_race("season-finale", ["Powerless"] * 2, [12, 26], [2, 4], places=1)
        play(game, 2)
        self.assertEqual((game.race_over(), game.twist.seats, racers[1].points), (True, None, 5))

        game, racers = twist_race("season-finale", ["Powerless"] * 3, [12, 26, 0], [2, 4], places=2)
        game.take_turn()
        racers[0].eliminated = racers[2].eliminated = True
        game.take_turn()
        self.assertEqual((game.race_over(), game.twist.seats, racers[1].points), (True, None, 5))

        game, racers = twist_race("season-finale", ["Powerless", "Spoilsport"], [12, 5], [2])
        play(game, 2)
        self.assertEqual((game.race_cancelled, game.twist.seats, racers[1].points), (True, None, 3))

        # Spoilsport calls off the whole race, even after the 1st and 2nd have finished.
        game, racers = twist_race("season-finale", ["Powerless"] * 3 + ["Spoilsport"], [12, 27, 26, 5], [2, 3, 4], places=3)
        play(game, 4)
        self.assertEqual((game.race_cancelled, game.twist.seats, [r.points for r in racers]), (True, None, [0, 5, 3, 3]))

    def test_the_last_racer_left_can_be_in_it(self):
        game, racers = into_finale(["Powerless"] * 2, [27, 3], [3])
        self.assertEqual((game.racers, positions(racers)), (racers, [15, 15]))

    def test_it_still_happens_when_the_race_ends_before_the_fans_get_to_it(self):
        cards = ["fans-demand-chaos", "mirror-world", "season-finale"]
        game, racers = twist_race(cards, ["Powerless"] * 3, [12, 0, 0], [2])
        game.take_turn()  # the other two are on the Start, so they finish as the race turns around
        self.assertEqual((game.racers, positions(racers)), (racers[1:], [16, 15, 15]))
        self.assertFalse(game.track.turned)

    def test_it_ends_when_a_finalist_is_eliminated(self):
        game, racers = into_finale(["Powerless"] * 3, [14, 26, 27], [1, 4, 3, 2])
        racers[1].eliminated = True
        play(game, 2)
        self.assertEqual((game.race_over(), [r.points for r in racers]), (True, [0, 0, 8]))
        self.assertEqual(game.get_results(), [racers[2], racers[1], racers[0]])

    def test_nobody_gets_the_trophies_if_it_is_cancelled(self):
        game, racers = into_finale(["Spoilsport", "Powerless", "Powerless"], [27, 26, 24], [3, 4])
        racers[1].position = 20
        game.take_turn()
        self.assertEqual((game.race_over(), [r.points for r in racers]), (True, [3, 0, 0]))
        self.assertEqual(game.twist.seats, tuple(racers))  # and there's no third race

    def test_nepo_baby_starts_on_the_first_corner_and_draws_nothing(self):
        game, racers = into_finale(["NepoBaby", "Powerless", "Powerless"], [27, 26, 0], [3, 4, 3])
        self.assertEqual(positions(racers), [12, 15, 0])
        game.take_turn()
        self.assertEqual((racers[0].position, game.twist.drawn), (15, ("season-finale",)))

    def test_gloth_gets_points_only_for_races_it_was_in(self):
        game, racers = into_finale(["Gloth", "Powerless", "Powerless"], [3, 26, 27], [2, 4, 3])
        self.assertEqual(racers[0].points, 3)
        racers[1].position = 29
        game.rng.rolls[:] = [1]
        game.run_race()
        self.assertEqual([r.points for r in racers], [3, 8, 0])

    def test_racers_get_their_own_power_back_as_new(self):
        game, racers = twist_race("season-finale", ["Mush", "Understudy", "Banana"], [0, 0, 0], [3, 4], start=True)
        game.gain_power(racers[0], roster.lookup("Heckler").make())
        self.assertEqual([type(p).__name__ for p in racers[1].powers], ["MushPower"])
        game.twist = dataclasses.replace(game.twist, drawn=game.twist.cards, printed=game.track)
        racers[0].is_tripped = racers[2].is_tripped = True
        racers[1].position, racers[2].position = 27, 1
        game.turn_index = 1
        play(game, 1)
        racers[0].position, racers[0].is_tripped = 26, False
        play(game, 2)
        self.assertEqual(game.racers, racers[:2])
        self.assertEqual([[type(p).__name__ for p in r.powers] for r in game.racers], [["MushPower"], ["MushPower"]])
        self.assertIsNot(racers[0].powers[0], racers[1].powers[0])

    def test_mush_does_not_draw_racers_from_the_first_race(self):
        game, racers = into_finale(["Heckler", "Mush", "Powerless"], [2, 26, 27], [3, 4, 3], deck=["Heckler", "Banana"])
        game.rng.rolls[:] = [1]
        game.take_turn()
        self.assertEqual([type(p).__name__ for p in racers[1].powers], ["MushPower", "BananaPower"])

    def test_other_cards_end_with_the_first_race(self):
        for card in CARDS:
            if card in ("season-finale", "time-imp", "roast-chicken", "fans-demand-chaos"):
                continue
            with self.subTest(card=card):
                config, _ = batch.build_config(games=40, seed=5, track="twisty")
                deck = finale_deck(config, "fans-demand-chaos", card)
                finales = 0
                for number in range(40):
                    game = setup_game(deck, number)
                    while game.can_continue() and game.twist.seats is None:
                        game.take_turn()
                    if card not in game.twist.drawn or game.twist.seats is None:
                        continue
                    finales += 1
                    self.assertIs(game.track, deck.track)
                    twist = game.twist
                    self.assertEqual(
                        (twist.bonus, twist.deadly_distance, twist.rolls, twist.wands, twist.weremouth, twist.loose, twist.turnaround),
                        (0, None, None, False, None, (), None))
                self.assertGreater(finales, 3)

    def test_it_runs_just_like_a_new_race(self):
        """Nothing is left of the first race: the same two racers and dice in a new game do exactly the same."""
        config, _ = batch.build_config(games=400, seed=6, track="twisty", include=["second-wind"])
        config = finale_deck(config, "fans-demand-chaos", "conveyor-belt", "mirror-world", "curse-wands", "alchemy-lab")
        begun = []
        start_race = Game.start_race

        def remember(game):
            if game.twist.seats is not None:
                begun.append((game.rng.getstate(), len(game.log), [r.points for r in game.racers], game.turn_index))
            start_race(game)

        finales = 0
        for number in range(400):
            begun.clear()
            with mock.patch.object(Game, "start_race", remember):
                game = setup_game(config, number)
                game.run_race()
            if not begun or not game.race_over():
                continue
            finales += 1
            [(dice, line, points, first)] = begun
            rng = random.Random()
            rng.setstate(dice)
            racers = [roster.lookup(r.name).make() for r in game.racers]
            new = Game(racers, dataclasses.replace(config.track, twist=game.twist), rng=rng, deck=game.deck)
            for racer, had in zip(racers, points):
                racer.points, racer.position = had, 15
            new.turn_index = first
            new.run_race()
            self.assertEqual([re.sub(r"^Turn \d+", "Turn", text) for text in game.log[line:]],
                             [re.sub(r"^Turn \d+", "Turn", text) for text in new.log])
            self.assertEqual([(r.points, r.position, r.finished, r.eliminated) for r in game.racers],
                             [(r.points, r.position, r.finished, r.eliminated) for r in racers])
        self.assertGreater(finales, 80)

    def test_every_racer_gets_through_one(self):
        config, _ = batch.build_config(games=1, seed=2, track="twisty", include=["second-wind"])
        for entry in config.pool:
            with self.subTest(racer=entry.name):
                pair = finale_deck(batch.build_config(
                    games=30, seed=2, track="twisty", players=3, include=["second-wind"], focus=[entry.name])[0])
                finals = 0
                for number in range(30):
                    game = setup_game(pair, number, keep_log=False)
                    game.run_race()
                    finals += entry.name in [r.name for r in game.racers] and game.twist.seats is not None
                self.assertGreater(finals, 0)

    def test_records_cover_everyone(self):
        config = finale_deck(batch.build_config(games=60, seed=3, track="twisty")[0])
        for number in range(60):
            racers = play_game(config, number)["racers"]
            self.assertEqual([r["seat"] for r in racers], list(range(1, 8)))
            self.assertEqual(sorted(r["place"] for r in racers), list(range(1, 8)))
            self.assertLessEqual(sum(r["finished"] and r["place"] == 1 for r in racers), 1)

    def test_whoever_was_listening_still_is(self):
        heard = []
        game, _ = twist_race("season-finale", ["Powerless"] * 2, [12, 27], [2, 3, 1])
        game.event_bus.on(StartTurnEvent, lambda game, event: heard.append(event.racer.name), always=True)
        play(game, 3)
        self.assertEqual(len(heard), 3)

    def test_replays_show_both_races(self):
        config = finale_deck(batch.build_config(
            games=80, seed=3, track="twisty", include=["second-wind"], focus=["CrossingGuard"])[0], "mirror-world", "fans-demand-chaos")
        crosswalks, turned = set(), 0
        for number in range(80):
            replay = record_game(config, number)
            self.assertEqual((len(replay["racers"]), len(replay["results"]), replay["crosswalk"]), (7, 7, 27))
            at = next((i for i, frame in enumerate(replay["frames"]) if frame["text"].startswith("Season Finale:")), None)
            if at is None:
                continue
            before, start, end = replay["frames"][at - 1], replay["frames"][at], replay["frames"][-1]
            self.assertNotIn("watching", before["status"])
            finalists = [seat for seat, status in enumerate(start["status"]) if status != "watching"]
            self.assertEqual(sorted(before["finish_order"][:2]), finalists)
            self.assertEqual([start["positions"][seat] for seat in finalists], [15, 15])
            self.assertNotIn("turned", start)
            turned += "turned" in before
            self.assertEqual({r["seat"] for r in replay["results"][:2]}, set(finalists))
            self.assertEqual([r["points"] for r in sorted(replay["results"], key=lambda r: r["seat"])], end["points"])
            guard = next(r["seat"] - 1 for r in replay["racers"] if r["name"] == "CrossingGuard")
            crosswalks.add((guard in finalists, end["crosswalk"]))
        self.assertEqual(crosswalks, {(True, 27), (False, None)})
        self.assertGreater(turned, 0)

    def test_agents_play_the_same_game(self):
        config = finale_deck(batch.build_config(games=300, seed=9, track="twisty", include=["second-wind"])[0])
        paused = Race(config)
        chosen = 0
        for number in range(300):
            paused.reset(number)
            rewards = [0] * 7
            while not paused.over:
                chosen += paused.game.twist.seats is not None
                paused.step(HEURISTIC)
                rewards = [a + b for a, b in zip(rewards, paused.take_rewards())]
            expected = [(r["name"], r["points"], r["finished"]) for r in play_game(config, number)["racers"]]
            self.assertEqual([(r.name, r.points, r.finished) for r in paused.game.seats], expected)
            if any(rewards):  # a race can end without a choice
                self.assertEqual(rewards, [r.points for r in paused.game.seats])
        self.assertGreater(chosen, 100)

    def test_agents_see_who_is_in_it(self):
        game, racers = into_finale(["Powerless", "Soulmate", "Powerless"], [3, 26, 27], [2, 4, 3])
        racers[0].powers = [roster.lookup("Soulmate").make().powers[0]]
        racers[0].powers[0].soulmate = racers[1]  # left over from the first race
        encoding = Encoding(game.track, 3)
        names = encoding.feature_names()
        seen = dict(zip(names, encoding.observe(game, 1, "ride", 0)[0], strict=True))
        self.assertEqual(seen["Season Finale's second race"], 1)
        self.assertEqual([seen[f"racer +{i}: eliminated"] for i in range(3)], [0, 0, 1])
        self.assertAlmostEqual(seen["racers still in"], 2 / 3, places=5)
        self.assertEqual(seen["racer +0: position"], 0.5)
        self.assertEqual(seen["racer +0: their turn"], 1)
        self.assertEqual([seen[f"racer +{i}: attached"] for i in range(3)], [0, 1, 0])  # only the finalist's own soulmate
        # Racers keep their seat numbers, so an action means the same racer as before.
        self.assertEqual(encoding.actions(game, 1, "hypnotize", [None, racers[2]]), {0: None, 8: racers[2]})
        self.assertEqual(encoding.actions(game, 2, "hypnotize", [None, racers[1]]), {0: None, 9: racers[1]})


class TwistFileTest(unittest.TestCase):
    def spec(self, twist):
        return {"name": "Test", "length": 30, "twist": twist}

    def test_twisty_twirl(self):
        track = tracks.lookup("twisty")
        self.assertEqual((track.name, track.length, track.spaces), ("Twisty Twirl", 30, {}))
        self.assertEqual((track.twist.after, track.twist.cards), (13, tuple(CARDS)))

    def test_a_deck_of_your_own_survives_saving(self):
        track = track_from_spec(self.spec({"after": 5, "cards": ["time-imp", "pinata"]}))
        self.assertEqual(track.twist.cards, ("time-imp", "pinata"))
        self.assertEqual(track_from_spec(tracks.track_to_json(track)), track)

    def test_other_tracks_are_saved_as_before(self):
        self.assertNotIn("twist", tracks.track_to_json(tracks.lookup("whirly")))

    def test_explains_mistakes(self):
        for message, twist in (
            ("expected", 13),
            ("expected", {"cards": ["time-imp"]}),
            ("expected", {"after": 13, "deck": []}),
            ("from 1 to 28", {"after": 29}),
            ("from 1 to 28", {"after": True}),
            ("at least one card", {"after": 13, "cards": []}),
            ("unknown card 'time-gnome'", {"after": 13, "cards": ["time-gnome"]}),
            ("listed twice", {"after": 13, "cards": ["time-imp", "time-imp"]}),
        ):
            with self.subTest(twist=twist):
                with self.assertRaisesRegex(TrackError, message):
                    track_from_spec(self.spec(twist))


class TwistyTwirlTest(unittest.TestCase):
    # A race nobody can finish any more runs into the turn limit, and its remaining places score
    # nothing, which is also what the rulebook says. It takes one of these:
    #   Randomness Ceased, when every lap comes out the same
    #   the Conveyor Belt with Stickler, as nobody can move just 1 or 2 to finish exactly
    #   a crowd next to Stunner
    #   Season Finale with a power the built-in play uses every turn, such as two Flip Flops swapping places
    MAX_DEADLOCKS = 10  # in 1,500 races; 1 or 2 is usual

    def test_every_card_gets_drawn(self):
        config, _ = batch.build_config(games=200, seed=4, track="twisty")
        firsts = set()
        for number in range(200):
            frames = record_game(config, number)["frames"]
            firsts.update(frames[-1]["twists"][:1])
        self.assertEqual(firsts, {card.name for card in CARDS.values()})

    def test_replays_show_the_cards_and_the_changed_board(self):
        config, _ = batch.build_config(games=300, seed=4, track="twisty")
        seen = False
        for number in range(300):
            replay = record_game(config, number)
            self.assertEqual(replay["initial"]["twists"], [])
            self.assertNotIn("spaces", replay["initial"])
            if replay["frames"][-1]["twists"] == ["Bonkbug Infestation"]:
                self.assertEqual([(s["position"], s["move"]) for s in replay["frames"][-1]["spaces"]], [(28, -5), (29, -5)])
                seen = True
        self.assertTrue(seen)

    def test_every_racer_races_with_each_card_that_keeps_acting(self):
        config, _ = batch.build_config(games=90, seed=1, track="twisty", include=["second-wind"])
        for card in ("alchemy-lab", "curse-wands", "mirror-world"):
            with self.subTest(card=card):
                track = dataclasses.replace(config.track, twist=Twist(after=2, cards=(card,)))
                one_card, seen = dataclasses.replace(config, track=track), set()
                for number in range(90):
                    record = play_game(one_card, number)
                    self.assertIsNone(record["error"])
                    seen.update(r["name"] for r in record["racers"])
                self.assertEqual(seen, {entry.name for entry in config.pool})

    def test_turning_around_leaves_everything_in_place(self):
        config, _ = batch.build_config(games=400, seed=8, track="twisty", include=["second-wind"])
        turns = bombs = 0
        for number in range(400):
            replay = record_game(config, number)
            frames = [replay["initial"], *replay["frames"]]
            at = next((i for i, frame in enumerate(frames) if "turned" in frame), None)
            if at is None:
                continue
            before, after = frames[at - 1], frames[at]
            self.assertIn("turns around", after["text"])
            for seat, status in enumerate(before["status"]):
                if status != "finished":
                    self.assertEqual(before["positions"][seat] + after["positions"][seat], 30)
            self.assertEqual(sorted(30 - position for position in after["bombs"]), before["bombs"])
            turns += 1
            bombs += len(before["bombs"])
        self.assertGreater(turns, 20)
        self.assertGreater(bombs, 0)

    def test_replays_give_the_crosswalk_as_it_was_first_numbered(self):
        config, _ = batch.build_config(games=1, seed=8, track="twisty", focus=["CrossingGuard"])
        for card in ("mirror-world", "curse-wands"):
            track = dataclasses.replace(config.track, twist=Twist(after=2, cards=(card,)))
            self.assertEqual(record_game(dataclasses.replace(config, track=track), 0)["crosswalk"], 27)

    def test_replays_show_the_weremouth(self):
        config, _ = batch.build_config(games=1, seed=8, track="twisty")
        track = dataclasses.replace(config.track, twist=Twist(after=2, cards=("alchemy-lab",)))
        replay = record_game(dataclasses.replace(config, track=track), 0)
        spots = list(dict.fromkeys(frame["weremouth"] for frame in replay["frames"] if "weremouth" in frame))
        self.assertEqual((spots[0], spots), (0, sorted(spots)))
        self.assertGreater(len(spots), 3)

    def test_agents_play_the_same_game(self):
        config, _ = batch.build_config(games=400, seed=3, track="twisty", include=["second-wind"])
        paused = Race(config)
        for number in range(400):
            paused.reset(number)
            while not paused.over:
                paused.step(HEURISTIC)
            expected = [(r["name"], r["points"], r["finished"]) for r in play_game(config, number)["racers"]]
            self.assertEqual([(r.name, r.points, r.finished) for r in paused.game.seats], expected)

    def test_agents_see_the_cards(self):
        game, racers = twist_race(["fans-demand-chaos", "pinata", "randomness-ceased", "time-imp"],
                                  ["Powerless", "Powerless"], [12, 14], [3, 6, 3])
        encoding = Encoding(game.track, 2)
        names = encoding.feature_names()
        self.assertEqual(len(names), encoding.num_features)
        blank = dict(zip(names, encoding.observe(game, 1, "ride", 0)[0], strict=True))
        self.assertEqual((blank["twist: The Piñata"], blank["space +2: points"], blank["racer +0: always rolls / 6"]), (0, 0, 0))
        game.take_turn()
        seen = dict(zip(names, encoding.observe(game, 1, "ride", 0)[0], strict=True))
        self.assertEqual((seen["twist: The Piñata"], seen["twist: Time Imp"], seen["space +2: points"]), (1, 0, 1))
        self.assertEqual((seen["racer +0: always rolls / 6"], seen["racer +1: always rolls / 6"]), (0.5, 1))

    def test_agents_see_the_weremouth(self):
        game, _ = twist_race("alchemy-lab", ["Powerless", "Powerless"], [12, 14], [3, 6])
        encoding = Encoding(game.track, 2)
        names = encoding.feature_names()
        self.assertEqual(len(names), encoding.num_features)
        for on_track, position in ((0, 0), (1, 0.2)):
            seen = dict(zip(names, encoding.observe(game, 1, "ride", 0)[0], strict=True))
            self.assertEqual(seen["W.E.R.E.M.O.U.T.H. on the track"], on_track)
            self.assertAlmostEqual(seen["W.E.R.E.M.O.U.T.H. position"], position, places=5)
            if not on_track:
                game.take_turn()
        # An agent trained with a deck from before this card, or before Season Finale, still fits it.
        for cards, extra in ((8, 0), (11, 2)):
            old = Encoding(dataclasses.replace(game.track, twist=Twist(after=13, cards=tuple(CARDS)[:cards])), 7)
            self.assertEqual(old.num_features, Encoding(tracks.lookup("whirly"), 7).num_features + cards + 7 + extra)

    def test_agents_for_other_tracks_see_what_they_did(self):
        plain = Encoding(tracks.lookup("whirly"), 5)
        self.assertEqual(plain.num_features, len(plain.feature_names()))
        self.assertFalse([name for name in plain.feature_names() if "twist" in name or "always rolls" in name])

    def test_races_never_crash_and_rarely_deadlock(self):
        config, _ = batch.build_config(games=1500, seed=11, track="twisty", include=["second-wind"])
        deadlocks = 0
        for _, _, records in run_batch(config, workers=2, keep_records=True):
            for record in records:
                self.assertIsNone(record["error"])
                if record["stalled"]:
                    deadlocks += 1
                    stuck = [r["name"] for r in record["racers"] if not (r["finished"] or r["eliminated"])]
                    twists = record_game(config, record["game"])["frames"][-1]["twists"]
                    self.assertTrue(
                        "Randomness Ceased" in twists or "Season Finale" in twists or "Stunner" in stuck
                        or ("The Conveyor Belt" in twists and "Stickler" in stuck), record)
        self.assertLessEqual(deadlocks, self.MAX_DEADLOCKS)


if __name__ == "__main__":
    unittest.main()
