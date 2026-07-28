"""Is a sheet's balance predictable from its structure alone?

Screening candidates is the expensive part of generation, and the cost is
driven by how many candidates have to be simulated, not by how long each
simulation takes. A predictor that could reject hopeless candidates before
any dice are rolled would attack the right term.

This script tests whether that is even possible: build a dataset of sheets
with their measured mean score, extract cheap structural features, and
report how much of the variance those features explain. If the answer is
"almost none", a predictor is not worth building and that is a useful thing
to have measured rather than assumed.

    python3 tools/fit_predictor.py --sheets 120 --games 400
"""

from __future__ import annotations

import argparse
import random
import statistics
from concurrent.futures import ProcessPoolExecutor

from clever.generate import generate_sheet
from clever.model import FOX, PLUS1, REROLL, Sheet, original_sheet
from clever.simulate import evaluate_sheet


def features(sheet: Sheet) -> dict[str, float]:
    """Cheap structural descriptors, all computable without rolling a die.

    Some of these come out constant across every sheet the generator can
    produce — the design rules see to that — and `main` drops those before
    fitting rather than letting them pad the feature count.
    """
    out: dict[str, float] = {}

    # How deep into each row field its bonuses sit. Bonuses placed late are
    # harder to reach, so a sheet with deep bonuses should score lower.
    for name, field in (
        ("green", sheet.green),
        ("orange", sheet.orange),
        ("purple", sheet.purple),
    ):
        positions = [i for i, b in enumerate(field.bonus) if b]
        out[f"{name}_depth"] = statistics.fmean(positions) / 10 if positions else 0.0
        fox = [i for i, b in enumerate(field.bonus) if b == FOX]
        out[f"{name}_fox_depth"] = fox[0] / 10 if fox else 0.0

    # Free entries are what drive the chain; tokens are worth much less.
    grants = 0
    tokens = 0
    for source, bonuses in sheet.bonuses_by_field().items():
        if source == "rounds":
            continue
        for b in bonuses:
            if b in (REROLL, PLUS1):
                tokens += 1
            elif b != FOX:
                grants += 1
    out["grants"] = grants / 15
    out["tokens"] = tokens / 11

    # Where the grants sit: the same three-per-colour rule can put them all
    # early or all late.
    depths = []
    for name, field in (
        ("green", sheet.green),
        ("orange", sheet.orange),
        ("purple", sheet.purple),
    ):
        for i, b in enumerate(field.bonus):
            if b and b not in (REROLL, PLUS1, FOX):
                depths.append(i / 10)
    out["grant_depth"] = statistics.fmean(depths) if depths else 0.0

    out["green_threshold_sum"] = sum(sheet.green.threshold) / 40
    out["orange_multiplier_weight"] = (
        sum(i * (m - 1) for i, m in enumerate(sheet.orange.multiplier)) / 40
    )
    out["yellow_col_spread"] = (
        statistics.pstdev(
            [
                sum(sheet.yellow.grid[r][c] for r in range(4) if sheet.yellow.grid[r][c])
                for c in range(4)
            ]
        )
        / 5
    )
    out["yellow_diag_main"] = 1.0 if sheet.yellow.diag_cells[0] == (0, 0) else 0.0

    # Yellow's fox and blue's fox both live on rows; which row matters.
    out["yellow_fox_row"] = (
        float(sheet.yellow.row_bonus.index(FOX)) / 3
        if FOX in sheet.yellow.row_bonus
        else 0.0
    )
    out["blue_fox_row"] = (
        float(sheet.blue.row_bonus.index(FOX)) / 2
        if FOX in sheet.blue.row_bonus
        else 0.0
    )
    return out


def _measure(args: tuple[Sheet, int, int]) -> float:
    sheet, games, seed = args
    return evaluate_sheet(sheet, games=games, seed=seed, workers=1).mean


def _fit(rows: list[list[float]], targets: list[float]) -> list[float]:
    """Least squares by normal equations with a small ridge term."""
    n = len(rows[0])
    xtx = [[sum(r[i] * r[j] for r in rows) for j in range(n)] for i in range(n)]
    for i in range(n):
        xtx[i][i] += 1e-3
    xty = [sum(r[i] * t for r, t in zip(rows, targets)) for i in range(n)]

    # Gaussian elimination
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(xtx[r][col]))
        xtx[col], xtx[pivot] = xtx[pivot], xtx[col]
        xty[col], xty[pivot] = xty[pivot], xty[col]
        if abs(xtx[col][col]) < 1e-12:
            continue
        for r in range(n):
            if r == col:
                continue
            factor = xtx[r][col] / xtx[col][col]
            for c in range(col, n):
                xtx[r][c] -= factor * xtx[col][c]
            xty[r] -= factor * xty[col]
    return [xty[i] / xtx[i][i] if abs(xtx[i][i]) > 1e-12 else 0.0 for i in range(n)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheets", type=int, default=120)
    ap.add_argument("--games", type=int, default=400)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()

    rng = random.Random(args.seed)
    sheets = [
        generate_sheet(variation=rng.uniform(0.3, 1.0), rng=rng, sheet_id=f"s{i}")
        for i in range(args.sheets)
    ]
    work = [(s, args.games, 4242) for s in sheets]
    work.append((original_sheet(), args.games, 4242))
    with ProcessPoolExecutor() as pool:
        measured = list(pool.map(_measure, work))
    means, original_mean = measured[:-1], measured[-1]

    table = [features(s) for s in sheets]
    names = sorted(table[0])
    # The design rules make some descriptors constant by construction: three
    # grants per colour and a fixed token pool pin `grants` and `tokens`, and
    # purple's nine bonuses filling its nine free boxes pin `purple_depth`. A
    # constant column explains nothing, so drop it rather than let it inflate
    # the apparent size of the feature set.
    constant = [n for n in names if max(f[n] for f in table) == min(f[n] for f in table)]
    names = [n for n in names if n not in constant]
    if constant:
        print(f"dropped {len(constant)} constant features: {', '.join(constant)}")
    rows = [[f[k] for k in names] + [1.0] for f in table]

    split = int(len(rows) * 0.75)
    coef = _fit(rows[:split], means[:split])

    def predict(row: list[float]) -> float:
        return sum(c * v for c, v in zip(coef, row))

    held_rows, held_means = rows[split:], means[split:]
    predictions = [predict(r) for r in held_rows]
    baseline = statistics.fmean(means[:split])
    ss_res = sum((p - t) ** 2 for p, t in zip(predictions, held_means))
    ss_tot = sum((t - baseline) ** 2 for t in held_means)
    r2 = 1 - ss_res / ss_tot if ss_tot else 0.0
    mae = statistics.fmean([abs(p - t) for p, t in zip(predictions, held_means)])

    print(f"{args.sheets} sheets x {args.games} games, {len(names)} features")
    print(
        f"measured mean {statistics.fmean(means):.1f}, "
        f"sd {statistics.pstdev(means):.1f}   original {original_mean:.1f}"
    )
    print(f"held-out R^2             {r2:.3f}  ({len(held_rows)} sheets)")
    print(f"held-out mean abs error  {mae:.2f}")

    # Does ranking by prediction actually raise the hit rate? That is the
    # only use a predictor this coarse could have: it cannot reject safely
    # (the band is narrower than the error), but it might put the promising
    # candidates first. The target is the original sheet's mean and the band
    # is generate_balanced's default tolerance, so "hit" means what the
    # generator means by it.
    target = original_mean
    band = 0.04 * target
    print(f"acceptance band          +/-{band:.1f} points around {target:.1f}")
    # Rank the held-out sheets only: the coefficients were fitted on the
    # other 75%, and ranking those too would flatter the predictor.
    hit = [abs(m - target) <= band for m in held_means]
    baseline_rate = sum(hit) / len(hit)

    order = sorted(range(len(held_rows)), key=lambda i: abs(predict(held_rows[i]) - target))
    for keep in (0.25, 0.50):
        top = order[: max(1, int(len(order) * keep))]
        rate = sum(hit[i] for i in top) / len(top)
        print(
            f"hit rate, best {keep:.0%} by prediction: {rate:.0%} of {len(top)}"
            f"   (random: {baseline_rate:.0%} of {len(hit)})"
        )

    print("\nlargest coefficients:")
    for name, c in sorted(
        zip(names + ["intercept"], coef), key=lambda kv: -abs(kv[1])
    )[:8]:
        print(f"  {name:26s} {c:+8.2f}")


if __name__ == "__main__":
    main()
