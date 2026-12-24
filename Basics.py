#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Sun Jun  7 22:15:14 2026

@author: kaltmann
"""

from Racers import *
from Powers import *
from dataclasses import dataclass, field, replace
import random

DANGER_POWER_TYPES = (
    ScoocherPower,
    RomanticPower,
    HecklerPower,
    FlipFlopPower,
    SkipperPower,
)

@dataclass
class TrackSpace:
    trip: bool = False
    move: int = 0   # +3 arrow, -2 arrow, etc.
    points: int = 0
    warp: int | None = None  # whirl: the space at its other end
    once: bool = False  # the points are a chip, gone once somebody takes it

@dataclass
class SpaceInfo:
    position: int
    track_space: TrackSpace | None
    racers: list
    has_bomb: bool = False
    bomb_owner: Racer | None = None

    @property
    def occupied(self):
        return len(self.racers) > 0

    @property
    def has_trip(self):
        return self.track_space is not None and self.track_space.trip

    @property
    def arrow_move(self):
        """How far stopping here carries a racer, by arrow or by whirl."""
        if self.track_space is None:
            return 0
        if self.track_space.warp is not None:
            return self.track_space.warp - self.position
        return self.track_space.move

    @property
    def points(self):
        if self.track_space is None:
            return 0
        return self.track_space.points

    @property
    def is_marked(self):
        if self.track_space is None:
            return False
        if self.track_space.points != 0:
            return True
        if self.track_space.move != 0:
            return True
        if self.track_space.trip:
            return True
        if self.track_space.warp is not None:
            return True
        return False

@dataclass
class Track:
    name: str = "Unnamed"
    length: int = 30
    spaces: dict[int, TrackSpace] = field(default_factory=dict)
    twist: object = None  # a Twists.Twist, on a track that has one
    turned: bool = False  # whether it's being run the other way; see turned_around()

    # The standard board is a loop with corners on 12 and 15 of its 30 spaces.
    # Other lengths put them at the same fractions of the track.
    @property
    def first_corner(self):
        return self.length - round(self.length * 15 / 30) if self.turned else round(self.length * 12 / 30)

    @property
    def second_corner(self):
        return self.length - round(self.length * 12 / 30) if self.turned else round(self.length * 15 / 30)

    def resolve_space(self, game, racer):
        """
        Apply the space a racer stopped on. Returns the space a whirl took them
        from, or None if they didn't end up in one.
        """
        position = racer.position
        effect = self.spaces.get(position)

        if effect is None:
            return

        state = game.get_track_loop_state(racer)

        if state in game.seen_track_states:
            game.log.append(
                f"Track effect loop detected at space {racer.position}; stopping track resolution."
            )
            return

        game.seen_track_states.add(state)

        if effect.trip:
            game.log.append(f"{racer.name} lands on a trip space.")
            game.trip_racer(racer, source="track")

        whirl_from = None

        if effect.move != 0:
            game.log.append(
                f"{racer.name} lands on an arrow and moves {effect.move}."
            )
            whirl_from = game.move_racer(racer, effect.move, source="track")

        if effect.points:
            racer.points += effect.points

            game.log.append(
                f"{racer.name} gains {effect.points} point chip from space {racer.position}."
            )
            if effect.once:
                game.track = game.track.with_spaces({position: replace(effect, points=0, once=False)})

        # A warp, not a move: nobody is passed, and the far end doesn't send them back.
        if effect.warp is not None:
            whirl_from = racer.position
            racer.position = effect.warp
            game.log.append(
                f"{racer.name} is whirled from {whirl_from} to {racer.position}."
            )

        return whirl_from

    def has_finished(self, position: int) -> bool:
        return position >= self.length

    def with_spaces(self, changes):
        """A copy with some spaces changed. Races share their track, so they never change it."""
        spaces = {**self.spaces, **changes}
        return replace(self, spaces={p: spaces[p] for p in sorted(spaces) if spaces[p] != TrackSpace()})

    def turned_around(self):
        """The same track run the other way. Its spaces are numbered from the new Start: 20 of 30 is now 10."""
        spaces = {
            self.length - position: space if space.warp is None else replace(space, warp=self.length - space.warp)
            for position, space in reversed(self.spaces.items())
        }
        return replace(self, spaces=spaces, turned=not self.turned)


class NoLog(list):
    """Stands in for game.log when nobody will read it."""

    def append(self, text):
        pass


@dataclass
class Game:
    TROPHIES = (5, 3)  # points for 1st and 2nd place
    MAX_TURNS = 1000  # a race still going by then is stuck
    MAX_REPEATED_EXTRA_TURNS = 10  # extra turns for one racer with everyone exactly where they were

    racers: list[Racer]
    track: Track
    rng: random.Random = field(default_factory=random.Random)
    turn_index: int = 0
    turn_number: int = 1
    log: list[str] = field(default_factory=list)
    places_to_award: int = 1


    # Python reads an object's fields faster while it has 30 or fewer. One more made races 10% slower.
    def __init__(self, racers, track, rng=None, places_to_award = 2, keep_log=True, deck=()):
        self.racers = racers
        self.track = track
        self.rng = rng or random.Random()
        self.places_to_award = places_to_award
        self.event_bus = EventBus()
        self.turn_order = list(racers)
        #self.current_turn_index = 0
        self.round_number = 1
        self.phase = "setup"
        self.finished = False
        # Batches and training skip the log, which costs more than the racing does.
        self.keep_log = keep_log
        self.decider = None  # answers players' choices in place of the built-in play; see decide()
        self.log = [] if keep_log else NoLog()
        self.power_holders = {}  # power type -> racers with it; see holders()
        self.nulls = self.holders(NullPower)
        self.register_powers()
        self.seen_chain_states = set()
        self.seen_track_states = set()
        self.romantic_seen_states = set()
        self.next_racer_override = None
        self.extra_turns = {}  # (racer, state of the race) -> extra turns taken there
        self.finish_order = []
        self.race_cancelled = False  # called off by Spoilsport
        self.sliding = None  # a racer taking their main move while tripped
        self.duels_this_chain = 0
        self.max_duels_per_chain = 20
        self.bombs = {}  # position -> owner
        self.deck = deck  # roster entries a racer card can be drawn from; see draw_racer()
        self.drawn = ()  # names of the ones drawn so far
        self.twist = track.twist  # and what its cards have done; replaced, never changed

    def start_over(self, racers, track, twist):
        """
        Set up another race in this game. It runs the setup above again, so that nothing is
        left of the last race but the log, the turn count, and whoever is choosing or
        listening without being a racer's power or a card.
        """
        log, decider, twist_type = self.log, self.decider, type(self.twist)
        others = [
            (event_type, listener) for event_type, listeners in self.event_bus.listeners.items()
            for listener in listeners
            if not isinstance(getattr(listener[1], "__self__", None), (Power, twist_type))
        ]
        self.__init__(racers, track, self.rng, self.places_to_award, self.keep_log, self.deck)
        self.log, self.decider, self.twist = log, decider, twist
        for event_type, (priority, callback, always) in others:
            self.event_bus.on(event_type, callback, priority, always)

    @property
    def seats(self):
        """
        Every racer in the game, in seat order. That's self.racers, except in Season Finale's
        second race, which only two of them are in.
        """
        return self.racers if self.twist is None or self.twist.seats is None else self.twist.seats

    def holders(self, power_type):
        """
        Racers with a power, in seat order, including any who are out of the race.
        Remembered, because the engine asks on every step. gain_power() starts it afresh.
        """
        found = self.power_holders.get(power_type)
        if found is None:
            found = [racer for racer in self.racers if racer.has_power(power_type)]
            self.power_holders[power_type] = found
        return found

    def powers_are_off(self, racer, at=None):
        """
        Whether a Null behind this racer takes its powers away. `at` asks about another space.
        It works from positions alone, so powers go and come back the moment anyone moves.
        A Null who is behind the others keeps its own power and takes theirs.
        """
        if not self.nulls:
            return False
        position = racer.position if at is None else at
        return any(
            null.position < position and null is not racer and not null.finished and not null.eliminated
            for null in self.nulls
        )

    def decide(self, racer, kind, options, default, value=0):
        """
        Every choice a player makes during a race comes through here.

        racer    whose player chooses
        kind     what the choice is about, one of rl.encoding.KINDS
        options  the legal picks: a sequence, or a function returning one. None means "don't".
        default  function returning the built-in heuristic's pick
        value    the number the choice hangs on, such as the roll just made

        With no decider the heuristic plays, which is what the batch simulator does.
        """
        if self.decider is None:
            return default()
        if callable(options):
            options = options()
        if len(options) < 2:
            return default()
        return self.decider(self, racer, kind, options, default, value)

    def other_racers(self, racer):
        return [other for other in self.get_active_racers() if other is not racer]

    def has_listeners(self, event_type):
        """Whether any power reacts to this event, so unheard ones needn't be built."""
        return bool(self.event_bus.listeners[event_type])

    def has_danger_power(self, racer):
        return any(
            racer.has_power(power_type)
            for power_type in DANGER_POWER_TYPES
        )

    def get_danger_racers(self):
        return [
            racer for racer in self.get_active_racers()
            if self.has_danger_power(racer)
        ]

    def get_racers_behind_position(self, position, ignore_finished=True):
        racers = self.get_active_racers()

        if ignore_finished:
            racers = [r for r in racers if not r.finished]

        return [r for r in racers if r.position < position]

    def racers_before(self, target):
        start = self.turn_index
        target_index = self.racers.index(target)

        racers = []
        i = (start + 1) % len(self.racers)

        while i != target_index:
            racers.append(self.racers[i])
            i = (i + 1) % len(self.racers)

        return racers

    def inspect_space(self, position, ignore_racer=None):
        return SpaceInfo(
            position=position,
            track_space=self.track.spaces.get(position),
            racers=[
                racer for racer in self.racers
                if racer is not ignore_racer
                   and not racer.finished
                   and not racer.eliminated
                   and racer.position == position
            ],
            has_bomb = position in self.bombs,
            bomb_owner = self.bombs.get(position)
        )

    def get_scores(self):
        return {
            racer.name: racer_score(self, racer)
            for racer in self.racers
        }

    def would_power_activation_finish_scoocher(self):
        for racer in self.active_holders(ScoocherPower):
            # ok, not finish, but put within a die roll of finishing
            if racer.position >= self.track.length - 7:
                return True

        return False

    def would_power_activation_finish_dicemonger(self):
        # ok, not finish, but put within a die roll of finishing
        return any(
            dicemonger.position >= self.track.length - 7
            for dicemonger in self.active_holders(DicemongerPower)
        )

    def offer_dicemonger_reroll(self, roll_event, dicemonger):
        racer, roll = roll_event.racer, roll_event.value
        power = power_to_ask(self, racer, "should_use_dicemonger_reroll")

        def should_reroll():
            rolls = self.possible_rolls(racer)
            if len(rolls) == 1:
                return False  # it can only come up the same again
            if any(self.is_deadly_roll(racer, number) for number in rolls):
                return self.is_deadly_roll(racer, roll)
            if power is None:
                return roll <= 3
            return power.should_use_dicemonger_reroll(self, roll)

        if not self.decide(racer, "dicemonger", NO_YES, should_reroll, roll):
            return

        self.roll_main_move(roll_event)

        self.log.append(
            f"{racer.name} uses Dicemonger's reroll and gets {roll_event.value}."
        )

        self.emit(
            DicemongerRerollEvent(
                racer=racer,
                old_value=roll,
                new_value=roll_event.value,
                dicemonger=dicemonger,
            )
        )

    def exact_finish_required_for(self, racer):
        if racer.finished or racer.eliminated:
            return False
        return self.stickler_against(racer) is not None

    def stickler_against(self, racer):
        """A Stickler who makes this racer finish exactly. The card says "other racers"."""
        for stickler in self.active_holders(SticklerPower):
            if stickler is not racer:
                return stickler
        return None

    def would_overshoot_with_stickler(self, racer, distance):
        if not self.exact_finish_required_for(racer):
            return False

        return distance > 0 and racer.position + distance > self.track.length

    def would_overshoot_finish(self, position):
        return position > self.track.length

    def prevented_by_stickler(self, racer, attempted_distance):
        stickler = self.stickler_against(racer)

        if stickler:
            stickler_power = stickler.get_power(SticklerPower)
            prevented_event = MovePreventedEvent(
                racer=racer,
                attempted_distance=attempted_distance,
                reason="stickler"
            )

            stickler_power.activate_power(
                self,
                prevented_event,
                f"{stickler_power.owner.name}'s Stickler Power prevents {racer.name} from overshooting the finish."
            )

            self.emit(prevented_event)

    def get_active_racers(self):
        return [
            racer
            for racer in self.racers
            if not racer.finished
               and not racer.eliminated
        ]

    def get_last_place_racers(self):
        active_racers = [r for r in self.racers if not (r.finished or r.eliminated)]

        if not active_racers:
            return []

        last_position = min(r.position for r in active_racers)

        return [r for r in active_racers if r.position == last_position]

    def mark_finished_if_needed(self, racer):
        if racer.finished or racer.eliminated:
            return

        if self.track.has_finished(racer.position):
            if self.takes_a_dive(racer):
                return
            self.finish(racer)

    def finish(self, racer):
        """Give a racer the next place."""
        racer.finished = True

        if racer not in self.finish_order:
            self.finish_order.append(racer)

        trophies = self.TROPHIES if self.twist is None else self.twist.trophies
        if len(self.finish_order) <= len(trophies):
            racer.points += trophies[len(self.finish_order) - 1]

        self.log.append(
            f"{racer.name} finishes in place {len(self.finish_order)}!"
        )
        self.emit(RacerFinishedEvent(racer=racer, place=len(self.finish_order)))

    def place_last_one_left(self):
        """
        The Second Wind rulebook's rule for a racer left alone: the race ends, and they get
        the next place from wherever they are. The game asks on tracks with a twist only,
        as it would change results people already have for the others.
        """
        if self.race_over():
            return
        left = self.get_active_racers()
        if len(left) == 1:
            self.log.append(f"{left[0].name} is the only racer left, so the race is over.")
            self.finish(left[0])

    def takes_a_dive(self, racer):
        """Whether a Doppelgangster eliminates this racer, about to finish 1st, instead."""
        if self.finish_order:
            return False
        for doppelgangster in self.active_holders(DoppelgangsterPower):
            power = doppelgangster.get_power(DoppelgangsterPower)
            if not power.used:
                power.take_a_dive(self, racer)
                return True
        return False

    def emit(self, event):
        listeners = self.event_bus.listeners[type(event)]
        if not self.nulls:
            for _, callback, _ in listeners:
                callback(self, event)
            return event

        # Asked afresh for each power, as the one before may have moved somebody.
        for _, callback, always in listeners:
            if always or not self.powers_are_off(callback.__self__.owner):
                callback(self, event)
            else:
                callback.__self__.forget()
        return event
    
    def active_holders(self, power_type):
        """Racers with a power that works right now: they're in the race, and not ahead of a Null."""
        holders = self.holders(power_type)
        if not holders:  # nearly always, and the engine asks on every roll
            return ()
        return [r for r in holders if not r.finished and not r.eliminated and not self.powers_are_off(r)]

    def roll_die(self, roller) -> int:
        """
        Every die rolled in a race comes through here. `roller` is the racer rolling
        it, because some powers change what others roll.
        """
        for stunner in self.active_holders(StunnerPower):
            power = stunner.get_power(StunnerPower)
            if power.stuns(roller):
                power.stop_traffic(self, roller)
                return 1

        fixed = None if self.twist is None else self.fixed_roll(roller)
        value = self.rng.randint(1, 6) if fixed is None else fixed

        if value == 6:
            poopers = self.active_holders(PartyPooperPower)
            if poopers:
                for pooper in poopers:
                    pooper.get_power(PartyPooperPower).complain(self, roller)
                if fixed is None:  # else it would be a 6 forever, so once is enough
                    return self.roll_die(roller)

        return value

    def is_stunned(self, roller):
        return any(
            stunner.get_power(StunnerPower).stuns(roller)
            for stunner in self.active_holders(StunnerPower)
        )

    def fixed_roll(self, roller):
        """What this racer's die always shows since the Randomness Ceased card, or None."""
        if self.twist is None or self.twist.rolls is None:
            return None
        return self.twist.rolls.get(roller)

    def possible_rolls(self, roller):
        """The numbers this racer's die can come up with right now."""
        if self.is_stunned(roller):
            return range(1, 2)
        fixed = self.fixed_roll(roller)
        if fixed is not None:
            return range(fixed, fixed + 1)
        return range(1, 6 if self.active_holders(PartyPooperPower) else 7)

    def is_deadly(self, distance):
        """Whether the Scrying Pool would eliminate a racer for this main move, before the Conveyor Belt's bonus."""
        return self.twist is not None and self.twist.eliminates(abs(distance) + self.twist.bonus)

    def is_deadly_roll(self, racer, roll):
        """The same for a roll, as far as anyone can tell before powers change the distance."""
        if self.twist is None or self.twist.deadly_distance is None:
            return False
        power = power_to_ask(self, racer, "main_move_for")
        return self.is_deadly(power.main_move_for(self, roll) if power else roll)

    def roll_main_move(self, roll_event):
        """Roll, or reroll, for a main move. Fills in the event's value and dice."""
        racer = roll_event.racer

        if racer in self.active_holders(MrDiceGuyPower):
            racer.get_power(MrDiceGuyPower).roll_all(self, roll_event)
            return

        roll_event.value = self.roll_die(racer)
        roll_event.dice = (roll_event.value,)

    def saboteur_against(self, racer, dice):
        """The Saboteur who sends this racer's main move backward for these dice. One is enough."""
        if 3 not in dice:
            return None
        return next((r for r in self.active_holders(LeSaboteurPower) if r is not racer), None)

    def is_sabotaged(self, racer, dice):
        """Whether these dice would send the racer's main move backward."""
        return self.saboteur_against(racer, dice) is not None

    def current_racer(self) -> Racer:
        return self.racers[self.turn_index]

    def advance_turn_order(self):
        cursed = self.twist is not None and self.twist.wands and not self.race_over()
        skip = self.twist.wave_wand(self, self.current_racer()) if cursed else 0

        if self.next_racer_override is not None:
            racer, self.next_racer_override = self.next_racer_override, None

            # Some racers can hand themselves turns forever without the race moving on
            # (Skipper next to Stunner, with Gunk), so the same one only comes so often.
            if self.allow_extra_turn(racer):
                self.turn_index = self.racers.index(racer)
                return

            self.log.append(f"{racer.name}'s extra turns aren't getting anywhere, so play passes on.")

        self.turn_index = (self.turn_index + 1 + skip) % len(self.racers)
        if cursed:
            self.twist.skip_past_racers_who_are_out(self)
            # The wands can also keep coming back to the same few racers.
            if not self.race_over() and not self.allow_extra_turn(self.current_racer()):
                self.log.append(f"The curse wands keep coming back to {self.current_racer().name}, so play passes on.")
                self.pass_on()

    def allow_extra_turn(self, racer):
        """Count a turn that isn't simply the next in order. No once it has come too often with nobody moving."""
        key = (racer.identifier, self.get_loop_state())
        taken = self.extra_turns.get(key, 0)
        if taken >= self.MAX_REPEATED_EXTRA_TURNS:
            return False
        self.extra_turns[key] = taken + 1
        return True

    def pass_on(self):
        """Give the turn to the next racer who is still in the race."""
        for _ in self.racers:
            self.turn_index = (self.turn_index + 1) % len(self.racers)
            racer = self.current_racer()
            if not (racer.finished or racer.eliminated):
                return

    def take_turn(self):
        self.duels_this_chain = 0
        self.seen_chain_states.clear()
        self.seen_track_states.clear()
        self.romantic_seen_states.clear()

        racer = self.current_racer()

        if racer.finished or racer.eliminated:
            self.advance_turn_order()
            return

        turn_start_position = racer.position
        recovered_from_trip = False
        start_roll_event = StartTurnEvent(racer)
        self.emit(start_roll_event)
        if self.keep_log:
            self.log.append(f"Turn {self.turn_number}: {racer.name}'s turn.")

        if start_roll_event.cancelled:
            self.end_turn(racer, start_position=turn_start_position)
            return

        if racer.is_tripped and not self.trip_costs_a_move(racer):
            self.sliding = racer
        elif racer.is_tripped:
            self.log.append(f"{racer.name} recovers from tripping and skips their main move.")
            racer.is_tripped = False
            recovered_from_trip = True

            self.end_turn(
                racer,
                start_position=turn_start_position,
                recovered_from_trip=recovered_from_trip
            )
            return

        if racer.virus_skip_main_turn:
            racer.virus_skip_main_turn = False

            self.log.append(
                f"{racer.name} is affected by Virus and moves 2 instead of taking their main turn."
            )

            self.move_racer(racer, 2, source="main")

            self.end_turn(
                racer,
                start_position=turn_start_position
            )
            return

# BEFORE ROLL
        before_roll_event = BeforeRollEvent(racer)
        self.emit(before_roll_event)
        if before_roll_event.cancelled:
            if before_roll_event.forced_main_distance is not None:
                distance = before_roll_event.forced_main_distance
                if distance and self.twist is not None:
                    distance += self.twist.bonus
                self.log.append(f"{racer.name} will move {distance} steps.")
                self.move_racer(racer, distance, source="main")
            self.end_turn(
                racer,
                start_position=turn_start_position
            )
            return


# THE ROLL
        roll_event = RollEvent(racer=racer, value=0)
        self.roll_main_move(roll_event)

        if self.keep_log and not roll_event.every_die_counts:
            self.log.append(f"{racer.name} rolls {roll_event.value}.")
        self.emit(roll_event)

        # Dicemonger reroll chance here
        for dicemonger in self.active_holders(DicemongerPower):
            self.offer_dicemonger_reroll(roll_event, dicemonger)
        final_roll_event = FinalRollEvent(
            racer=racer,
            value=roll_event.value,
            dice=roll_event.dice,
            every_die_counts=roll_event.every_die_counts,
        )
        self.emit(final_roll_event)

        # A value of 0 means the dice gave nothing to move by, whatever bonuses there are.
        if roll_event.main_move_cancelled or final_roll_event.main_move_cancelled or not roll_event.value:
            self.log.append(f"{racer.name}'s main move is skipped.")
            self.end_turn(
                racer,
                start_position=turn_start_position
            )
            return

# BEFORE THE MOVE
        before_main_event = BeforeMainEvent(
            racer=racer,
            distance=roll_event.value,
            dice=roll_event.dice,
        )
        self.emit(before_main_event)

        if self.keep_log:
            self.log.append(f"{racer.name} will move {before_main_event.distance} steps.")

# THE MOVE
        self.move_racer(racer, before_main_event.distance)

        if roll_event.tripped:
            self.trip_racer(racer, source="DaredevilPower")

        self.end_turn(
            racer,
            start_position=turn_start_position
        )

        if self.race_over():
            return

    def move_racer(self, racer, steps, source="main", together=()):
        """
        Move a racer. Returns the space a whirl took them from, if they ended in one.
        `together` names all the racers a card moves at the same time.
        """
        if steps == 0:
            return

        direction = 1
        if steps < 0:
            direction = -1
            steps = abs(steps)

        if (
                direction > 0
                and self.would_overshoot_finish(racer.position + steps)
                and self.stickler_against(racer) is not None
        ):
            self.prevented_by_stickler(racer, steps)
            return

            # existing move_racer logic continues...

        # A racer can already be home by now: Cheerleader may finish with its power before its main move.
        if source == "main" and self.twist is not None and self.twist.eliminates(steps) and not racer.finished:
            racer.eliminated = True
            self.log.append(f"{racer.name} would move {steps}, so the Scrying Pool eliminates them.")
            return

        start_position = racer.position
        move_event = MoveEvent(
            racer=racer,
            steps_remaining=steps,
            direction=direction,
            source=source,
            start_position=start_position,
            together=together,
            twist=self.twist,
        )

        steps_are_watched = self.has_listeners(EnterSpaceEvent)

        safety = 100

        while move_event.steps_remaining > 0:
            safety -= 1
            if safety <= 0:
                raise RuntimeError(
                    f"Movement loop exceeded safety limit: {racer.name}, "
                    f"position={racer.position}, steps_remaining={move_event.steps_remaining}"
                )
            if racer.finished or racer.eliminated:
                break

            old_position = racer.position
            new_position = max(
                0,
                racer.position + move_event.direction
            )

            if new_position == racer.position:
                move_event.steps_remaining -= 1
                continue

            if steps_are_watched:
                enter_space_event = EnterSpaceEvent(
                    racer=racer,
                    old_position=old_position,
                    new_position=new_position,
                    move=move_event,
                    occupied=self.is_space_occupied(new_position, ignore_racer=racer),
                )
                self.emit(enter_space_event)

                if enter_space_event.cancelled:
                    continue
                new_position = enter_space_event.new_position

            if self.would_overshoot_finish(new_position) and self.exact_finish_required_for(racer):
                self.prevented_by_stickler(racer, move_event.steps_remaining)
                return

            racer.position = new_position
            move_event.steps_remaining -= 1

            if self.keep_log:
                self.log.append(
                    f"{racer.name} moves from {old_position} to {racer.position}."
                )

            if new_position >= self.track.length:
                self.mark_finished_if_needed(racer)

            if racer.finished or racer.eliminated:
                break

        # Racer completed movement
        if racer.finished or racer.eliminated:
            return

        if source == "main":
            self.stop_sliding(racer)

        twist = self.twist
        if twist is not None and not twist.drawn and start_position <= twist.after < racer.position:
            stopped_on = racer.position
            twist.draw(self, move_event)
            if racer.finished or racer.eliminated:
                return
            taken_away = racer.position != stopped_on
        else:
            taken_away = False

        if self.has_listeners(LandOnSpaceEvent) and not taken_away:
            land_event = LandOnSpaceEvent(
                racer=racer,
                position=racer.position
            )
            self.emit(land_event)

            if land_event.cancelled:
                return

        # A card that took them off their space counts as a whirl: they ran no further.
        whirl_from = stopped_on if taken_away else self.track.resolve_space(self, racer)

        # Now powers react

        end_position = racer.position
        walked_to = end_position if whirl_from is None else whirl_from
        actual_distance = end_position - start_position

        if self.has_listeners(AfterMoveEvent):
            after_move_event = AfterMoveEvent(
                racer=racer,
                start_position=start_position,
                end_position=end_position,
                move=move_event,
                walked_to=walked_to,
            )
            self.emit(after_move_event)

            if after_move_event.tripped:
                self.trip_racer(racer, source="AfterMoveEvent")

        if source == "main" and self.has_listeners(AfterMainEvent):
            after_main_event = AfterMainEvent(
                racer=racer,
                start_position=start_position,
                end_position=end_position,
                distance=actual_distance,
                walked_to=walked_to,
                move=move_event,
            )
            self.emit(after_main_event)

            if after_main_event.tripped:
                self.trip_racer(racer, source="AfterMainEvent")

        return whirl_from

    def is_space_occupied(self, position: int, ignore_racer: Racer | None = None) -> bool:
        for other in self.racers:
            if (
                other.position == position
                and other is not ignore_racer
                and not other.finished
                and not other.eliminated
            ):
                return True
        return False

    def end_turn(self, racer, start_position, recovered_from_trip=False):
        self.stop_sliding(racer)
        if self.twist is not None:
            self.place_last_one_left()
        end_turn_event = EndTurnEvent(
            racer=racer,
            start_position=start_position,
            end_position=racer.position,
            recovered_from_trip=recovered_from_trip,
        )
        if not self.race_cancelled:  # nobody gets to react to that
            self.emit(end_turn_event)
        if self.twist is not None:
            self.place_last_one_left()
            self.twist.after_turn(self)

        self.turn_number += 1
        if self.twist is not None and self.twist.finale_is_due(self):
            self.twist.start_finale(self)
        else:
            self.advance_turn_order()

    def race_over(self):
        if self.race_cancelled:
            return True

        if len(self.finish_order) >= self.places_to_award:
            return True

        if len(self.get_active_racers()) == 0:
            return True

        return False

    def can_continue(self):
        return not self.race_over() and self.turn_number < self.MAX_TURNS

    def start_race(self):
        """Everything that happens before the first turn."""
        self.emit(SetUpEvent())
        self.emit(BeforeRaceEvent())

    def run_race(self):
        self.start_race()
        while self.can_continue():
            self.take_turn()

        self.emit(RaceEndEvent())
        return self.get_results()

    def get_results(self):
        results = []

        # Finishers in actual finish order
        results.extend(self.finish_order)

        # Active racers who did not finish
        active = [
            racer
            for racer in self.racers
            if racer not in self.finish_order
               and not racer.eliminated
        ]

        active.sort(key=lambda r: r.position, reverse=True)
        results.extend(active)

        # Eliminated racers last
        eliminated = [
            racer
            for racer in self.racers
            if racer.eliminated
        ]

        eliminated.sort(key=lambda r: r.position, reverse=True)
        results.extend(eliminated)

        # Racers who weren't in Season Finale's second race, as they came in the first
        if self.twist is not None:
            results.extend(self.twist.others)

        return results
    
    def register_powers(self):
        for racer in self.racers:
            for power in racer.powers:
                power.register(self.event_bus)

    def gain_power(self, racer, source, instead=False):
        """
        Give a racer the power on another racer's card, as new. Powers that racer gained
        itself stay behind. instead=True swaps it for the racer's own power.

        The lists it goes into are replaced, never changed: an event being sent doesn't
        reach the new power, and a turn can still be taken back (see rl.race.Checkpoint).
        """
        gained = [type(power)(racer) for power in source.powers[:1]]
        if instead:
            racer.swapped_powers = racer.powers
        racer.powers = gained if instead else racer.powers + gained
        swapped = len(source.powers) == 1 and source.power_from is not None
        racer.power_from = source.power_from if swapped else source.identifier

        self.event_bus = self.event_bus.copy()
        self.power_holders = {}
        self.nulls = self.holders(NullPower)
        for power in gained:
            power.register(self.event_bus)

    def draw_racer(self):
        """Draw the card of a racer that isn't in this game, or None if there are none left."""
        taken = {racer.name for racer in self.seats}.union(self.drawn)
        cards = [entry for entry in self.deck if entry.name not in taken]
        if not cards:
            return None
        card = self.rng.choice(cards)
        self.drawn += (card.name,)
        return card.make()

    def get_leaders(self):
        active_racers = [
            racer
            for racer in self.racers
            if not racer.finished
               and not racer.eliminated
        ]

        if not active_racers:
            return []

        lead_spot = max(r.position for r in active_racers)

        return [
            racer
            for racer in active_racers
            if racer.position == lead_spot
        ]

    def racers_at_position(self, position: int, exclude: Racer | None = None) -> list[Racer]:
        return [
            racer for racer in self.racers
            if racer is not exclude
               and not racer.finished
               and not racer.eliminated
               and racer.position == position
        ]

    def get_loop_state(self):
        return tuple(
            (r.identifier, r.position, r.is_tripped, r.finished, r.eliminated)
            for r in self.racers
        )

    def get_track_loop_state(self, racer):
        return (
            racer.identifier,
            racer.position,
            tuple(
                (r.identifier, r.position, r.is_tripped, r.finished, r.eliminated)
                for r in self.racers
            )
        )

    def trip_racer(self, racer, source=""):
        if racer.is_tripped:
            return

        trip_event = TripEvent(
            racer=racer,
            source=source
        )

        self.emit(trip_event)
        if trip_event.cancelled:
            return

        racer.is_tripped = True

    def trip_costs_a_move(self, racer):
        """Whether a trip holds this racer back. It makes Penguin go further."""
        return self.powers_are_off(racer) or not any(power.moves_while_tripped for power in racer.powers)

    def stop_sliding(self, racer):
        """
        Get up after a main move taken while tripped. That's as soon as the move stops,
        so whatever happens there (a trip space, Banana) can trip the racer again.
        """
        if self.sliding is not racer:
            return
        self.sliding = None
        racer.is_tripped = False
        if not racer.finished and not racer.eliminated:
            self.log.append(f"{racer.name} gets back up.")

def racer_score(game, racer):
    base = min(racer.position, game.track.length)

    #if racer in game.finish_order:
    #    place = game.finish_order.index(racer) + 1

    #    if place == 1:
    #        base += 5   # winner: 35 max
    #    elif place == 2:
    #        base += 3
    #    elif place == 3:
    #        base += 1

    return base
