"""
One race as a turn-based, multi-agent environment.

The engine runs a turn as nested function calls, and a choice can come up deep
inside one. To hand it to an agent, Race abandons the turn, puts everything back
as it was when the turn began, and runs the turn again once it has the answer,
with the same dice and the same earlier answers. Turns take microseconds and few
hold a choice, so this is cheap, and it needs no threads or changes to powers.
"""
import random

from Events import RaceEndEvent
from rl.encoding import HEURISTIC, KIND_INDEX, RANDOM, Encoding
from sim.runner import setup_game


class Paused(BaseException):
    """Unwinds the engine when a learner has to choose. Not an Exception, so nothing swallows it."""


class Dice:
    """The race's random numbers, able to repeat the ones drawn so far this turn."""

    def __init__(self, rng):
        self.rng = rng
        self.drawn = []
        self.next = 0

    def rewind(self):
        self.next = 0

    def forget(self):
        self.drawn.clear()
        self.next = 0

    def _index(self, count):
        if self.next == len(self.drawn):
            self.drawn.append(self.rng.choice(range(count)))
        self.next += 1
        return self.drawn[self.next - 1]

    def randint(self, low, high):
        if self.next == len(self.drawn):
            self.drawn.append(self.rng.randint(low, high))
        self.next += 1
        return self.drawn[self.next - 1]

    def choice(self, options):
        return options[self._index(len(options))]

    def choices(self, options, weights):
        if self.next == len(self.drawn):
            self.drawn.append(self.rng.choices(range(len(options)), weights=weights)[0])
        self.next += 1
        return [options[self.drawn[self.next - 1]]]


def _copy_state(thing):
    state = thing.__dict__.copy()
    for name, value in state.items():
        if type(value) in (list, dict, set):
            state[name] = value.copy()
    return state


class Checkpoint:
    """The race at the start of a turn. Restores objects in place, so references to them stay good."""

    # The game's own containers, which turns change in place.
    CONTAINERS = ("finish_order", "bombs", "seen_chain_states", "seen_track_states", "romantic_seen_states",
                  "extra_turns")

    def __init__(self, game):
        self.game = game
        self.event_bus = None
        self.save()

    def save(self):
        game = self.game
        if game.event_bus is not self.event_bus:  # new at the start, and when a racer gains a power
            self.event_bus = game.event_bus
            # A power with nothing but its owner has no state to save.
            self.powers = [p for racer in game.racers for p in racer.powers if len(p.__dict__) > 1]
        self.game_state = game.__dict__.copy()
        for name in self.CONTAINERS:
            self.game_state[name] = self.game_state[name].copy()
        self.racer_states = [racer.__dict__.copy() for racer in game.racers]
        self.power_states = [_copy_state(power) for power in self.powers]

    def restore(self):
        game = self.game
        game.__dict__.update(self.game_state)
        for name in self.CONTAINERS:
            setattr(game, name, self.game_state[name].copy())
        for racer, state in zip(game.racers, self.racer_states):
            racer.__dict__.update(state)
        for power, state in zip(self.powers, self.power_states):
            for name, value in state.items():
                power.__dict__[name] = value.copy() if type(value) in (list, dict, set) else value


class Race:
    """
    learners="all" asks for every player's choices (self-play). learners="focus" asks
    only for the config's focus racers, and the built-in logic plays everyone else.

        race = Race(config)
        race.reset(game=0)
        while not race.over:
            race.step(pick(race.legal))   # race.seat, race.kind, race.features, race.racer_ids
        race.points                       # each seat's score
    """

    def __init__(self, config, learners="all", encoding=None):
        if learners not in ("all", "focus"):
            raise ValueError('learners must be "all" or "focus".')
        if learners == "focus" and not config.focus:
            raise ValueError('learners="focus" needs at least one focus racer.')
        self.config = config
        self.learners = learners
        self.focus_names = {entry.name for entry in config.focus}
        self.encoding = encoding or Encoding(config.track, config.racers_per_game)
        self.over = True

    def reset(self, game):
        """Start this game number and run to its first choice. It can end without one."""
        self.game_number = game
        self.game = setup_game(self.config, game, keep_log=False)
        self.game.rng = self.dice = Dice(self.game.rng)
        self.game.decider = self._decide
        self.seat_of = {
            id(racer): seat for seat, racer in enumerate(self.game.racers)
            if self.learners == "all" or racer.name in self.focus_names
        }
        self.policy_rng = None  # made when a RANDOM action first needs it
        self.answers = []
        self.next_answer = 0
        self.started = False
        self.over = False
        self.reported = [0] * len(self.game.racers)
        self.checkpoint = Checkpoint(self.game)
        self._run()

    @property
    def points(self):
        return [racer.points for racer in self.game.racers]

    def step(self, action):
        """Answer the current choice, then run to the next one or the end of the race."""
        if self.over:
            raise RuntimeError("This race is over; call reset().")
        if action == RANDOM:
            # Its own generator, so random play never touches the dice.
            self.policy_rng = self.policy_rng or random.Random(self.game_number)
            action = self.policy_rng.choice(list(self.legal))
        if action == HEURISTIC:
            self.answers.append(Ellipsis)
        elif action in self.legal:
            self.answers.append(self.legal[action])
        else:
            raise ValueError(f"Action {action} isn't legal for {self.kind!r}; legal: {sorted(self.legal)}.")
        self._run()

    def take_rewards(self):
        """Points each seat has gained (or lost) since this was last called."""
        points = self.points
        rewards = [now - before for now, before in zip(points, self.reported)]
        self.reported = points
        return rewards

    def _decide(self, game, racer, kind, options, default, value):
        seat = self.seat_of.get(id(racer))
        if seat is None:
            return default()

        if self.next_answer < len(self.answers):
            answer = self.answers[self.next_answer]
            self.next_answer += 1
            return default() if answer is Ellipsis else answer

        # Describe the race now, mid-turn, before the turn is rolled back.
        self.seat, self.kind, self.kind_index = seat, kind, KIND_INDEX[kind]
        self.legal = self.encoding.actions(game, seat, kind, options)
        self.features, self.racer_ids = self.encoding.observe(game, seat, kind, value)
        raise Paused

    def _run(self):
        game = self.game
        self.next_answer = 0
        self.dice.rewind()
        while True:
            try:
                if not self.started:
                    game.start_race()
                    self.started = True
                elif game.can_continue():
                    game.take_turn()
                else:
                    game.emit(RaceEndEvent())
                    self.over = True
                    return
            except Paused:
                self.checkpoint.restore()
                return

            # The turn is done, so the next one starts from here.
            if self.answers:
                self.answers.clear()
                self.next_answer = 0
            self.dice.forget()
            self.checkpoint.save()
