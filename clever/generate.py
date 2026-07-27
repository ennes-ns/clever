"""Generate a fresh Clever sheet that plays like the original.

The variation slider runs from 0 (byte-for-byte the original) to 1 (fully
reshuffled). Whatever the slider says, the generator only ever produces
layouts that satisfy the design rules read off the original sheet:

  1. No field ever grants a bonus in its own colour.
  2. Every colour receives exactly three free entries, from three different
     fields. Orange's three are the distinct values 4, 5 and 6.
  3. Exactly one fox per field, always deep in that field.
  4. The number of bonus slots per field is fixed (5/7/5/5/9), as is the
     pool of tokens: five re-rolls and six +1s.
  5. The first two boxes of green, orange and purple stay bare.
  6. Yellow holds each value 1-6 twice with no repeat in a row or column,
     and its column points follow the order of the column sums.

Because the slider only ever *mutates* a valid layout — swapping two bonuses
or sliding one to a free box, rejecting anything that breaks a rule — the
result is valid at every setting. The Monte Carlo check on top is what turns
"structurally sound" into "plays like the original".
"""

from __future__ import annotations

import copy
import random
from dataclasses import dataclass

from .model import (
    BONUS_TARGET,
    COLOURS,
    FOX,
    GRANT_POOL,
    BlueField,
    GreenField,
    OrangeField,
    PurpleField,
    Sheet,
    YellowField,
    original_sheet,
)

# (field, kind, index) addresses every place a bonus icon can be printed.
Slot = tuple[str, str, int]

ROW_FIELDS = ("green", "orange", "purple")
BOXES = 11
BARE_PREFIX = 2  # first two boxes of a row field carry no icon
FOX_MIN_BOX = 6  # 0-based: the fox sits at box 7 or later
YELLOW_FOX_MIN_ROW = 2
BLUE_FOX_MIN_ROW = 1

MAX_MUTATIONS = 80

# Every candidate is played against the same dice sequence as the reference
# sheet. Common random numbers: the two sheets meet identical luck, so the
# difference between them is signal rather than sampling noise.
SCREEN_SEED = 12345
FINAL_SEED = 7

# Green threshold ramps: ascending runs that reset. Same length and same
# rough difficulty as the original, which is the first entry.
GREEN_RAMPS = [
    [1, 2, 3, 4, 5, 1, 2, 3, 4, 5, 6],
    [1, 2, 3, 4, 5, 6, 1, 2, 3, 4, 5],
    [1, 2, 3, 4, 1, 2, 3, 4, 5, 1, 2],
    [1, 1, 2, 3, 4, 5, 1, 2, 3, 4, 5],
]

GREEN_SCORES = [1, 3, 6, 10, 15, 21, 28, 36, 45, 55, 66]
BLUE_LADDER = [0, 1, 2, 4, 7, 11, 16, 22, 29, 37, 46, 56]
YELLOW_COL_SCORES = [10, 14, 16, 20]


# --------------------------------------------------------------------------
# layout: which bonus sits in which slot
# --------------------------------------------------------------------------


def layout_of(sheet: Sheet) -> dict[Slot, str]:
    layout: dict[Slot, str] = {}
    for r, b in enumerate(sheet.yellow.row_bonus):
        if b:
            layout[("yellow", "row", r)] = b
    if sheet.yellow.diag_bonus:
        layout[("yellow", "diag", 0)] = sheet.yellow.diag_bonus
    for r, b in enumerate(sheet.blue.row_bonus):
        if b:
            layout[("blue", "row", r)] = b
    for c, b in enumerate(sheet.blue.col_bonus):
        if b:
            layout[("blue", "col", c)] = b
    for name, field in (
        ("green", sheet.green),
        ("orange", sheet.orange),
        ("purple", sheet.purple),
    ):
        for i, b in enumerate(field.bonus):
            if b:
                layout[(name, "box", i)] = b
    return layout


def slots_by_field(layout: dict[Slot, str]) -> dict[str, list[Slot]]:
    out: dict[str, list[Slot]] = {c: [] for c in COLOURS}
    for slot in layout:
        out[slot[0]].append(slot)
    return out


def _fox_slot_ok(slot: Slot) -> bool:
    field, kind, index = slot
    if field in ROW_FIELDS:
        return kind == "box" and index >= FOX_MIN_BOX
    if field == "yellow":
        return kind == "row" and index >= YELLOW_FOX_MIN_ROW
    if field == "blue":
        return kind == "row" and index >= BLUE_FOX_MIN_ROW
    return False


def valid_layout(layout: dict[Slot, str]) -> bool:
    by_field = slots_by_field(layout)

    for field, slots in by_field.items():
        foxes = [s for s in slots if layout[s] == FOX]
        if len(foxes) != 1 or not _fox_slot_ok(foxes[0]):
            return False
        for slot in slots:
            bonus = layout[slot]
            # rule 1: a field never grants its own colour
            if BONUS_TARGET.get(bonus) == field:
                return False
            # rule 5: keep the opening boxes bare
            if field in ROW_FIELDS and slot[2] < BARE_PREFIX:
                return False

    # rule 2: each colour's three grants come from three different fields
    for colour in COLOURS:
        codes = set(GRANT_POOL[colour])
        granting = [slot[0] for slot, bonus in layout.items() if bonus in codes]
        if len(granting) != 3 or len(set(granting)) != 3:
            return False

    return True


def _free_boxes(layout: dict[Slot, str], field: str) -> list[int]:
    used = {slot[2] for slot in layout if slot[0] == field and slot[1] == "box"}
    return [i for i in range(BARE_PREFIX, BOXES) if i not in used]


def mutate_layout(
    layout: dict[Slot, str], rng: random.Random, steps: int
) -> dict[Slot, str]:
    """Apply `steps` accepted mutations, each one keeping the layout valid."""
    layout = dict(layout)
    slots = list(layout)
    attempts = 0
    done = 0

    while done < steps and attempts < steps * 40:
        attempts += 1
        candidate = dict(layout)

        if rng.random() < 0.65:
            # swap the icons in two slots
            a, b = rng.sample(slots, 2)
            if candidate[a] == candidate[b]:
                continue
            candidate[a], candidate[b] = candidate[b], candidate[a]
        else:
            # slide one icon to a free box in the same row field
            movable = [s for s in slots if s[0] in ROW_FIELDS]
            if not movable:
                continue
            src = rng.choice(movable)
            free = _free_boxes(candidate, src[0])
            if not free:
                continue
            dst = (src[0], "box", rng.choice(free))
            candidate[dst] = candidate.pop(src)

        if valid_layout(candidate):
            layout = candidate
            slots = list(layout)
            done += 1

    return layout


# --------------------------------------------------------------------------
# yellow grid
# --------------------------------------------------------------------------


def generate_yellow_grid(rng: random.Random, anti: bool = True) -> list[list[int | None]]:
    """4x4 grid: each value 1-6 twice, no repeat per row or column.

    One diagonal is pre-crossed, which leaves three open cells per row and
    per column.
    """
    blocked = {(i, 3 - i) for i in range(4)} if anti else {(i, i) for i in range(4)}
    cells = [(r, c) for r in range(4) for c in range(4) if (r, c) not in blocked]

    grid: list[list[int | None]] = [[None] * 4 for _ in range(4)]
    remaining = {v: 2 for v in range(1, 7)}

    def solve(index: int) -> bool:
        if index == len(cells):
            return True
        r, c = cells[index]
        values = [v for v, n in remaining.items() if n > 0]
        rng.shuffle(values)
        for v in values:
            if any(grid[r][cc] == v for cc in range(4)):
                continue
            if any(grid[rr][c] == v for rr in range(4)):
                continue
            grid[r][c] = v
            remaining[v] -= 1
            if solve(index + 1):
                return True
            grid[r][c] = None
            remaining[v] += 1
        return False

    if not solve(0):  # pragma: no cover - the search space always has solutions
        raise RuntimeError("could not build a yellow grid")
    return grid


def yellow_column_scores(grid: list[list[int | None]]) -> list[int]:
    """Column points follow the order of the column sums, as on the original."""
    sums = [
        (sum(grid[r][c] for r in range(4) if grid[r][c] is not None), c)
        for c in range(4)
    ]
    order = [c for _, c in sorted(sums)]
    scores = [0] * 4
    for rank, c in enumerate(order):
        scores[c] = YELLOW_COL_SCORES[rank]
    return scores


def generate_orange_multipliers(rng: random.Random) -> list[int]:
    """Three x2 and one x3, never adjacent, never in the opening boxes."""
    for _ in range(500):
        positions = sorted(rng.sample(range(3, BOXES), 4))
        if any(b - a == 1 for a, b in zip(positions, positions[1:])):
            continue
        if positions[-1] < BOXES - 2:
            continue  # the x3 belongs at the very end
        mult = [1] * BOXES
        for p in positions[:-1]:
            mult[p] = 2
        mult[positions[-1]] = 3
        return mult
    return [1, 1, 1, 2, 1, 1, 2, 1, 2, 1, 3]


# --------------------------------------------------------------------------
# assembling a sheet
# --------------------------------------------------------------------------


def sheet_from_layout(
    base: Sheet,
    layout: dict[Slot, str],
    yellow_grid: list[list[int | None]],
    anti_diagonal: bool,
    green_thresholds: list[int],
    orange_multipliers: list[int],
    sheet_id: str,
) -> Sheet:
    diag_cells = (
        [(i, i) for i in range(4)] if anti_diagonal else [(i, 3 - i) for i in range(4)]
    )

    yellow = YellowField(
        grid=yellow_grid,
        row_bonus=[layout.get(("yellow", "row", r)) for r in range(4)],
        col_score=yellow_column_scores(yellow_grid),
        diag_cells=diag_cells,
        diag_bonus=layout.get(("yellow", "diag", 0)),
    )
    blue = BlueField(
        grid=copy.deepcopy(base.blue.grid),
        row_bonus=[layout.get(("blue", "row", r)) for r in range(3)],
        col_bonus=[layout.get(("blue", "col", c)) for c in range(4)],
        score_by_count=list(BLUE_LADDER),
    )
    green = GreenField(
        threshold=list(green_thresholds),
        score=list(GREEN_SCORES),
        bonus=[layout.get(("green", "box", i)) for i in range(BOXES)],
    )
    orange = OrangeField(
        multiplier=list(orange_multipliers),
        bonus=[layout.get(("orange", "box", i)) for i in range(BOXES)],
    )
    purple = PurpleField(
        bonus=[layout.get(("purple", "box", i)) for i in range(BOXES)],
    )
    return Sheet(
        id=sheet_id,
        name=f"Clever blad {sheet_id}",
        yellow=yellow,
        blue=blue,
        green=green,
        orange=orange,
        purple=purple,
        round_bonus=copy.deepcopy(base.round_bonus),
        rounds=base.rounds,
        note="Gegenereerd blad.",
    )


def generate_sheet(
    variation: float = 0.5,
    rng: random.Random | None = None,
    base: Sheet | None = None,
    sheet_id: str = "gen",
) -> Sheet:
    """One candidate sheet. Structurally valid, not yet balance-checked."""
    rng = rng or random.Random()
    base = base or original_sheet()
    v = max(0.0, min(1.0, variation))

    layout = mutate_layout(layout_of(base), rng, round(v * MAX_MUTATIONS))

    if rng.random() < v:
        anti = rng.random() < 0.5
        yellow_grid = generate_yellow_grid(rng, anti=anti)
    else:
        anti = base.yellow.diag_cells == [(i, i) for i in range(4)]
        yellow_grid = copy.deepcopy(base.yellow.grid)

    if rng.random() < v * 0.8:
        green_thresholds = rng.choice(GREEN_RAMPS)
    else:
        green_thresholds = list(base.green.threshold)

    if rng.random() < v * 0.8:
        orange_multipliers = generate_orange_multipliers(rng)
    else:
        orange_multipliers = list(base.orange.multiplier)

    return sheet_from_layout(
        base,
        layout,
        yellow_grid,
        anti,
        green_thresholds,
        orange_multipliers,
        sheet_id,
    )


# --------------------------------------------------------------------------
# balance-checked generation
# --------------------------------------------------------------------------


@dataclass
class BalancedResult:
    sheet: Sheet
    report: "object"
    comparison: "object"
    attempts: int
    accepted: bool


def generate_balanced(
    variation: float = 0.5,
    tolerance: float = 0.04,
    field_tolerance: float = 12.0,
    games: int = 600,
    attempts: int = 12,
    rng: random.Random | None = None,
    base: Sheet | None = None,
    baseline: "object" = None,
    sheet_id: str = "gen",
    final_games: int = 2500,
) -> BalancedResult:
    """Generate candidates until one plays like the original.

    A candidate has to clear two bars. Its mean score must land within
    `tolerance` of the reference sheet, and no single colour may drift more
    than `field_tolerance` points — otherwise a sheet could hit the right
    total while quietly turning into a green-only sheet, which is a different
    game even though the number matches.

    Candidates get a cheap screen first; the winner is re-measured with a
    larger sample so the reported figures are tight.
    """
    from .simulate import Comparison, evaluate_sheet

    rng = rng or random.Random()
    base = base or original_sheet()
    if baseline is None:
        baseline = evaluate_sheet(base, games=games, seed=SCREEN_SEED)

    def finalise(sheet: Sheet, attempt: int, accepted: bool) -> BalancedResult:
        final = evaluate_sheet(sheet, games=final_games, seed=FINAL_SEED)
        final_baseline = evaluate_sheet(base, games=final_games, seed=FINAL_SEED)
        return BalancedResult(
            sheet=sheet,
            report=final,
            comparison=Comparison(candidate=final, baseline=final_baseline),
            attempts=attempt,
            accepted=accepted,
        )

    best: tuple[float, Sheet] | None = None

    for attempt in range(1, attempts + 1):
        candidate = generate_sheet(
            variation=variation, rng=rng, base=base, sheet_id=sheet_id
        )
        report = evaluate_sheet(candidate, games=games, seed=SCREEN_SEED)
        comparison = Comparison(candidate=report, baseline=baseline)

        drift = max(abs(v) for v in comparison.field_shifts().values())
        distance = abs(comparison.mean_ratio - 1.0) + max(
            0.0, drift - field_tolerance
        ) / 100.0

        if best is None or distance < best[0]:
            best = (distance, candidate)

        if comparison.within(tolerance) and drift <= field_tolerance:
            return finalise(candidate, attempt, True)

    assert best is not None
    return finalise(best[1], attempts, False)
