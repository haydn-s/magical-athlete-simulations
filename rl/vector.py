"""
Many races at once, spread over worker processes, for training at scale.

Every environment always has one player waiting to choose. All arrays live in
memory shared with the workers, so a step copies nothing between processes, and
numpy or torch can read them directly:

    env = make(num_envs=2048, track="whirly", include=["second-wind"])
    features = np.asarray(env.features)   # a live view, updated by every step

When a race ends, `done` is set, `rewards` holds its last points, and the
environment has already moved on to a new race: features, seat and mask describe
the new race's first choice. Races that give the learners nothing to choose are
skipped (about 1 in 20 when everyone learns).

Workers are started with spawn, so scripts need `if __name__ == "__main__":`.
"""
import multiprocessing
import os
import traceback
from array import array

from rl.encoding import Encoding
from rl.race import Race
from sim import batch, settings
from sim.runner import deck_for

# name -> (ctypes code, format, length of each environment's row)
ARRAYS = {
    "features": ("f", "f", lambda e: (e.num_features,)),
    "racer_ids": ("h", "h", lambda e: (e.players,)),
    "mask": ("B", "B", lambda e: (e.num_actions,)),
    "seat": ("h", "h", lambda e: ()),
    "kind": ("h", "h", lambda e: ()),
    "rewards": ("f", "f", lambda e: (e.players,)),
    "done": ("B", "B", lambda e: ()),
    "actions": ("h", "h", lambda e: ()),
}
MAX_EMPTY_RACES = 2000


def make(num_envs, num_workers=None, learners="all", track="wild", players=7, places=2, seed=0, **racers):
    """
    A VecEnv from the same settings as `python -m sim run`: focus, include, exclude, only,
    and overrides as (power class, setting, value), e.g. ("SisyphusPower", "STARTING_POINTS", 3).
    """
    config, _ = batch.build_config(games=1, track=track, players=players, places=places, seed=seed, **racers)
    return VecEnv(config, num_envs, num_workers=num_workers, learners=learners)


def _view(buffer, code, shape):
    return memoryview(buffer).cast("B").cast(code, shape=shape)


class _Slots:
    """The environments one worker (or an unparallel VecEnv) runs: a range of rows in the shared arrays."""

    def __init__(self, config, learners, num_envs, rows, buffers):
        self.races = [Race(config, learners) for _ in rows]
        self.rows = rows
        self.num_envs = num_envs
        self.games = list(rows)
        encoding = self.races[0].encoding
        self.players, self.width, self.num_actions = encoding.players, encoding.num_features, encoding.num_actions
        self.flat = {name: memoryview(buffers[name]).cast("B").cast(ARRAYS[name][1]) for name in ARRAYS}
        self.no_actions = bytes(self.num_actions)

    def reset(self):
        self.games = list(self.rows)
        for i, row in enumerate(self.rows):
            self._start(i)
            self.flat["done"][row] = 0
            self.flat["rewards"][row * self.players:(row + 1) * self.players] = array("f", bytes(4 * self.players))
            self._describe(self.races[i], row)

    def _start(self, i):
        # Environment e plays games e, e + num_envs, e + 2 * num_envs, and so on, so
        # results depend only on the seed, never on the number of workers.
        race = self.races[i]
        for _ in range(MAX_EMPTY_RACES):
            race.reset(self.games[i])
            self.games[i] += self.num_envs
            if not race.over:
                return
        raise RuntimeError(f"{MAX_EMPTY_RACES} races in a row gave the learners nothing to choose. "
                           "Pick racers whose powers involve a choice.")

    def step(self):
        actions, rewards, done, players = self.flat["actions"], self.flat["rewards"], self.flat["done"], self.players
        for i, row in enumerate(self.rows):
            race = self.races[i]
            race.step(actions[row])
            rewards[row * players:(row + 1) * players] = array("f", race.take_rewards())
            done[row] = race.over
            if race.over:
                self._start(i)
            self._describe(race, row)

    def _describe(self, race, row):
        flat, width, players, num_actions = self.flat, self.width, self.players, self.num_actions
        flat["features"][row * width:(row + 1) * width] = race.features
        flat["racer_ids"][row * players:(row + 1) * players] = race.racer_ids
        flat["seat"][row] = race.seat
        flat["kind"][row] = race.kind_index
        mask = flat["mask"]
        start = row * num_actions
        mask[start:start + num_actions] = self.no_actions
        for action in race.legal:
            mask[start + action] = 1


def _work(config, learners, num_envs, rows, buffers, pipe):
    try:
        with settings.applied(config.overrides):
            slots = _Slots(config, learners, num_envs, rows, buffers)
            commands = {b"r": slots.reset, b"s": slots.step}
            while True:
                command = pipe.recv_bytes()
                if command == b"q":
                    return
                commands[command]()
                pipe.send_bytes(b"")
    except (EOFError, KeyboardInterrupt):
        pass  # the parent is gone or stopping
    except Exception:
        pipe.send_bytes(traceback.format_exc().encode())


class VecEnv:
    """
    features   [envs, features]  what the choosing player sees (Encoding.feature_names())
    racer_ids  [envs, players]   racers by seat from the chooser's left, for an embedding
    mask       [envs, actions]   1 for each legal action
    seat       [envs]            who is choosing
    kind       [envs]            what about (index into KINDS)
    rewards    [envs, players]   points each seat gained in the last step, by seat
    done       [envs]            1 if that step ended the race
    actions    [envs]            write the picks here, or pass them to step()

    Use it in a `with` block, or call close(). num_workers=0 runs in this process.
    """

    def __init__(self, config, num_envs, num_workers=None, learners="all"):
        if num_workers is None:
            num_workers = max(1, (os.cpu_count() or 2) - 1)  # leave a core for the learner
        num_workers = min(num_workers, num_envs)
        if num_envs < 1 or num_workers < 0:
            raise ValueError("num_envs must be at least 1 and num_workers at least 0.")
        if num_workers == 0 and config.overrides:
            raise ValueError("Setting overrides need at least one worker process.")

        Race(config, learners)  # reports a bad setup here rather than in a worker
        self.config = config
        self.num_envs = num_envs
        self.num_workers = num_workers
        self.encoding = Encoding(config.track, config.racers_per_game)
        self.num_actions = self.encoding.num_actions
        self.num_features = self.encoding.num_features
        self.num_racer_ids = 1 + max(entry.identifier for entry in config.pool + config.focus + deck_for(config))

        buffers = {}
        for name, (ctype, code, row_shape) in ARRAYS.items():
            shape = (num_envs, *row_shape(self.encoding))
            size = 1
            for length in shape:
                size *= length
            buffers[name] = multiprocessing.RawArray(ctype, size)
            setattr(self, name, _view(buffers[name], code, shape))

        self._waiting = False
        self._pipes, self._workers, self._slots = [], [], None
        if num_workers == 0:
            self._slots = _Slots(config, learners, num_envs, range(num_envs), buffers)
            return

        # spawn, because forking a process that has loaded torch or started threads is unsafe
        context = multiprocessing.get_context("spawn")
        for w in range(num_workers):
            rows = range(w * num_envs // num_workers, (w + 1) * num_envs // num_workers)
            ours, theirs = context.Pipe()
            worker = context.Process(
                target=_work, args=(config, learners, num_envs, rows, buffers, theirs), daemon=True
            )
            worker.start()
            theirs.close()
            self._pipes.append(ours)
            self._workers.append(worker)

    def reset(self):
        """Start every environment from its first game."""
        self._send(b"r")
        self.receive()

    def step(self, actions=None):
        """Answer every environment's choice and wait for the next ones."""
        self.send(actions)
        self.receive()

    def send(self, actions=None):
        """Start a step without waiting, so the learner can work meanwhile. Finish it with receive()."""
        if actions is not None:
            if not isinstance(actions, (array, memoryview, bytes)) and not hasattr(actions, "__array__"):
                actions = array("h", actions)
            source = memoryview(actions)
            if source.shape != (self.num_envs,):
                raise ValueError(f"Expected {self.num_envs} actions, got shape {source.shape}.")
            if source.format != "h":
                source = array("h", source.tolist())
            self.actions[:] = source
        self._send(b"s")

    def _send(self, command):
        if self._waiting:
            raise RuntimeError("Call receive() before starting another step.")
        self._waiting = True
        if self._slots is not None:
            (self._slots.reset if command == b"r" else self._slots.step)()
        for pipe in self._pipes:
            pipe.send_bytes(command)

    def receive(self):
        """Wait for the step started by send()."""
        problems = []
        for pipe in self._pipes:
            try:
                problems.append(pipe.recv_bytes().decode())
            except EOFError:
                problems.append("A worker process stopped unexpectedly.")
        self._waiting = False
        if any(problems):
            self.close()
            raise RuntimeError("A simulation worker failed:\n" + next(p for p in problems if p))

    def close(self):
        for pipe in self._pipes:
            try:
                pipe.send_bytes(b"q")
            except (BrokenPipeError, OSError):
                pass
            pipe.close()
        for worker in self._workers:
            worker.join(timeout=5)
            if worker.is_alive():
                worker.terminate()
        self._pipes, self._workers = [], []

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()
