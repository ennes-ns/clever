"""Monte Carlo evaluation of a sheet.

There are far too many dice sequences to enumerate, so instead the bot plays
the sheet a few thousand times and we read the distribution of the results.
With N games the standard error on the mean is sd/sqrt(N) — around half a
point at N=2000 — which is tight enough to tell two sheets apart.

Games are run in fixed-size chunks with seeds derived from the run's seed,
so a result depends only on (sheet, games, seed) and never on how many
cores happened to be available.
"""

from __future__ import annotations

import math
import os
import random
import statistics
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

from .bot import play_game
from .model import COLOURS, Sheet

CHUNK = 200  # games per work unit; fixed so results stay reproducible


@dataclass
class Report:
    games: int
    mean: float
    sd: float
    p10: float
    p50: float
    p90: float
    field_means: dict[str, float]
    fox_mean: float
    fox_count_mean: float
    dead_field_rate: dict[str, float] = field(default_factory=dict)

    @property
    def stderr(self) -> float:
        return self.sd / math.sqrt(self.games) if self.games else 0.0

    @property
    def swing(self) -> float:
        """Spread relative to the mean: how luck-driven the sheet plays."""
        return self.sd / self.mean if self.mean else 0.0

    def summary(self) -> str:
        lines = [
            f"games      {self.games}",
            f"mean       {self.mean:.1f}  (+/- {self.stderr:.1f})",
            f"sd         {self.sd:.1f}   swing {self.swing:.3f}",
            f"p10/50/90  {self.p10:.0f} / {self.p50:.0f} / {self.p90:.0f}",
            "fields     "
            + "  ".join(f"{c} {self.field_means[c]:.1f}" for c in COLOURS),
            f"foxes      {self.fox_count_mean:.2f} caught, worth {self.fox_mean:.1f}",
        ]
        return "\n".join(lines)


@dataclass
class _Chunk:
    """One batch of games: totals, per-field scores and fox payouts."""

    totals: list[int]
    per_field: dict[str, list[int]]
    fox_points: list[int]
    fox_counts: list[int]


def _play_chunk(args: tuple[Sheet, int, int]) -> _Chunk:
    sheet, games, seed = args
    totals: list[int] = []
    per_field: dict[str, list[int]] = {c: [] for c in COLOURS}
    fox_points: list[int] = []
    fox_counts: list[int] = []

    for index in range(games):
        # Seed per game rather than per chunk. Two sheets playing "game 17"
        # then start from the same dice, and one sheet making a different
        # choice cannot shift every later game out of step with the other's.
        # Worth about 9% off the standard error of the difference.
        rng = random.Random(seed * 7_919 + index)
        state = play_game(sheet, rng)
        totals.append(state.total_score())
        scores = state.field_scores()
        for colour in COLOURS:
            per_field[colour].append(scores[colour])
        fox_points.append(state.fox_score())
        fox_counts.append(state.foxes)

    return _Chunk(totals, per_field, fox_points, fox_counts)


def _chunk_plan(games: int, seed: int) -> list[tuple[int, int]]:
    plan = []
    remaining, index = games, 0
    while remaining > 0:
        size = min(CHUNK, remaining)
        plan.append((size, seed * 1_000_003 + index))
        remaining -= size
        index += 1
    return plan


def evaluate_sheet(
    sheet: Sheet, games: int = 2000, seed: int = 0, workers: int | None = None
) -> Report:
    plan = _chunk_plan(games, seed)
    work = [(sheet, size, chunk_seed) for size, chunk_seed in plan]

    if workers is None:
        workers = min(os.cpu_count() or 1, len(work))
    if workers > 1 and len(work) > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            chunks = list(pool.map(_play_chunk, work))
    else:
        chunks = [_play_chunk(item) for item in work]

    totals = [t for chunk in chunks for t in chunk.totals]
    per_field = {
        colour: [v for chunk in chunks for v in chunk.per_field[colour]]
        for colour in COLOURS
    }
    fox_points = [v for chunk in chunks for v in chunk.fox_points]
    fox_counts = [v for chunk in chunks for v in chunk.fox_counts]

    totals_sorted = sorted(totals)

    def pct(p: float) -> float:
        idx = min(len(totals_sorted) - 1, int(p * len(totals_sorted)))
        return float(totals_sorted[idx])

    return Report(
        games=len(totals),
        mean=statistics.fmean(totals),
        sd=statistics.pstdev(totals),
        p10=pct(0.10),
        p50=pct(0.50),
        p90=pct(0.90),
        field_means={c: statistics.fmean(per_field[c]) for c in COLOURS},
        fox_mean=statistics.fmean(fox_points),
        fox_count_mean=statistics.fmean(fox_counts),
        dead_field_rate={
            c: sum(1 for v in per_field[c] if v == 0) / len(per_field[c])
            for c in COLOURS
        },
    )


@dataclass
class Comparison:
    """How a candidate sheet stacks up against the reference sheet."""

    candidate: Report
    baseline: Report

    @property
    def mean_delta(self) -> float:
        return self.candidate.mean - self.baseline.mean

    @property
    def mean_ratio(self) -> float:
        return self.candidate.mean / self.baseline.mean if self.baseline.mean else 0.0

    @property
    def swing_delta(self) -> float:
        return self.candidate.swing - self.baseline.swing

    def field_shifts(self) -> dict[str, float]:
        return {
            c: self.candidate.field_means[c] - self.baseline.field_means[c]
            for c in COLOURS
        }

    def difficulty(self) -> float:
        """1 (much easier) .. 10 (much harder), 5.5 = same as the original.

        Anchored so that scoring 20% below the original reads as 10 and 20%
        above reads as 1 — a full point of difficulty per ~4.4% of score.
        """
        ratio = self.mean_ratio
        scaled = 5.5 - (ratio - 1.0) * 22.5
        return max(1.0, min(10.0, scaled))

    def difficulty_label(self) -> str:
        d = self.difficulty()
        if d < 3.5:
            return "makkelijker dan het origineel"
        if d < 4.75:
            return "iets makkelijker"
        if d <= 6.25:
            return "als het origineel"
        if d <= 7.5:
            return "iets pittiger"
        return "pittiger dan het origineel"

    def within(self, tolerance: float) -> bool:
        return abs(self.mean_ratio - 1.0) <= tolerance

    def summary(self) -> str:
        shifts = self.field_shifts()
        return "\n".join(
            [
                f"gemiddelde score   {self.candidate.mean:.1f}"
                f"   (origineel {self.baseline.mean:.1f},"
                f" {self.mean_delta:+.1f})",
                f"moeilijkheid       {self.difficulty():.1f}/10"
                f"  -- {self.difficulty_label()}",
                f"spreiding          {self.candidate.swing:.3f}"
                f"   (origineel {self.baseline.swing:.3f})",
                "per veld t.o.v. origineel   "
                + "  ".join(f"{c} {shifts[c]:+.1f}" for c in COLOURS),
            ]
        )
