#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
The Twist cards of Second Wind's Twisty Twirl track.

The first move that crosses a track's twist line draws a card, which changes the
race. Twists are a track power, so a card is dealt with before racers' powers react
to that move, and nothing it does counts as a racer's power.

Not here: Alchemy Lab, Curse Wands, Mirror World and Season Finale, which are still to
come, and Swap Meet, which is about a player's other racers.
"""
from dataclasses import dataclass, field, replace

from Basics import TrackSpace
from Events import BeforeMainEvent
from Powers import CrossingGuardPower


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

    def draw(self, game, move):
        """Draw the race's card for the racer whose move crossed the line, and do what it says."""
        card = game.rng.choice(self.cards)
        game.twist = replace(self, drawn=(card,))
        game.log.append(f"{move.racer.name} is first through the twist and draws {CARDS[card].name}.")
        CARDS[card].play(game, move)

    def eliminates(self, distance):
        """Whether a main move this long, forward or backward, eliminates its racer instead."""
        return self.deadly_distance is not None and abs(distance) >= self.deadly_distance

    def add_bonus(self, game, event):
        event.distance += game.twist.bonus
        game.log.append(f"The Conveyor Belt adds {game.twist.bonus} to {event.racer.name}'s main move.")


@dataclass(frozen=True)
class Card:
    name: str
    play: object  # function(game, move): `move` is the one that crossed the line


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

    game.twist = replace(game.twist, bonus=3, warped_from=warped_from)
    # After powers that multiply the roll, before the ones that turn the whole move around.
    game.event_bus = game.event_bus.copy()
    game.event_bus.on(BeforeMainEvent, game.twist.add_bonus, priority=-5, always=True)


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
        game.log.append(f"The fans get {CARDS[card].name}.")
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


def time_imp(game, move):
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
}
