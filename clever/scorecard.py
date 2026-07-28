"""The back side of a sheet: somewhere to add up the score.

Deliberately separate from `render.py` and from the generator. Nothing here
feeds back into how a sheet is built or judged — it is the same five fields
in the same colours with a box to write a number in, printed on the reverse
so a game night needs one sheet of paper per player instead of two.

The layout is driven by the sheet it belongs to, so a generated sheet's
back side reminds you of *its* ladders, not the original's.
"""

from __future__ import annotations

from .model import COLOURS, Sheet
from .render import (
    FOX_RED,
    HEIGHT,
    INK,
    MARGIN,
    PAPER,
    PALETTE,
    WIDTH,
    panel,
    rect,
    text,
)

FIELD_LABEL = {
    "yellow": "geel",
    "blue": "blauw",
    "green": "groen",
    "orange": "oranje",
    "purple": "paars",
}

ROW_H = 84
WRITE_BOX = 110

FOX_TINT = "#F6F1EC"
FOX_INK = "#8A2B27"
TOTAL_TINT = "#F0F0F0"
TOTAL_EDGE = "#8A8A8A"
CAPTION = "#5A5A5A"


def _how_it_scores(sheet: Sheet, colour: str) -> str:
    """One line reminding you what the field pays out."""
    if colour == "yellow":
        scores = "/".join(str(v) for v in sheet.yellow.col_score)
        return f"volle kolommen: {scores}"
    if colour == "blue":
        return f"aantal kruisjes, oplopend tot {sheet.blue.score_by_count[-1]}"
    if colour == "green":
        return f"laatst bereikte vakje, oplopend tot {sheet.green.score[-1]}"
    if colour == "orange":
        return "som van de waarden, multipliers meegerekend"
    return "som van de waarden"


def _score_row(sheet: Sheet, colour: str, x: float, y: float, width: float) -> str:
    _, dark, _tint = PALETTE[colour]
    out = [panel(x, y, width, ROW_H - 8, colour)]
    out.append(text(x + 18, y + 26, FIELD_LABEL[colour], 22, dark, "start", "700"))
    out.append(
        text(x + 18, y + 50, _how_it_scores(sheet, colour), 13, CAPTION, "start", "500")
    )
    box_x = x + width - WRITE_BOX - 16
    out.append(rect(box_x, y + 12, WRITE_BOX, ROW_H - 32, r=8))
    return "".join(out)


def render_score_sheet_svg(sheet: Sheet) -> str:
    width = WIDTH - 2 * MARGIN
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" '
        f'width="{WIDTH}" height="{HEIGHT}">',
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{PAPER}"/>',
        text(MARGIN, MARGIN + 12, "Score", 22, "#444", "start", "700"),
        text(
            WIDTH - MARGIN, MARGIN + 14, sheet.name or sheet.id,
            13, "#8A8A8A", "end", "500",
        ),
    ]

    y = MARGIN + 40
    for colour in COLOURS:
        parts.append(_score_row(sheet, colour, MARGIN, y, width))
        y += ROW_H

    # Foxes pay out the weakest field, so they need their own two-part row:
    # how many you caught, and what the weakest field ended on.
    y += 10
    parts.append(
        rect(MARGIN, y, width, ROW_H, r=12, fill=FOX_TINT, stroke=FOX_RED, sw=3)
    )
    parts.append(text(MARGIN + 18, y + 26, "vossen", 22, FOX_INK, "start", "700"))
    parts.append(
        text(
            MARGIN + 18, y + 50,
            "aantal vossen × je laagst scorende veld",
            13, CAPTION, "start", "500",
        )
    )
    small = 66
    box_h = ROW_H - 32
    fox_x = MARGIN + width - WRITE_BOX - small * 2 - 62
    parts.append(rect(fox_x, y + 12, small, box_h, r=8))
    parts.append(text(fox_x + small + 13, y + 12 + box_h / 2, "×", 20, INK))
    parts.append(rect(fox_x + small + 26, y + 12, small, box_h, r=8))
    parts.append(text(fox_x + small * 2 + 39, y + 12 + box_h / 2, "=", 20, INK))
    parts.append(rect(MARGIN + width - WRITE_BOX - 16, y + 12, WRITE_BOX, box_h, r=8))

    y += ROW_H + 26
    parts.append(
        rect(MARGIN, y, width, ROW_H, r=12, fill=TOTAL_TINT, stroke=TOTAL_EDGE, sw=3)
    )
    parts.append(text(MARGIN + 18, y + ROW_H / 2, "totaal", 26, INK, "start", "700"))
    parts.append(
        rect(MARGIN + width - WRITE_BOX - 16, y + 12, WRITE_BOX, ROW_H - 32, r=8)
    )

    parts.append(
        text(
            MARGIN, HEIGHT - MARGIN - 6,
            "Print op de achterzijde van het scoreblad.",
            12, "#9A9A9A", "start", "500",
        )
    )
    parts.append("</svg>")
    return "".join(parts)


def write_score_sheet_svg(sheet: Sheet, path) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(render_score_sheet_svg(sheet))
