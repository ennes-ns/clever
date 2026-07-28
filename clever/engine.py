"""Game state and rules for Clever.

Deliberately models a single player over the full six rounds: three dice
picks per round plus everything the bonus chain hands out. That is the solo
game, and it is the right harness for judging a sheet — the passing of dice
between players adds volume but does not change which sheet is better.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from .model import (
    ANY_6,
    ANY_X,
    BONUS_TARGET,
    BLUE_X,
    FOX,
    GREEN_X,
    ORANGE_4,
    ORANGE_5,
    ORANGE_6,
    PLUS1,
    JOKERS,
    PURPLE_6,
    REROLL,
    Sheet,
    YELLOW_X,
)

DICE = ("white", "yellow", "blue", "green", "orange", "purple")


@dataclass
class Placement:
    """A single entry on the sheet."""

    colour: str
    detail: object = None  # cell coords for yellow/blue, value for the rows


@dataclass
class GameState:
    sheet: Sheet
    yellow_crossed: set[tuple[int, int]] = field(default_factory=set)
    blue_crossed: set[tuple[int, int]] = field(default_factory=set)
    green_count: int = 0
    orange_values: list[int] = field(default_factory=list)
    purple_values: list[int] = field(default_factory=list)
    foxes: int = 0
    rerolls: int = 0
    plus_ones: int = 0
    # Fraction of the game already played, 0.0 at the first roll and 1.0 in
    # the last round. Drives how optimistic the bot is allowed to be about
    # fields it has not finished yet.
    progress: float = 0.0

    def __post_init__(self) -> None:
        if not self.yellow_crossed:
            self.yellow_crossed = set(self.sheet.yellow.pre_crossed())

    def copy(self) -> "GameState":
        return GameState(
            sheet=self.sheet,
            yellow_crossed=set(self.yellow_crossed),
            blue_crossed=set(self.blue_crossed),
            green_count=self.green_count,
            orange_values=list(self.orange_values),
            purple_values=list(self.purple_values),
            foxes=self.foxes,
            rerolls=self.rerolls,
            plus_ones=self.plus_ones,
            progress=self.progress,
        )

    # -- scoring -----------------------------------------------------------

    def yellow_score(self) -> int:
        y = self.sheet.yellow
        total = 0
        for c in range(4):
            column = [(r, c) for r in range(4)]
            if all(cell in self.yellow_crossed for cell in column):
                total += y.col_score[c]
        return total

    def blue_score(self) -> int:
        n = len([c for c in self.blue_crossed])
        table = self.sheet.blue.score_by_count
        return table[min(n, len(table) - 1)]

    def green_score(self) -> int:
        if self.green_count == 0:
            return 0
        return self.sheet.green.score[self.green_count - 1]

    def orange_score(self) -> int:
        mult = self.sheet.orange.multiplier
        return sum(v * mult[i] for i, v in enumerate(self.orange_values))

    def purple_score(self) -> int:
        return sum(self.purple_values)

    def field_scores(self) -> dict[str, int]:
        return {
            "yellow": self.yellow_score(),
            "blue": self.blue_score(),
            "green": self.green_score(),
            "orange": self.orange_score(),
            "purple": self.purple_score(),
        }

    def fox_score(self) -> int:
        if self.foxes == 0:
            return 0
        return self.foxes * min(self.field_scores().values())

    def total_score(self) -> int:
        return sum(self.field_scores().values()) + self.fox_score()

    # -- legal entries -----------------------------------------------------

    def yellow_options(self, value: int) -> list[Placement]:
        y = self.sheet.yellow
        return [
            Placement("yellow", (r, c))
            for (r, c) in y.cells()
            if y.grid[r][c] == value and (r, c) not in self.yellow_crossed
        ]

    def yellow_free_options(self) -> list[Placement]:
        y = self.sheet.yellow
        return [
            Placement("yellow", cell)
            for cell in y.cells()
            if cell not in self.yellow_crossed
        ]

    def blue_options(self, total: int) -> list[Placement]:
        b = self.sheet.blue
        return [
            Placement("blue", (r, c))
            for (r, c) in b.cells()
            if b.grid[r][c] == total and (r, c) not in self.blue_crossed
        ]

    def blue_free_options(self) -> list[Placement]:
        b = self.sheet.blue
        return [
            Placement("blue", cell)
            for cell in b.cells()
            if cell not in self.blue_crossed
        ]

    def green_ok(self, value: int) -> bool:
        g = self.sheet.green
        if self.green_count >= len(g.threshold):
            return False
        return value >= g.threshold[self.green_count]

    def orange_ok(self) -> bool:
        return len(self.orange_values) < len(self.sheet.orange.multiplier)

    def purple_ok(self, value: int) -> bool:
        if len(self.purple_values) >= len(self.sheet.purple.bonus):
            return False
        if not self.purple_values:
            return True
        last = self.purple_values[-1]
        if last == 6:
            return True  # a 6 restarts the run, so anything may follow it
        return value == 6 or value > last

    # -- applying an entry -------------------------------------------------

    def apply(self, placement: Placement) -> list[str]:
        """Write one entry and return the bonus codes it triggers."""
        if placement.colour == "yellow":
            return self._apply_yellow(placement.detail)
        if placement.colour == "blue":
            return self._apply_blue(placement.detail)
        if placement.colour == "green":
            return self._apply_green()
        if placement.colour == "orange":
            return self._apply_orange(placement.detail)
        if placement.colour == "purple":
            return self._apply_purple(placement.detail)
        raise ValueError(f"unknown colour {placement.colour}")

    def _apply_yellow(self, cell: tuple[int, int]) -> list[str]:
        y = self.sheet.yellow
        self.yellow_crossed.add(cell)
        bonuses: list[str] = []
        r, _ = cell
        row = [(r, c) for c in range(4)]
        if all(x in self.yellow_crossed for x in row) and y.row_bonus[r]:
            bonuses.append(y.row_bonus[r])
        if y.diag_bonus and cell in y.diag_cells:
            if all(x in self.yellow_crossed for x in y.diag_cells):
                bonuses.append(y.diag_bonus)
        return bonuses

    def _apply_blue(self, cell: tuple[int, int]) -> list[str]:
        b = self.sheet.blue
        self.blue_crossed.add(cell)
        bonuses: list[str] = []
        r, c = cell
        row = [(r, cc) for cc in range(len(b.grid[r])) if b.grid[r][cc] is not None]
        if all(x in self.blue_crossed for x in row) and b.row_bonus[r]:
            bonuses.append(b.row_bonus[r])
        col = [(rr, c) for rr in range(len(b.grid)) if b.grid[rr][c] is not None]
        if all(x in self.blue_crossed for x in col) and b.col_bonus[c]:
            bonuses.append(b.col_bonus[c])
        return bonuses

    def _apply_green(self) -> list[str]:
        g = self.sheet.green
        idx = self.green_count
        self.green_count += 1
        return [g.bonus[idx]] if g.bonus[idx] else []

    def _apply_orange(self, value: int) -> list[str]:
        o = self.sheet.orange
        idx = len(self.orange_values)
        self.orange_values.append(value)
        return [o.bonus[idx]] if o.bonus[idx] else []

    def _apply_purple(self, value: int) -> list[str]:
        p = self.sheet.purple
        idx = len(self.purple_values)
        self.purple_values.append(value)
        return [p.bonus[idx]] if p.bonus[idx] else []


def free_entry_placements(state: GameState, bonus: str) -> list[Placement]:
    """The entries a free-entry bonus may be spent on.

    The round track's two jokers are the wide cases. A joker cross goes in
    any field where an entry is just a cross — yellow, blue, green — but not
    into orange or purple, which need a value written. A joker six is a die
    showing 6 and so goes wherever a 6 can: it crosses a yellow 6, clears any
    green threshold, and writes a 6 in orange or purple. Blue is out, since
    blue reads the sum of two dice rather than one value.
    """
    if bonus == ANY_X:
        options = state.yellow_free_options() + state.blue_free_options()
        if state.green_count < len(state.sheet.green.threshold):
            options.append(Placement("green"))
        return options
    if bonus == ANY_6:
        options = state.yellow_options(6)
        if state.green_ok(6):
            options.append(Placement("green"))
        if state.orange_ok():
            options.append(Placement("orange", 6))
        if state.purple_ok(6):
            options.append(Placement("purple", 6))
        return options
    if bonus == YELLOW_X:
        return state.yellow_free_options()
    if bonus == BLUE_X:
        return state.blue_free_options()
    if bonus == GREEN_X:
        # A free green cross ignores the threshold.
        if state.green_count < len(state.sheet.green.threshold):
            return [Placement("green")]
        return []
    if bonus in (ORANGE_4, ORANGE_5, ORANGE_6):
        value = {ORANGE_4: 4, ORANGE_5: 5, ORANGE_6: 6}[bonus]
        return [Placement("orange", value)] if state.orange_ok() else []
    if bonus == PURPLE_6:
        # A 6 is always legal in purple: it resets the run.
        return [Placement("purple", 6)] if state.purple_ok(6) else []
    return []


def resolve_bonuses(state: GameState, bonuses: list[str], chooser) -> None:
    """Work through a bonus chain. `chooser(state, options)` picks a placement.

    Free entries can complete a row and hand out further bonuses, so this
    runs as a queue until it drains.
    """
    queue = list(bonuses)
    guard = 0
    while queue:
        guard += 1
        if guard > 64:  # a chain this long means a malformed sheet
            break
        bonus = queue.pop(0)
        if bonus == REROLL:
            state.rerolls += 1
        elif bonus == PLUS1:
            state.plus_ones += 1
        elif bonus == FOX:
            state.foxes += 1
        elif bonus in BONUS_TARGET or bonus in JOKERS:
            options = free_entry_placements(state, bonus)
            if not options:
                continue
            chosen = chooser(state, options)
            if chosen is None:
                continue
            queue.extend(state.apply(chosen))


# -- dice ------------------------------------------------------------------


def roll(dice: list[str], rng: random.Random) -> dict[str, int]:
    return {d: rng.randint(1, 6) for d in dice}


def die_placements(state: GameState, colour: str, value: int, roll_values: dict[str, int]) -> list[tuple[Placement, str]]:
    """Entries available if this die is spent. Returns (placement, colour used).

    The white die is a joker for any colour. Blue always needs the blue and
    white dice together and crosses their sum, so either of the two can be
    the die you spend.
    """
    out: list[tuple[Placement, str]] = []
    as_colours = list(("yellow", "blue", "green", "orange", "purple")) if colour == "white" else [colour]

    for used in as_colours:
        if used == "blue":
            if "blue" in roll_values and "white" in roll_values:
                total = roll_values["blue"] + roll_values["white"]
                out.extend((p, "blue") for p in state.blue_options(total))
            continue
        v = value
        if used == "yellow":
            out.extend((p, "yellow") for p in state.yellow_options(v))
        elif used == "green":
            if state.green_ok(v):
                out.append((Placement("green"), "green"))
        elif used == "orange":
            if state.orange_ok():
                out.append((Placement("orange", v), "orange"))
        elif used == "purple":
            if state.purple_ok(v):
                out.append((Placement("purple", v), "purple"))
    return out
