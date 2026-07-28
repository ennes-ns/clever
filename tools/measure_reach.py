"""Re-measure the reachability table in clever/generate.py.

The generator holds a candidate layout's *reachable* value near the
original's, weighting each bonus by how often a player actually gets to it.
Those weights come from playing the original sheet and recording how far
each field got.

That makes them a property of the bot, not of the game. Change how the bot
plays — a sharper evaluation, a deeper lookahead — and the table describes a
player who no longer exists, so the generator ends up enforcing a standard
that has quietly drifted. Run this after any change to clever/bot.py and
paste the output back into clever/generate.py.

    python3 tools/measure_reach.py --games 1500
"""

from __future__ import annotations

import argparse
import collections
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from clever.bot import play_game  # noqa: E402
from clever.model import original_sheet  # noqa: E402


def measure(games: int, seed: int) -> dict[str, list[float]]:
    sheet = original_sheet()
    rng = random.Random(seed)
    hits: collections.Counter = collections.Counter()

    for _ in range(games):
        state = play_game(sheet, rng)
        depth = {
            "green": state.green_count,
            "orange": len(state.orange_values),
            "purple": len(state.purple_values),
        }
        for field, reached in depth.items():
            for i in range(reached):
                hits[(field, i)] += 1

        for r in range(4):
            if all((r, c) in state.yellow_crossed for c in range(4)):
                hits[("yellow_row", r)] += 1
        if all(c in state.yellow_crossed for c in sheet.yellow.diag_cells):
            hits[("yellow_diag", 0)] += 1

        for r in range(len(sheet.blue.grid)):
            cells = [
                (r, c)
                for c in range(len(sheet.blue.grid[r]))
                if sheet.blue.grid[r][c] is not None
            ]
            if all(cell in state.blue_crossed for cell in cells):
                hits[("blue_row", r)] += 1
        for c in range(len(sheet.blue.grid[0])):
            cells = [
                (r, c)
                for r in range(len(sheet.blue.grid))
                if sheet.blue.grid[r][c] is not None
            ]
            if cells and all(cell in state.blue_crossed for cell in cells):
                hits[("blue_col", c)] += 1

    def curve(prefix: str, size: int) -> list[float]:
        return [round(hits[(prefix, i)] / games, 2) for i in range(size)]

    return {
        "green": curve("green", len(sheet.green.threshold)),
        "orange": curve("orange", len(sheet.orange.multiplier)),
        "purple": curve("purple", len(sheet.purple.bonus)),
        "yellow_row": curve("yellow_row", 4),
        "yellow_diag": curve("yellow_diag", 1),
        "blue_row": curve("blue_row", len(sheet.blue.grid)),
        "blue_col": curve("blue_col", len(sheet.blue.grid[0])),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=1500)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()

    table = measure(args.games, args.seed)
    print(f"# measured over {args.games} games by tools/measure_reach.py")
    print("REACH = {")
    for field in ("green", "orange", "purple"):
        print(f'    "{field}": {table[field]},')
    print("}")
    print(f"YELLOW_ROW_REACH = {table['yellow_row']}")
    print(f"YELLOW_DIAG_REACH = {table['yellow_diag'][0]}")
    print(f"BLUE_ROW_REACH = {table['blue_row']}")
    print(f"BLUE_COL_REACH = {table['blue_col']}")


if __name__ == "__main__":
    main()
