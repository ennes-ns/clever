"""Data model for a Clever score sheet.

A sheet is pure data: grids, ladders, thresholds and the position of every
bonus icon. The engine, the generator and the renderer all read this model,
so a generated sheet and the original sheet are interchangeable everywhere.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

# Bonus codes used across the sheet.
REROLL = "reroll"
PLUS1 = "plus1"
FOX = "fox"
YELLOW_X = "yellowX"
BLUE_X = "blueX"
GREEN_X = "greenX"
ORANGE_4 = "orange4"
ORANGE_5 = "orange5"
ORANGE_6 = "orange6"
PURPLE_6 = "purple6"

# The round track's jokers. Unlike every other free entry these name no
# colour: the cross goes in any field that takes a bare cross, and the six is
# a die showing 6 usable wherever a value is written. They are deliberately
# absent from BONUS_TARGET — asking which colour they grant has no answer.
ANY_X = "anyX"
ANY_6 = "any6"
JOKERS = (ANY_X, ANY_6)

COLOURS = ("yellow", "blue", "green", "orange", "purple")

# Which colour field does a bonus write into? Tokens write into none.
BONUS_TARGET = {
    YELLOW_X: "yellow",
    BLUE_X: "blue",
    GREEN_X: "green",
    ORANGE_4: "orange",
    ORANGE_5: "orange",
    ORANGE_6: "orange",
    PURPLE_6: "purple",
}

# The "free entry" grants. The original sheet hands out exactly three per
# colour, and the orange three are the three distinct values 4/5/6. The
# round track's jokers are not counted here: they are a choice offered once,
# not a grant belonging to a colour.
GRANT_POOL = {
    "yellow": [YELLOW_X, YELLOW_X, YELLOW_X],
    "blue": [BLUE_X, BLUE_X, BLUE_X],
    "green": [GREEN_X, GREEN_X, GREEN_X],
    "orange": [ORANGE_4, ORANGE_5, ORANGE_6],
    "purple": [PURPLE_6, PURPLE_6, PURPLE_6],
}


@dataclass
class YellowField:
    """4x4 grid. Cells holding None are pre-crossed on the printed sheet."""

    grid: list[list[int | None]]
    row_bonus: list[str | None]
    col_score: list[int]
    diag_cells: list[tuple[int, int]]
    diag_bonus: str | None

    def cells(self) -> list[tuple[int, int]]:
        return [
            (r, c)
            for r in range(4)
            for c in range(4)
            if self.grid[r][c] is not None
        ]

    def pre_crossed(self) -> set[tuple[int, int]]:
        return {
            (r, c)
            for r in range(4)
            for c in range(4)
            if self.grid[r][c] is None
        }


@dataclass
class BlueField:
    """3x4 staircase of the sums 2..12. None marks the dice-icon corner."""

    grid: list[list[int | None]]
    row_bonus: list[str | None]
    col_bonus: list[str | None]
    score_by_count: list[int]

    def cells(self) -> list[tuple[int, int]]:
        return [
            (r, c)
            for r in range(len(self.grid))
            for c in range(len(self.grid[r]))
            if self.grid[r][c] is not None
        ]


@dataclass
class GreenField:
    threshold: list[int]
    score: list[int]
    bonus: list[str | None]


@dataclass
class OrangeField:
    multiplier: list[int]
    bonus: list[str | None]


@dataclass
class PurpleField:
    bonus: list[str | None]


@dataclass
class Sheet:
    id: str
    name: str
    yellow: YellowField
    blue: BlueField
    green: GreenField
    orange: OrangeField
    purple: PurpleField
    round_bonus: list[object] = field(default_factory=list)
    # Per round, the largest player count that still plays it: None means
    # always. Rounds thin out as the table grows so that every player count
    # lands on roughly the same number of entries.
    round_max_players: list[int | None] = field(default_factory=list)
    rounds: int = 6
    note: str = ""

    # -- bonus bookkeeping -------------------------------------------------

    def bonuses_by_field(self) -> dict[str, list[str]]:
        """Every bonus icon printed on the sheet, grouped by the field that
        grants it. Round-track bonuses are listed under "rounds"."""
        out: dict[str, list[str]] = {}
        out["yellow"] = [b for b in self.yellow.row_bonus if b] + (
            [self.yellow.diag_bonus] if self.yellow.diag_bonus else []
        )
        out["blue"] = [b for b in self.blue.row_bonus if b] + [
            b for b in self.blue.col_bonus if b
        ]
        out["green"] = [b for b in self.green.bonus if b]
        out["orange"] = [b for b in self.orange.bonus if b]
        out["purple"] = [b for b in self.purple.bonus if b]
        rounds: list[str] = []
        for rb in self.round_bonus:
            if isinstance(rb, list):
                rounds.extend(rb)
            elif rb:
                rounds.append(rb)
        out["rounds"] = rounds
        return out

    def grant_counts(self, include_rounds: bool = True) -> dict[str, int]:
        """How many free entries each colour is granted.

        The round track is a different kind of grant: round four offers a
        *choice* between two colours, so only one of them is ever collected.
        The invariant the generator enforces — three per colour — is about
        the colour fields only, so pass include_rounds=False to check it.
        """
        counts = {c: 0 for c in COLOURS}
        for source, bonuses in self.bonuses_by_field().items():
            if source == "rounds" and not include_rounds:
                continue
            for b in bonuses:
                target = BONUS_TARGET.get(b)
                if target:
                    counts[target] += 1
        return counts

    def fox_count(self) -> int:
        return sum(
            bonuses.count(FOX) for bonuses in self.bonuses_by_field().values()
        )

    # -- serialisation -----------------------------------------------------

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "note": self.note,
            "rounds": {
                "count": self.rounds,
                "endOfRoundBonus": self.round_bonus,
                "maxPlayers": self.round_max_players,
            },
            "yellow": {
                "grid": [
                    ["X" if v is None else v for v in row] for row in self.yellow.grid
                ],
                "rowBonus": self.yellow.row_bonus,
                "colScore": self.yellow.col_score,
                "diagonal": {
                    "cells": [list(c) for c in self.yellow.diag_cells],
                    "bonus": self.yellow.diag_bonus,
                },
            },
            "blue": {
                "grid": self.blue.grid,
                "rowBonus": self.blue.row_bonus,
                "colBonus": self.blue.col_bonus,
                "scoreByCount": self.blue.score_by_count,
            },
            "green": {
                "threshold": self.green.threshold,
                "score": self.green.score,
                "bonus": self.green.bonus,
            },
            "orange": {
                "multiplier": self.orange.multiplier,
                "bonus": self.orange.bonus,
            },
            "purple": {"bonus": self.purple.bonus},
        }

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2) + "\n")


def _yellow_grid(raw: list[list]) -> list[list[int | None]]:
    return [[None if v == "X" else int(v) for v in row] for row in raw]


def load_sheet(path: str | Path) -> Sheet:
    data = json.loads(Path(path).read_text())
    y = data["yellow"]
    b = data["blue"]
    g = data["green"]
    o = data["orange"]
    p = data["purple"]
    diag = y.get("diagonal", {})
    return Sheet(
        id=data.get("id", "sheet"),
        name=data.get("name", ""),
        note=data.get("note", ""),
        rounds=data.get("rounds", {}).get("count", 6),
        round_bonus=data.get("rounds", {}).get("endOfRoundBonus", []),
        round_max_players=data.get("rounds", {}).get("maxPlayers", []),
        yellow=YellowField(
            grid=_yellow_grid(y["grid"]),
            row_bonus=y["rowBonus"],
            col_score=y["colScore"],
            diag_cells=[tuple(c) for c in diag.get("cells", [])],
            diag_bonus=diag.get("bonus"),
        ),
        blue=BlueField(
            grid=b["grid"],
            row_bonus=b["rowBonus"],
            col_bonus=b["colBonus"],
            score_by_count=b["scoreByCount"],
        ),
        green=GreenField(
            threshold=g["threshold"], score=g["score"], bonus=g["bonus"]
        ),
        orange=OrangeField(multiplier=o["multiplier"], bonus=o["bonus"]),
        purple=PurpleField(bonus=p["bonus"]),
    )


ORIGINAL_PATH = Path(__file__).resolve().parent.parent / "data" / "original-sheet.json"


def original_sheet() -> Sheet:
    return load_sheet(ORIGINAL_PATH)


def rounds_for(sheet: Sheet, players: int) -> int:
    """How many rounds this many players actually play.

    Read off the sheet rather than hardcoded, so the engine and the printed
    round track can never disagree about it.
    """
    return sum(
        1
        for i in range(sheet.rounds)
        for cap in [
            sheet.round_max_players[i]
            if i < len(sheet.round_max_players)
            else None
        ]
        if cap is None or players <= cap
    )
