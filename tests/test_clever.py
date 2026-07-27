"""Tests for the rules engine, the design constraints and the generator."""

from __future__ import annotations

import random

import pytest

from clever import bot
from clever.engine import GameState, Placement, resolve_bonuses
from clever.generate import (
    generate_balanced,
    generate_sheet,
    generate_yellow_grid,
    layout_of,
    valid_layout,
    yellow_column_scores,
)
from clever.model import BONUS_TARGET, COLOURS, FOX, original_sheet
from clever.render import render_svg
from clever.simulate import evaluate_sheet


@pytest.fixture(scope="module")
def sheet():
    return original_sheet()


# -- the original sheet obeys the rules we read off it ----------------------


def test_original_grants_three_free_entries_per_colour(sheet):
    on_sheet = {c: 0 for c in COLOURS}
    by_field = sheet.bonuses_by_field()
    for field, bonuses in by_field.items():
        if field == "rounds":
            continue
        for b in bonuses:
            target = BONUS_TARGET.get(b)
            if target:
                on_sheet[target] += 1
    assert on_sheet == {c: 3 for c in COLOURS}


def test_original_never_grants_its_own_colour(sheet):
    for field, bonuses in sheet.bonuses_by_field().items():
        if field == "rounds":
            continue
        for b in bonuses:
            assert BONUS_TARGET.get(b) != field, f"{field} grants {b}"


def test_original_has_one_fox_per_field(sheet):
    by_field = sheet.bonuses_by_field()
    for colour in COLOURS:
        assert by_field[colour].count(FOX) == 1


def test_original_yellow_grid_is_a_valid_arrangement(sheet):
    grid = sheet.yellow.grid
    values = [v for row in grid for v in row if v is not None]
    assert sorted(values) == sorted([1, 2, 3, 4, 5, 6] * 2)
    for r in range(4):
        row = [v for v in grid[r] if v is not None]
        assert len(row) == len(set(row))
    for c in range(4):
        col = [grid[r][c] for r in range(4) if grid[r][c] is not None]
        assert len(col) == len(set(col))


def test_original_yellow_column_points_follow_the_column_sums(sheet):
    assert yellow_column_scores(sheet.yellow.grid) == sheet.yellow.col_score


def test_original_layout_passes_the_generator_constraints(sheet):
    assert valid_layout(layout_of(sheet))


# -- rules engine ----------------------------------------------------------


def test_yellow_pre_crossed_cells_start_marked(sheet):
    state = GameState(sheet=sheet)
    assert state.yellow_crossed == sheet.yellow.pre_crossed()
    assert len(state.yellow_crossed) == 4


def test_completing_a_yellow_row_pays_its_bonus(sheet):
    state = GameState(sheet=sheet)
    triggered = []
    for c in range(4):
        if sheet.yellow.grid[0][c] is not None:
            triggered = state.apply(Placement("yellow", (0, c)))
    assert triggered == [sheet.yellow.row_bonus[0]]


def test_yellow_columns_score_only_when_complete(sheet):
    state = GameState(sheet=sheet)
    for r in range(4):
        if sheet.yellow.grid[r][0] is not None:
            assert state.yellow_score() == 0
            state.apply(Placement("yellow", (r, 0)))
    assert state.yellow_score() == sheet.yellow.col_score[0]


def test_purple_needs_a_higher_value(sheet):
    state = GameState(sheet=sheet)
    state.apply(Placement("purple", 4))
    assert not state.purple_ok(3)
    assert not state.purple_ok(4)
    assert state.purple_ok(5)


def test_a_six_restarts_the_purple_run(sheet):
    state = GameState(sheet=sheet)
    state.apply(Placement("purple", 5))
    assert state.purple_ok(6)
    state.apply(Placement("purple", 6))
    assert state.purple_ok(1), "after a 6 any value is allowed again"


def test_green_respects_its_thresholds(sheet):
    state = GameState(sheet=sheet)
    threshold = sheet.green.threshold[0]
    if threshold > 1:
        assert not state.green_ok(threshold - 1)
    assert state.green_ok(threshold)


def test_orange_scores_through_its_multipliers(sheet):
    state = GameState(sheet=sheet)
    for _ in range(len(sheet.orange.multiplier)):
        state.apply(Placement("orange", 3))
    assert state.orange_score() == 3 * sum(sheet.orange.multiplier)


def test_foxes_pay_out_the_weakest_field(sheet):
    state = GameState(sheet=sheet)
    state.foxes = 2
    assert state.fox_score() == 0, "a field on zero makes foxes worthless"
    # give every field something, with green deliberately the weakest
    state.apply(Placement("green"))  # green ladder position 1
    for _ in range(3):
        state.apply(Placement("orange", 6))
        state.apply(Placement("purple", 6))
    for r in range(4):
        if sheet.yellow.grid[r][0] is not None:
            state.apply(Placement("yellow", (r, 0)))
    for cell in sheet.blue.cells()[:4]:
        state.apply(Placement("blue", cell))
    weakest = min(state.field_scores().values())
    assert state.fox_score() == 2 * weakest


def test_bonus_chain_resolves_without_looping(sheet):
    state = GameState(sheet=sheet)
    resolve_bonuses(state, ["reroll", "plus1", FOX], bot._greedy_chooser)
    assert (state.rerolls, state.plus_ones, state.foxes) == (1, 1, 1)


# -- bot and simulation ----------------------------------------------------


def test_a_game_finishes_and_stays_within_the_sheet(sheet):
    state = bot.play_game(sheet, random.Random(4))
    assert len(state.orange_values) <= len(sheet.orange.multiplier)
    assert len(state.purple_values) <= len(sheet.purple.bonus)
    assert state.green_count <= len(sheet.green.threshold)
    assert len(state.blue_crossed) <= len(sheet.blue.cells())
    assert state.total_score() > 0


def test_the_bot_uses_most_of_its_three_picks(sheet):
    """A bot that picks high dice ends its own turn early. Guard against it."""
    rng = random.Random(8)
    entries = []
    for _ in range(30):
        state = GameState(sheet=sheet)
        before = len(state.yellow_crossed)
        bot.play_active_turn(state, rng)
        entries.append(
            len(state.yellow_crossed) - before
            + len(state.blue_crossed)
            + state.green_count
            + len(state.orange_values)
            + len(state.purple_values)
        )
    assert sum(entries) / len(entries) > 2.4


def test_every_field_gets_played(sheet):
    report = evaluate_sheet(sheet, games=120, seed=3)
    for colour in COLOURS:
        assert report.dead_field_rate[colour] < 0.5, f"{colour} is nearly always dead"


def test_simulation_is_reproducible(sheet):
    a = evaluate_sheet(sheet, games=60, seed=11)
    b = evaluate_sheet(sheet, games=60, seed=11)
    assert a.mean == b.mean


# -- generator -------------------------------------------------------------


def test_variation_zero_reproduces_the_original(sheet):
    generated = generate_sheet(variation=0.0, rng=random.Random(1), base=sheet)
    assert generated.yellow.grid == sheet.yellow.grid
    assert generated.green.threshold == sheet.green.threshold
    assert generated.orange.multiplier == sheet.orange.multiplier
    assert layout_of(generated) == layout_of(sheet)


@pytest.mark.parametrize("variation", [0.2, 0.5, 0.8, 1.0])
def test_generated_sheets_always_satisfy_the_constraints(variation, sheet):
    for seed in range(12):
        generated = generate_sheet(
            variation=variation, rng=random.Random(seed), base=sheet
        )
        assert valid_layout(layout_of(generated))
        assert generated.grant_counts() == sheet.grant_counts()
        assert generated.fox_count() == 5
        assert yellow_column_scores(generated.yellow.grid) == generated.yellow.col_score


def test_high_variation_actually_changes_the_sheet(sheet):
    changed = 0
    for seed in range(10):
        generated = generate_sheet(
            variation=1.0, rng=random.Random(seed), base=sheet
        )
        if layout_of(generated) != layout_of(sheet):
            changed += 1
    assert changed >= 8


def test_generated_yellow_grids_are_valid():
    rng = random.Random(2)
    for _ in range(20):
        grid = generate_yellow_grid(rng, anti=rng.random() < 0.5)
        values = [v for row in grid for v in row if v is not None]
        assert sorted(values) == sorted([1, 2, 3, 4, 5, 6] * 2)
        for r in range(4):
            row = [v for v in grid[r] if v is not None]
            assert len(row) == len(set(row))
        for c in range(4):
            col = [grid[r][c] for r in range(4) if grid[r][c] is not None]
            assert len(col) == len(set(col))


def test_balanced_generation_lands_near_the_original(sheet):
    result = generate_balanced(
        variation=0.6,
        tolerance=0.05,
        games=180,
        attempts=8,
        rng=random.Random(5),
        base=sheet,
        final_games=400,
    )
    assert valid_layout(layout_of(result.sheet))
    # Whether or not a candidate passed the screen, the one returned should
    # not be wildly off the original.
    assert abs(result.comparison.mean_ratio - 1.0) < 0.15


# -- rendering -------------------------------------------------------------


def test_svg_renders_every_bonus_and_closes(sheet):
    svg = render_svg(sheet)
    assert svg.startswith("<svg") and svg.endswith("</svg>")
    assert svg.count("<rect") > 40
    # every bonus icon on the sheet reaches the drawing
    assert svg.count('fill="#D9453F"') == sheet.fox_count()


def test_svg_survives_a_generated_sheet():
    generated = generate_sheet(variation=1.0, rng=random.Random(9))
    svg = render_svg(generated)
    assert svg.startswith("<svg") and svg.endswith("</svg>")
