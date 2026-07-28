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
import itertools
import random
from dataclasses import dataclass

from .model import (
    BLUE_X,
    BONUS_TARGET,
    COLOURS,
    FOX,
    GRANT_POOL,
    GREEN_X,
    ORANGE_5,
    PLUS1,
    PURPLE_6,
    REROLL,
    YELLOW_X,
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

# How often the bot actually reaches each slot on the original sheet,
# measured over 1500 games by tools/measure_reach.py. These numbers describe
# *this* bot: change how it plays and they need re-measuring, or the
# generator will be holding layouts to a standard that no longer applies. Bonuses in green box 10 or blue row 2 are
# almost never collected; bonuses in the first orange boxes almost always
# are. A layout's worth is therefore not the bonuses it holds but the
# bonuses you can expect to reach.
#
# This matters because reshuffling bonuses freely within the structural
# rules produces sheets that score about eleven points above the original:
# the original interleaves cheap tokens with valuable free entries, while a
# free shuffle happily clusters four free entries in the reachable opening
# of purple. Holding a layout's reachable value near the original's is what
# keeps generated sheets in the same league before a single die is rolled.
REACH = {
    "green": [0.92, 0.77, 0.66, 0.47, 0.29, 0.25, 0.21, 0.14, 0.07, 0.01, 0.00],
    "orange": [0.99, 0.98, 0.96, 0.94, 0.78, 0.67, 0.60, 0.45, 0.33, 0.21, 0.11],
    "purple": [1.00, 0.99, 0.93, 0.84, 0.70, 0.57, 0.31, 0.18, 0.08, 0.01, 0.00],
}
YELLOW_ROW_REACH = [0.02, 0.07, 0.16, 0.02]
YELLOW_DIAG_REACH = 0.10
BLUE_ROW_REACH = [0.17, 0.01, 0.00]
BLUE_COL_REACH = [0.06, 0.05, 0.04, 0.00]

# What a bonus is worth if you do reach it. A free entry is an extra die out
# of nowhere and can start a chain; a token is worth far less.
SLOT_VALUE = {REROLL: 1.0, PLUS1: 1.0, FOX: 7.0}
GRANT_VALUE = 5.0

# How far a layout's reachable value may drift from the original's.
REACH_BAND = 0.6


def slot_reach(slot: Slot) -> float:
    field, kind, index = slot
    if field in REACH:
        return REACH[field][index]
    if field == "yellow":
        return YELLOW_DIAG_REACH if kind == "diag" else YELLOW_ROW_REACH[index]
    return BLUE_ROW_REACH[index] if kind == "row" else BLUE_COL_REACH[index]


def reachable_value(layout: dict[Slot, str]) -> float:
    """What a player can expect to actually collect from this layout."""
    return sum(
        slot_reach(slot) * SLOT_VALUE.get(bonus, GRANT_VALUE)
        for slot, bonus in layout.items()
    )

# Candidate and reference are played on the same seed, which makes a run
# reproducible. It does not make the comparison noise-free: measured, the
# shared seed buys 0% variance reduction, because the moment the bot makes a
# different choice on two sheets their dice streams desynchronise. Seeding
# per game rather than per chunk recovers about 9% of it.
SCREEN_SEED = 12345
FINAL_SEED = 7

# Green is two strictly ascending runs of thresholds that reset in the
# middle — on the original, 1-5 then 1-6. Rather than pick from a hand-made
# list, derive every ramp that keeps the original's shape and difficulty:
# the same eleven boxes split the same way, an easy first box, a hardest
# last box, and a total threshold weight close to the original's 36. Higher
# total means a stingier field, so this band is what keeps green from
# quietly becoming the best or worst row on the sheet.
GREEN_RUN_SPLITS = ((5, 6), (6, 5))
GREEN_SUM_MIN, GREEN_SUM_MAX = 34, 38

GREEN_SCORES = [1, 3, 6, 10, 15, 21, 28, 36, 45, 55, 66]

# Round-track bonuses: two re-rolls and a +1 over the first three rounds,
# then a choice between two free entries. The choice pool holds one grant
# per colour so the two options always target different fields.
ROUND_TOKENS = (REROLL, REROLL, PLUS1)
ROUND_CHOICE_POOL = (YELLOW_X, BLUE_X, GREEN_X, ORANGE_5, PURPLE_6)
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
    layout: dict[Slot, str],
    rng: random.Random,
    steps: int,
    reach_target: float | None = None,
    reach_band: float = REACH_BAND,
) -> dict[Slot, str]:
    """Apply `steps` accepted mutations, each one keeping the layout valid.

    A mutation also has to leave the layout's reachable value near
    `reach_target`, so the shuffle explores sideways rather than drifting
    towards whatever arrangement hands out the most.
    """
    if reach_target is None:
        reach_target = reachable_value(layout)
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

        if not valid_layout(candidate):
            continue
        if abs(reachable_value(candidate) - reach_target) > reach_band:
            continue
        layout = candidate
        slots = list(layout)
        done += 1

    return layout


# --------------------------------------------------------------------------
# yellow grid
# --------------------------------------------------------------------------


def green_ramps() -> list[list[int]]:
    """Every threshold ramp allowed by the rules above."""
    ramps: list[list[int]] = []
    full = list(range(1, 7))
    for first_len, second_len in GREEN_RUN_SPLITS:
        short_len = min(first_len, second_len)
        for combo in itertools.combinations(full, short_len):
            short = list(combo)
            sequence = short + full if first_len == short_len else full + short
            if sequence[0] != 1 or sequence[-1] != 6:
                continue
            if not GREEN_SUM_MIN <= sum(sequence) <= GREEN_SUM_MAX:
                continue
            ramps.append(sequence)
    return ramps


def valid_green_thresholds(thresholds: list[int]) -> bool:
    return thresholds in green_ramps()


def generate_round_bonus(rounds: int, rng: random.Random) -> list[object]:
    tokens = list(ROUND_TOKENS)
    rng.shuffle(tokens)
    choice = list(rng.sample(ROUND_CHOICE_POOL, 2))
    track: list[object] = tokens + [choice]
    return track + [None] * max(0, rounds - len(track))


def valid_round_bonus(track: list[object]) -> bool:
    tokens = [b for b in track[:3] if isinstance(b, str)]
    if sorted(tokens) != sorted(ROUND_TOKENS):
        return False
    choice = track[3] if len(track) > 3 else None
    if not isinstance(choice, list) or len(choice) != 2:
        return False
    targets = {BONUS_TARGET.get(b) for b in choice}
    return len(targets) == 2 and None not in targets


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
    round_bonus: list[object] | None = None,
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
        round_bonus=copy.deepcopy(
            base.round_bonus if round_bonus is None else round_bonus
        ),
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
        green_thresholds = rng.choice(green_ramps())
    else:
        green_thresholds = list(base.green.threshold)

    if rng.random() < v * 0.8:
        round_bonus = generate_round_bonus(base.rounds, rng)
    else:
        round_bonus = copy.deepcopy(base.round_bonus)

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
        round_bonus,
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
    final_baseline: "object" = None,
    sheet_id: str = "gen",
    final_games: int = 2500,
    exclude: list[dict] | None = None,
) -> BalancedResult:
    """Generate candidates until one plays like the original.

    A candidate has to clear two bars. Its mean score must land within
    `tolerance` of the reference sheet, and no single colour may drift more
    than `field_tolerance` points — otherwise a sheet could hit the right
    total while quietly turning into a green-only sheet, which is a different
    game even though the number matches.

    Candidates get a cheap screen first; the winner is re-measured with a
    larger sample so the reported figures are tight. Pass `exclude` with the
    layouts of sheets already produced to keep a batch from repeating itself.
    """
    from .simulate import Comparison, evaluate_sheet

    rng = rng or random.Random()
    base = base or original_sheet()
    if baseline is None:
        baseline = evaluate_sheet(base, games=games, seed=SCREEN_SEED)

    reference = final_baseline
    if reference is None:
        reference = evaluate_sheet(base, games=final_games, seed=FINAL_SEED)

    def finalise(sheet: Sheet, attempt: int, accepted: bool) -> BalancedResult:
        final = evaluate_sheet(sheet, games=final_games, seed=FINAL_SEED)
        return BalancedResult(
            sheet=sheet,
            report=final,
            comparison=Comparison(candidate=final, baseline=reference),
            attempts=attempt,
            accepted=accepted,
        )

    best: tuple[float, Sheet] | None = None

    for attempt in range(1, attempts + 1):
        candidate = generate_sheet(
            variation=variation, rng=rng, base=base, sheet_id=sheet_id
        )
        if exclude and layout_of(candidate) in exclude:
            continue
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


def generate_batch(
    count: int,
    variation: float = 0.5,
    rng: random.Random | None = None,
    base: Sheet | None = None,
    prefix: str = "blad",
    **kwargs,
) -> list[BalancedResult]:
    """Several distinct sheets, measured against one shared baseline.

    Computing the reference sheet's distribution once instead of once per
    sheet is most of the cost of a batch.
    """
    from .simulate import evaluate_sheet

    rng = rng or random.Random()
    base = base or original_sheet()
    screen_games = kwargs.get("games", 600)
    final_games = kwargs.get("final_games", 2500)

    baseline = evaluate_sheet(base, games=screen_games, seed=SCREEN_SEED)
    final_baseline = evaluate_sheet(base, games=final_games, seed=FINAL_SEED)

    results: list[BalancedResult] = []
    seen: list[dict] = []
    for index in range(1, count + 1):
        result = generate_balanced(
            variation=variation,
            rng=rng,
            base=base,
            baseline=baseline,
            final_baseline=final_baseline,
            sheet_id=f"{prefix}-{index}",
            exclude=seen,
            **kwargs,
        )
        seen.append(layout_of(result.sheet))
        results.append(result)
    return results
