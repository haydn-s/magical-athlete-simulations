#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Mon Jun  8 11:00:36 2026

@author: kaltmann
"""
from collections import defaultdict
from typing import Callable, DefaultDict, Type
from dataclasses import dataclass

class Event:
    """
    Base class for all events.
    Specific events should inherit from this.
    """
    cancelled: bool = False


class EventBus:
    def __init__(self):
        self.listeners: DefaultDict[Type[Event], list] = defaultdict(list)

    # Events.py

    def on(self, event_type, callback, priority=0, always=False):
        """always=True: heard even while Null has taken the racer's powers away."""
        self.listeners[event_type].append((priority, callback, always))
        self.listeners[event_type].sort(key=lambda item: item[0])
        #print(
        #    "REGISTER",
        #    "bus", id(self),
        #    "listeners", id(self.listeners),
        #    "event_type", event_type,
        #    "event_type_id", id(event_type),
        #    "len", len(self.listeners[event_type])
        #)

    def copy(self):
        """The same listeners in new lists, so adding some leaves an event being sent alone."""
        bus = EventBus()
        for event_type, listeners in self.listeners.items():
            bus.listeners[event_type] = listeners.copy()
        return bus

    def emit(self, game, event):
        event_type = type(event)

        #print("About to emit", event_type)

        for priority, callback, always in self.listeners[event_type]:
            #print("CALLING", callback)
            callback(game, event)

        #print("Finished emit")



@dataclass
class StartTurnEvent(Event):
    racer: "Racer"
    cancelled: bool = False


@dataclass
class BeforeRollEvent(Event):
    racer: "Racer"
    value: int = 0
    cancelled: bool = False
    forced_main_distance: int | None = None
    
class DiceEvent(Event):
    """Base for events about the dice of a main move roll."""

    def times_rolled(self, number):
        """How often a number was rolled. Only the value counts, unless every die does."""
        if self.every_die_counts:
            return self.dice.count(number)
        return int(self.value == number)

@dataclass
class RollEvent(DiceEvent):
    racer: "Racer"
    value: int
    main_move_cancelled: bool = False
    cancelled: bool = False
    tripped: bool = False
    dice: tuple = ()  # the dice behind the value, without any that were rerolled
    every_die_counts: bool = False  # each die is a roll of its own (Mr. Dice Guy)

@dataclass
class BeforeMainEvent(Event):
    racer: "Racer"
    distance: int
    tripped: bool = False
    cancelled: bool = False
    dice: tuple = ()  # the dice rolled for this move

@dataclass
class AfterMainEvent(Event):
    racer: "Racer"
    start_position: int
    end_position: int
    distance: int
    tripped: bool = False
    cancelled: bool = False
    walked_to: int | None = None  # where they stopped, if a whirl then moved them

    def passed(self, position):
        """Whether the racer ran past this space. A whirl isn't running past anyone."""
        reached = self.end_position if self.walked_to is None else self.walked_to
        return self.start_position < position < reached

@dataclass
class MoveEvent(Event):
    racer: "Racer"
    steps_remaining: int
    direction: int = 1
    source: str = "main"
    tripped: bool = False
    cancelled: bool = False
    start_position: int = 0

@dataclass
class AfterMoveEvent(Event):
    racer: "Racer"
    start_position: int
    end_position: int
    move: MoveEvent
    tripped: bool = False
    cancelled: bool = False
    walked_to: int | None = None  # where they stopped, if a whirl then moved them

    def passed(self, position):
        """Whether the racer ran past this space. A whirl isn't running past anyone."""
        reached = self.end_position if self.walked_to is None else self.walked_to
        return self.start_position < position < reached

@dataclass
class EnterSpaceEvent(Event):
    racer: "Racer"
    old_position: int
    new_position: int
    move: MoveEvent
    occupied: bool = False
    cancelled: bool = False


@dataclass
class PassRacerEvent(Event):
    mover: "Racer"
    passed: "Racer"
    position: int
    move: MoveEvent
    cancelled: bool = False


@dataclass
class EndTurnEvent(Event):
    racer: "Racer"
    start_position: int
    end_position: int
    recovered_from_trip: bool = False
    cancelled: bool = False

@dataclass
class PowerActivatedEvent(Event):
    owner: "Racer"
    power: object
    source_event: Event
    cancelled: bool = False

@dataclass
class SetUpEvent(Event):
    """Before BeforeRaceEvent, so a power copied now can still act before the race."""

@dataclass
class BeforeRaceEvent(Event):
    pass

@dataclass
class RaceEndEvent(Event):
    pass

@dataclass
class RacerFinishedEvent(Event):
    racer: "Racer"
    place: int

@dataclass
class TripEvent(Event):
    racer: "Racer"
    source: str = ""
    cancelled: bool = False

@dataclass
class MovePreventedEvent(Event):
    racer: "Racer"
    attempted_distance: int
    reason: str

@dataclass
class LandOnSpaceEvent(Event):
    racer: "Racer"
    position: int

@dataclass
class DicemongerRerollEvent(Event):
    racer: "Racer"
    old_value: int
    new_value: int
    dicemonger: "Racer | None" = None  # whose deal it was

@dataclass
class FinalRollEvent(DiceEvent):
    racer: "Racer"
    value: int
    main_move_cancelled: bool = False
    dice: tuple = ()
    every_die_counts: bool = False
