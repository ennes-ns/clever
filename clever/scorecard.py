"""The back side of a sheet: somewhere to add up the score.

Deliberately separate from `render.py` and from the generator. Nothing here
feeds back into how a sheet is built or judged — it is the same five fields
in the same colours with a box to write a number in, printed on the reverse
so a game night needs one sheet of paper per player instead of two.

Every number quoted here is read off the sheet it belongs to, so a
generated sheet's back side reminds you of *its* ladders and not the
original's. Today only the yellow column scores actually differ between
sheets — the generator reuses one blue and one green ladder — but reading
them from the sheet means the back side keeps up if that ever changes.
"""

from __future__ import annotations

from .model import COLOURS, Sheet
from .render import (
    FOX_RED,
    HEIGHT,
    INK,
    MARGIN,
    PALETTE,
    WIDTH,
    panel,
    rect,
    svg_document,
    text,
)

FIELD_LABEL = {
    "yellow": "geel",
    "blue": "blauw",
    "green": "groen",
    "orange": "oranje",
    "purple": "paars",
}
assert set(FIELD_LABEL) == set(COLOURS), "every colour field needs a label"

ROW_H = 84  # vertical pitch from one row to the next
PANEL_H = ROW_H - 8  # the drawn height of a row; the rest is the gap below it
WRITE_BOX = 110  # the box you write the field's score in
BOX_H = PANEL_H - 24
FOX_BOX = 66  # the two narrower boxes in the fox row
SIGN_GAP = 26  # room for the × and = between them

FOX_TINT = "#F6F1EC"
FOX_INK = "#8A2B27"
TOTAL_TINT = "#F0F0F0"
TOTAL_EDGE = "#8A8A8A"
CAPTION = "#5A5A5A"
TITLE = "#444444"
SHEET_NAME = "#8A8A8A"
FOOTNOTE = "#9A9A9A"


def _how_it_scores(sheet: Sheet, colour: str) -> str:
    """One line reminding you what the field pays out."""
    if colour == "yellow":
        # Spelled out left to right: a generated sheet shuffles these four
        # numbers, so a bare "10/14/16/20" would read like a 1-4 column ladder.
        scores = "/".join(str(v) for v in sheet.yellow.col_score)
        return f"volle kolom, van links naar rechts: {scores}"
    if colour == "blue":
        return f"aantal kruisjes, oplopend tot {sheet.blue.score_by_count[-1]}"
    if colour == "green":
        return f"laatst bereikte vakje, oplopend tot {sheet.green.score[-1]}"
    if colour == "orange":
        return "som van de waarden, multipliers meegerekend"
    return "som van de waarden"


def _write_box(right: float, y: float, width: float = WRITE_BOX) -> str:
    """A box to write a number in, ending at `right` and centred in its row."""
    return rect(right - width, y + (PANEL_H - BOX_H) / 2, width, BOX_H, r=8)


def _heading(x: float, y: float, title: str, ink: str, caption: str) -> str:
    """A row's heading and its one-line reminder, centred in the row."""
    return text(x, y + PANEL_H / 2 - 12, title, 22, ink, "start", "700") + text(
        x, y + PANEL_H / 2 + 12, caption, 13, CAPTION, "start", "500"
    )


def _score_row(sheet: Sheet, colour: str, x: float, y: float, width: float) -> str:
    dark = PALETTE[colour][1]
    return (
        panel(x, y, width, PANEL_H, colour)
        + _heading(x + 18, y, FIELD_LABEL[colour], dark, _how_it_scores(sheet, colour))
        + _write_box(x + width - 16, y)
    )


def _fox_row(x: float, y: float, width: float) -> str:
    """Foxes pay out the weakest field, so they get their own two-part row:
    how many you caught, times what the weakest field ended on."""
    out = [
        rect(x, y, width, PANEL_H, r=12, fill=FOX_TINT, stroke=FOX_RED, sw=3),
        _heading(
            x + 18, y, "vossen", FOX_INK, "aantal vossen × je laagst scorende veld"
        ),
    ]
    # Laid out from the right: [count] × [lowest field] = [total].
    result_right = x + width - 16
    lowest_right = result_right - WRITE_BOX - SIGN_GAP
    count_right = lowest_right - FOX_BOX - SIGN_GAP
    middle = y + PANEL_H / 2
    out.append(_write_box(count_right, y, FOX_BOX))
    out.append(text(count_right + SIGN_GAP / 2, middle, "×", 20, INK))
    out.append(_write_box(lowest_right, y, FOX_BOX))
    out.append(text(lowest_right + SIGN_GAP / 2, middle, "=", 20, INK))
    out.append(_write_box(result_right, y))
    return "".join(out)


def _total_row(x: float, y: float, width: float) -> str:
    return (
        rect(x, y, width, PANEL_H, r=12, fill=TOTAL_TINT, stroke=TOTAL_EDGE, sw=3)
        + text(x + 18, y + PANEL_H / 2, "totaal", 26, INK, "start", "700")
        + _write_box(x + width - 16, y)
    )


def render_score_sheet_svg(sheet: Sheet) -> str:
    width = WIDTH - 2 * MARGIN
    parts = [
        text(MARGIN, MARGIN + 12, "Score", 22, TITLE, "start", "700"),
        text(
            WIDTH - MARGIN, MARGIN + 14, sheet.name or sheet.id,
            13, SHEET_NAME, "end", "500",
        ),
    ]

    y = MARGIN + 40
    for colour in COLOURS:
        parts.append(_score_row(sheet, colour, MARGIN, y, width))
        y += ROW_H

    y += 10
    parts.append(_fox_row(MARGIN, y, width))

    y += ROW_H + 26
    parts.append(_total_row(MARGIN, y, width))

    parts.append(
        text(
            MARGIN, HEIGHT - MARGIN - 6,
            "Print op de achterzijde van het scoreblad.",
            12, FOOTNOTE, "start", "500",
        )
    )
    return svg_document("".join(parts))


def write_score_sheet_svg(sheet: Sheet, path) -> None:
    # Explicit UTF-8 for the same reason as the front side: the captions carry
    # a multiplication sign and the sheet's name may carry anything.
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(render_score_sheet_svg(sheet))
