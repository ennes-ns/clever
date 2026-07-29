"""Render a sheet to a self-contained, printable SVG.

Light background rather than the original's dark card: the point of a
generator is that you print the results, and a full-bleed dark sheet is a
lot of ink. Everything else follows the original's layout so the sheet is
readable to anyone who knows the game.
"""

from __future__ import annotations

from .model import (
    ANY_6,
    ANY_X,
    BONUS_TARGET,
    FOX,
    PLUS1,
    REROLL,
    Sheet,
)

WIDTH, HEIGHT = 760, 880
MARGIN = 18

PALETTE = {
    "yellow": ("#E8C33A", "#8A6D08", "#FBF3D4"),
    "blue": ("#5B8FC7", "#274F7C", "#DDE8F5"),
    "green": ("#6FB552", "#2F6323", "#E0F0D8"),
    "orange": ("#E08A4C", "#9A4A12", "#FAE6D6"),
    "purple": ("#8E7AB5", "#4A3B70", "#E8E2F3"),
}
INK = "#2B2B2B"
BOX_FILL = "#FFFFFF"
BOX_EDGE = "#B4B4B4"
TOKEN_BG = "#2B2B2B"
JOKER_BG = "#6E6E6E"  # the round jokers belong to no colour, so neither does their tile
FOX_RED = "#D9453F"
PAPER = "#FFFFFF"

BOX = 46  # standard entry box
GAP = 8


def _esc(s: str) -> str:
    # Not named `text` any more: that is a function in this module now.
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def rect(x, y, w, h, r=6, fill=BOX_FILL, stroke=BOX_EDGE, sw=1.6) -> str:
    return (
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
        f'rx="{r}" ry="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
    )


def text(x, y, s, size=22, fill=INK, anchor="middle", weight="600") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" '
        f'text-anchor="{anchor}" font-weight="{weight}" '
        f'font-family="DejaVu Sans, Verdana, sans-serif" '
        f'dominant-baseline="central">{_esc(str(s))}</text>'
    )


def draw_cross(cx, cy, size, colour=INK, width=3.4) -> str:
    h = size / 2
    return (
        f'<path d="M{cx-h:.1f},{cy-h:.1f} L{cx+h:.1f},{cy+h:.1f} '
        f'M{cx+h:.1f},{cy-h:.1f} L{cx-h:.1f},{cy+h:.1f}" stroke="{colour}" '
        f'stroke-width="{width}" stroke-linecap="round" fill="none"/>'
    )


def _fox(x, y, size) -> str:
    """A fox head, drawn rather than set in a font so it always prints."""
    s = size / 12.0
    eye = 0.85 * s
    return (
        f'<g transform="translate({x:.1f},{y:.1f}) scale({s:.3f})">'
        '<path d="M0.2,0.2 L3.6,3.6 L8.4,3.6 L11.8,0.2 L11.5,6.2 '
        'C11.5,9.6 9.1,11.8 6,11.8 C2.9,11.8 0.5,9.6 0.5,6.2 Z" '
        f'fill="{FOX_RED}" stroke="#FFFFFF" stroke-width="0.7"/>'
        "</g>"
        f'<circle cx="{x + 4.0 * s:.1f}" cy="{y + 6.2 * s:.1f}" r="{eye:.1f}" fill="#FFFFFF"/>'
        f'<circle cx="{x + 8.0 * s:.1f}" cy="{y + 6.2 * s:.1f}" r="{eye:.1f}" fill="#FFFFFF"/>'
        f'<circle cx="{x + 6.0 * s:.1f}" cy="{y + 9.1 * s:.1f}" r="{eye * 0.8:.1f}" fill="#FFFFFF"/>'
    )


def _reroll(x, y, size) -> str:
    """Circular arrow on a dark tile."""
    r = size * 0.30
    cx, cy = x + size / 2, y + size / 2
    tip = size * 0.13
    return (
        rect(x, y, size, size, r=size * 0.22, fill=TOKEN_BG, stroke="#FFFFFF", sw=1.2)
        + f'<path d="M{cx:.1f},{cy - r:.1f} A{r:.1f},{r:.1f} 0 1 1 {cx - r:.1f},{cy:.1f}" '
        f'stroke="#FFFFFF" stroke-width="{size * 0.11:.1f}" fill="none" stroke-linecap="round"/>'
        + f'<path d="M{cx - r - tip:.1f},{cy - tip * 0.6:.1f} '
        f'L{cx - r + tip:.1f},{cy - tip * 0.6:.1f} '
        f'L{cx - r:.1f},{cy + tip:.1f} Z" fill="#FFFFFF"/>'
    )


def bonus_icon(x: float, y: float, size: float, code: str | None) -> str:
    """Draw one bonus icon with its top-left corner at (x, y)."""
    if not code:
        return ""
    if code == FOX:
        return _fox(x, y, size)
    if code == REROLL:
        return _reroll(x, y, size)
    if code == PLUS1:
        return rect(
            x, y, size, size, r=size * 0.22, fill=TOKEN_BG, stroke="#FFFFFF", sw=1.2
        ) + text(x + size / 2, y + size / 2, "+1", size * 0.52, "#FFFFFF")

    if code in (ANY_X, ANY_6):
        # A joker names no field, so it gets a neutral tile: a bare cross for
        # "cross anywhere", a bare 6 for "a six anywhere".
        tile = rect(
            x, y, size, size, r=size * 0.22, fill=JOKER_BG, stroke="#FFFFFF", sw=1.2
        )
        if code == ANY_X:
            return tile + draw_cross(
                x + size / 2, y + size / 2, size * 0.44, "#FFFFFF", size * 0.12
            )
        return tile + text(x + size / 2, y + size / 2, "6", size * 0.58, "#FFFFFF")

    colour = BONUS_TARGET.get(code)
    if not colour:
        return ""
    fill, dark, _ = PALETTE[colour]
    tile = rect(x, y, size, size, r=size * 0.22, fill=fill, stroke="#FFFFFF", sw=1.2)
    if code.endswith("X"):
        return tile + draw_cross(x + size / 2, y + size / 2, size * 0.44, "#FFFFFF", size * 0.12)
    return tile + text(x + size / 2, y + size / 2, code[-1], size * 0.58, "#FFFFFF")


def panel(x, y, w, h, colour) -> str:
    fill, dark, tint = PALETTE[colour]
    return rect(x, y, w, h, r=12, fill=tint, stroke=fill, sw=3)


def svg_document(body: str) -> str:
    """Wrap drawing instructions in a page.

    Both sides of a sheet go through here, so the front and the back are the
    same size by construction — they are printed back to back.
    """
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" '
        f'width="{WIDTH}" height="{HEIGHT}">'
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{PAPER}"/>'
        f"{body}</svg>"
    )


# --------------------------------------------------------------------------


def _render_tracks(sheet: Sheet, x: float, y: float, width: float) -> tuple[str, float]:
    out = [text(x, y + 14, "ronde", 16, "#666", anchor="start", weight="500")]
    size = 44
    step = size + 14
    top = y + 30
    for i in range(sheet.rounds):
        bx = x + i * step
        out.append(rect(bx, top, size, size, r=8))
        out.append(text(bx + size / 2, top + size / 2, i + 1, 20))
        bonus = sheet.round_bonus[i] if i < len(sheet.round_bonus) else None
        codes = bonus if isinstance(bonus, list) else ([bonus] if bonus else [])
        for j, code in enumerate(codes):
            out.append(bonus_icon(bx + j * 24, top + size - 12, 24, code))

        # A round the biggest table skips needs saying so on the paper, or a
        # printed sheet is unplayable without the rulebook next to it.
        cap = (
            sheet.round_max_players[i]
            if i < len(sheet.round_max_players)
            else None
        )
        if cap is not None:
            label = f"1-{cap} sp." if cap > 1 else "solo"
            out.append(
                text(bx + size / 2, top - 12, label, 11, "#8A8A8A", weight="600")
            )

    # spent-token tracks
    track_y = top + size + 30
    for label, code in (("herworp", REROLL), ("+1", PLUS1)):
        out.append(bonus_icon(x, track_y, 32, code))
        for i in range(7):
            cx = x + 46 + i * 34
            out.append(
                f'<circle cx="{cx:.1f}" cy="{track_y + 16:.1f}" r="12" '
                f'fill="{BOX_FILL}" stroke="{BOX_EDGE}" stroke-width="1.6"/>'
            )
        out.append(text(x + 46 + 7 * 34 + 8, track_y + 16, label, 14, "#666", "start", "500"))
        track_y += 42
    return "".join(out), track_y


def _render_yellow(sheet: Sheet, x: float, y: float) -> str:
    y_field = sheet.yellow
    out = [panel(x, y, 4 * (BOX + GAP) + 88, 4 * (BOX + GAP) + 74, "yellow")]
    ox, oy = x + 16, y + 16
    for r in range(4):
        for c in range(4):
            bx, by = ox + c * (BOX + GAP), oy + r * (BOX + GAP)
            out.append(rect(bx, by, BOX, BOX))
            value = y_field.grid[r][c]
            if value is None:
                out.append(draw_cross(bx + BOX / 2, by + BOX / 2, BOX * 0.5))
            else:
                out.append(text(bx + BOX / 2, by + BOX / 2, value, 24))
        out.append(
            bonus_icon(ox + 4 * (BOX + GAP) + 4, oy + r * (BOX + GAP) + 6, 34, y_field.row_bonus[r])
        )
    star_y = oy + 4 * (BOX + GAP) + 4
    for c in range(4):
        cx = ox + c * (BOX + GAP) + BOX / 2
        out.append(
            f'<circle cx="{cx:.1f}" cy="{star_y + 16:.1f}" r="17" '
            f'fill="{PALETTE["yellow"][0]}" stroke="#FFFFFF" stroke-width="1.6"/>'
        )
        out.append(text(cx, star_y + 16, y_field.col_score[c], 17, INK))
    out.append(bonus_icon(ox + 4 * (BOX + GAP) + 4, star_y, 34, y_field.diag_bonus))
    # mark the diagonal that pays the bonus
    if y_field.diag_cells:
        pts = " ".join(
            f"{ox + c * (BOX + GAP) + BOX / 2:.1f},{oy + r * (BOX + GAP) + BOX / 2:.1f}"
            for r, c in y_field.diag_cells
        )
        out.append(
            f'<polyline points="{pts}" fill="none" stroke="{PALETTE["yellow"][1]}" '
            'stroke-width="2" stroke-dasharray="5 4" opacity="0.55"/>'
        )
    return "".join(out)


def _render_blue(sheet: Sheet, x: float, y: float) -> str:
    b = sheet.blue
    cols = len(b.grid[0])
    out = [panel(x, y, cols * (BOX + GAP) + 88, 4 * (BOX + GAP) + 74, "blue")]
    ox, oy = x + 16, y + 16

    ladder_y = oy
    marks = len(b.score_by_count) - 1
    span = cols * (BOX + GAP) + 40
    step = (span - 24) / (marks - 1)
    for i, value in enumerate(b.score_by_count[1:], start=1):
        cx = ox + 12 + (i - 1) * step
        out.append(
            f'<circle cx="{cx:.1f}" cy="{ladder_y + 12:.1f}" r="11.5" '
            f'fill="{PALETTE["blue"][0]}" stroke="#FFFFFF" stroke-width="1.2"/>'
        )
        out.append(text(cx, ladder_y + 12, value, 11, "#FFFFFF"))
        out.append(text(cx, ladder_y + 30, i, 9.5, "#5A5A5A", weight="500"))

    oy += 52
    for r, row in enumerate(b.grid):
        for c, value in enumerate(row):
            if value is None:
                continue
            bx, by = ox + c * (BOX + GAP), oy + r * (BOX + GAP)
            out.append(rect(bx, by, BOX, BOX))
            out.append(text(bx + BOX / 2, by + BOX / 2, value, 22, PALETTE["blue"][1]))
        out.append(bonus_icon(ox + cols * (BOX + GAP) + 4, oy + r * (BOX + GAP) + 6, 34, b.row_bonus[r]))
    for c in range(cols):
        out.append(
            bonus_icon(ox + c * (BOX + GAP) + (BOX - 34) / 2, oy + 3 * (BOX + GAP) + 4, 34, b.col_bonus[c])
        )
    return "".join(out)


def _render_row_field(
    colour: str,
    x: float,
    y: float,
    width: float,
    bonuses: list[str | None],
    labels: list[str],
    scores: list[int] | None = None,
    chevrons: bool = False,
) -> str:
    n = len(bonuses)
    out = [panel(x, y, width, 104 if scores else 84, colour)]
    ox = x + 16
    step = (width - 32) / n
    box = step - GAP
    oy = y + (40 if scores else 18)

    if scores:
        for i, value in enumerate(scores):
            cx = ox + i * step + box / 2
            out.append(
                f'<circle cx="{cx:.1f}" cy="{y + 20:.1f}" r="15" '
                f'fill="{PALETTE[colour][0]}" stroke="#FFFFFF" stroke-width="1.4"/>'
            )
            out.append(text(cx, y + 20, value, 13, "#FFFFFF"))

    for i in range(n):
        bx = ox + i * step
        out.append(rect(bx, oy, box, box))
        if labels[i]:
            out.append(text(bx + box / 2, oy + box / 2, labels[i], 17, PALETTE[colour][1]))
        out.append(bonus_icon(bx + box - 14, oy + box - 14, 28, bonuses[i]))
        if chevrons and i:
            # purple only accepts a value higher than the one before it
            gx, gy = bx - GAP / 2, oy + box * 0.42
            out.append(
                f'<path d="M{gx + 3:.1f},{gy - 5:.1f} L{gx - 3:.1f},{gy:.1f} '
                f'L{gx + 3:.1f},{gy + 5:.1f}" fill="none" '
                f'stroke="{PALETTE[colour][1]}" stroke-width="2" '
                'stroke-linecap="round" stroke-linejoin="round"/>'
            )
    return "".join(out)


def render_svg(sheet: Sheet) -> str:
    parts = [
        text(MARGIN, MARGIN + 12, sheet.name or sheet.id, 18, "#444", "start", "700"),
    ]

    tracks, tracks_bottom = _render_tracks(sheet, MARGIN, MARGIN + 26, WIDTH - 2 * MARGIN)
    parts.append(tracks)

    grid_y = tracks_bottom + 12
    parts.append(_render_yellow(sheet, MARGIN, grid_y))
    parts.append(_render_blue(sheet, MARGIN + 4 * (BOX + GAP) + 96, grid_y))

    row_y = grid_y + 4 * (BOX + GAP) + 90
    width = WIDTH - 2 * MARGIN
    parts.append(
        _render_row_field(
            "green", MARGIN, row_y, width,
            sheet.green.bonus,
            [f"≥{t}" for t in sheet.green.threshold],
            sheet.green.score,
        )
    )
    row_y += 114
    parts.append(
        _render_row_field(
            "orange", MARGIN, row_y, width,
            sheet.orange.bonus,
            ["" if m == 1 else f"×{m}" for m in sheet.orange.multiplier],
        )
    )
    row_y += 94
    parts.append(
        _render_row_field(
            "purple", MARGIN, row_y, width,
            sheet.purple.bonus,
            [""] * len(sheet.purple.bonus),
            chevrons=True,
        )
    )
    return svg_document("".join(parts))


def write_svg(sheet: Sheet, path) -> None:
    # Explicit UTF-8: sheets carry non-ASCII glyphs (the game's name, the
    # >= in green, the x in orange), and an SVG file with no XML declaration
    # is read as UTF-8 by every parser regardless of the writer's locale.
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(render_svg(sheet))
