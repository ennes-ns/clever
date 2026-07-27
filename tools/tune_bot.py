"""Random search over the bot's heuristic weights.

The bot is the measuring instrument for every balance claim this repo makes,
so it is worth having it play well. Hand-tuning the weights is guesswork;
searching them against self-play score on the original sheet is not.

    python3 tools/tune_bot.py --configs 60 --games 200

Prints the best weights found. Paste them into clever/bot.py.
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", type=int, default=60)
    ap.add_argument("--games", type=int, default=200)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()

    rng = random.Random(args.seed)
    configs = [sample(rng) for _ in range(args.configs)]
    work = [(cfg, args.games, 99) for cfg in configs]

    with ProcessPoolExecutor() as pool:
        results = list(pool.map(score_config, work))

    results.sort(key=lambda r: -r[0])
    baseline, _ = score_config(
        (
            {
                "OPTIMISM_EARLY": 0.85,
                "OPTIMISM_LATE": 0.15,
                "ANTICIPATION": 1.0,
                "LOOKAHEAD_DECAY": 0.5,
                "REROLL_FLOOR": 6.0,
                "PLUS_ONE_FLOOR": 8.0,
                "fox": 20.0,
                "free_entry": 12.0,
                "token": 6.0,
                "CONTINUATION": 5.0,
            },
            args.games,
            99,
        )
    )
    print(f"current weights: {baseline:.1f}")
    for mean, cfg in results[:5]:
        pretty = "  ".join(f"{k}={v:.2f}" for k, v in cfg.items())
        print(f"{mean:7.1f}  {pretty}")


if __name__ == "__main__":
    main()
