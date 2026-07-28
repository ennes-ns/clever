"""Random search over the bot's heuristic weights.

The bot is the measuring instrument for every balance claim this repo makes,
so it is worth having it play well. Hand-tuning the weights is guesswork;
searching them against self-play score on the original sheet is not.

    python3 tools/tune_bot.py --configs 60 --games 200

Search and validation use *different* dice. Picking the best of sixty
configs on one dice sequence reliably picks the config that got luckiest on
that sequence: an earlier run promoted a config that beat the incumbent by
seven points on the search seed and lost to it by six on fresh dice. So the
top few are re-scored on a held-out seed with more games, and the ranking
printed is that one. A search-seed win that does not survive is not a win.
"""

from __future__ import annotations

import argparse
import random
import statistics
from concurrent.futures import ProcessPoolExecutor

from clever import bot as B
from clever.model import original_sheet

SPACE = {
    "OPTIMISM_EARLY": (0.45, 1.0),
    "OPTIMISM_LATE": (0.0, 0.55),
    "ANTICIPATION": (0.4, 2.2),
    "LOOKAHEAD_DECAY": (0.25, 0.85),
    "REROLL_FLOOR": (2.0, 14.0),
    "PLUS_ONE_FLOOR": (3.0, 16.0),
    "fox": (8.0, 40.0),
    "free_entry": (6.0, 22.0),
    "token": (2.0, 11.0),
    "CONTINUATION": (0.0, 12.0),
}


def sample(rng: random.Random) -> dict[str, float]:
    return {k: rng.uniform(lo, hi) for k, (lo, hi) in SPACE.items()}


def apply_config(cfg: dict[str, float]) -> None:
    B.OPTIMISM_EARLY = cfg["OPTIMISM_EARLY"]
    B.OPTIMISM_LATE = cfg["OPTIMISM_LATE"]
    B.ANTICIPATION = cfg["ANTICIPATION"]
    B.LOOKAHEAD_DECAY = cfg["LOOKAHEAD_DECAY"]
    B.REROLL_FLOOR = cfg["REROLL_FLOOR"]
    B.PLUS_ONE_FLOOR = cfg["PLUS_ONE_FLOOR"]
    B.CONTINUATION = cfg["CONTINUATION"]
    B.BONUS_VALUE.update(
        {
            B.FOX: cfg["fox"],
            "yellowX": cfg["free_entry"],
            "blueX": cfg["free_entry"],
            "greenX": cfg["free_entry"] * 1.08,
            B.ORANGE_4: cfg["free_entry"] * 0.9,
            B.ORANGE_5: cfg["free_entry"],
            B.ORANGE_6: cfg["free_entry"] * 1.08,
            B.PURPLE_6: cfg["free_entry"],
            B.REROLL: cfg["token"],
            B.PLUS1: cfg["token"],
        }
    )


def score_config(args: tuple[dict[str, float], int, int]) -> tuple[float, dict]:
    cfg, games, seed = args
    apply_config(cfg)
    sheet = original_sheet()
    rng = random.Random(seed)  # common random numbers across configs
    totals = [B.play_game(sheet, rng).total_score() for _ in range(games)]
    return statistics.fmean(totals), cfg


def _incumbent() -> dict[str, float]:
    """The weights clever/bot.py is currently using.

    Read from the module rather than copied here. The whole job of this tool
    is to say whether a candidate beats what is shipping, and a hardcoded
    copy would go stale the first time the bot is tuned — quietly, and in the
    direction of claiming improvements that are not there.

    Snapshotted at import, before apply_config can mutate BONUS_VALUE.
    """
    return {
        "OPTIMISM_EARLY": B.OPTIMISM_EARLY,
        "OPTIMISM_LATE": B.OPTIMISM_LATE,
        "ANTICIPATION": B.ANTICIPATION,
        "LOOKAHEAD_DECAY": B.LOOKAHEAD_DECAY,
        "REROLL_FLOOR": B.REROLL_FLOOR,
        "PLUS_ONE_FLOOR": B.PLUS_ONE_FLOOR,
        "fox": B.BONUS_VALUE[B.FOX],
        "free_entry": B.BONUS_VALUE[B.ORANGE_5],
        "token": B.BONUS_VALUE[B.REROLL],
        "CONTINUATION": B.CONTINUATION,
    }


CURRENT = _incumbent()

SEARCH_SEED = 99
HOLDOUT_SEED = 5150


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", type=int, default=60)
    ap.add_argument("--games", type=int, default=200)
    ap.add_argument("--finalists", type=int, default=5,
                    help="how many search leaders to re-score on held-out dice")
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()

    rng = random.Random(args.seed)
    configs = [sample(rng) for _ in range(args.configs)]

    with ProcessPoolExecutor() as pool:
        search = list(
            pool.map(
                score_config, [(cfg, args.games, SEARCH_SEED) for cfg in configs]
            )
        )
    search.sort(key=lambda r: -r[0])

    # Re-score the leaders, plus the incumbent, on dice none of them were
    # selected against — and with more games, since this is the ranking that
    # actually decides anything.
    finalists = [cfg for _, cfg in search[: args.finalists]] + [CURRENT]
    holdout_games = args.games * 4
    with ProcessPoolExecutor() as pool:
        validated = list(
            pool.map(
                score_config,
                [(cfg, holdout_games, HOLDOUT_SEED) for cfg in finalists],
            )
        )

    # Configs round-trip through the worker processes, so they come back as
    # different objects; match them on their values instead of identity.
    def key(cfg: dict[str, float]) -> tuple:
        return tuple(sorted((k, round(v, 6)) for k, v in cfg.items()))

    search_scores = {key(cfg): score for score, cfg in search}
    incumbent = key(CURRENT)
    validated.sort(key=lambda r: -r[0])

    print(f"search: {args.configs} configs x {args.games} games (seed {SEARCH_SEED})")
    print(f"held out: {holdout_games} games (seed {HOLDOUT_SEED})\n")
    print(f"{'held out':>9}  {'search':>7}  weights")
    for mean, cfg in validated:
        label = "incumbent" if key(cfg) == incumbent else "         "
        found = search_scores.get(key(cfg))
        found_text = f"{found:7.1f}" if found is not None else "      -"
        pretty = "  ".join(f"{k}={v:.2f}" for k, v in cfg.items())
        print(f"{mean:9.1f}  {found_text}  {label} {pretty}")

    best_mean, best_cfg = validated[0]
    if key(best_cfg) == incumbent:
        print("\nNo candidate beat the incumbent on held-out dice. Keep as is.")
    else:
        print(f"\nBest on held-out dice: {best_mean:.1f}. Paste into clever/bot.py.")


if __name__ == "__main__":
    main()
