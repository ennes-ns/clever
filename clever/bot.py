"""A heuristic player, plus the turn structure of a full game.

The bot is not optimal and does not need to be. It needs to be *fair*: the
same policy plays every sheet, so a sheet that scores higher under this bot
really does hand out more value.

What it must not have is a blind spot. Blue and green pay out on a convex
ladder — the first cross in blue is worth a single point, the eleventh is
worth ten — so a bot that only ever looks at the points it banks this second
would never touch either field, and every change to their layout would be
invisible to the balance check. The evaluation therefore blends banked points
with what each field's ladder pays per entry on average, which prices an
early investment at roughly what it is really worth.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from functools import lru_cache

from .engine import (
    DICE,
    GameState,
    Placement,
    die_placements,
    resolve_bonuses,
    roll,
)
from .model import (
    ANY_6,
    ANY_X,
    FOX,
    ORANGE_4,
    ORANGE_5,
    ORANGE_6,
    PLUS1,
    PURPLE_6,
    REROLL,
    Sheet,
)

# Static worth of each bonus icon, in points. A free entry is worth more
# than the points it writes: it is an extra die out of thin air, and it can
# complete a row that hands out another bonus. Chaining is where the game's
# big scores come from, so these are priced well above their face value.
# These, and the weights below, were found by random search against
# self-play score on the original sheet (tools/tune_bot.py) rather than
# guessed. See README for what the search did and did not settle.
BONUS_VALUE = {
    REROLL: 2.0,
    PLUS1: 2.0,
    FOX: 14.4,
    "yellowX": 14.1,
    "blueX": 14.1,
    "greenX": 15.2,
    ORANGE_4: 12.7,
    ORANGE_5: 14.1,
    ORANGE_6: 15.2,
    PURPLE_6: 14.1,
    # The round jokers are strictly better than a colour-specific free entry:
    # they buy the same thing without dictating where it goes. Priced just
    # above the best of them.
    ANY_X: 16.0,
    ANY_6: 16.0,
}

# How much a field is judged on its ladder rather than on banked points.
# High at the start of the game — there is still time to finish a field, so
# an early cross in green really is worth its share of the eventual 66 — and
# low at the end, when only what is actually banked can still be scored.
OPTIMISM_EARLY = 0.62
OPTIMISM_LATE = 0.20


def optimism(progress: float) -> float:
    return OPTIMISM_EARLY + (OPTIMISM_LATE - OPTIMISM_EARLY) * progress


ANTICIPATION = 0.40  # weight on progress towards a bonus
LOOKAHEAD_DECAY = 0.48  # how fast an upcoming row-field bonus loses its pull
REROLL_FLOOR = 7.7  # burn a re-roll if the best move is worth less than this
PLUS_ONE_FLOOR = 9.5  # only shop for a +1 when the plain moves are poor
AVG_DIE = 3.5

# Worth of one more pick this turn. Choosing a high die knocks every lower
# die off the table, which can end your own turn after a single placement —
# so a move has to be judged on what it leaves behind as well as what it
# scores. Without this the bot throws away roughly a third of its dice.
CONTINUATION = 3.2


def _progress_credit(bonus: str | None, done: int, size: int) -> float:
    """Credit for being part-way to a bonus: each step earns its share."""
    if not bonus or done >= size:
        return 0.0
    return ANTICIPATION * BONUS_VALUE.get(bonus, 5.0) * (done / size)


def _upcoming_credit(bonuses: list[str | None], filled: int) -> float:
    """Pull towards the next bonuses ahead in a green/orange/purple row."""
    total = 0.0
    for step, index in enumerate(range(filled, min(filled + 3, len(bonuses)))):
        bonus = bonuses[index]
        if bonus:
            total += BONUS_VALUE.get(bonus, 5.0) * LOOKAHEAD_DECAY ** (step + 1)
    return total


def _ladder_value(
    banked: float, ceiling: float, filled: int, capacity: int, progress: float
) -> float:
    """Blend what a field has banked with what its ladder pays on average.

    Blue and green pay out convexly: the first cross in blue is worth one
    point, the eleventh is worth ten. Judging a field purely on banked points
    makes those first crosses look worthless and the bot never starts them.
    Judging purely on the ladder average overvalues a half-finished field
    that will never pay out. Blending the two prices an early investment at
    roughly what a human reads it as.
    """
    w = optimism(progress)
    per_entry = ceiling / capacity if capacity else 0.0
    return (1.0 - w) * banked + w * per_entry * filled


def _yellow_potential(state: GameState) -> float:
    """Yellow only pays for *complete* columns, so value it per column.

    Judging yellow on how many cells are crossed rewards scattering, and a
    scattered yellow field scores nothing at all: a bot spreading its
    crosses evenly finished zero columns in a quarter of its games. Squaring
    each column's progress makes the fourth cross in a column worth far more
    than the first in a fresh one, which is how the field actually pays.

    `banked + w * reachable` looks unlike the `_ladder_value` blend the other
    fields use, but it is the same thing: that blend is
    `(1-w)*banked + w*estimate`, and yellow's estimate of its eventual score
    is `banked + reachable` — the columns already paid for, plus partial
    credit for the ones still open. Substituting cancels the banked terms.

    `done` counts the pre-crossed cell as well, so a fresh column starts at
    1/4. That is not a distortion: every sheet pre-crosses a whole diagonal,
    so all four columns start level, and a pre-crossed cell really does
    count towards completing its column.
    """
    y = state.sheet.yellow
    banked = float(state.yellow_score())
    reachable = 0.0
    for c in range(4):
        column = [(r, c) for r in range(4)]
        done = sum(1 for cell in column if cell in state.yellow_crossed)
        if done < len(column):
            reachable += y.col_score[c] * (done / len(column)) ** 2
    total = banked + optimism(state.progress) * reachable

    for r in range(4):
        bonus = y.row_bonus[r]
        if not bonus:
            continue
        row = [(r, c) for c in range(4)]
        done = sum(1 for cell in row if cell in state.yellow_crossed)
        total += _progress_credit(bonus, done, len(row))
    if y.diag_bonus:
        done = sum(1 for cell in y.diag_cells if cell in state.yellow_crossed)
        total += _progress_credit(y.diag_bonus, done, len(y.diag_cells))
    return total


def _blue_potential(state: GameState) -> float:
    b = state.sheet.blue
    cells = b.cells()
    n = len(state.blue_crossed)
    banked = float(state.blue_score())
    total = _ladder_value(banked, float(b.score_by_count[-1]), n, len(cells), state.progress)

    for r in range(len(b.grid)):
        bonus = b.row_bonus[r]
        if not bonus:
            continue
        row = [(r, c) for c in range(len(b.grid[r])) if b.grid[r][c] is not None]
        done = sum(1 for cell in row if cell in state.blue_crossed)
        total += _progress_credit(bonus, done, len(row))
    for c in range(len(b.grid[0])):
        bonus = b.col_bonus[c]
        if not bonus:
            continue
        col = [(r, c) for r in range(len(b.grid)) if b.grid[r][c] is not None]
        if not col:
            continue
        done = sum(1 for cell in col if cell in state.blue_crossed)
        total += _progress_credit(bonus, done, len(col))
    return total


def _green_potential(state: GameState) -> float:
    g = state.sheet.green
    n = state.green_count
    banked = float(g.score[n - 1]) if n > 0 else 0.0
    ladder = _ladder_value(banked, float(g.score[-1]), n, len(g.score), state.progress)
    return ladder + _upcoming_credit(g.bonus, n)


def _orange_potential(state: GameState) -> float:
    o = state.sheet.orange
    n = len(state.orange_values)
    banked = float(state.orange_score())
    ceiling = sum(o.multiplier) * AVG_DIE
    ladder = _ladder_value(banked, ceiling, n, len(o.multiplier), state.progress)
    return ladder + _upcoming_credit(o.bonus, n)


def _purple_potential(state: GameState) -> float:
    p = state.sheet.purple
    n = len(state.purple_values)
    banked = float(state.purple_score())
    ceiling = len(p.bonus) * (AVG_DIE + 0.6)  # purple values trend upwards
    ladder = _ladder_value(banked, ceiling, n, len(p.bonus), state.progress)
    return ladder + _upcoming_credit(p.bonus, n)


def evaluate(state: GameState) -> float:
    """Estimated eventual worth of this sheet position."""
    fields = [
        _yellow_potential(state),
        _blue_potential(state),
        _green_potential(state),
        _orange_potential(state),
        _purple_potential(state),
    ]
    total = sum(fields)
    if state.foxes:
        # A fox pays out the weakest field. Early on every field is near
        # zero, so blend in the average to keep foxes from looking worthless
        # in round one.
        weakest = min(fields)
        typical = total / len(fields)
        total += state.foxes * max(weakest, 0.25 * typical)
    total += state.rerolls * BONUS_VALUE[REROLL]
    total += state.plus_ones * BONUS_VALUE[PLUS1]
    return total


@lru_cache(maxsize=None)
def _make_chooser(depth: int):
    """Spend a free entry on the square that looks best.

    A free cross can complete a row and pay out another bonus. At depth 0
    the chooser scores an option without ever resolving what it triggers,
    and that is worse than merely blind: `_progress_credit` pays for being
    part-way to a bonus and drops to zero once the row is full, so an
    unresolved completion reads as a small *loss*. The bot was being steered
    away from exactly the cascades the game is built around. From depth 1 up
    the option is scored with its chain played out, which is what fixes it.

    Note that `resolve_bonuses` drains its own queue, so the chain itself is
    always followed to the end — at every depth, and on the real state. What
    `depth` buys is how well the choices *inside* that probed chain are made:
    a free cross handed out by the chain is placed by a depth-1 chooser, and
    so on down. The recursion terminates because depth strictly decreases and
    stops at 0.

    Cached per depth: the chain is walked inside the option loop, so
    rebuilding the closure there would allocate one per candidate square.
    """

    def chooser(state: GameState, options: list[Placement]) -> Placement | None:
        best, best_value = None, float("-inf")
        for option in options:
            probe = state.copy()
            triggered = probe.apply(option)
            if triggered and depth > 0:
                resolve_bonuses(probe, triggered, _make_chooser(depth - 1))
            value = evaluate(probe)
            if value > best_value:
                best, best_value = option, value
        return best

    return chooser


# Two is where the recursion stops changing anything: over 400 games on the
# original sheet, depth 0 averages 95.2, depth 1 averages 99.2, and depths 2,
# 3 and 4 play the identical games at 99.3. A chain that hands out a free
# entry which hands out another is rare enough that a third level of
# lookahead never gets consulted.
CHAIN_DEPTH = 2

_greedy_chooser = _make_chooser(CHAIN_DEPTH)


@dataclass
class Move:
    die: str
    placement: Placement
    gain: float
    uses_plus_one: bool = False
    survivors: int = 0  # dice still on the table after this pick

    def value(self, picks_left: int) -> float:
        """Immediate gain plus what the rest of the turn is still worth."""
        return self.gain + CONTINUATION * min(picks_left, self.survivors)


def _survivors(values: dict[str, int], die: str) -> int:
    """Dice left on the table once `die` is taken and the lower ones drop."""
    cut = values[die]
    return sum(1 for d, v in values.items() if d != die and v >= cut)


def _moves_for_roll(
    state: GameState, values: dict[str, int], baseline: float, plus_one: bool
) -> list[Move]:
    moves: list[Move] = []
    for die, value in values.items():
        placements = die_placements(state, die, value, values)
        if not placements:
            continue
        survivors = _survivors(values, die)
        for placement, _colour in placements:
            probe = state.copy()
            if plus_one:
                probe.plus_ones -= 1
            bonuses = probe.apply(placement)
            resolve_bonuses(probe, bonuses, _greedy_chooser)
            moves.append(
                Move(die, placement, evaluate(probe) - baseline, plus_one, survivors)
            )
    return moves


def best_move(
    state: GameState, values: dict[str, int], picks_left: int = 0
) -> Move | None:
    baseline = evaluate(state)
    moves = _moves_for_roll(state, values, baseline, plus_one=False)
    best = max(moves, key=lambda m: m.value(picks_left), default=None)

    # Shopping for a +1 is expensive to search, so only do it when the plain
    # options are poor enough that a token might be worth burning.
    if state.plus_ones > 0 and (
        best is None or best.value(picks_left) < PLUS_ONE_FLOOR
    ):
        for die, value in values.items():
            if value >= 6:
                continue
            bumped = dict(values)
            bumped[die] = value + 1
            for move in _moves_for_roll(state, bumped, baseline, plus_one=True):
                if best is None or move.value(picks_left) > best.value(picks_left):
                    best = move
    return best


# --------------------------------------------------------------------------
# turn structure
# --------------------------------------------------------------------------


def _commit(state: GameState, move: Move) -> None:
    if move.uses_plus_one:
        state.plus_ones -= 1
    bonuses = state.apply(move.placement)
    resolve_bonuses(state, bonuses, _greedy_chooser)


def play_active_turn(state: GameState, rng: random.Random) -> None:
    """Our own turn: three picks, each one knocking the lower dice out."""
    available = list(DICE)
    for pick in range(3):
        if not available:
            break
        picks_left = 2 - pick
        values = roll(available, rng)
        move = best_move(state, values, picks_left)

        if state.rerolls > 0 and (
            move is None or move.value(picks_left) < REROLL_FLOOR
        ):
            state.rerolls -= 1
            values = roll(available, rng)
            move = best_move(state, values, picks_left)

        if move is None:
            break
        _commit(state, move)

        cut = values[move.die]
        available = [d for d in available if d != move.die and values[d] >= cut]


def opponent_platter(rng: random.Random) -> dict[str, int]:
    """Run an opponent's turn and return what they leave on the platter.

    The opponent picks without a plan — good enough, because all we need
    from them is a realistic spread of leftover dice.
    """
    available = list(DICE)
    platter: dict[str, int] = {}
    for _ in range(3):
        if not available:
            break
        values = roll(available, rng)
        die = rng.choice(available)
        cut = values[die]
        for d in available:
            if d != die and values[d] < cut:
                platter[d] = values[d]
        available = [d for d in available if d != die and values[d] >= cut]
    return platter


def take_from_platter(state: GameState, platter: dict[str, int]) -> None:
    """Passive turn: one die from what the active player discarded."""
    if not platter:
        return
    move = best_move(state, platter)
    if move is not None:
        _commit(state, move)


def rounds_for(players: int) -> int:
    """Fewer players, more rounds — as printed on the round track."""
    if players >= 4:
        return 4
    if players == 3:
        return 5
    return 6


def play_game(sheet: Sheet, rng: random.Random, players: int = 4) -> GameState:
    state = GameState(sheet=sheet)
    total_rounds = min(rounds_for(players), sheet.rounds)

    for round_index in range(total_rounds):
        state.progress = round_index / max(1, total_rounds - 1)
        play_active_turn(state, rng)
        for _ in range(players - 1):
            take_from_platter(state, opponent_platter(rng))
        if round_index < len(sheet.round_bonus):
            _apply_round_bonus(state, sheet.round_bonus[round_index])
    return state


def _apply_round_bonus(state: GameState, bonus: object) -> None:
    if not bonus:
        return
    if isinstance(bonus, list):
        # The sheet offers a choice; take whichever is worth more.
        best, best_value = None, float("-inf")
        for option in bonus:
            probe = state.copy()
            resolve_bonuses(probe, [option], _greedy_chooser)
            value = evaluate(probe)
            if value > best_value:
                best, best_value = option, value
        if best:
            resolve_bonuses(state, [best], _greedy_chooser)
        return
    resolve_bonuses(state, [bonus], _greedy_chooser)
