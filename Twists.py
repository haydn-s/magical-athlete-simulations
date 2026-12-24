#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
The Twist cards of Second Wind's Twisty Twirl track.

The first move that crosses a track's twist line draws a card, which changes the
race. Twists are a track power, so a card is dealt with before racers' powers react
to that move, and nothing it does counts as a racer's power.

Not here: Swap Meet, which is about a player's other racers.
"""
from dataclasses import dataclass, field, replace

from Basics import Game, TrackSpace
from Events import BeforeMainEvent, RaceEndEvent
from Powers import BiteMarkPower, CrossingGuardPower


@dataclass(frozen=True)
class Twist:
    """
    A track's twist line and deck, and what the cards drawn so far have done to a race.

    A race starts with its track's own Twist and swaps it for a new one when something
    changes, so tracks can be shared between races and a turn can be taken back.
    """
    after: int  # the line is between this space and the next
    cards: tuple = field(default_factory=lambda: tuple(CARDS))
    drawn: tuple = ()
    bonus: int = 0  # added to every main move
    warped_from: dict = field(default_factory=dict)  # racer -> where they stood before a card warped them
    deadly_distance: int | None = None  # a main move this long or longer eliminates the racer
    rolls: dict | None = None  # racer -> what their die always shows
    wands: bool = False  # whether each turn's racer rolls for how many racers to skip
    weremouth: int | None = None  # where the W.E.R.E.M.O.U.T.H. piece is, while it's on the track
    loose: tuple = ()  # racers who move again after every turn, being the W.E.R.E.M.O.U.T.H. themselves
    turnaround: tuple | None = None  # (move that drew it, cards that wait for it): turns the race at the end of the turn
    printed: object = None  # the track as it was before any card changed it
    trophies: tuple = Game.TROPHIES
    seats: tuple | None = None  # in Season Finale's second race: every racer of the first, in seat order
    others: tuple = ()  # and the ones who aren't in it, as they came in the first

    def draw(self, game, move):
        """Draw the race's card for the racer whose move crossed the line, and do what it says."""
        card = game.rng.choice(self.cards)
        game.twist = replace(self, drawn=(card,), printed=game.track)
        game.log.append(f"{move.racer.name} is first through the twist and draws {CARDS[card].name}.")
        CARDS[card].play(game, move)

    def eliminates(self, distance):
        """Whether a main move this long, forward or backward, eliminates its racer instead."""
        return self.deadly_distance is not None and abs(distance) >= self.deadly_distance

    def add_bonus(self, game, event):
        event.distance += game.twist.bonus
        game.log.append(f"The Conveyor Belt adds {game.twist.bonus} to {event.racer.name}'s main move.")

    def after_turn(self, game):
        """What the cards do whenever a turn has ended, up to the end of the race."""
        if self.turnaround is not None and not game.race_over():
            turn_around(game, *self.turnaround)
            game.place_last_one_left()

        for racer in game.twist.loose:
            if not game.race_over() and not is_out(racer):
                roll = game.roll_die(racer)
                game.log.append(f"{racer.name} rolls {roll} for the W.E.R.E.M.O.U.T.H. and moves again.")
                game.move_racer(racer, roll, source="twist")
                game.place_last_one_left()

        if game.twist.weremouth is not None and not game.race_over():
            move_weremouth(game)

    def wave_wand(self, game, racer):
        """Roll for how many racers a racer's curse wand skips. Powers don't reach the ones who are out."""
        if not is_out(racer):
            roll = game.roll_die(racer)
        else:
            roll = game.fixed_roll(racer) or game.rng.randint(1, 6)
        game.log.append(f"{racer.name} rolls {roll} for their curse wand, to skip that many racers.")
        return roll

    def skip_past_racers_who_are_out(self, game):
        """
        A turn that comes to a racer who is out is only a roll of their curse wand. With
        Randomness Ceased that can go round in circles, and then play passes to the next
        racer after one lap, which is what the rulebook has loops do.
        """
        lap = set()  # seats since the last roll that could have come out differently
        while is_out(game.current_racer()) and not game.race_over():
            if game.turn_index in lap:
                game.log.append("The curse wands go round in circles, so play passes on.")
                game.pass_on()
                return
            if game.fixed_roll(game.current_racer()) is None:
                lap.clear()
            else:
                lap.add(game.turn_index)
            game.turn_index = (game.turn_index + 1 + self.wave_wand(game, game.current_racer())) % len(game.racers)

    def finale_is_due(self, game):
        """Whether a race has just ended that Season Finale follows with another. It needs a 1st and a 2nd place."""
        return (
            "season-finale" in self.drawn and self.seats is None
            and game.race_over() and not game.race_cancelled and len(game.finish_order) >= 2
        )

    def start_finale(self, game):
        """
        Have the racers who finished 1st and 2nd race again, for both trophies. The card's
        note calls this a new race, so they and the track start as new, and only points
        carry over. To the powers it's a race with two racers. Nobody draws a second card.
        """
        game.emit(RaceEndEvent())  # the first race ends like any other, so Gloth gets its points
        finalists = game.finish_order[:2]
        others = tuple(racer for racer in game.get_results() if racer not in finalists)
        for racer, trophy in zip(finalists, self.trophies):
            racer.points -= trophy
            racer.start_afresh()
            racer.position = self.printed.second_corner

        game.start_over(
            [racer for racer in game.racers if racer in finalists],
            self.printed,
            Twist(after=self.after, cards=self.cards, drawn=self.drawn, printed=self.printed,
                  trophies=(sum(self.trophies), 0), seats=tuple(game.racers), others=others),
        )
        game.turn_index = game.racers.index(finalists[0])
        game.log.append(
            f"Season Finale: {finalists[0].name} and {finalists[1].name} race again from the second corner, "
            f"for both trophies."
        )
        game.start_race()


@dataclass(frozen=True)
class Card:
    name: str
    play: object  # function(game, move): `move` is the one that crossed the line


def is_out(racer):
    return racer.finished or racer.eliminated


def alchemy_lab(game, move):
    loose = tuple(
        racer for racer in game.get_active_racers()
        if any(isinstance(power, BiteMarkPower) and power.transformed for power in racer.powers)
    )
    if not loose:
        game.twist = replace(game.twist, weremouth=0)
        game.log.append("The W.E.R.E.M.O.U.T.H. is on the Start, and moves after every turn.")
        return

    warped_from = {racer: racer.position for racer in loose}
    for racer in loose:
        racer.position = 0
    game.twist = replace(game.twist, loose=loose, warped_from={**warped_from, **game.twist.warped_from})
    for racer in loose:
        game.log.append(f"{racer.name} is the W.E.R.E.M.O.U.T.H., so they warp to the Start and move after every turn.")


def move_weremouth(game):
    start, roll = game.twist.weremouth, game.rng.randint(1, 6)
    end = start + roll
    crossed = end >= game.track.length
    game.twist = replace(game.twist, weremouth=None if crossed else end)
    game.log.append(
        f"The W.E.R.E.M.O.U.T.H. rolls {roll} and "
        + ("leaves over the finish line." if crossed else f"moves from {start} to {end}.")
    )
    for space in range(start + 1, end):
        passed = game.racers_at_position(space)
        for racer in passed:
            racer.eliminated = True
        for racer in passed:
            game.log.append(f"The W.E.R.E.M.O.U.T.H. passes {racer.name} and eliminates them.")
        if passed:
            game.place_last_one_left()
            if game.race_over():
                return


def bonkbug_infestation(game, move):
    game.track = game.track.with_spaces({
        position: replace(game.track.spaces.get(position, TrackSpace()), move=-5, warp=None)
        for position in (game.track.length - 2, game.track.length - 1)
    })


def conveyor_belt(game, move):
    warped_from = {racer: racer.position for racer in game.get_active_racers()}
    for racer in warped_from:
        racer.position = 1
    game.log.append("Every racer is warped to space 1.")

    game.twist = replace(game.twist, bonus=3, warped_from={**warped_from, **game.twist.warped_from})
    # After powers that multiply the roll, before the ones that turn the whole move around.
    game.event_bus = game.event_bus.copy()
    game.event_bus.on(BeforeMainEvent, game.twist.add_bonus, priority=-5, always=True)


def curse_wands(game, move):
    game.twist = replace(game.twist, wands=True)
    game.log.append("After each turn, that racer rolls to skip that many racers.")


def fans_demand_chaos(game, move):
    left = [card for card in game.twist.cards if card not in game.twist.drawn]
    picked = []
    while left and len(picked) < 2:
        card = game.rng.choice(left)
        left.remove(card)
        picked.append(card)
    game.twist = replace(game.twist, drawn=game.twist.drawn + tuple(picked))

    for card in picked:
        if game.race_over():
            return
        if game.twist.turnaround is not None:
            game.twist = replace(game.twist, turnaround=(move, (card,)))
            game.log.append(f"The fans get {CARDS[card].name}, once the race has turned around.")
            return
        game.log.append(f"The fans get {CARDS[card].name}.")
        CARDS[card].play(game, move)


def mirror_world(game, move):
    # Not right away: the move that drew it still has powers to set off, with spaces in their events.
    game.twist = replace(game.twist, turnaround=(move, ()))
    game.log.append("The race turns around at the end of this turn.")


def turn_around(game, move, waiting):
    """
    Run the rest of the race the other way. Everything on the track keeps its place and
    gets the number that space has from the new Start, so to the engine it's a race like
    any other. Racers who are out have left the track and keep the number they had.
    """
    length = game.track.length
    game.track = game.track.turned_around()
    for racer in game.get_active_racers():
        racer.position = length - racer.position
    game.bombs = {length - position: owner for position, owner in game.bombs.items()}
    for guard in game.holders(CrossingGuardPower):
        power = guard.get_power(CrossingGuardPower)
        if power.crosswalk_position is not None:
            power.crosswalk_position = length - power.crosswalk_position
    piece = game.twist.weremouth
    game.twist = replace(game.twist, turnaround=None, weremouth=length - piece if piece else None)
    game.log.append("The race turns around: the Start is now the finish line.")
    if piece == 0:
        game.log.append("The W.E.R.E.M.O.U.T.H. was still on it, so it leaves.")

    # Racers who were on the Start are over the finish line, closest in turn order first.
    for step in range(1, len(game.racers) + 1):
        if game.race_over():
            return
        game.mark_finished_if_needed(game.racers[(game.turn_index + step) % len(game.racers)])

    for card in waiting:
        if game.race_over():
            return
        game.log.append(f"The fans' other card is {CARDS[card].name}.")
        CARDS[card].play(game, move)


def pinata(game, move):
    taken = {*game.track.spaces, *game.bombs, *(racer.position for racer in game.get_active_racers())}
    taken.update(guard.get_power(CrossingGuardPower).crosswalk_position for guard in game.holders(CrossingGuardPower))
    game.track = game.track.with_spaces({
        position: TrackSpace(points=1, once=True)
        for position in range(game.track.first_corner + 1, game.track.length)
        if position not in taken
    })


def randomness_ceased(game, move):
    rolls = {racer: game.rng.randint(1, 6) for racer in game.get_active_racers()}
    game.twist = replace(game.twist, rolls=rolls)
    for racer, roll in rolls.items():
        game.log.append(f"{racer.name} rolls {roll}, and that's their roll from now on.")


def roast_chicken(game, move):
    hungry = tuple(game.get_last_place_racers())
    for racer in hungry:
        game.log.append(f"{racer.name} is in last place and moves 7.")
        game.move_racer(racer, 7, source="twist", together=hungry)


def scrying_pool(game, move):
    game.twist = replace(game.twist, deadly_distance=6)


def season_finale(game, move):
    # Twist.finale_is_due() asks about this card when the race ends.
    game.log.append("The racers who finish 1st and 2nd will race again.")


def time_imp(game, move):
    if is_out(move.racer):
        return
    move.racer.eliminated = True
    game.log.append(f"{move.racer.name} tromped on a Time Imp and is eliminated.")


# The keys are what track files call the cards.
CARDS = {
    "bonkbug-infestation": Card("Bonkbug Infestation", bonkbug_infestation),
    "conveyor-belt": Card("The Conveyor Belt", conveyor_belt),
    "fans-demand-chaos": Card("The Fans Demand Chaos", fans_demand_chaos),
    "pinata": Card("The Piñata", pinata),
    "randomness-ceased": Card("Randomness Ceased", randomness_ceased),
    "roast-chicken": Card("Roast Chicken", roast_chicken),
    "scrying-pool": Card("The Scrying Pool", scrying_pool),
    "time-imp": Card("Time Imp", time_imp),
    "alchemy-lab": Card("Alchemy Lab", alchemy_lab),
    "curse-wands": Card("Curse Wands", curse_wands),
    "mirror-world": Card("Mirror World", mirror_world),
    "season-finale": Card("Season Finale", season_finale),
}
