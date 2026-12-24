"""
Turn-by-turn recordings of single games, for the viewer's replay page.

A game is re-run from (seed, game number) exactly as it ran in its batch. Every
line the engine writes to game.log becomes a frame holding the board at that
moment, so the animation and the log always line up. The engine is untouched:
the recorder only swaps game.log for a list that takes a snapshot on append,
and listens for StartTurnEvent to know whose turn it is.
"""
from Events import StartTurnEvent
from Powers import CrossingGuardPower
from Twists import CARDS

from sim import settings
from sim.runner import lineup_for, setup_game
from sim.tracks import spaces_to_json, track_to_json

# Stop scanning for matching games after this many, so a filter that matches
# nothing (a racer who isn't in the run) still answers quickly.
MAX_SCAN = 20_000


def racer_status(racer):
    if racer.finished:
        return "finished"
    if racer.eliminated:
        return "eliminated"
    if racer.is_tripped:
        return "tripped"
    return ""


def crosswalk_of(racers):
    """The space a Crossing Guard among these racers has marked, or None."""
    return next(
        (p.crosswalk_position for r in racers for p in r.powers
         if isinstance(p, CrossingGuardPower) and p.crosswalk_position is not None),
        None,
    )


class _RecordingLog(list):
    def __init__(self, recorder):
        super().__init__()
        self._recorder = recorder

    def append(self, text):
        super().append(text)
        self._recorder.snapshot(text)


class Recorder:
    def __init__(self, game):
        self.game = game
        self.track = game.track
        self.left_before = set()  # seats eliminated before Mirror World turned the race around
        self.crosswalk = None  # as it was numbered before that, and in the first race if there are two
        self.actor = None
        self.frames = []
        # Not a power, so Null must never switch it off: always=True.
        game.event_bus.on(StartTurnEvent, self._start_turn, priority=-1000, always=True)
        game.log = _RecordingLog(self)

    def _start_turn(self, game, event):
        self.actor = next(i for i, r in enumerate(game.seats) if r is event.racer)

    def state(self):
        game = self.game
        seat_of = {id(r): i for i, r in enumerate(game.seats)}
        state = {
            "positions": [r.position for r in game.seats],
            "status": [racer_status(r) for r in game.seats],
            "points": [r.points for r in game.seats],
            "finish_order": [seat_of[id(r)] for r in game.finish_order],
            "bombs": sorted(game.bombs),
        }
        finale = game.seats is not game.racers
        crosswalk = crosswalk_of(game.racers)
        if finale:  # a new race, with its own crosswalk or none
            state["crosswalk"] = crosswalk
            for racer in game.twist.others:
                state["status"][seat_of[id(racer)]] = "watching"
        elif crosswalk is not None:
            self.crosswalk = game.track.length - crosswalk if game.track.turned else crosswalk
        if game.twist is not None:
            state["twists"] = [CARDS[card].name for card in game.twist.drawn]
            if game.track is not self.track:  # a card changed the board
                state["spaces"] = spaces_to_json(game.track)
            if game.twist.weremouth is not None:
                state["weremouth"] = game.twist.weremouth
            if game.track.turned:
                # Every position now counts from the other end, also for tokens that were out by then.
                state["turned"] = True
                for seat in self.left_before:
                    state["positions"][seat] = game.track.length - state["positions"][seat]
            else:
                self.left_before = {seat for seat, r in enumerate(game.seats) if r.eliminated}
        return state

    def snapshot(self, text):
        self.frames.append({"text": text, "turn": self.game.turn_number, "actor": self.actor, **self.state()})


def record_game(config, index):
    """Re-run one game of a batch and return every frame of it as JSON-ready data."""
    with settings.applied(config.overrides, exclusive=True):
        game = setup_game(config, index)
        recorder = Recorder(game)
        initial = recorder.state()

        error = None
        try:
            results = game.run_race()
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            results = game.get_results()

    seat_of = {id(r): i for i, r in enumerate(game.seats)}
    return {
        "game": index,
        "seed": config.seed,
        "track": track_to_json(config.track),
        "places_to_award": config.places_to_award,
        "racers": [{"name": r.name, "seat": seat} for seat, r in enumerate(game.seats, 1)],
        "crosswalk": recorder.crosswalk,
        "initial": initial,
        "frames": recorder.frames,
        "results": [
            {"seat": seat_of[id(r)], "place": place, "points": r.points, "status": racer_status(r)}
            for place, r in enumerate(results, 1)
        ],
        "turns": game.turn_number - 1,
        "stalled": error is None and not game.race_over(),
        "error": error,
    }


def find_games(config, racer=None, start=0, limit=20):
    """
    Game numbers (with their lineups) from `start` on, optionally only games
    `racer` was in. Lineups come from the seed alone, so nothing is simulated.
    Returns (games, next_start), where next_start is None at the end of the batch.
    """
    games = []
    index = max(0, start)
    stop = min(config.games, index + MAX_SCAN)
    while index < stop and len(games) < limit:
        lineup, _, _ = lineup_for(config, index)
        names = [entry.name for entry in lineup]
        if racer is None or racer in names:
            games.append({"game": index, "lineup": names})
        index += 1
    return games, (index if index < config.games else None)
