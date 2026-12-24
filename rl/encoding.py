"""
What an agent sees and the actions it can pick, as fixed-size arrays.

Everything is from the point of view of the player who is choosing: seat offset 0
is them, 1 is the racer to their left (next in turn order), and so on. An action
number therefore means the same thing whichever seat an agent is in.

Actions, for P racers per race:

    0                    no / don't use the power
    1                    yes
    2 to 7               the number 1 to 6 (a die to set or guess, or which bomb)
    8 to 6+P             the racer 1 to P-1 seats to the left
    then P-1 more        push that racer forward 1 (Traffic Cop)
    then P-1 more        pull that racer back 1 (Traffic Cop)
"""
from array import array

from Powers import CrossingGuardPower
from Twists import CARDS

# Sent instead of an action number, to have the simulator pick for this player.
HEURISTIC = -1  # what the built-in racer logic would do
RANDOM = -2     # any legal action

# Every kind of choice in the engine (the `kind` passed to Game.decide).
# Only add to the end: agents see a kind as its position in this list.
KINDS = (
    "dicemonger", "skip roll", "reroll", "roll again", "double", "save roll", "cheer", "duel", "swap",
    "hypnotize", "join pair", "move bomb", "snap", "ride", "direct traffic", "wrangle", "set die",
    "guess die", "diva swap", "trip leader", "grab", "drop in", "soulmate", "pick die",
    "make reroll", "copy power",
)
KIND_INDEX = {kind: i for i, kind in enumerate(KINDS)}

NO, YES, FIRST_NUMBER, FIRST_RACER = 0, 1, 1, 7  # number n is action 1 + n; offset k is action 7 + k

GLOBAL_FEATURES = ("spaces left / 30", "value / 10", "my turn", "scoring places left", "racers still in", "turn / 100")
DIE_FACES = 6  # the value again, one feature per number: easier to learn from than its size
RACER_FEATURES = ("position", "finished", "eliminated", "tripped", "points / 10", "virus", "their turn",
                  "power progress", "attached")
SPACE_FEATURES = ("moves me / 5", "trips me", "points", "bomb", "crosswalk")
LOOKAHEAD = 12  # spaces ahead of the chooser that are described


class Encoding:
    """Sizes and encoding for one track and number of racers."""

    def __init__(self, track, players):
        self.track = track
        self.players = players
        self.num_actions = FIRST_RACER + 1 + 3 * (players - 1)
        self.first_push = FIRST_RACER + players - 1
        self.first_pull = self.first_push + players - 1

        self.racer_start = len(GLOBAL_FEATURES) + DIE_FACES + len(KINDS)
        self.track_start = self.racer_start + players * len(RACER_FEATURES)
        self.num_features = self.track_start + LOOKAHEAD * len(SPACE_FEATURES)
        # Only a track with a twist has these, so agents for the others see what they always did:
        # which cards are drawn, then what each racer's die always shows (Randomness Ceased).
        self.cards = track.twist.cards if track.twist else ()
        if self.cards:
            self.num_features += len(self.cards) + players
        self.has_weremouth = "alchemy-lab" in self.cards  # and where its piece is
        if self.has_weremouth:
            self.num_features += 2
        self.has_finale = "season-finale" in self.cards  # and whether it's the second race
        if self.has_finale:
            self.num_features += 1

        self._faces = [[float(face == value) for face in range(1, DIE_FACES + 1)] for value in range(DIE_FACES + 1)]
        self._kinds = [[float(i == k) for i in range(len(KINDS))] for k in range(len(KINDS))]
        self._ahead = [self._spaces_ahead(track, position) for position in range(track.length + 1)]

    def _spaces_ahead(self, track, position):
        features = []
        for space in range(position + 1, position + 1 + LOOKAHEAD):
            effect = track.spaces.get(space)
            if effect is None:
                features += (0.0, 0.0, 0.0, 0.0, 0.0)
            else:
                carried = effect.warp - space if effect.warp is not None else effect.move
                features += (carried / 5, float(effect.trip), float(effect.points), 0.0, 0.0)
        return features

    def feature_names(self):
        names = list(GLOBAL_FEATURES) + [f"value is {face}" for face in range(1, DIE_FACES + 1)]
        names += [f"choice: {kind}" for kind in KINDS]
        names += [f"racer +{offset}: {name}" for offset in range(self.players) for name in RACER_FEATURES]
        names += [f"space +{ahead}: {name}" for ahead in range(1, LOOKAHEAD + 1) for name in SPACE_FEATURES]
        if self.cards:
            names += [f"twist: {CARDS[card].name}" for card in self.cards]
            names += [f"racer +{offset}: always rolls / {DIE_FACES}" for offset in range(self.players)]
        if self.has_weremouth:
            names += ["W.E.R.E.M.O.U.T.H. on the track", "W.E.R.E.M.O.U.T.H. position"]
        if self.has_finale:
            names += ["Season Finale's second race"]
        return names

    def actions(self, game, seat, kind, options):
        """{action number: option} for every legal pick."""
        players = self.players
        legal = {}
        for i, option in enumerate(options):
            if option is None or option is False:
                action = NO
            elif option is True:
                action = YES
            elif kind == "move bomb":
                action = FIRST_NUMBER + i
            elif kind == "join pair":
                # Named by the nearer (by seat) of the two racers standing there.
                action = FIRST_RACER + min(
                    (game.seats.index(racer) - seat) % players for racer in game.racers_at_position(option)
                )
            elif isinstance(option, int):
                action = FIRST_NUMBER + option
            elif isinstance(option, tuple):
                racer, direction = option
                first = self.first_push if direction > 0 else self.first_pull
                action = first + (game.seats.index(racer) - seat) % players
            else:
                action = FIRST_RACER + (game.seats.index(option) - seat) % players
            legal[action] = option
        return legal

    def observe(self, game, seat, kind, value):
        """(features, racer ids) as the player in this seat sees the race."""
        racers = game.seats[seat:] + game.seats[:seat]
        finale = game.seats is not game.racers
        watching = game.twist.others if finale else ()  # shown like racers who are eliminated
        length = self.track.length
        chooser = racers[0]
        position = min(chooser.position, length)
        current = game.racers[game.turn_index]

        attached = []
        progress = []
        for racer in racers:
            level = 0.0
            for power in () if racer in watching else racer.powers:
                progressed, other = power.public_state()
                level = max(level, progressed)
                if other is not None:
                    attached.append(other)
            progress.append(level)

        still_in = 0
        seats = []
        for racer, level in zip(racers, progress):
            eliminated = racer.eliminated or (racer in watching and not racer.finished)
            if not (racer.finished or eliminated):
                still_in += 1
            seats += (
                racer.position / length, racer.finished, eliminated, racer.is_tripped, racer.points / 10,
                racer.virus_skip_main_turn, racer is current, level, racer in attached,
            )

        features = [
            (length - position) / 30,
            value / 10,
            chooser is current,
            (game.places_to_award - len(game.finish_order)) / game.places_to_award,
            still_in / len(racers),
            game.turn_number / 100,
        ]
        features += self._faces[value if 0 < value <= DIE_FACES else 0]
        features += self._kinds[KIND_INDEX[kind]]
        features += seats
        # A Twist card can change the track during the race.
        features += self._ahead[position] if game.track is self.track else self._spaces_ahead(game.track, position)

        width = len(SPACE_FEATURES)
        for bomb in game.bombs:
            if 0 < bomb - position <= LOOKAHEAD:
                features[self.track_start + (bomb - position - 1) * width + 3] = 1.0
        for guard in game.holders(CrossingGuardPower):
            crosswalk = guard.get_power(CrossingGuardPower).crosswalk_position
            if crosswalk is not None and 0 < crosswalk - position <= LOOKAHEAD:
                features[self.track_start + (crosswalk - position - 1) * width + 4] = 1.0

        if self.cards:
            features += [card in game.twist.drawn for card in self.cards]
            features += [(game.fixed_roll(racer) or 0) / DIE_FACES for racer in racers]
        if self.has_weremouth:
            piece = game.twist.weremouth
            features += (piece is not None, (piece or 0) / length)
        if self.has_finale:
            features.append(finale)

        # A racer who gained a power shows as the racer it came from.
        shown = [racer.identifier if racer.power_from is None else racer.power_from for racer in racers]
        return array("f", features), array("h", shown)
