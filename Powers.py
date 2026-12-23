#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Mon Jun  8 10:55:01 2026

@author: kaltmann

"""

from Events import *
from collections import Counter

from Racers import Racer

NO_YES = (False, True)


def power_to_ask(game, racer, method):
    """
    Which of a racer's powers knows best for the built-in play: the first with its own
    version of the method, else any. None for a racer without powers.
    """
    if game.powers_are_off(racer):
        return Power(racer)  # so it plays like a racer whose power does nothing
    for power in racer.powers:
        if getattr(type(power), method) is not getattr(Power, method):
            return power
    return racer.powers[0] if racer.powers else None


class Power:
    moves_while_tripped = False  # takes the main move that a trip would cost

    def __init__(self, owner):
        self.owner = owner

    def inactive(self):
        return self.owner.finished or self.owner.eliminated

    def register(self, bus):
        pass

    def forget(self):
        """
        Null has this power switched off, so an event passed it by. Drop anything it was
        remembering for later this turn. What lasts all race stays.
        """

    def public_state(self):
        """
        What everyone at the table can see about this power, for a learning agent:
        (progress from 0 to 1, a racer it's attached to or None).
        """
        return 0.0, None

    def main_move_for(self, game, roll):
        """About how far this racer's main move goes on a roll, for rivals who can spoil it."""
        return roll

    def log_power(self, game, message):
        game.log.append(message)

    def activate_power(self, game, source_event, message):
        if not game.keep_log and not game.has_listeners(PowerActivatedEvent):
            return  # nobody is reading the log or waiting to react

        state = game.get_loop_state()

        key = (
            self.owner.identifier,
            type(self).__name__,
            type(source_event).__name__,
            state,
        )

        if key in game.seen_chain_states:
            game.log.append(
                f"Loop detected at {self.owner.name}'s {type(self).__name__}; ending repeated loop."
            )
            return

        game.seen_chain_states.add(key)

        game.log.append(message)

        game.emit(
            PowerActivatedEvent(
                owner=self.owner,
                power=self,
                source_event=source_event,
            )
        )


    def should_use_dicemonger_reroll(self, game, roll):
        spaces_left = game.track.length - self.owner.position

        # Keep a roll that wins.
        if roll == spaces_left:
            return False

        if game.would_power_activation_finish_dicemonger():
            return False

        if game.would_power_activation_finish_scoocher():
            return False

        # If exact finish is required, reroll overshoots.
        if game.exact_finish_required_for(self.owner) and roll > spaces_left:
            return True

        # Basic EV rule.
        return roll <= 3

    
class AlchemistPower(Power):
    def main_move_for(self, game, roll):
        return max(roll, 4) if roll != 3 else 3

    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main, priority=-10)

    def should_use_dicemonger_reroll(self, game, roll):
        # Alchemist likes 1 and 2 because they become 4.
        if game.would_power_activation_finish_dicemonger():
            return False
        if game.would_power_activation_finish_scoocher():
            return False
        return roll == 3

    def before_main(self, game, event):
        if self.inactive():
            return
        if event.racer.identifier != self.owner.identifier:
            return

        if event.distance in [1, 2]:
            if game.would_overshoot_with_stickler(self.owner, 4):
                return

            original_distance = event.distance
            event.distance = 4

            self.activate_power(
                game,
                event,
                f"{event.racer.name} uses Alchemist Power to change {original_distance} to 4."
            )

class BabaYagaPower(Power):
    def register(self, bus):
        bus.on(AfterMainEvent, self.after_main)

    def after_main(self, game, event):
        if self.inactive():
            return
        baba = self.owner

        if event.racer is baba:
            # Baba stopped on someone else's space
            for other in game.racers_at_position(baba.position, exclude=baba):
                if event.arrived_with(game, other):
                    continue
                game.trip_racer(other, source="Baba Yaga")
                #other.is_tripped = True
                self.activate_power(
                    game,
                    event,
                    f"{baba.name} trips {other.name} by stopping on their space."
                )
        else:
            # Someone else stopped on Baba's space
            if (event.racer.position == baba.position and not baba.finished and not baba.eliminated
                    and not event.arrived_with(game, baba)):
                game.trip_racer(event.racer, source="Baba Yaga")
                #event.racer.is_tripped = True
                self.activate_power(
                    game,
                    event,
                    f"{event.racer.name} trips by stopping on {baba.name}'s space."
                )

class BananaPower(Power):
    def register(self, bus):
        bus.on(AfterMainEvent, self.after_main)

    def after_main(self, game, event):
        if self.inactive():
            return
        if event.racer.identifier == self.owner.identifier:
            return

        if event.passed(game, self.owner):
            game.trip_racer(event.racer, source="Banana")
            #event.racer.is_tripped = True
            self.activate_power(
                game,
                event,
                f"{event.racer.name} trips after passing {self.owner.name}."
            )

class BlackHolePower(Power):
    def register(self, bus):
        bus.on(AfterMoveEvent, self.after_move, priority=-10)

    def after_move(self, game, event):
        if self.inactive():
            return
        black_hole = self.owner

        if black_hole.finished or black_hole.eliminated:
            return

        # Case 1: Black Hole moved.
        # Carry tripped racers that started on Black Hole's old space.
        if event.racer is black_hole:
            delta = event.end_position - event.start_position

            if delta == 0:
                return

            for other in game.racers:
                if other is black_hole or other.finished or other.eliminated or event.arrived_with(game, other):
                    continue

                if other.is_tripped and other.position == event.start_position:
                    old_position = other.position
                    other.position = max(0, other.position + delta)

                    self.activate_power(
                        game,
                        event,
                        f"{black_hole.name} carries tripped {other.name} from {old_position} to {other.position}."
                    )

            return

        # Case 2: Another racer ended movement near Black Hole.
        mover = event.racer

        if mover.finished or mover.eliminated or event.arrived_with(game, black_hole):
            return

        if abs(mover.position - black_hole.position) > 1:
            return

        # Huge Baby exception:
        # Huge Baby cannot share Black Hole's space.
        # If Huge Baby is within 1, Black Hole trips it but does not pull it.
        if mover in game.active_holders(HugeBabyPower):
            #mover.is_tripped = True
            game.trip_racer(mover, source="Black Hole")
            self.activate_power(
                game,
                event,
                f"{mover.name} is tripped by {black_hole.name}, but cannot be pulled onto {black_hole.name}'s space."
            )
            return

        old_position = mover.position
        mover.position = black_hole.position
        game.trip_racer(mover, source="Black Hole")
        ##mover.is_tripped = True

        self.activate_power(
            game,
            event,
            f"{mover.name} is pulled from {old_position} onto {black_hole.name}'s space and is tripped."
        )

class BlimpPower(Power):
    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main)

    def before_main(self, game, event):
        if self.inactive():
            return
        if event.racer.identifier != self.owner.identifier:
            return

        original_distance = event.distance
        # Before the halfway point (space 15 on a 30-space track).
        if self.owner.position < game.track.length / 2:
            event.distance += 3
            self.activate_power(
                game,
                event,
                f"{event.racer.name} uses Blimp Power to change {original_distance} to {event.distance}."
            )
        else:
            event.distance -= 1
            self.activate_power(
                game,
                event,
                f"{event.racer.name} uses Blimp Power to change {original_distance} to {event.distance}."
            )

class CentaurPower(Power):
    def register(self, bus):
        bus.on(AfterMainEvent, self.after_main)

    def after_main(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner:
            return

        for other in game.racers:
            if other is self.owner or other.finished or other.eliminated:
                continue

            if event.passed(game, other):
                old_position = other.position
                other.position = max(0, other.position - 2)

                self.activate_power(
                    game,
                    event,
                    f"{self.owner.name} hoofwhacks {other.name} from {old_position} to {other.position}."
                )

class CheerleaderPower(Power):
    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main)

    def before_main(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner:
            return

        last_place_racers = game.get_last_place_racers()

        if not last_place_racers:
            return

        if not game.decide(self.owner, "cheer", NO_YES, lambda: self.should_cheer(game, last_place_racers)):
            return

        for racer in last_place_racers:
            game.move_racer(racer, 2, source="power")

        self.activate_power(
            game,
            event,
            f"{self.owner.name} cheers for last place and moves 1."
        )

        game.move_racer(self.owner, 1, source="power")

    def should_cheer(self, game, last_place_racers):
        # only cheer others if they are not close to finishing
        if self.owner not in last_place_racers and any(
            r.position >= game.track.length - 3
            for r in last_place_racers
        ):
            return False

        if game.would_power_activation_finish_scoocher():
            return False

        return not game.would_overshoot_with_stickler(self.owner, 2)

class CoachPower(Power):
    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main)

    def before_main(self, game, event):
        if self.inactive():
            return
        if event.racer.position == self.owner.position:
            event.distance += 1
            self.activate_power(
                game,
                event,
                f"{event.racer.name} gains +1 from {self.owner.name}'s Coach Power."
            )

class CollectorPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.rolls_seen = set()
        self.can_move_this_turn = True

    def public_state(self):
        return len(self.rolls_seen) / 6, None

    def forget(self):
        self.can_move_this_turn = True

    def main_move_for(self, game, roll):
        return 0 if roll in self.rolls_seen else roll

    def register(self, bus):
        bus.on(BeforeRollEvent, self.before_roll)
        bus.on(RollEvent, self.after_roll)
        bus.on(BeforeMainEvent, self.before_main)
        bus.on(DicemongerRerollEvent, self.after_dicemonger_reroll)

    def after_dicemonger_reroll(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        self.collect_roll(game, event, event.new_value)

    def before_roll(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner or event.cancelled:
            return

        if len(self.rolls_seen) < 5:
            return

        distance = min(15, game.track.length - self.owner.position)

        event.cancelled = True
        event.forced_main_distance = distance

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Collector Power to move {distance} instead of rolling."
        )

    def should_use_dicemonger_reroll(self, game, roll):
        # Keep any new number, even if it is low.
        if roll not in self.rolls_seen:
            return False
        # Reroll duplicates because they give no movement.
        return True

    def after_roll(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner:
            return

        self.collect_roll(game, event, event.value)
        '''if event.value in self.rolls_seen:
            self.can_move_this_turn = False
            return

        self.rolls_seen.add(event.value)
        self.can_move_this_turn = True

        self.activate_power(
            game,
            event,
            f"{self.owner.name} collects a new roll: {event.value}."
        )'''

    def collect_roll(self, game, event, value):
        if value in self.rolls_seen:
            self.can_move_this_turn = False
            return

        self.rolls_seen.add(value)
        self.can_move_this_turn = True

        game.log.append(
            f"{self.owner.name} collects a new roll: {value}. Collected: {sorted(self.rolls_seen)}."
        )

    def before_main(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner:
            return

        if not self.can_move_this_turn:
            self.activate_power(
                game,
                event,
                f"{self.owner.name} has already rolled {event.distance} and does not move."
            )
            event.distance = 0

class CrossingGuardPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.crosswalk_position = None

    def register(self, bus):
        bus.on(BeforeRaceEvent, self.before_race)
        bus.on(EnterSpaceEvent, self.enter_space, priority=-20)

    def before_race(self, game, event):
        empty_spaces = [
            position for position in range(1, game.track.length)
            if not game.inspect_space(position).is_marked
        ]

        if not empty_spaces:
            return

        # Simple AI: three spaces before the finish (27 on a 30-space track),
        # or the nearest unmarked space before that.
        target = game.track.length - 3
        before_target = [position for position in empty_spaces if position <= target]
        self.crosswalk_position = max(before_target) if before_target else min(empty_spaces)

        game.log.append(f"{self.owner.name} marks space {self.crosswalk_position} as the Crosswalk.")

    def enter_space(self, game, event):
        if self.inactive():
            return

        if self.crosswalk_position is None:
            return

        if event.racer is self.owner:
            return

        if self.guard_is_near_crosswalk():
            return

        old_position = event.old_position
        new_position = event.new_position

        if event.move.direction <= 0:
            return

        if old_position < self.crosswalk_position <= new_position:
            event.new_position = self.crosswalk_position
            event.move.steps_remaining = 1

            self.activate_power(
                game,
                event,
                f"{self.owner.name}'s Crossing Guard Power stops {event.racer.name} at the Crosswalk."
            )

    def guard_is_near_crosswalk(self):
        return abs(self.owner.position - self.crosswalk_position) <= 1

class DaredevilPower(Power):
    def register(self, bus):
        bus.on(RollEvent, self.after_roll)

    def after_roll(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        total_bonus = 0
        previous_roll = event.value
        current_total = event.value
        will_trip = False

        while game.decide(
            self.owner, "roll again", NO_YES,
            lambda: not game.is_sabotaged(self.owner, event.dice)
            and self.should_roll_again(game, previous_roll, current_total), current_total
        ):
            new_roll = game.roll_die(self.owner)
            event.dice += (new_roll,)
            current_total += new_roll
            total_bonus += new_roll

            game.log.append(
                f"{self.owner.name} uses Daredevil Power and rolls {new_roll}."
            )

            if new_roll <= previous_roll:
                will_trip = True
                break

            previous_roll = new_roll

        if total_bonus == 0:
            return

        old_value = event.value
        event.value = current_total

        if will_trip:
            event.tripped = True

        self.activate_power(
            game,
            event,
            f"{self.owner.name}'s Daredevil Power changes {old_value} to {event.value}."
        )

        if will_trip:
            game.log.append(f"{self.owner.name} will trip after moving.")

    def should_roll_again(self, game, previous_roll, current_total):
        projected_position = self.owner.position + current_total
        if game.would_power_activation_finish_scoocher():
            return False

        spaces_left = game.track.length - projected_position

        rolls = game.possible_rolls(self.owner)
        if any(game.is_deadly(current_total + roll) for roll in rolls):
            return False
        if len(rolls) == 1:
            # The same again always trips, so only to finish.
            return spaces_left == rolls[0] or 0 < spaces_left < rolls[0] and not game.stickler_against(self.owner)

        if game.exact_finish_required_for(self.owner):
            return 1 <= spaces_left <= 6 and previous_roll < spaces_left

        if projected_position >= game.track.length - 3:
            return True

        return previous_roll < 5

class DicemongerPower(Power):
    def register(self, bus):
        bus.on(DicemongerRerollEvent, self.after_dicemonger_reroll)

    def after_dicemonger_reroll(self, game, event):
        if self.inactive():
            return

        if event.racer is self.owner or event.dicemonger is not self.owner:
            return

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Dicemonger Power because {event.racer.name} rerolled."
        )

        game.move_racer(self.owner, 1, source="power")

class DominoPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.toppling = False

    def register(self, bus):
        bus.on(TripEvent, self.trip)

    def trip(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner:
            return

        # Two Dominoes side by side would knock each other over forever.
        if self.toppling:
            event.cancelled = True
            return
        self.toppling = True

        takedown = False
        # spread left
        pos = self.owner.position - 1
        while game.is_space_occupied(pos):
            for racer in game.racers_at_position(pos):
                game.trip_racer(racer, source="Domino")
                game.log.append(f"{racer.name} is knocked over by {self.owner.name}.")
                takedown = True
            pos -= 1

        # spread right
        pos = self.owner.position + 1
        while game.is_space_occupied(pos):
            for racer in game.racers_at_position(pos):
                game.trip_racer(racer, source="Domino")
                game.log.append(f"{racer.name} is knocked over by {self.owner.name}.")
                takedown = True
            pos += 1

        self.toppling = False
        if takedown:
            event.cancelled = True
            self.activate_power(
                game,
                event,
                f"{self.owner.name} avoids a trip by taking nearby racers out."
            )

class DrafterPower(Power):
    def register(self, bus):
        bus.on(AfterMainEvent, self.after_main)

    def after_main(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner:
            return

        ahead = [
            racer.position
            for racer in game.racers
            if racer is not self.owner
               and not racer.finished
               and not racer.eliminated
               and racer.position > self.owner.position
        ]

        if not ahead:
            return

        next_ahead = min(ahead)

        empty_spaces = next_ahead - self.owner.position - 1

        if empty_spaces in [1, 2]:
            self.activate_power(
                game,
                event,
                f"{self.owner.name} uses Drafter Power to move {empty_spaces}."
            )

            game.move_racer(self.owner, empty_spaces, source="power")

class DuelistPower(Power):
    def register(self, bus):
        bus.on(StartTurnEvent, self.duel_if_sharing)
        bus.on(AfterMoveEvent, self.duel_if_sharing)

    def duel_if_sharing(self, game, event):
        if self.inactive():
            return

        opponents = game.racers_at_position(self.owner.position, exclude=self.owner)

        if not opponents:
            return

        if game.duels_this_chain >= game.max_duels_per_chain:
            game.log.append(f"{self.owner.name}'s duel chain stops after too many duels.")
            return

        opponent = game.decide(
            self.owner, "duel", [None] + opponents, lambda: self.choose_opponent(game, opponents)
        )
        if opponent is None:
            return

        game.duels_this_chain += 1
        self.duel(game, event, opponent)

    def choose_opponent(self, game, opponents):
        if game.would_overshoot_with_stickler(self.owner, 2):
            return None

        if game.would_power_activation_finish_scoocher():
            return None

        # If winning the duel is bad, don't do it
        landing_position = self.owner.position + 2
        info = game.inspect_space(landing_position, ignore_racer=self.owner)
        if info.has_trip or info.arrow_move < 0 or info.has_bomb:
            return None

        return game.rng.choice(opponents)

    def duel(self, game, source_event, opponent):
        duelist_roll = game.roll_die(self.owner)
        opponent_roll = game.roll_die(opponent)

        game.log.append(
            f"DUEL!! between {self.owner.name} and {opponent.name}: "
            f"{self.owner.name} rolls {duelist_roll}, {opponent.name} rolls {opponent_roll}."
        )

        if duelist_roll >= opponent_roll:
            winner = self.owner
        else:
            winner = opponent

        self.activate_power(
            game,
            source_event,
            f"{winner.name} wins the duel and moves 2."
        )

        game.move_racer(winner, 2, source="power")

class EvenStevenPower(Power):
    def main_move_for(self, game, roll):
        return roll + 4 if roll % 2 == 0 else 0

    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main, priority=-10)
        bus.on(RollEvent, self.after_roll)

    def after_roll(self, game, event):
        if self.inactive():
            return
        if event.racer is self.owner:
            return

        if event.value % 2 == 0 and event.racer.has_power(OddToddPower):
            self.activate_power(
                game,
                event,
                f"{self.owner.name} uses Even Steven Power to move on {event.racer.name}'s even roll."
            )
            game.move_racer(self.owner, event.value, source="power")

    def before_main(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner:
            return

        if event.distance % 2 == 0:
            old_distance = event.distance
            event.distance += 4

            self.activate_power(
                game,
                event,
                f"{self.owner.name} uses Even Steven Power to change {old_distance} to {event.distance}."
            )
        else:
            event.distance = 0

            self.activate_power(
                game,
                event,
                f"{self.owner.name} uses Even Steven Power and does not move on an odd roll."
            )

class FlipFlopPower(Power):
    def register(self, bus):
        bus.on(BeforeRollEvent, self.before_roll)

    def before_roll(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner or event.cancelled:
            return

        target = game.decide(
            self.owner, "swap", lambda: [None] + game.other_racers(self.owner), lambda: self.choose_swap(game)
        )
        if target is None:
            return

        event.cancelled = True
        old_position = target.position
        target.position = self.owner.position
        self.owner.position = old_position

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Flip Flop Power to switch with {target.name}."
        )

    def choose_swap(self, game):
        target = self.choose_target(game)
        if target is None or not self.should_use_flip(game, target):
            return None
        return target

    def should_use_flip(self, game, target):
        # Avoid activating if it lets Scoocher immediately win.
        if game.would_power_activation_finish_scoocher():
            return False
        # If a roll could win it for me, do that because switching will never win it for me
        if self.owner.position + 6 >= game.track.length:
            return False

        # I don't want to trip when I land
        info = game.inspect_space(target.position, ignore_racer=self.owner)
        if info.has_trip:
            return False

        if info.has_bomb:
            return False

        # if the leaders could win, I swap
        if target.position + 6 >= game.track.length:
            return True

        # if the leaders are less than 6 away, we may do better with a dice roll
        if target.position < self.owner.position + 6:
            return False

        return True

    def choose_target(self, game):
        candidates = game.get_leaders()
        if not candidates:
            return None

        # *** Could check to see if anyone is on a point space
        return game.rng.choice(candidates)

class GamblerPower(Power):
    MAX_SAVED = 5

    def __init__(self, owner):
        super().__init__(owner)
        self.saved_values = []
        self.scored_full_house = False
        self.scored_straight = False
        self.scored_five_kind = False

    def register(self, bus):
        bus.on(RollEvent, self.after_roll)

    def after_roll(self, game, event):
        if self.inactive():
            return

        # Only save other racers' rolls.
        if event.racer is self.owner:
            return

        if not event.value:
            return

        if not game.decide(self.owner, "save roll", NO_YES, lambda: self.should_save_roll(event.value), event.value):
            return

        self.save_roll(event.value)

        self.log_power(game,f"{self.owner.name} uses Gambler Power to save {event.value}. "
            f"Saved values: {self.saved_values}."
        )

        self.try_score_hand(game, event)

    def hand_potential_score(self, values):
        counts = Counter(values)
        unique_values = set(values)

        score = 0

        # Five of a Kind potential
        if not self.scored_five_kind:
            most_common_count = max(counts.values(), default=0)
            score += 100 * most_common_count

        # Straight potential
        if not self.scored_straight:
            best_straight_overlap = max(
                len(unique_values & {1, 2, 3, 4, 5}),
                len(unique_values & {2, 3, 4, 5, 6})
            )
            score += 40 * best_straight_overlap

        # Full House potential
        if not self.scored_full_house:
            count_values = sorted(counts.values(), reverse=True)
            if len(count_values) >= 2:
                score += 30 * min(count_values[0], 3)
                score += 20 * min(count_values[1], 2)
            elif len(count_values) == 1:
                score += 30 * min(count_values[0], 3)

        return score

    def should_save_roll(self, value):
        # Always save until full.
        if len(self.saved_values) < self.MAX_SAVED:
            return True

        # If full, replace a value only if the new value improves the hand.
        current_score = self.hand_potential_score(self.saved_values)

        best_replacement_score = current_score
        for i in range(len(self.saved_values)):
            test_values = self.saved_values.copy()
            test_values[i] = value
            best_replacement_score = max(
                best_replacement_score,
                self.hand_potential_score(test_values)
            )

        return best_replacement_score > current_score

    def save_roll(self, value):
        if len(self.saved_values) < self.MAX_SAVED:
            self.saved_values.append(value)
            return

        # Replace the value that gives the best resulting hand.
        best_values = self.saved_values
        best_score = self.hand_potential_score(self.saved_values)

        for i in range(len(self.saved_values)):
            test_values = self.saved_values.copy()
            test_values[i] = value
            test_score = self.hand_potential_score(test_values)

            if test_score > best_score:
                best_score = test_score
                best_values = test_values

        self.saved_values = best_values

    def try_score_hand(self, game, event):
        if len(self.saved_values) < 5:
            return

        hand_type, bonus = self.best_scoring_hand()

        if hand_type is None:
            return

        if game.would_power_activation_finish_scoocher():
            return

        self.activate_power(
            game,
            event,
            f"{self.owner.name} scores {hand_type} with Gambler Power and moves {bonus}."
        )

        self.saved_values.clear()

        game.move_racer(self.owner, bonus, source="power")

    def best_scoring_hand(self):
        values = self.saved_values

        if not self.scored_five_kind and self.is_five_of_kind(values):
            self.scored_five_kind = True
            return "Five of a Kind", 4

        if not self.scored_straight and self.is_straight(values):
            self.scored_straight = True
            return "Straight", 2

        if not self.scored_full_house and self.is_full_house(values):
            self.scored_full_house = True
            return "Full House", 1

        return None, 0

    '''def best_possible_score(self, values):
        score = 0

        if not self.scored_five_kind and self.is_five_of_kind(values):
            score = max(score, 4)

        if not self.scored_straight and self.is_straight(values):
            score = max(score, 2)

        if not self.scored_full_house and self.is_full_house(values):
            score = max(score, 1)

        return score'''

    def is_five_of_kind(self, values):
        return len(values) == 5 and len(set(values)) == 1

    def is_straight(self, values):
        return sorted(values) in ([1, 2, 3, 4, 5], [2, 3, 4, 5, 6])

    def is_full_house(self, values):
        counts = sorted(Counter(values).values())
        return counts == [2, 3]

class GeniusPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.prediction = None

    def forget(self):
        self.prediction = None

    def register(self, bus):
        bus.on(BeforeRollEvent, self.before_roll)
        bus.on(RollEvent, self.after_roll, priority=-40)

    def before_roll(self, game, event):
        if event.racer is not self.owner:
            return

        rolls = game.possible_rolls(self.owner)
        self.prediction = rolls[game.rng.randint(1, len(rolls)) - 1]

        game.log.append(
            f"{self.owner.name} predicts they will roll {self.prediction}."
        )

    def after_roll(self, game, event):
        if event.racer is not self.owner:
            return

        if self.prediction is None:
            return

        if event.value == self.prediction:
            self.activate_power(
                game,
                event,
                f"{self.owner.name} uses Genius Power correctly and will take the next turn."
            )
            game.next_racer_override = self.owner

        self.prediction = None

class GunkPower(Power):
    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main)

    def before_main(self, game, event):
        if self.inactive():
            return
        if event.racer is self.owner:
            return

        event.distance -= 1

        self.activate_power(
            game,
            event,
            f"{self.owner.name}'s Gunk Power reduces {event.racer.name}'s main move by 1."
        )

class HarePower(Power):
    def register(self, bus):
        bus.on(BeforeRollEvent, self.before_roll)
        bus.on(BeforeMainEvent, self.before_main)

    def before_roll(self, game, event):
        if self.inactive():
            return
        if event.racer.identifier == self.owner.identifier:
            leaders = game.get_leaders()
            if len(leaders) == 1:
                if leaders[0].identifier == self.owner.identifier:
                    event.cancelled = True
                    event.forced_main_distance = None
                    self.activate_power(
                        game,
                        event,
                        f"{event.racer.name} loses turn by Hare Power."
                    )

    def before_main(self, game, event: BeforeMainEvent):
        if self.inactive():
            return
        if event.racer.identifier == self.owner.identifier:
            original_distance = event.distance
            event.distance += 2

            self.activate_power(
                game,
                event,
                f"{event.racer.name} uses Hare Power to change {original_distance} to {event.distance}."
            )

class HecklerPower(Power):
    def register(self, bus):
        bus.on(EndTurnEvent, self.end_turn)

    def end_turn(self, game, event):
        if self.inactive():
            return
        if self.owner.finished or self.owner.eliminated:
            return

        if abs(event.end_position - event.start_position) <= 1:
            self.activate_power(
                game,
                event,
                f"{self.owner.name} uses Heckler Power because {event.racer.name} ended within 1 space of where they started."
            )
            game.move_racer(self.owner, 2, source="power")

class HighFivePower(Power):
    def register(self, bus):
        bus.on(AfterMoveEvent, self.after_move)

    def after_move(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner:
            return

        # Every multiple of 5 before the finish (5-25 on a 30-space track).
        position = self.owner.position
        if position <= 0 or position % 5 != 0 or position >= game.track.length:
            return

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses High Five Power and will take the next turn."
        )

        game.next_racer_override = self.owner

class HugeBabyPower(Power):
    def register(self, bus):
        bus.on(AfterMoveEvent, self.after_move, priority=-30)

    def after_move(self, game, event):
        if self.inactive():
            return
        baby = self.owner

        if baby.finished or baby.eliminated:
            return

        # Case 1: another racer stopped on Huge Baby
        if event.racer is not baby:
            if event.racer.position == baby.position and not event.arrived_with(game, baby):
                old_position = event.racer.position
                event.racer.position = max(0, baby.position - 1)

                self.activate_power(
                    game,
                    event,
                    f"{event.racer.name} cannot stop on {baby.name}'s space and is put from {old_position} to {event.racer.position}."
                )
            return

        # Case 2: Huge Baby stopped on other racers
        for other in game.racers:
            if other is baby or other.finished or other.eliminated or event.arrived_with(game, other):
                continue

            if other.position == baby.position:
                old_position = other.position
                other.position = max(0, baby.position - 1)

                self.activate_power(
                    game,
                    event,
                    f"{other.name} cannot be on {baby.name}'s space and is put from {old_position} to {other.position}."
                )

class HypnotistPower(Power):
    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main, priority=-10)

    def before_main(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        target = game.decide(
            self.owner, "hypnotize", lambda: [None] + game.other_racers(self.owner), lambda: self.choose_target(game)
        )
        if target is None:
            return

        old_position = target.position
        target.position = self.owner.position

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Hypnotist Power to warp {target.name} "
            f"from {old_position} to {self.owner.position}."
        )

    def choose_target(self, game):
        # Don't give away points with the warp
        info = game.inspect_space(self.owner.position, ignore_racer=self.owner)
        if info.points > 0:
            return None

        candidates = [
            racer for racer in game.racers
            if racer is not self.owner
            and not racer.finished
            and not racer.eliminated
            and racer.position > self.owner.position
        ]

        if not candidates:
            return None

        # Avoid activating if it lets Scoocher immediately win.
        if game.would_power_activation_finish_scoocher():
            return None

        # 1. Scoocher / Romantic ahead of me
        priority_targets = [
            racer for racer in candidates
            if racer.has_power(ScoocherPower)
               or racer.has_power(RomanticPower)
        ]

        if priority_targets:
            return max(priority_targets, key=lambda r: r.position)

        # 2. Pull the furthest-ahead racer
        return max(candidates, key=lambda r: r.position)

class InchwormPower(Power):
    def register(self, bus):
        bus.on(RollEvent, self.after_roll, priority=10)

    def after_roll(self, game, event):
        if self.inactive():
            return
        if event.racer is self.owner:
            return

        for _ in range(event.times_rolled(1)):
            event.main_move_cancelled = True

            self.activate_power(
                game,
                event,
                f"{self.owner.name} uses Inchworm Power. {event.racer.name}'s main move is skipped."
            )

            game.move_racer(self.owner, 1, source="power")

class LackeyPower(Power):
    def register(self, bus):
        bus.on(RollEvent, self.after_roll)

    def after_roll(self, game, event):
        if self.inactive():
            return
        if event.racer is self.owner:
            return

        for _ in range(event.times_rolled(6)):
            self.activate_power(
                game,
                event,
                f"{self.owner.name} uses Lackey Power because {event.racer.name} rolled a 6."
            )
            game.move_racer(self.owner, 2, source="power")

class LeaptoadPower(Power):
    def register(self, bus):
        bus.on(EnterSpaceEvent, self.enter_space)

    def enter_space(self, game, event):
        if self.inactive():
            return
        if event.racer.identifier != self.owner.identifier:
            return

        if not event.occupied:
            return

        skipped_positions = []
        next_position = event.new_position

        while game.is_space_occupied(next_position, ignore_racer=event.racer):
            skipped_positions.append(next_position)
            next_position += 1

        event.new_position = next_position

        for skipped_position in skipped_positions:
            self.activate_power(
                game,
                event,
                f"{event.racer.name} uses Leaptoad Power to skip occupied space {skipped_position}."
            )

class LegsPower(Power):
    def register(self, bus):
        bus.on(BeforeRollEvent, self.before_roll)

    def before_roll(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner or event.cancelled:
            return

        if not game.decide(self.owner, "skip roll", NO_YES, lambda: self.should_use_legs(game), 5):
            return

        distance = 5

        event.cancelled = True
        event.forced_main_distance = distance

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Legs Power to move {distance} instead of rolling."
        )

    def should_use_legs(self, game):
        if game.would_overshoot_with_stickler(self.owner, 5) or game.is_deadly(5):
            return False

        finish = game.track.length

        # Always use it if it wins.
        if self.owner.position + 5 >= finish:
            return True

        # Don't activate if it lets Scoocher immediately finish.
        if game.would_power_activation_finish_scoocher():
            return False

        # If the 5th space is bad, don't do it
        landing_position = self.owner.position + 5

        info = game.inspect_space(landing_position, ignore_racer=self.owner)
        if info.has_trip:
            return False
        if info.arrow_move < 0:
            return False
        if info.has_bomb:
            return False

        return True

class LovableLoserPower(Power):
    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main)

    def before_main(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        if not self.is_alone_in_last_place(game):
            return

        self.owner.points += 1

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Lovable Loser Power and gains 1 point chip."
        )

    def is_alone_in_last_place(self, game):
        active = [
            racer for racer in game.get_active_racers()
            if not racer.finished
            and not racer.eliminated
        ]

        if not active:
            return False

        last_position = min(racer.position for racer in active)

        racers_in_last = [
            racer for racer in active
            if racer.position == last_position
        ]

        return len(racers_in_last) == 1 and racers_in_last[0] is self.owner

class MadBomberPower(Power):
    NUM_BOMBS = 3

    def register(self, bus):
        bus.on(BeforeRaceEvent, self.before_race)
        bus.on(BeforeMainEvent, self.before_main, priority=-20)
        bus.on(LandOnSpaceEvent, self.land_on_space, priority=-30)

    def before_race(self, game, event):
        #empty_spaces = [
        #    position for position in range(1, game.track.length)
        #    if not game.inspect_space(position).occupied
        #    and position not in game.bombs
        #]

        #if not empty_spaces:
        #    return

        #chosen_spaces = sorted(empty_spaces, reverse=True)[:self.NUM_BOMBS]
        chosen_spaces = self.starting_bomb_spaces(game)

        for position in chosen_spaces:
            game.bombs[position] = self.owner

        game.log.append(
            f"{self.owner.name} places bombs on spaces {chosen_spaces}."
        )

    def starting_bomb_spaces(self, game):
        # The same spots on any track: 8, 20 and 29 on a 30-space track, scaled to
        # the track's length, each moved to the nearest free unmarked space.
        length = game.track.length
        targets = [round(length * 8 / 30), round(length * 20 / 30), length - 1]
        chosen = []
        for target in targets:
            free = [position for position in range(1, length) if position not in chosen]
            unmarked = [position for position in free if not game.inspect_space(position).is_marked]
            chosen.append(min(unmarked or free, key=lambda position: (abs(position - target), -position)))
        return chosen

    def before_main(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        if self.owner.position < 3:
            return

        if self.owner.position in game.bombs:
            return

        old_space = game.decide(
            self.owner, "move bomb", lambda: [None] + sorted(self.get_my_bomb_spaces(game)),
            lambda: self.choose_bomb_move(game)
        )
        if old_space is None:
            return

        del game.bombs[old_space]
        game.bombs[self.owner.position] = self.owner

        self.activate_power(
            game,
            event,
            f"{self.owner.name} moves a bomb from space {old_space} to their space {self.owner.position}."
        )

    def land_on_space(self, game, event):
        if self.inactive():
            return

        bomb_owner = game.bombs.get(event.position)

        if bomb_owner is not self.owner:
            return

        del game.bombs[event.position]
        event.cancelled = True

        self.activate_power(
            game,
            event,
            f"{event.racer.name} lands on {self.owner.name}'s bomb at space {event.position} and moves back 3."
        )

        game.move_racer(event.racer, -3, source="power")

        # Reward the Mad Bomber.
        game.move_racer(self.owner, 2, source="power")

        game.log.append(
            f"{self.owner.name} advances 2 spaces because a bomb exploded."
        )

    def choose_bomb_move(self, game):
        old_space = self.choose_bomb_to_move(game)
        if old_space is None or not self.should_move_bomb_to_self(game, old_space):
            return None
        return old_space

    def choose_bomb_to_move(self, game):
        bomb_spaces = self.get_my_bomb_spaces(game)

        risky_bombs = [
            space for space in bomb_spaces
            if 1 <= space - self.owner.position <= 6
        ]

        if risky_bombs:
            return min(risky_bombs)

        if not bomb_spaces:
            return None

        return min(bomb_spaces)

    def should_move_bomb_to_self(self, game, old_space):
        if game.would_power_activation_finish_scoocher():
            return False

        # Defensive: move a bomb I might hit this turn.
        if 1 <= old_space - self.owner.position <= 6:
            return True

        old_behind = len(game.get_racers_behind_position(old_space))
        new_behind = len(game.get_racers_behind_position(self.owner.position))

        return new_behind > old_behind

    def get_my_bomb_spaces(self, game):
        return [
            position for position, owner in game.bombs.items()
            if owner is self.owner
        ]

class MagicianPower(Power):
    def register(self, bus):
        bus.on(RollEvent, self.after_roll)

    def should_use_dicemonger_reroll(self, game, roll):
        # Magician already has better rerolls, so probably avoid Dicemonger.
        return False

    def after_roll(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        original_roll = event.value
        current_roll = event.value
        rerolls_used = 0

        while rerolls_used < 2 and game.decide(
            self.owner, "reroll", NO_YES,
            lambda: self.should_reroll(game, current_roll, rerolls_used), current_roll
        ):
            rerolls_used += 1
            current_roll = game.roll_die(self.owner)
            event.dice = (current_roll,)

            game.log.append(
                f"{self.owner.name} uses Magician Power to reroll and gets {current_roll}."
            )

        if current_roll == original_roll:
            return

        event.value = current_roll

        self.activate_power(
            game,
            event,
            f"{self.owner.name}'s Magician Power changes {original_roll} to {current_roll}."
        )

    def should_reroll(self, game, current_roll, rerolls_used):
        if game.is_deadly(current_roll):
            return True
        if rerolls_used and game.is_deadly(6):
            return False  # nothing could undo a 6 now

        spaces_left = game.track.length - self.owner.position

        # If this roll finishes, keep it.
        if current_roll >= spaces_left:
            if not game.exact_finish_required_for(self.owner):
                return False

            if current_roll == spaces_left:
                return False

        # With Stickler/exact-finish, avoid keeping an overshoot.
        if game.exact_finish_required_for(self.owner):
            if current_roll > spaces_left:
                return True

        # First roll: reroll 1-4.
        if rerolls_used == 0:
            return current_roll <= 4

        # Second roll: reroll 1-3.
        if rerolls_used == 1:
            return current_roll <= 3

        return False

class MOUTHPower(Power):
    def register(self, bus):
        bus.on(AfterMoveEvent, self.after_move, priority=-20 )

    def after_move(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner:
            return

        if self.owner.finished or self.owner.eliminated:
            return

        others_on_space = [
            racer for racer in game.racers
            if racer is not self.owner
               and not racer.finished
               and not racer.eliminated
               and not event.arrived_with(game, racer)
               and racer.position == self.owner.position
        ]

        if len(others_on_space) != 1:
            return

        victim = others_on_space[0]
        victim.eliminated = True

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses M.O.U.T.H. Power and eliminates {victim.name} from the race."
        )

class OddballPower(Power):
    def main_move_for(self, game, roll):
        return roll + 2 if roll % 2 == 1 else roll

    def register(self, bus):
        bus.on(RollEvent, self.after_roll)

    def after_roll(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        if event.value % 2 == 0:
            return

        original = event.value
        event.value += 2

        self.activate_power(
            game,
            event,
            f"{self.owner.name}'s Oddball Power changes {original} to {event.value}."
        )

    def should_use_dicemonger_reroll(self, game, roll):
        modified_roll = roll + 2 if roll % 2 == 1 else roll

        spaces_left = game.track.length - self.owner.position

        if game.would_power_activation_finish_dicemonger():
            return False

        if game.would_power_activation_finish_scoocher():
            return False

        if modified_roll == spaces_left:
            return False

        if game.exact_finish_required_for(self.owner):
            if modified_roll > spaces_left:
                return True

        return modified_roll <= 4

class OddToddPower(Power):
    def main_move_for(self, game, roll):
        return 2 * roll + 1 if roll % 2 == 1 else 0

    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main, priority=-10)
        bus.on(RollEvent, self.after_roll)

    def after_roll(self, game, event):
        if self.inactive():
            return
        if event.racer is self.owner:
            return

        if event.value % 2 == 1 and event.racer.has_power(EvenStevenPower):
            distance = 2 * event.value + 1

            self.activate_power(
                game,
                event,
                f"{self.owner.name} uses Odd Todd Power to move on {event.racer.name}'s odd roll."
            )
            game.move_racer(self.owner, distance, source="power")

    def before_main(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner:
            return

        if event.distance % 2 == 1:
            old_distance = event.distance
            event.distance = 2 * event.distance + 1

            self.activate_power(
                game,
                event,
                f"{self.owner.name} uses Odd Todd Power to change {old_distance} to {event.distance}."
            )
        else:
            event.distance = 0

            self.activate_power(
                game,
                event,
                f"{self.owner.name} uses Odd Todd Power and does not move on an even roll."
            )

class PartyAnimalPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.pulled_this_turn = False

    def register(self, bus):
        bus.on(BeforeRollEvent, self.before_roll)
        bus.on(BeforeMainEvent, self.before_main)

    def before_roll(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner:
            return

        self.pulled_this_turn = False
        party_position = self.owner.position

        for other in game.racers:
            if other is self.owner or other.finished or other.eliminated:
                continue

            old_position = other.position

            if other.position < party_position:
                other.position += 1
            elif other.position > party_position:
                other.position -= 1

            if other.position != old_position:
                self.pulled_this_turn = True
                game.log.append(
                    f"{other.name} is pulled by {self.owner.name}'s Party Animal Power from {old_position} to {other.position}."
                )

        if self.pulled_this_turn:
            self.activate_power(
                game,
                event,
                f"{self.owner.name} uses Party Animal Power to pull racers closer."
            )

    def before_main(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner:
            return

        if getattr(event, "main_move_cancelled", False):
            return

        bonus = sum(
            1
            for other in game.racers
            if other is not self.owner
            and not other.finished
            and not other.eliminated
            and other.position == self.owner.position
        )

        if bonus <= 0:
            return

        old_distance = event.distance
        event.distance += bonus

        self.activate_power(
            game,
            event,
            f"{self.owner.name} gains +{bonus} to the main move from racers on its space."
        )

class PendulumPower(Power):
    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main)

    def before_main(self, game, event):
        if self.inactive():
            return
        if event.racer is not self.owner:
            return

        ahead = 0
        behind = 0

        for racer in game.racers:
            if racer is self.owner:
                continue

            if racer.position > self.owner.position:
                ahead += 1
            elif racer.position < self.owner.position:
                behind += 1

        # modifier = (ahead // 2 - behind // 2)  # original power
        # modifier = (ahead - behind // 2) // 2  #less generous correction
        modifier = (ahead // 2 - behind // 4) #more generous correction

        if modifier == 0:
            return

        old_distance = event.distance
        event.distance += modifier

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Pendulum Power to change {old_distance} to {event.distance}."
        )

class PowerlessPower(Power):
    def register(self, bus):
        pass

class RocketScientistPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.using_power_this_turn = False

    def forget(self):
        self.using_power_this_turn = False

    def register(self, bus):
        bus.on(RollEvent, self.after_roll)
        bus.on(AfterMainEvent, self.after_main, always=True)  # once it has doubled, the trip is due

    def after_roll(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        if not game.decide(
            self.owner, "double", NO_YES,
            lambda: not game.is_sabotaged(self.owner, event.dice) and self.should_use_power(game, event.value),
            event.value
        ):
            self.using_power_this_turn = False
            return

        old_value = event.value
        event.value = 2 * old_value
        self.using_power_this_turn = True

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Rocket Scientist Power to change {old_value} to {event.value} and will trip."
        )

    def after_main(self, game, event):
        if event.racer is not self.owner:
            return

        if not self.using_power_this_turn:
            return

        self.using_power_this_turn = False
        game.trip_racer(self.owner, source="RocketScientistPower")

    def should_use_power(self, game, roll):
        finish = game.track.length

        if game.would_overshoot_with_stickler(self.owner, 2 * roll) or game.is_deadly(2 * roll):
            return

        landing_position = self.owner.position + 2 * roll
        if landing_position >= finish:
            return True

        if game.would_power_activation_finish_scoocher():
            return False

        # If the landing_position is bad, don't do it
        info = game.inspect_space(landing_position, ignore_racer=self.owner)
        if info.has_trip:
            return False
        if info.arrow_move < 0:
            return False
        if info.has_bomb:
            return False

        return roll >= 4

class RomanticPower(Power):
    def register(self, bus):
        bus.on(AfterMoveEvent, self.after_move, priority=-5)

    def after_move(self, game, event):
        if self.inactive():
            return
        if self.owner.finished or self.owner.eliminated:
            return

        racers_on_space = [
            racer for racer in game.racers_at_position(event.racer.position, exclude=event.racer)
            if not event.arrived_with(game, racer)
        ]

        if len(racers_on_space) != 1:
            return

        state = (
            self.owner.position,
            tuple(
                (r.identifier, r.position, r.is_tripped, r.finished, r.eliminated)
                for r in game.racers
            )
        )

        if state in game.romantic_seen_states:
            game.log.append("Romantic loop detected; stopping Romantic chain.")
            return

        game.romantic_seen_states.add(state)

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Romantic Power because {event.racer.name} stopped with exactly one other racer."
        )

        game.move_racer(self.owner, 2, source="power")

class RubberBandPower(Power):
    MIN_GAIN = 4

    def register(self, bus):
        bus.on(BeforeRollEvent, self.before_roll)

    def before_roll(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner or event.cancelled:
            return

        ahead = [r.position for r in game.get_active_racers() if r.position > self.owner.position]
        target_position = min(ahead, default=0) - 1

        if target_position <= self.owner.position:
            return

        if not game.decide(
            self.owner, "snap", NO_YES, lambda: self.should_snap(game), target_position - self.owner.position
        ):
            return

        old_position = self.owner.position
        self.owner.position = target_position
        event.cancelled = True

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Rubber Band Power to snap from {old_position} to {target_position}."
        )

    def should_snap(self, game):
        return self.choose_target_position(game) is not None and not game.would_power_activation_finish_scoocher()

    def choose_target_position(self, game):
        finish = game.track.length

        # If a normal roll could win, roll instead.
        if finish - self.owner.position <= 6:
            return None

        racers_ahead = [
            racer for racer in game.get_active_racers()
            if racer is not self.owner
            and racer.position > self.owner.position
        ]

        if not racers_ahead:
            return None

        nearest_ahead = min(racers_ahead, key=lambda r: r.position)

        target_position = nearest_ahead.position - 1

        if target_position <= self.owner.position:
            return None

        if target_position - self.owner.position < self.MIN_GAIN:
            return None

        info = game.inspect_space(target_position, ignore_racer=self.owner)

        if info.has_trip:
            return None
        if info.arrow_move < 0:
            return None
        if info.has_bomb:
            return None

        return target_position

class ScoocherPower(Power):
    def register(self, bus):
        bus.on(PowerActivatedEvent, self.power_activated)
        #bus.on(MovePreventedEvent, self.after_prevented_move)

    def after_prevented_move(self, game, event):
        if event.reason != "stickler":
            return
        if self.inactive():
            return

        self.log_power(
            game,
            f"{self.owner.name} uses Scoocher Power because Stickler stopped a move."
        )
        game.move_racer(self.owner, 1, source="power")


    def power_activated(self, game, event):
        #print("Scoocher heard:", event.owner.name, type(event.power).__name__)
        if self.inactive():
            return
        if event.owner is self.owner:
            return

        if self.owner.finished or self.owner.eliminated:
            return

        self.log_power(
            game,
            f"{self.owner.name} uses Scoocher Power because {event.owner.name}'s power happened."
        )
        game.move_racer(self.owner, 1, source="power")

class ScoocherPowerWeakened(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.used_this_turn = False

    def register(self, bus):
        bus.on(StartTurnEvent, self.start_turn)
        bus.on(PowerActivatedEvent, self.power_activated)

    def start_turn(self, game, event):
        if self.inactive():
            return
        self.used_this_turn = False

    def power_activated(self, game, event):
        if self.inactive():
            return
        if self.used_this_turn:
            return

        if event.owner is self.owner:
            return

        self.used_this_turn = True
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Scoocher Power because {event.owner.name}'s power happened."
        )
        game.move_racer(self.owner, 1, source="power")

class SisyphusPower(Power):
    STARTING_POINTS = 4

    def main_move_for(self, game, roll):
        return -self.owner.position if roll == 6 else roll

    def register(self, bus):
        bus.on(BeforeRaceEvent, self.before_race)
        bus.on(RollEvent, self.after_roll)

    def before_race(self, game, event):
        if self.inactive():
            return

        self.owner.points += self.STARTING_POINTS

        game.log.append(f"{self.owner.name} uses Sisyphus Power and starts with {self.STARTING_POINTS} point chips.")

    def after_roll(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        if event.value != 6:
            return

        old_position = self.owner.position
        self.owner.position = 0
        event.main_move_cancelled = True

        if self.owner.points > 0:
            self.owner.points -= 1

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Sisyphus Power after rolling a 6, warps from {old_position} to Start, "
            f"loses 1 point chip, and skips their main move."
        )

class SixSevenPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.turns_taken = 0

    def public_state(self):
        return min(self.turns_taken / 6, 1.0), None

    def register(self, bus):
        bus.on(BeforeRollEvent, self.before_roll)
        bus.on(AfterMainEvent, self.after_turn, always=True)  # just counting

    def should_use_dicemonger_reroll(self, game, roll):
        if game. would_power_activation_finish_dicemonger():
            return False
        if game.would_power_activation_finish_scoocher():
            return False
        if self.turns_taken >= 6:
            return roll < 6
        return roll <= 3


    def after_turn(self, game, event):
        if event.racer is self.owner:
            self.turns_taken += 1

    def before_roll(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner or event.cancelled:
            return

        if self.turns_taken < 6:
            return

        if not game.decide(self.owner, "skip roll", NO_YES, lambda: self.should_use_power(game), 6):
            return

        event.cancelled = True

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Six Seven Power to move 6."
        )

        game.move_racer(self.owner, 6, source="power")

    def should_use_power(self, game):
        finish_distance = game.track.length - self.owner.position

        # If 6 finishes, take it.
        if finish_distance <= 6:
            return True

        info = game.inspect_space(
            self.owner.position + 6,
            ignore_racer=self.owner
        )

        # Avoid obvious disasters.
        if info.has_trip:
            return False
        if info.arrow_move < 0:
            return False
        if info.has_bomb:
            return False

        # Otherwise a guaranteed 6 beats rolling.
        return True

class SkipperPower(Power):
    def register(self, bus):
        bus.on(RollEvent, self.after_roll, priority=-30)

    def after_roll(self, game, event):
        if self.inactive():
            return
        if not event.times_rolled(1):
            return

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Skipper Power and will go next."
        )

        game.next_racer_override = self.owner

class SticklerPower(Power):
    def register(self, bus):
        pass

class SuckerfishPower(Power):
    MIN_RIDE_DISTANCE = 4

    def register(self, bus):
        bus.on(AfterMoveEvent, self.after_move)

    def after_move(self, game, event):
        if self.inactive():
            return

        if event.racer is self.owner or event.arrived_with(game, self.owner):
            return

        # Suckerfish must have started on the mover's space.
        if self.owner.position != event.start_position:
            return

        distance = event.end_position - event.start_position

        # Don't ride backward.
        if distance <= 0:
            return

        if not game.decide(self.owner, "ride", NO_YES, lambda: self.should_take_ride(game, event, distance), distance):
            return

        old_position = self.owner.position
        self.owner.position = event.end_position

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Suckerfish Power to ride with {event.racer.name} from {old_position} to {self.owner.position}."
        )

        game.mark_finished_if_needed(self.owner)

    def should_take_ride(self, game, event, distance):
        destination = event.end_position

        #Don't overshoot with stickler
        if game.would_overshoot_with_stickler(self.owner, distance):
            return False

        # Don't let Scoocher win
        if game.would_power_activation_finish_scoocher():
            return False

        # Finish the race if possible
        if destination >= game.track.length:
            return True

        # Don't ride with a BabaYaga. It will trip you.
        if event.racer.has_power(BabaYagaPower):
            return False

        info = game.inspect_space(destination, ignore_racer=self.owner)

        # Avoid obvious bad landings.
        if info.has_trip:
            return False
        if info.arrow_move < 0:
            return False
        if info.has_bomb:
            return False

        # Take strong rides.
        if distance >= self.MIN_RIDE_DISTANCE:
            return True

        # If no one else on my current space will move before me, take the small ride.
        if not self.better_ride_likely_before_my_turn(game):
            return True

        return False

    def better_ride_likely_before_my_turn(self, game):
        for racer in game.racers_before(self.owner):
            if racer is self.owner:
                continue

            if racer.finished or racer.eliminated:
                continue

            if racer.position == self.owner.position:
                return True

        return False

class ThirdWheelPower(Power):
    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main, priority=-20)

    def before_main(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        target = game.decide(
            self.owner, "join pair", lambda: [None] + self.pair_spaces(game), lambda: self.choose_target_space(game)
        )
        if target is None:
            return

        old_position = self.owner.position
        info = game.inspect_space(target, ignore_racer=self.owner)

        self.owner.position = target

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Third Wheel Power to warp from space {old_position} "
            f"to space {target} with {info.racers[0].name} and {info.racers[1].name}."
        )

    def pair_spaces(self, game):
        """Every space holding exactly two other racers."""
        spots = Counter(racer.position for racer in game.other_racers(self.owner))
        return sorted(spot for spot, count in spots.items() if count == 2 and spot != self.owner.position)

    def choose_target_space(self, game):
        if game.would_power_activation_finish_scoocher():
            return None

        candidates = []

        for position in range(self.owner.position + 1, game.track.length):
            info = game.inspect_space(position, ignore_racer=self.owner)

            if len(info.racers) != 2:
                continue

            if info.has_trip:
                continue
            if info.arrow_move < 0:
                continue
            if info.has_bomb:
                continue

            candidates.append(position)

        if not candidates:
            return None

        return max(candidates)

class TrackerPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.previous_roll = None
        self.previous_racer = None

    def register(self, bus):
        bus.on(RollEvent, self.after_roll, always=True)  # everyone saw the roll
        bus.on(BeforeRollEvent, self.before_roll)

    def after_roll(self, game, event):
        if self.inactive():
            return

        if event.racer is self.owner:
            return

        if not event.value:
            return

        self.previous_roll = event.value
        self.previous_racer = event.racer

    def before_roll(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner or event.cancelled:
            return

        if self.previous_roll is None:
            return

        if not game.decide(
            self.owner, "skip roll", NO_YES,
            lambda: self.should_use_tracker(game, self.previous_roll), self.previous_roll
        ):
            return

        event.cancelled = True
        event.forced_main_distance = self.previous_roll

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Tracker Power to move {self.previous_roll}, matching {self.previous_racer.name}'s roll."
        )

    def should_use_tracker(self, game, distance):
        if game.is_deadly(distance):
            return False

        if game.would_power_activation_finish_scoocher():
            return False

        if game.exact_finish_required_for(self.owner):
            if self.owner.position + distance > game.track.length:
                return False

        if self.owner.position + distance >= game.track.length:
                return True

        # If the landing_position is bad, don't do it
        info = game.inspect_space(self.owner.position + distance, ignore_racer=self.owner)
        if info.has_trip:
            return False
        if info.arrow_move < 0:
            return False
        if info.has_bomb:
            return False

        return distance >= 4

class TrafficCopPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.last_main_roll = None

    def forget(self):
        self.last_main_roll = None

    def register(self, bus):
        bus.on(RollEvent, self.after_roll)
        bus.on(AfterMainEvent, self.after_main)

    def after_roll(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        self.last_main_roll = event.value

    def after_main(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        if self.last_main_roll is None:
            return

        points = 7 - self.last_main_roll
        self.last_main_roll = None

        if points <= 0:
            return

        planned_moves = self.plan_moves(game, points)

        if not planned_moves:
            return

        parts = []

        for entry in planned_moves.values():
            racer = entry["racer"]
            steps = entry["steps"]

            if steps == 0:
                continue

            direction_text = "forward" if steps > 0 else "back"
            parts.append(f"{racer.name} {direction_text} {abs(steps)}")

        if not parts:
            return

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Traffic Cop Power to move "
            + ", ".join(parts)
            + "."
        )

        for entry in planned_moves.values():
            racer = entry["racer"]
            steps = entry["steps"]

            if steps:
                game.move_racer(racer, steps, source="power")

    def plan_moves(self, game, points):
        planned_moves = {}

        for left in range(points, 0, -1):
            action = game.decide(
                self.owner, "direct traffic", lambda: [None] + self.one_step_actions(game, planned_moves),
                lambda: self.choose_best_one_step_action(game, planned_moves), left
            )

            if action is None:
                break

            target, direction = action
            rid = target.identifier

            if rid not in planned_moves:
                planned_moves[rid] = {
                    "racer": target,
                    "steps": 0
                }

            planned_moves[rid]["steps"] += direction

        return planned_moves

    def one_step_actions(self, game, planned_moves):
        """Every (racer, 1 or -1) that can still be added to the plan."""
        actions = []
        for racer in game.other_racers(self.owner):
            steps = planned_moves.get(racer.identifier, {}).get("steps", 0)
            actions.append((racer, 1))
            if racer.position + steps > 0:
                actions.append((racer, -1))
        return actions

    def choose_best_one_step_action(self, game, planned_moves):
        if game.would_power_activation_finish_scoocher():
            return None

        best_action = None
        best_score = 0

        for racer in game.get_active_racers():
            if racer is self.owner:
                continue

            # Forward action
            forward_score = self.score_one_step_action(
                game,
                racer,
                direction=1,
                planned_moves=planned_moves
            )

            if forward_score > best_score:
                best_score = forward_score
                best_action = (racer, 1)

            # Backward action
            backward_score = self.score_one_step_action(
                game,
                racer,
                direction=-1,
                planned_moves=planned_moves
            )

            if backward_score > best_score:
                best_score = backward_score
                best_action = (racer, -1)

        return best_action

    def score_one_step_action(self, game, racer, direction, planned_moves):
        current_offset = (
            planned_moves.get(racer.identifier, {})
            .get("steps", 0)
        )
        current_position = racer.position + current_offset
        new_position = current_position + direction

        if new_position < 0:
            return -9999

        if game.exact_finish_required_for(racer) and new_position > game.track.length:
            return -9999

        info = game.inspect_space(new_position, ignore_racer=racer)

        score = 0

        # Avoid helping another racer finish.
        if new_position >= game.track.length:
            if direction > 0:
                return -9999

        # Strongly move immediate threats backward.
        if direction < 0:
            spaces_left = game.track.length - current_position

            if 1 <= spaces_left <= 6:
                score += 100

            if game.has_danger_power(racer):
                score += 60

            if racer in game.get_leaders():
                score += 40

            score += max(0, current_position - self.owner.position)

        # Only move racers forward for specific tactical reasons.
        if direction > 0:
            if info.has_trip:
                score += 80

            if info.has_bomb:
                score += 60

            if info.arrow_move < 0:
                score += 60

            # Push far-behind racers forward a little to compress the field.
            if current_position < self.owner.position - 8:
                score += 10

            # Do not generally help leaders forward.
            if current_position >= self.owner.position:
                score -= 50

        # Avoid moving onto beneficial spaces.
        if info.arrow_move > 0:
            score -= 50

        # Avoid creating Huge Baby conflicts unless you want chaos.
        if any(r.has_power(HugeBabyPower) for r in info.racers):
            score -= 40

        return score

class TripleJumpPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.resolving_triple_jump = False

    def register(self, bus):
        bus.on(TripEvent, self.after_trip)

    def after_trip(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        if self.resolving_triple_jump:
            return

        self.resolving_triple_jump = True

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Triple Jump Power and moves 3 more spaces."
        )

        game.move_racer(self.owner, 3, source="triple_jump")

        self.resolving_triple_jump = False

class UnderdogPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.my_last_roll = None
        self.waiting_for_next_roll = False

    def forget(self):
        self.waiting_for_next_roll = False

    def register(self, bus):
        bus.on(FinalRollEvent, self.after_final_roll)

    def after_final_roll(self, game, event):
        if self.inactive():
            return

        if event.racer is self.owner:
            self.my_last_roll = event.value
            self.waiting_for_next_roll = True
            return

        if not self.waiting_for_next_roll:
            return

        self.waiting_for_next_roll = False

        if event.value > self.my_last_roll:
            self.activate_power(
                game,
                event,
                f"{self.owner.name} uses Underdog Power because {event.racer.name} rolled higher than {self.my_last_roll}."
            )
            game.move_racer(self.owner, 2, source="power")

class VirusPower(Power):
    def register(self, bus):
        bus.on(RollEvent, self.after_roll)

    def after_roll(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner:
            return

        if event.value not in [1, 2]:
            return

        for racer in game.get_active_racers():
            if racer is self.owner:
                continue

            racer.virus_skip_main_turn = True

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Virus Power. Each other racer will move 2 instead of taking their next main turn."
        )

class WranglerPower(Power):
    def register(self, bus):
        bus.on(BeforeRollEvent, self.before_roll)

    def before_roll(self, game, event):
        if self.inactive():
            return

        if event.racer is not self.owner or event.cancelled:
            return

        target = game.decide(
            self.owner, "wrangle",
            lambda: [None] + [r for r in game.other_racers(self.owner) if not r.is_tripped],
            lambda: self.choose_wrangle(game)
        )
        if target is None:
            return

        event.cancelled = True

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Wrangler Power to trip {target.name}."
        )

        game.trip_racer(target, source="WranglerPower")
        game.move_racer(self.owner, 3, source="power")

    def choose_wrangle(self, game):
        if game.exact_finish_required_for(self.owner):
            if self.owner.position + 3 > game.track.length:
                return None

        if lands_badly(game, self.owner, 3) or game.would_power_activation_finish_scoocher():
            return None

        return self.choose_trip_target(game)

    def choose_trip_target(self, game):
        candidates = [
            racer for racer in game.get_active_racers()
            if racer is not self.owner
               and not racer.is_tripped
               and racer.position > self.owner.position
               and game.trip_costs_a_move(racer)
        ]

        if not candidates:
            return None

        priority = [
            racer for racer in candidates
            if racer.position >= game.track.length / 2
               and (
                       game.has_danger_power(racer)
                       or game.track.length - racer.position <= 6
               )
        ]

        if priority:
            return max(priority, key=lambda r: r.position)


# =============================================================================
# Second Wind (2026 expansion)
#
# Card effects follow the card text and rulings transcribed by the fan project
# magsim (github.com/pschonev/magsim, docs/racers.md). As with the racers above,
# warps set a position directly: nobody is passed and the space has no effect.
# =============================================================================


def lands_badly(game, racer, distance):
    """Whether moving this far would stop the racer on a trip, a bomb or a way back."""
    info = game.inspect_space(racer.position + distance, ignore_racer=racer)
    return info.has_trip or info.has_bomb or info.arrow_move < 0


class PassingPower(Power):
    """
    Base for powers that act as their owner runs past other racers.

    They watch each step, because AfterMoveEvent and AfterMainEvent aren't sent
    when the owner finishes the race.
    """

    def register(self, bus):
        bus.on(EnterSpaceEvent, self.watch_step, priority=50)

    def watch_step(self, game, event):
        if self.inactive() or event.racer is not self.owner or event.cancelled:
            return

        if event.move.direction < 0 or event.old_position == event.move.start_position:
            return

        # Running past Null switches the power off before it can act.
        if game.powers_are_off(self.owner, at=event.new_position):
            return

        passed = game.racers_at_position(event.old_position, exclude=self.owner)
        if passed:
            self.pass_racers(game, event, passed)

    def pass_racers(self, game, event, passed):
        raise NotImplementedError


class BiteMarkPower(PassingPower):
    def __init__(self, owner):
        super().__init__(owner)
        self.transformed = False

    def public_state(self):
        return float(self.transformed), None

    def register(self, bus):
        super().register(bus)
        bus.on(FinalRollEvent, self.after_final_roll)

    def should_use_dicemonger_reroll(self, game, roll):
        # A 1 or 2 is what sets Bite Mark loose.
        if not self.transformed and roll <= 2:
            return False
        return super().should_use_dicemonger_reroll(game, roll)

    def after_final_roll(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return
        if self.transformed or event.value > 2:
            return

        self.transformed = True
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Bite Mark Power on a {event.value} and becomes a W.E.R.E.M.O.U.T.H."
        )

    def pass_racers(self, game, event, passed):
        if not self.transformed:
            return

        for racer in passed:
            racer.eliminated = True
            self.activate_power(
                game,
                event,
                f"{self.owner.name} passes {racer.name} and eliminates them from the race."
            )


class BlunderdogPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.going_backward = False

    def forget(self):
        self.going_backward = False

    def main_move_for(self, game, roll):
        return 3 * roll if self.owner in game.get_last_place_racers() else -roll

    def register(self, bus):
        # Tripling applies to the roll, before other racers' modifiers. Turning
        # around applies to the whole main move, after them.
        bus.on(BeforeMainEvent, self.triple, priority=-10)
        bus.on(BeforeMainEvent, self.turn_around, priority=90)

    def should_use_dicemonger_reroll(self, game, roll):
        if self.owner in game.get_last_place_racers():
            return super().should_use_dicemonger_reroll(game, roll)
        # Going backward, so a small roll is the good one.
        return roll > 3 and not game.would_power_activation_finish_scoocher()

    def triple(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return

        self.going_backward = self.owner not in game.get_last_place_racers()
        if self.going_backward:
            return

        old_distance = event.distance
        event.distance *= 3
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Blunderdog Power in last place to change {old_distance} to {event.distance}."
        )

    def turn_around(self, game, event):
        if self.inactive() or event.racer is not self.owner or not self.going_backward:
            return

        event.distance = -event.distance
        self.activate_power(
            game,
            event,
            f"{self.owner.name} isn't in last place, so Blunderdog Power sends them backward."
        )


class CheatahPower(Power):
    # Numbers worth hiding, and how often to pick each. A picked number n is worth
    # n * (1 - chance it's guessed), so the opponent makes 4, 5 and 6 equally good
    # by guessing the bigger ones more, and Cheatah picks the smaller ones more.
    # Both sides play that balance (average move 3.24); 1 to 3 are never worth it.
    BLUFFS = (4, 5, 6)

    def register(self, bus):
        bus.on(BeforeRollEvent, self.before_roll)

    def before_roll(self, game, event):
        if self.inactive() or event.racer is not self.owner or event.cancelled:
            return

        seat = game.racers.index(self.owner)
        guesser = game.racers[seat - 1]
        # The guess is made without knowing the number, so its value says nothing.
        number = game.decide(self.owner, "set die", range(1, 7), lambda: self.pick_number(game))
        guess = game.decide(guesser, "guess die", range(1, 7), lambda: self.guess_number(game))

        event.cancelled = True  # setting the die isn't rolling it
        event.forced_main_distance = 0 if guess == number else number

        outcome = "and stays put" if guess == number else f"and moves {number}"
        self.activate_power(
            game,
            event,
            f"{self.owner.name} secretly sets the die to {number}; {guesser.name}'s player guesses {guess}, {outcome}."
        )

    def winning_numbers(self, game):
        spaces_left = game.track.length - self.owner.position
        if game.exact_finish_required_for(self.owner):
            return [spaces_left] if spaces_left <= 6 else []
        return [number for number in range(max(1, spaces_left), 7) if not game.is_deadly(number)]

    def bluffs(self, game):
        """The numbers worth hiding, without any the Scrying Pool makes deadly."""
        safe = [number for number in range(1, 7) if not game.is_deadly(number)]
        return [number for number in self.BLUFFS if number in safe] or safe

    # When several numbers win, each is worth the same, so both sides pick evenly.

    def pick_number(self, game):
        winners = self.winning_numbers(game)
        if len(winners) > 1:
            return game.rng.choice(winners)
        bluffs = self.bluffs(game)
        return game.rng.choices(bluffs, weights=[1 / n for n in bluffs])[0]

    def guess_number(self, game):
        winners = self.winning_numbers(game)
        if len(winners) > 1:
            return game.rng.choice(winners)
        bluffs = self.bluffs(game)
        value = (len(bluffs) - 1) / sum(1 / n for n in bluffs)
        return game.rng.choices(bluffs, weights=[1 - value / n for n in bluffs])[0]


class CriticPower(Power):
    TRIP_COST = 3  # about what losing a turn is worth, in spaces

    def register(self, bus):
        # First of all, so nobody has reacted to a roll that then doesn't stand.
        bus.on(RollEvent, self.after_roll, priority=-100)

    def after_roll(self, game, event):
        if self.inactive() or event.racer is self.owner or event.racer.position <= self.owner.position:
            return
        if not game.decide(self.owner, "make reroll", NO_YES, lambda: self.should_criticize(game, event), event.value):
            return

        old_value = event.value
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Critic Power to make {event.racer.name} reroll the {old_value}."
        )
        game.roll_main_move(event)
        game.log.append(f"{event.racer.name} gets {event.value} instead.")

    def should_criticize(self, game, event):
        """Whether the roll is better for its racer than a new one would be on average."""
        racer = event.racer
        faces = game.possible_rolls(racer)
        average = sum(self.worth(game, racer, face, (face,)) for face in faces) / len(faces)
        worth = self.worth(game, racer, event.value, event.dice)
        if worth <= average:
            return False
        return worth >= game.track.length or not game.would_power_activation_finish_scoocher()

    def worth(self, game, racer, roll, dice):
        """What a roll gains its racer in spaces, with a finish worth the whole track."""
        power = power_to_ask(game, racer, "main_move_for")
        distance = power.main_move_for(game, roll) if power else roll
        if game.is_sabotaged(racer, dice):
            distance = -distance
        if game.is_deadly(distance):
            return -game.track.length

        spaces_left = game.track.length - racer.position
        if distance >= spaces_left:
            exact = game.exact_finish_required_for(racer)
            return 0 if exact and distance > spaces_left else game.track.length
        if distance <= 0:
            return distance

        info = game.inspect_space(racer.position + distance, ignore_racer=racer)
        trips = (info.has_trip or info.has_bomb) and game.trip_costs_a_move(racer)
        return distance + info.arrow_move - self.TRIP_COST * trips


class DivaPower(Power):
    def register(self, bus):
        bus.on(StartTurnEvent, self.start_turn)

    def start_turn(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return

        last_place = game.get_last_place_racers()
        candidates = game.get_leaders() if self.owner in last_place else last_place
        candidates = [racer for racer in candidates if racer.position != self.owner.position]
        if not candidates:
            return

        target = game.decide(self.owner, "diva swap", candidates, lambda: game.rng.choice(candidates))
        old_position = self.owner.position
        self.owner.position, target.position = target.position, old_position

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Diva Power to swap from {old_position} to {self.owner.position} with {target.name}."
        )


class DoppelgangsterPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.used = False

    def public_state(self):
        return float(self.used), None

    def take_a_dive(self, game, racer):
        """Eliminate the racer about to finish 1st and take their power. Game.takes_a_dive asks."""
        self.used = True
        racer.eliminated = True
        if racer is self.owner:
            message = f"{racer.name} would finish 1st, so Doppelgangster Power eliminates its own racer."
        else:
            game.gain_power(self.owner, racer)
            message = (f"{self.owner.name} uses Doppelgangster Power: {racer.name} is eliminated "
                       f"instead of finishing 1st, and {self.owner.name} gets their power.")
        self.activate_power(game, RacerFinishedEvent(racer=racer, place=1), message)


class GlothPower(Power):
    CONSOLATION_POINTS = 3

    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main)
        bus.on(RaceEndEvent, self.race_end)

    def before_main(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return

        old_distance = event.distance
        event.distance -= 1
        self.activate_power(
            game,
            event,
            f"{self.owner.name}'s Gloth Power changes {old_distance} to {event.distance}."
        )

    def race_end(self, game, event):
        # Standing on the second corner still counts.
        if self.inactive() or self.owner.position > game.track.second_corner:
            return

        self.owner.points += self.CONSOLATION_POINTS
        self.log_power(
            game,
            f"{self.owner.name} uses Gloth Power and gains {self.CONSOLATION_POINTS} points "
            f"for not getting past the second corner."
        )


class HogKnightPower(Power):
    """
    The hog is its own piece: it stays in play when Hog Knight is out of the race,
    and waits on its space if its rider is eliminated.
    """
    HOG_BONUS = 2

    def __init__(self, owner):
        super().__init__(owner)
        self.rider = owner

    def public_state(self):
        return 0.0, self.rider

    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main, always=True)
        bus.on(AfterMoveEvent, self.after_move, always=True)

    def before_main(self, game, event):
        if event.racer is not self.rider or self.rider.finished or self.rider.eliminated:
            return

        old_distance = event.distance
        event.distance += self.HOG_BONUS
        self.activate_power(
            game,
            event,
            f"{self.rider.name} rides the hog and changes {old_distance} to {event.distance}."
        )

    def after_move(self, game, event):
        thief = event.racer
        if thief is self.rider or self.rider.finished:
            return
        if thief.finished or thief.eliminated or event.start_position == event.end_position:
            return
        if thief.position != self.rider.position or event.arrived_with(game, self.rider):
            return

        previous = self.rider
        self.rider = thief
        self.activate_power(
            game,
            event,
            f"{thief.name} stops on the hog's space and takes it from {previous.name}."
        )


class HopfrogPower(Power):
    # Some boards leave Hopfrog stuck behind a racer with no roll that moves it
    # (Stickler, a full crosswalk). Real players would call that, so stop here.
    MAX_STUCK_TURNS = 10

    def __init__(self, owner):
        super().__init__(owner)
        self.stuck_turns = 0

    def register(self, bus):
        bus.on(EndTurnEvent, self.end_turn)

    def end_turn(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return

        self.stuck_turns = self.stuck_turns + 1 if event.start_position == event.end_position else 0
        if not game.is_space_occupied(self.owner.position + 1):
            return
        if self.stuck_turns >= self.MAX_STUCK_TURNS:
            self.stuck_turns = 0
            self.log_power(game, f"{self.owner.name} is stuck, so the extra turns stop.")
            return

        self.activate_power(
            game,
            event,
            f"{self.owner.name} ends right behind a racer and uses Hopfrog Power to take another turn."
        )
        game.next_racer_override = self.owner


class HotelPower(Power):
    def register(self, bus):
        bus.on(AfterMoveEvent, self.after_move)

    def after_move(self, game, event):
        guest = event.racer
        if self.inactive() or guest is self.owner or guest.finished or guest.eliminated:
            return
        if guest.position != self.owner.position or event.start_position == event.end_position:
            return
        if event.arrived_with(game, self.owner):
            return

        if guest.points > 0:
            guest.points -= 1
            self.owner.points += 1
            outcome = "pays 1 point"
        else:
            game.trip_racer(guest, source="Hotel")
            outcome = "can't pay, so they trip"

        self.activate_power(
            game,
            event,
            f"{guest.name} stops at {self.owner.name} and {outcome}."
        )


class IcarusPower(Power):
    BONUS = 3

    def main_move_for(self, game, roll):
        return -game.track.length if roll == 6 else roll + self.BONUS  # a 6 is the end of it

    def register(self, bus):
        bus.on(FinalRollEvent, self.after_final_roll)
        bus.on(BeforeMainEvent, self.before_main)

    def should_use_dicemonger_reroll(self, game, roll):
        return roll == 6 or super().should_use_dicemonger_reroll(game, roll)

    def after_final_roll(self, game, event):
        if self.inactive() or event.racer is not self.owner or event.value != 6:
            return

        self.owner.eliminated = True
        event.main_move_cancelled = True
        self.activate_power(
            game,
            event,
            f"{self.owner.name} rolls a 6, flies too high and is eliminated by Icarus Power."
        )

    def before_main(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return

        old_distance = event.distance
        event.distance += self.BONUS
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Icarus Power to change {old_distance} to {event.distance}."
        )


class KingtripperPower(Power):
    def register(self, bus):
        bus.on(StartTurnEvent, self.start_turn)

    def start_turn(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return

        targets = [r for r in game.get_leaders() if r is not self.owner and not r.is_tripped]
        if not targets:
            return

        target = game.decide(self.owner, "trip leader", [None] + targets, lambda: self.choose_target(game, targets))
        if target is None:
            return

        game.trip_racer(target, source="Kingtripper")
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Kingtripper Power to trip {target.name}."
        )

    def choose_target(self, game, targets):
        targets = [racer for racer in targets if game.trip_costs_a_move(racer)]
        if not targets or game.would_power_activation_finish_scoocher():
            return None
        return game.rng.choice(targets)


class KrakenPower(Power):
    # Hold the one grab until a racer ahead is this close to finishing.
    # (7 won most often of the values tried from 4 to 30.)
    GRAB_DISTANCE = 7

    def __init__(self, owner):
        super().__init__(owner)
        self.used = False

    def public_state(self):
        return float(self.used), None

    def register(self, bus):
        bus.on(StartTurnEvent, self.start_turn)

    def start_turn(self, game, event):
        if self.used or self.inactive() or event.racer is not self.owner:
            return
        if not game.decide(self.owner, "grab", NO_YES, lambda: self.should_grab(game)):
            return

        self.used = True
        for racer in game.get_active_racers():
            if racer is not self.owner:
                racer.position = self.owner.position
                game.trip_racer(racer, source="Kraken")

        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Kraken Power to drag every racer to space {self.owner.position} and trip them."
        )

    def should_grab(self, game):
        if game.would_power_activation_finish_scoocher():
            return False
        return any(
            racer.position > self.owner.position
            and game.track.length - racer.position <= self.GRAB_DISTANCE
            for racer in game.get_active_racers()
        )


class LeSaboteurPower(Power):
    def register(self, bus):
        # With Blunderdog's turn, after every change to the distance. Two turns make a forward move.
        bus.on(BeforeMainEvent, self.turn_around, priority=90)

    def turn_around(self, game, event):
        if not event.distance or game.saboteur_against(event.racer, event.dice) is not self.owner:
            return

        event.distance = -event.distance
        self.activate_power(
            game,
            event,
            f"{event.racer.name} rolled a 3, so {self.owner.name} turns their main move around."
        )


class MagicalAthletePower(PassingPower):
    def __init__(self, owner):
        super().__init__(owner)
        self.roll = None
        self.main_move = None

    def main_move_for(self, game, roll):
        return {1: 7, 2: 0, 3: 0, 4: 7, 5: 0, 6: 6}[roll] if roll else 0  # a 4 is a move and another turn

    def register(self, bus):
        super().register(bus)
        bus.on(StartTurnEvent, self.start_turn, always=True)  # only clears the last roll
        bus.on(FinalRollEvent, self.after_final_roll)
        bus.on(BeforeMainEvent, self.before_main, priority=-10)

    def should_use_dicemonger_reroll(self, game, roll):
        if game.would_power_activation_finish_scoocher() or game.would_power_activation_finish_dicemonger():
            return False
        # 2 gives up the move, and 5 sends the leader back even when that's them.
        return roll == 2 or (roll == 5 and self.owner in game.get_leaders())

    def start_turn(self, game, event):
        self.roll = None

    def after_final_roll(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return

        self.roll = event.value
        if event.value == 2:
            event.main_move_cancelled = True
            self.fetch_last_place(game, event)
        elif event.value == 3:
            event.main_move_cancelled = True
            self.drop_in(game, event)
        elif event.value == 5:
            event.main_move_cancelled = True
            self.push_leaders_back(game, event)

    def fetch_last_place(self, game, event):
        fetched = [r for r in game.get_last_place_racers() if r.position != self.owner.position]
        if not fetched:
            return

        for racer in fetched:
            racer.position = self.owner.position
        self.activate_power(
            game,
            event,
            f"{self.owner.name} rolls a 2 and warps {', '.join(r.name for r in fetched)} to space {self.owner.position}."
        )

    def drop_in(self, game, event):
        others = game.other_racers(self.owner)
        if not others:
            return

        target = game.decide(self.owner, "drop in", others, lambda: max(others, key=lambda r: r.position))
        old_position = self.owner.position
        self.owner.position = target.position
        tripped = game.racers_at_position(self.owner.position, exclude=self.owner)
        for racer in tripped:
            game.trip_racer(racer, source="Magical Athlete")
        self.activate_power(
            game,
            event,
            f"{self.owner.name} rolls a 3, warps from {old_position} to {self.owner.position} "
            f"and trips {', '.join(r.name for r in tripped)}."
        )

    def push_leaders_back(self, game, event):
        leaders = game.get_leaders()
        self.activate_power(
            game,
            event,
            f"{self.owner.name} rolls a 5 and sends {', '.join(r.name for r in leaders)} back 5."
        )
        for racer in leaders:
            game.move_racer(racer, -5, source="power")

    def before_main(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return

        if self.roll == 1:
            event.distance += 6
            self.activate_power(game, event, f"{self.owner.name} rolls a 1 and moves 7 instead.")
        elif self.roll == 4:
            self.activate_power(game, event, f"{self.owner.name} rolls a 4 and will take another turn.")
            game.next_racer_override = self.owner

    def pass_racers(self, game, event, passed):
        if self.roll != 6 or event.move.source != "main":
            return

        for racer in passed:
            game.trip_racer(racer, source="Magical Athlete")
        self.activate_power(
            game,
            event,
            f"{self.owner.name} rolled a 6 and trips {', '.join(r.name for r in passed)} while passing."
        )


class MolePower(Power):
    TUNNEL_DISTANCE = 6

    def register(self, bus):
        bus.on(BeforeRollEvent, self.before_roll)

    def before_roll(self, game, event):
        if self.inactive() or event.racer is not self.owner or event.cancelled:
            return
        if not self.is_alone(game):
            return
        if not game.decide(self.owner, "skip roll", NO_YES, lambda: self.should_tunnel(game), self.TUNNEL_DISTANCE):
            return

        event.cancelled = True
        event.forced_main_distance = self.TUNNEL_DISTANCE
        self.activate_power(
            game,
            event,
            f"{self.owner.name} has nobody nearby and uses Mole Power to move {self.TUNNEL_DISTANCE} instead of rolling."
        )

    def is_alone(self, game):
        return not any(
            racer is not self.owner and abs(racer.position - self.owner.position) <= 1
            for racer in game.get_active_racers()
        )

    def should_tunnel(self, game):
        if game.would_overshoot_with_stickler(self.owner, self.TUNNEL_DISTANCE):
            return False
        if game.is_deadly(self.TUNNEL_DISTANCE):
            return False
        if self.owner.position + self.TUNNEL_DISTANCE >= game.track.length:
            return True
        if game.would_power_activation_finish_scoocher():
            return False
        return not lands_badly(game, self.owner, self.TUNNEL_DISTANCE)


class MrDiceGuyPower(Power):
    DICE = 6

    def roll_all(self, game, event):
        """Make a main move roll: throw every die, then pick a number that came up twice or more."""
        event.dice = tuple(game.roll_die(self.owner) for _ in range(self.DICE))
        event.every_die_counts = True
        pairs = sorted(number for number, count in Counter(event.dice).items() if count > 1)
        thrown = ", ".join(map(str, sorted(event.dice)))

        event.value = 0
        outcome = "gets no number twice"
        if pairs:
            event.value = game.decide(self.owner, "pick die", pairs, lambda: self.pick(game, pairs, event.dice))
            outcome = f"picks {event.value}"
        self.activate_power(game, event, f"{self.owner.name} uses Mr. Dice Guy Power, throws {thrown} and {outcome}.")

    def pick(self, game, pairs, dice):
        pairs = [number for number in pairs if not game.is_deadly(number)] or pairs
        if game.is_sabotaged(self.owner, dice):
            return pairs[0]  # going backward, whichever it is

        spaces_left = game.track.length - self.owner.position
        if spaces_left in pairs:
            return spaces_left
        if game.exact_finish_required_for(self.owner):
            pairs = [number for number in pairs if number < spaces_left] or pairs
        elif pairs[-1] > spaces_left:
            return pairs[-1]

        safe = [number for number in pairs if not lands_badly(game, self.owner, number)]
        return (safe or pairs)[-1]


class MushPower(Power):
    # With fewer spaces left than this, a better roll beats another power.
    POWER_WORTH_SPACES = 10

    def register(self, bus):
        bus.on(FinalRollEvent, self.after_final_roll)

    def should_use_dicemonger_reroll(self, game, roll):
        if roll <= 2 and game.track.length - self.owner.position >= self.POWER_WORTH_SPACES:
            return False
        return super().should_use_dicemonger_reroll(game, roll)

    def after_final_roll(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return
        if not event.times_rolled(1) and not event.times_rolled(2):
            return

        card = game.draw_racer()
        if card is None:
            self.log_power(game, f"There's no racer card left for {self.owner.name} to draw.")
            return

        game.gain_power(self.owner, card)
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Mush Power, draws {card.name} and gets that power too."
        )


class NemesisPower(Power):
    def __init__(self, owner):
        super().__init__(owner)
        self.matched = 0

    def forget(self):
        self.matched = 0

    def register(self, bus):
        bus.on(FinalRollEvent, self.after_final_roll)
        bus.on(EndTurnEvent, self.end_turn, priority=-10)

    def after_final_roll(self, game, event):
        if self.inactive() or event.racer is self.owner:
            return

        roll = game.roll_die(self.owner)
        self.matched = roll if event.times_rolled(roll) else 0
        self.log_power(game, f"{self.owner.name} rolls against {event.racer.name} and gets {roll}.")

    # The other racer moves first, then Nemesis.
    def end_turn(self, game, event):
        distance, self.matched = self.matched, 0
        if not distance or self.inactive() or game.race_over():
            return

        self.activate_power(
            game,
            event,
            f"{self.owner.name} matched {event.racer.name}'s roll and uses Nemesis Power to move {distance}."
        )
        game.move_racer(self.owner, distance, source="power")


class NepoBabyPower(Power):
    def register(self, bus):
        bus.on(BeforeRaceEvent, self.before_race)

    def before_race(self, game, event):
        self.owner.position = game.track.first_corner
        game.log.append(f"{self.owner.name} starts the race on the first corner, space {self.owner.position}.")


class NullPower(Power):
    """Takes away the powers of racers ahead, in Game.powers_are_off, and slows them down here."""
    PENALTY = 1

    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main)

    def before_main(self, game, event):
        if self.inactive() or event.racer.position <= self.owner.position:
            return

        old_distance = event.distance
        event.distance -= self.PENALTY
        self.activate_power(
            game,
            event,
            f"{event.racer.name} is ahead of {self.owner.name}, so they have no powers and {old_distance} becomes {event.distance}."
        )


class OvertakerPower(Power):
    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main)

    def before_main(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return

        # Racers who have finished no longer count as ahead.
        bonus = sum(racer.position > self.owner.position for racer in game.get_active_racers())
        if bonus == 0:
            return

        old_distance = event.distance
        event.distance += bonus
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Overtaker Power to change {old_distance} to {event.distance}."
        )


class PartyPooperPower(Power):
    STEPS = 1

    def complain(self, game, roller):
        """A 6 came up. Game.roll_die rolls it again after this."""
        self.activate_power(
            game,
            RollEvent(racer=roller, value=6),
            f"{self.owner.name} uses Party Pooper Power: {roller.name}'s 6 must be rerolled."
        )
        game.move_racer(self.owner, self.STEPS, source="power")


class PenguinPower(Power):
    moves_while_tripped = True

    def register(self, bus):
        # Watches each step, because a racer who finishes sends no event after the move.
        bus.on(EnterSpaceEvent, self.watch_step, priority=50)
        bus.on(BeforeMainEvent, self.before_main, priority=-10)

    def main_move_for(self, game, roll):
        return 2 * roll if self.owner.is_tripped else roll

    def watch_step(self, game, event):
        if self.inactive() or self.owner.is_tripped or event.racer is self.owner or event.cancelled:
            return

        # Leaptoad can go from behind Penguin to ahead in one step.
        here = self.owner.position
        if event.move.start_position >= here or not event.old_position <= here < event.new_position:
            return

        game.trip_racer(self.owner, source="Penguin")
        self.activate_power(
            game,
            event,
            f"{event.racer.name} passes {self.owner.name}, who trips and slides."
        )

    def before_main(self, game, event):
        if self.inactive() or event.racer is not self.owner or not self.owner.is_tripped:
            return

        game.sliding = self.owner  # also when the trip came after the roll
        old_distance = event.distance
        event.distance *= 2
        self.activate_power(
            game,
            event,
            f"{self.owner.name} is tripped and uses Penguin Power to double {old_distance} to {event.distance}."
        )


class ShowOffPower(Power):
    def register(self, bus):
        # Late, so racers that watch for a number see the first die, not the total.
        bus.on(RollEvent, self.after_roll, priority=20)

    def should_use_dicemonger_reroll(self, game, roll):
        # By now this is a total of several dice, not one roll to improve.
        return False

    def after_roll(self, game, event):
        if self.inactive() or event.racer is not self.owner or event.main_move_cancelled:
            return

        highest = total = event.value
        while game.decide(
            self.owner, "roll again", NO_YES,
            # Losing the move beats a sabotaged one, and rolling on is sure to lose it in the end.
            lambda: game.is_sabotaged(self.owner, event.dice) or self.should_roll_again(game, highest, total), total
        ):
            roll = game.roll_die(self.owner)
            event.dice += (roll,)
            total += roll
            game.log.append(f"{self.owner.name} shows off and rolls {roll}.")

            if roll <= highest:
                event.main_move_cancelled = True
                self.activate_power(
                    game,
                    event,
                    f"{self.owner.name} didn't beat {highest}, so Show-Off Power costs them their main move."
                )
                return
            highest = roll

        if total == event.value:
            return

        old_value = event.value
        event.value = total
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Show-Off Power to change {old_value} to {total}."
        )

    def should_roll_again(self, game, highest, total):
        spaces_left = game.track.length - self.owner.position
        exact = game.exact_finish_required_for(self.owner)
        if game.is_deadly(total):
            return True  # losing the move is the only way out
        if total == spaces_left or (total > spaces_left and not exact):
            return False
        if game.would_power_activation_finish_scoocher():
            return False

        # Roll on while the average result, counting a miss as no move, beats stopping.
        def worth(distance):
            return 0 if game.is_deadly(distance) or exact and distance > spaces_left else distance

        faces = game.possible_rolls(self.owner)
        average = sum(worth(total + roll) for roll in faces if roll > highest) / len(faces)
        return average > worth(total)


class SoulmatePower(Power):
    RANGE = 5

    def __init__(self, owner):
        super().__init__(owner)
        self.soulmate = None

    def public_state(self):
        return 0.0, self.soulmate

    def register(self, bus):
        bus.on(BeforeRaceEvent, self.before_race)
        bus.on(StartTurnEvent, self.start_turn)

    def before_race(self, game, event):
        others = game.other_racers(self.owner)
        self.soulmate = game.decide(self.owner, "soulmate", others, lambda: self.choose_soulmate(game, others))
        game.log.append(f"{self.owner.name} picks {self.soulmate.name} as their soulmate.")

    def choose_soulmate(self, game, others):
        # Joining these is a bad idea: they trip, eliminate or shove whoever is with them.
        hazards = (BabaYagaPower, MOUTHPower, HugeBabyPower)
        safe = [racer for racer in others if not any(racer.has_power(h) for h in hazards)]
        return game.rng.choice(safe or others)

    def start_turn(self, game, event):
        if self.inactive() or event.racer is not self.owner or self.soulmate is None:
            return
        if self.soulmate.finished or self.soulmate.eliminated:
            return

        distance = self.soulmate.position - self.owner.position
        if distance == 0 or abs(distance) > self.RANGE:
            return

        old_position = self.owner.position
        self.owner.position = self.soulmate.position
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Soulmate Power to warp from {old_position} to {self.soulmate.name} "
            f"on space {self.owner.position}."
        )


class SpeedDemonPower(Power):
    # Points the player brings from earlier races, which a single race can't know.
    CARRIED_POINTS = 0
    CRASH_LEAD = 4

    def register(self, bus):
        bus.on(StartTurnEvent, self.start_turn)
        bus.on(BeforeMainEvent, self.before_main)

    def start_turn(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return

        others = [racer.position for racer in game.get_active_racers() if racer is not self.owner]
        if not others or self.owner.position - max(others) < self.CRASH_LEAD:
            return

        self.owner.eliminated = True
        event.cancelled = True
        self.activate_power(
            game,
            event,
            f"{self.owner.name} is {self.owner.position - max(others)} spaces in the lead, "
            f"burns out and is eliminated by Speed Demon Power."
        )

    def before_main(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return

        bonus = self.owner.points + self.CARRIED_POINTS
        if bonus <= 0:
            return

        old_distance = event.distance
        event.distance += bonus
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Speed Demon Power to change {old_distance} to {event.distance}."
        )


class SpoilsportPower(Power):
    LEAD = 5
    CANCEL_POINTS = 3

    def register(self, bus):
        bus.on(StartTurnEvent, self.start_turn)

    def start_turn(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return

        others = [racer.position for racer in game.get_active_racers() if racer is not self.owner]
        if not others or min(others) - self.owner.position < self.LEAD:
            return

        event.cancelled = True
        game.race_cancelled = True
        self.owner.points += self.CANCEL_POINTS
        # Only logged: with the race off, Scoocher has nothing left to move for.
        self.log_power(
            game,
            f"Everyone is {self.LEAD} or more spaces ahead, so {self.owner.name} uses Spoilsport Power "
            f"to cancel the race and gains {self.CANCEL_POINTS} points."
        )


class StepdadPower(Power):
    BONUS = 2
    WIN_POINTS = 3

    def register(self, bus):
        bus.on(BeforeMainEvent, self.before_main)
        bus.on(RacerFinishedEvent, self.racer_finished)

    def stepkid(self, game):
        """The racer to the left: next in turn order, skipping any who are eliminated."""
        seat = game.racers.index(self.owner)
        for racer in game.racers[seat + 1:] + game.racers[:seat]:
            if not racer.eliminated:
                return racer
        return None

    def before_main(self, game, event):
        if self.inactive() or event.racer is not self.stepkid(game):
            return

        old_distance = event.distance
        event.distance += self.BONUS
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Stepdad Power to change {event.racer.name}'s {old_distance} to {event.distance}."
        )

    def racer_finished(self, game, event):
        if self.inactive() or event.place != 1 or event.racer is not self.stepkid(game):
            return

        self.owner.points += self.WIN_POINTS
        self.activate_power(
            game,
            event,
            f"{self.owner.name} gains {self.WIN_POINTS} points because {event.racer.name} finished first."
        )


class StreakerPower(PassingPower):
    def __init__(self, owner):
        super().__init__(owner)
        self.scored_move = None

    def pass_racers(self, game, event, passed):
        # One point per main move, however many racers are passed.
        if event.move.source != "main" or event.move is self.scored_move:
            return

        self.scored_move = event.move
        self.owner.points += 1
        self.activate_power(
            game,
            event,
            f"{self.owner.name} streaks past {passed[0].name} and gains 1 point."
        )


class StunnerPower(Power):
    RANGE = 1

    def stuns(self, roller):
        """Whether this racer can only roll 1s. Game.roll_die asks."""
        return roller is not self.owner and abs(roller.position - self.owner.position) <= self.RANGE

    def stop_traffic(self, game, roller):
        self.activate_power(
            game,
            RollEvent(racer=roller, value=1),
            f"{self.owner.name} uses Stunner Power, so {roller.name} can only roll a 1."
        )


class TailPower(Power):
    def register(self, bus):
        bus.on(StartTurnEvent, self.start_turn)

    def start_turn(self, game, event):
        if self.inactive() or event.racer is not self.owner:
            return

        ahead = [r.position for r in game.get_active_racers() if r.position > self.owner.position]
        if not ahead:
            return

        target = min(ahead) - 1
        if target == self.owner.position:
            return
        if not game.decide(
            self.owner, "snap", NO_YES,
            lambda: not game.would_power_activation_finish_scoocher(), target - self.owner.position
        ):
            return

        old_position = self.owner.position
        self.owner.position = target
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses Tail Power to warp from {old_position} to {target}."
        )


class TheHosePower(Power):
    def register(self, bus):
        bus.on(EndTurnEvent, self.end_turn)

    def end_turn(self, game, event):
        if self.inactive() or event.racer is not self.owner or game.race_over():
            return

        reach = game.roll_die(self.owner)
        soaked = [
            racer for racer in game.get_active_racers()
            if 0 < racer.position - self.owner.position <= reach and not racer.is_tripped
        ]
        self.log_power(game, f"{self.owner.name} turns on the water and rolls {reach}.")
        if not soaked:
            return

        for racer in soaked:
            game.trip_racer(racer, source="The Hose")
        self.activate_power(
            game,
            event,
            f"{self.owner.name} uses The Hose Power to trip {', '.join(r.name for r in soaked)}."
        )


class UnderstudyPower(Power):
    # What the built-in play copies, best first: the points Understudy averaged when it always
    # copied that racer (2,000 races each on Wild Wilds and Whirly World, December 2026).
    FAVORITES = (
        ScoocherPower, StreakerPower, SisyphusPower, HecklerPower, NemesisPower, SkipperPower,
        PartyPooperPower, PenguinPower, RomanticPower, DivaPower, DicemongerPower, LovableLoserPower,
        OvertakerPower, InchwormPower, LegsPower, LackeyPower, SuckerfishPower, PartyAnimalPower,
        LeaptoadPower, DaredevilPower, NepoBabyPower, MushPower, TailPower, StunnerPower, FlipFlopPower,
        StepdadPower, CheerleaderPower, GlothPower, RocketScientistPower, HopfrogPower,
    )

    def register(self, bus):
        bus.on(SetUpEvent, self.copy_power)

    def copy_power(self, game, event):
        others = game.other_racers(self.owner)
        target = game.decide(self.owner, "copy power", others, lambda: self.choose_power(game, others))
        game.gain_power(self.owner, target, instead=True)
        self.log_power(game, f"{self.owner.name} uses Understudy Power to copy {target.name}.")

    def choose_power(self, game, others):
        for power_type in self.FAVORITES:
            for racer in others:
                if racer.has_power(power_type):
                    return racer
        return game.rng.choice(others)
