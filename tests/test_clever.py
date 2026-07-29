"""Tests for the rules engine, the design constraints and the generator."""

from __future__ import annotations

import dataclasses
import pathlib
import random
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from clever import bot
from clever.cli import _write_outputs, format_written
from clever.engine import (
    GameState,
    Placement,
    free_entry_placements,
    resolve_bonuses,
)
from clever.generate import (
    GREEN_SUM_MAX,
    GREEN_SUM_MIN,
    generate_balanced,
    generate_batch,
    generate_round_bonus,
    generate_sheet,
    generate_yellow_grid,
    green_ramps,
    layout_of,
    valid_green_thresholds,
    valid_layout,
    valid_round_bonus,
    yellow_column_scores,
)
from clever.model import (
    ANY_6,
    ANY_X,
    BONUS_TARGET,
    COLOURS,
    FOX,
    original_sheet,
)
from clever.render import (
    BOX_EDGE,
    BOX_FILL,
    FOX_RED,
    HEIGHT,
    WIDTH,
    render_svg,
    write_svg,
)
from clever.scorecard import (
    FIELD_LABEL,
    PANEL_H,
    render_score_sheet_svg,
    write_score_sheet_svg,
)
from clever.simulate import evaluate_sheet


@pytest.fixture(scope="module")
def sheet():
    return original_sheet()


# -- the original sheet obeys the rules we read off it ----------------------


def test_original_grants_three_free_entries_per_colour(sheet):
    assert sheet.grant_counts(include_rounds=False) == {c: 3 for c in COLOURS}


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
    assert valid_green_thresholds(sheet.green.threshold)
    assert valid_round_bonus(sheet.round_bonus)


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
        assert valid_green_thresholds(generated.green.threshold)
        assert valid_round_bonus(generated.round_bonus)
        assert generated.grant_counts(include_rounds=False) == {
            c: 3 for c in COLOURS
        }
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
    assert svg.count(f'fill="{FOX_RED}"') == sheet.fox_count()


def test_svg_survives_a_generated_sheet():
    generated = generate_sheet(variation=1.0, rng=random.Random(9))
    svg = render_svg(generated)
    assert svg.startswith("<svg") and svg.endswith("</svg>")


def test_green_ramps_keep_the_original_shape_and_weight(sheet):
    ramps = green_ramps()
    assert sheet.green.threshold in ramps
    for ramp in ramps:
        assert len(ramp) == len(sheet.green.threshold)
        assert ramp[0] == 1, "the opening box stays easy"
        assert ramp[-1] == 6, "the last box stays the hardest"
        assert GREEN_SUM_MIN <= sum(ramp) <= GREEN_SUM_MAX
        # two strictly ascending runs, one reset in the middle
        resets = sum(1 for a, b in zip(ramp, ramp[1:]) if b <= a)
        assert resets == 1


def test_generated_round_tracks_are_valid(sheet):
    rng = random.Random(6)
    for _ in range(30):
        track = generate_round_bonus(sheet.rounds, rng)
        assert valid_round_bonus(track)
        assert len(track) == sheet.rounds


def test_round_four_offers_the_two_jokers(sheet):
    """The round-track crosses name no colour: a cross anywhere or a six
    anywhere. Handing one of those slots to a colour would give that colour a
    fourth free entry and tilt the three-per-colour balance."""
    rng = random.Random(15)
    for _ in range(30):
        assert sorted(generate_round_bonus(sheet.rounds, rng)[3]) == sorted(
            [ANY_6, ANY_X]
        )
    assert sorted(sheet.round_bonus[3]) == sorted([ANY_6, ANY_X])


def test_a_joker_cross_goes_anywhere_a_bare_cross_goes(sheet):
    """Yellow, blue and green take a cross on its own; orange and purple need
    a value written, so a bare cross cannot go there."""
    state = GameState(sheet=sheet)
    colours = {p.colour for p in free_entry_placements(state, ANY_X)}
    assert colours == {"yellow", "blue", "green"}


def test_a_joker_six_goes_wherever_a_six_goes(sheet):
    """A six clears any green threshold, writes itself in orange and purple,
    and crosses a yellow 6 — but blue reads a sum, not a single value."""
    state = GameState(sheet=sheet)
    placements = free_entry_placements(state, ANY_6)
    assert {p.colour for p in placements} == {"yellow", "green", "orange", "purple"}
    for p in placements:
        if p.colour == "yellow":
            r, c = p.detail
            assert sheet.yellow.grid[r][c] == 6
        elif p.colour in ("orange", "purple"):
            assert p.detail == 6


def test_jokers_belong_to_no_colour():
    """They are a choice offered once, not a grant a colour can count on."""
    assert ANY_X not in BONUS_TARGET and ANY_6 not in BONUS_TARGET


def test_parallel_and_serial_simulation_agree(sheet):
    serial = evaluate_sheet(sheet, games=400, seed=21, workers=1)
    parallel = evaluate_sheet(sheet, games=400, seed=21, workers=4)
    assert serial.mean == parallel.mean
    assert serial.field_means == parallel.field_means


def test_a_batch_produces_distinct_sheets(sheet):
    results = generate_batch(
        count=3,
        variation=0.8,
        rng=random.Random(2),
        base=sheet,
        tolerance=0.06,
        games=180,
        attempts=5,
        final_games=200,
    )
    assert len(results) == 3
    layouts = [layout_of(r.sheet) for r in results]
    assert all(layouts.count(layout) == 1 for layout in layouts)
    assert len({r.sheet.id for r in results}) == 3
    for result in results:
        assert valid_layout(layout_of(result.sheet))


# -- score sheet back side -------------------------------------------------


def _rects(svg: str) -> list[tuple[float, float, float, float]]:
    """Every rectangle in a drawing as (x, y, width, height)."""
    root = ET.fromstring(svg)
    out = []
    for node in root.iter("{http://www.w3.org/2000/svg}rect"):
        out.append(
            (
                float(node.get("x", 0)),
                float(node.get("y", 0)),
                float(node.get("width")),
                float(node.get("height")),
            )
        )
    return out


def test_score_sheet_lists_every_field(sheet):
    svg = render_score_sheet_svg(sheet)
    assert svg.startswith("<svg") and svg.endswith("</svg>")
    for colour in COLOURS:
        assert f">{FIELD_LABEL[colour]}<" in svg
    assert ">vossen<" in svg
    assert ">totaal<" in svg


def test_every_colour_field_has_a_label():
    """A new colour must not silently fall out of the back side."""
    assert set(FIELD_LABEL) == set(COLOURS)


def test_score_sheet_reflects_its_own_sheet():
    """A generated sheet's back side must quote that sheet's ladders."""
    generated = generate_sheet(variation=1.0, rng=random.Random(31))
    svg = render_score_sheet_svg(generated)
    expected = "/".join(str(v) for v in generated.yellow.col_score)
    assert expected in svg


def test_score_sheet_has_a_box_for_every_number(sheet):
    """Five fields, the two-part fox row, and a total: nine boxes to fill."""
    svg = render_score_sheet_svg(sheet)
    assert svg.count(f'fill="{BOX_FILL}" stroke="{BOX_EDGE}"') == 9


def test_both_sides_are_well_formed_xml_and_the_same_size(sheet):
    """They are printed back to back, so they must be one page size."""
    front = ET.fromstring(render_svg(sheet))
    back = ET.fromstring(render_score_sheet_svg(sheet))
    for root in (front, back):
        assert root.get("viewBox") == f"0 0 {WIDTH} {HEIGHT}"
        assert (root.get("width"), root.get("height")) == (str(WIDTH), str(HEIGHT))


def test_a_sheet_name_cannot_break_the_drawing(sheet):
    """The name and the id land in the output, so they have to be escaped."""
    nasty = dataclasses.replace(sheet, name='Ganz & Clever <script>"x"</script>')
    for svg in (render_svg(nasty), render_score_sheet_svg(nasty)):
        assert "<script>" not in svg
        assert "Ganz &amp; Clever &lt;script&gt;" in svg
        ET.fromstring(svg)  # still well formed


def test_score_sheet_stays_on_the_page(sheet):
    """Nothing runs off the paper, for the original or for a generated sheet."""
    generated = generate_sheet(variation=1.0, rng=random.Random(5))
    for candidate in (sheet, generated):
        for x, y, w, h in _rects(render_score_sheet_svg(candidate)):
            assert 0 <= x and x + w <= WIDTH, (x, w)
            assert 0 <= y and y + h <= HEIGHT, (y, h)


def test_score_sheet_rows_are_evenly_built(sheet):
    """Every row is one height and its write boxes sit centred inside it.

    The fox and total rows once stood taller than the colour rows while
    reusing the colour rows' box offset, which left their boxes riding high.
    """
    boxes = [r for r in _rects(render_score_sheet_svg(sheet)) if r[3] < PANEL_H]
    rows = [r for r in _rects(render_score_sheet_svg(sheet)) if r[3] == PANEL_H]
    assert len(rows) == len(COLOURS) + 2  # five fields, foxes, total
    assert len(boxes) == 9
    for row_x, row_y, row_w, _ in rows:
        inside = [b for b in boxes if row_y <= b[1] and b[1] + b[3] <= row_y + PANEL_H]
        assert inside, "every row offers somewhere to write"
        for box_x, box_y, box_w, box_h in inside:
            above, below = box_y - row_y, (row_y + PANEL_H) - (box_y + box_h)
            assert above == pytest.approx(below), "box is not centred in its row"
            assert box_x + box_w <= row_x + row_w


def test_svg_files_are_written_as_utf8(sheet, tmp_path):
    """Sheets carry non-ASCII glyphs; the writer must not follow the locale."""
    front, back = tmp_path / "f.svg", tmp_path / "b.svg"
    write_svg(sheet, front)
    write_score_sheet_svg(sheet, back)
    for path in (front, back):
        content = path.read_text(encoding="utf-8")
        assert content.startswith("<svg") and content.endswith("</svg>")
    assert "≥" in front.read_text(encoding="utf-8")
    assert "×" in back.read_text(encoding="utf-8")


def test_written_paths_are_reported_exactly_once(sheet, tmp_path):
    """What the CLI prints has to be what it actually put on disk."""
    written = _write_outputs(sheet, tmp_path)
    assert [p.name for p in written] == [
        f"{sheet.id}.json",
        f"{sheet.id}.svg",
        f"{sheet.id}-achterzijde.svg",
    ]
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        p.name for p in written
    )
    report = format_written(written)
    for path in written:
        assert str(path) in report
    # one label, then one path per line, all hanging under the same column
    lines = report.splitlines()
    assert len(lines) == len(written)
    assert len({len(line) - len(line.lstrip()) for line in lines[1:]}) == 1


def test_no_back_skips_the_back_side(sheet, tmp_path):
    written = _write_outputs(sheet, tmp_path, back=False)
    assert len(written) == 2
    assert not list(tmp_path.glob("*achterzijde*"))

def test_the_bot_completes_yellow_columns(sheet):
    """Yellow pays only for full columns, so scattering must be punished.

    The threshold has to sit below what the scattering bot managed or the
    test guards nothing: valuing yellow per crossed cell leaves 25-27% of
    games on zero yellow, valuing it per column leaves 17-19%.
    """
    games = 400
    rng = random.Random(12)
    empty = 0
    for _ in range(games):
        state = bot.play_game(sheet, rng)
        if state.yellow_score() == 0:
            empty += 1
    assert empty / games < 0.22


def test_a_free_entry_looks_down_its_own_chain(sheet):
    """A free cross that completes a row should be preferred over one that
    does not, because completing the row pays another bonus."""
    state = GameState(sheet=sheet)
    # leave yellow row 0 one cell short of complete
    row = [(0, c) for c in range(4) if sheet.yellow.grid[0][c] is not None]
    for cell in row[:-1]:
        state.apply(Placement("yellow", cell))
    chosen = bot._greedy_chooser(state, state.yellow_free_options())
    assert chosen.detail == row[-1], "should finish the row it can finish"


def test_the_tuner_compares_against_the_shipping_weights():
    """A hardcoded copy would go stale and silently claim improvements."""
    from tools.tune_bot import CURRENT

    assert CURRENT["CONTINUATION"] == bot.CONTINUATION
    assert CURRENT["OPTIMISM_EARLY"] == bot.OPTIMISM_EARLY
    assert CURRENT["OPTIMISM_LATE"] == bot.OPTIMISM_LATE
    assert CURRENT["ANTICIPATION"] == bot.ANTICIPATION
    assert CURRENT["LOOKAHEAD_DECAY"] == bot.LOOKAHEAD_DECAY
    assert CURRENT["REROLL_FLOOR"] == bot.REROLL_FLOOR
    assert CURRENT["PLUS_ONE_FLOOR"] == bot.PLUS_ONE_FLOOR
    assert CURRENT["fox"] == bot.BONUS_VALUE[FOX]
    assert CURRENT["free_entry"] == bot.BONUS_VALUE["yellowX"]
    assert CURRENT["token"] == bot.BONUS_VALUE["reroll"]


def test_the_tuner_runs_the_way_its_docstring_says_it_does():
    """`python3 tools/tune_bot.py` puts tools/ on sys.path, not the repo
    root, so the tool has to bootstrap its own import of clever."""
    root = pathlib.Path(__file__).resolve().parent.parent
    done = subprocess.run(
        [sys.executable, "tools/tune_bot.py", "--configs", "2", "--games", "8",
         "--finalists", "1"],
        cwd=root, capture_output=True, text=True, timeout=300,
    )
    assert done.returncode == 0, done.stderr
    assert "held out" in done.stdout


def test_chooser_is_built_once_per_depth():
    """The chain is walked inside the option loop; rebuilding it there would
    allocate a closure per candidate square."""
    assert bot._make_chooser(2) is bot._make_chooser(2)
    assert bot._make_chooser(1) is not bot._make_chooser(2)

# -- reachable value -------------------------------------------------------


def test_reachable_value_stays_near_the_original(sheet):
    """A free shuffle drifts towards generous layouts; this is the brake."""
    from clever.generate import REACH_BAND, reachable_value

    target = reachable_value(layout_of(sheet))
    for variation in (0.4, 0.7, 1.0):
        for seed in range(8):
            generated = generate_sheet(
                variation=variation, rng=random.Random(seed), base=sheet
            )
            drift = abs(reachable_value(layout_of(generated)) - target)
            assert drift <= REACH_BAND + 1e-9, f"drifted {drift:.2f}"


def test_deep_slots_are_worth_less_than_shallow_ones():
    """The whole point of the weighting: a bonus you cannot reach is cheap."""
    from clever.generate import slot_reach

    assert slot_reach(("purple", "box", 2)) > slot_reach(("purple", "box", 9))
    assert slot_reach(("green", "box", 0)) > slot_reach(("green", "box", 8))
    assert slot_reach(("blue", "col", 0)) > slot_reach(("blue", "col", 3))


def test_reach_curves_are_monotone_probabilities():
    """Reaching box i+1 implies reaching box i, so a curve cannot rise."""
    from clever.generate import (
        BLUE_COL_REACH,
        BLUE_ROW_REACH,
        REACH,
        YELLOW_DIAG_REACH,
        YELLOW_ROW_REACH,
    )

    for field, curve in REACH.items():
        assert all(0.0 <= p <= 1.0 for p in curve), field
        assert curve == sorted(curve, reverse=True), f"{field} reach rises"
    for curve in (YELLOW_ROW_REACH, BLUE_ROW_REACH, BLUE_COL_REACH):
        assert all(0.0 <= p <= 1.0 for p in curve)
    assert 0.0 <= YELLOW_DIAG_REACH <= 1.0


def test_measure_reach_matches_the_table_it_feeds(sheet):
    """The table is a property of the bot; keep the tool that regenerates it
    structurally in step with the constants it is pasted into."""
    import sys

    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
    from clever.generate import (
        BLUE_COL_REACH,
        BLUE_ROW_REACH,
        REACH,
        YELLOW_ROW_REACH,
    )
    from tools.measure_reach import measure

    table = measure(games=40, seed=1)
    for field in ("green", "orange", "purple"):
        assert len(table[field]) == len(REACH[field])
    assert len(table["yellow_row"]) == len(YELLOW_ROW_REACH)
    assert len(table["blue_row"]) == len(BLUE_ROW_REACH)
    assert len(table["blue_col"]) == len(BLUE_COL_REACH)


# -- player-count gate -----------------------------------------------------


def test_the_round_track_thins_out_as_the_table_grows(sheet):
    """Round 5 is for three players or fewer, round 6 for one or two. That is
    what keeps every player count on roughly the same number of entries."""
    from clever.model import rounds_for

    assert sheet.round_max_players == [None, None, None, None, 3, 2]
    assert [rounds_for(sheet, p) for p in (1, 2, 3, 4, 5)] == [6, 6, 5, 4, 4]


def test_the_bot_plays_exactly_the_rounds_the_sheet_prints(sheet):
    """The engine reads the gate off the sheet, so the two cannot drift."""
    from clever.model import rounds_for

    for players in (2, 3, 4):
        seen = []
        original = bot.play_active_turn

        def spy(state, rng, _seen=seen):
            _seen.append(1)
            original(state, rng)

        bot.play_active_turn = spy
        try:
            bot.play_game(sheet, random.Random(2), players=players)
        finally:
            bot.play_active_turn = original
        assert len(seen) == rounds_for(sheet, players)


def test_a_generated_sheet_keeps_the_gate(sheet):
    generated = generate_sheet(variation=1.0, rng=random.Random(4), base=sheet)
    assert generated.round_max_players == sheet.round_max_players


def test_the_sheet_says_which_rounds_a_big_table_skips(sheet):
    """A printed sheet has to be playable without the rulebook beside it."""
    svg = render_svg(sheet)
    assert ">1-3 sp.<" in svg
    assert ">1-2 sp.<" in svg
