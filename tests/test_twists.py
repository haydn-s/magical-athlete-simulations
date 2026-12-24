"""Rule tests for the Twist cards and Twisty Twirl, with scripted dice."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Basics import Track, TrackSpace
from Events import PowerActivatedEvent
from Twists import CARDS, Twist
from rl.encoding import HEURISTIC, Encoding
from rl.race import Race
from sim import batch, tracks
from sim.replay import record_game
from sim.runner import play_game, run_batch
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
        game, racers = twist_race("time-imp", ["Blunderdog", "Powerless"], [12, 13], [6, 1])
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
    #   a crowd next to Stunner, or one racer left who can't move, such as Hare
    MAX_DEADLOCKS = 10  # in 1,500 races; 3 is usual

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

    def test_agents_play_the_same_game(self):
        config, _ = batch.build_config(games=400, seed=3, track="twisty", include=["second-wind"])
        paused = Race(config)
        for number in range(400):
            paused.reset(number)
            while not paused.over:
                paused.step(HEURISTIC)
            expected = [(r["name"], r["points"], r["finished"]) for r in play_game(config, number)["racers"]]
            self.assertEqual([(r.name, r.points, r.finished) for r in paused.game.racers], expected)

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
                        "Randomness Ceased" in twists or "Stunner" in stuck or len(stuck) == 1
                        or ("The Conveyor Belt" in twists and "Stickler" in stuck), record)
        self.assertLessEqual(deadlocks, self.MAX_DEADLOCKS)


if __name__ == "__main__":
    unittest.main()
