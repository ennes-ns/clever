"""Command line front end.

    python3 -m clever original                     # measure the original
    python3 -m clever generate --variation 0.5     # a fresh balanced sheet
    python3 -m clever analyse sheet.json           # measure any sheet
"""

from __future__ import annotations

import argparse
import random
from pathlib import Path

from .generate import generate_batch
from .model import COLOURS, load_sheet, original_sheet
from .render import write_svg
from .scorecard import write_score_sheet_svg
from .simulate import Comparison, evaluate_sheet


_WRITTEN = "Geschreven:"


def _write_outputs(sheet, out_dir: Path, back: bool = True) -> list[Path]:
    """Write a sheet's files and return every path written."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{sheet.id}.json"
    svg_path = out_dir / f"{sheet.id}.svg"
    sheet.save(json_path)
    write_svg(sheet, svg_path)
    written = [json_path, svg_path]
    if back:
        back_path = out_dir / f"{sheet.id}-achterzijde.svg"
        write_score_sheet_svg(sheet, back_path)
        written.append(back_path)
    return written


def format_written(paths: list[Path]) -> str:
    """One label, then one path per line, hanging under the label.

    Both subcommands that write files report through here, so the number of
    files a sheet produces is never spelled out in two places.
    """
    indent = "\n" + " " * len(_WRITTEN)
    return _WRITTEN + indent.join(f" {p}" for p in paths)


def cmd_generate(args: argparse.Namespace) -> None:
    rng = random.Random(args.seed)
    base = original_sheet()

    plural = "bladen" if args.count > 1 else "blad"
    print(f"Variatie {args.variation:.2f} — {args.count} {plural} doorrekenen...")
    results = generate_batch(
        count=args.count,
        variation=args.variation,
        rng=rng,
        base=base,
        prefix=args.id,
        tolerance=args.tolerance,
        field_tolerance=args.field_tolerance,
        games=args.screen_games,
        attempts=args.attempts,
        final_games=args.games,
    )

    out_dir = Path(args.out)
    for result in results:
        print(f"\n--- {result.sheet.id} ---")
        print(result.comparison.summary())
        if result.accepted:
            print(
                f"Geaccepteerd na {result.attempts} "
                f"{'kandidaten' if result.attempts > 1 else 'kandidaat'}."
            )
        else:
            print(
                f"Geen kandidaat binnen {args.tolerance:.0%} na "
                f"{result.attempts} pogingen; het dichtstbijzijnde blad is "
                "gebruikt."
            )
        written = _write_outputs(result.sheet, out_dir, back=not args.no_back)
        print(format_written(written))


def _report(sheet, games: int, seed: int, compare_to_original: bool) -> None:
    report = evaluate_sheet(sheet, games=games, seed=seed)
    print(report.summary())
    print(
        "veld leeg    "
        + "  ".join(f"{c} {report.dead_field_rate[c]:.0%}" for c in COLOURS)
    )
    if compare_to_original:
        baseline = evaluate_sheet(original_sheet(), games=games, seed=seed)
        print()
        print(Comparison(candidate=report, baseline=baseline).summary())


def cmd_analyse(args: argparse.Namespace) -> None:
    sheet = load_sheet(args.sheet)
    print(f"{sheet.name or sheet.id}\n")
    _report(sheet, args.games, args.seed, compare_to_original=True)


def cmd_original(args: argparse.Namespace) -> None:
    sheet = original_sheet()
    print(f"{sheet.name}\n")
    _report(sheet, args.games, args.seed, compare_to_original=False)
    if args.out:
        written = _write_outputs(sheet, Path(args.out), back=not args.no_back)
        print("\n" + format_written(written))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="clever", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="genereer een gebalanceerd blad")
    gen.add_argument(
        "--variation",
        type=float,
        default=0.5,
        help="0 = identiek aan het origineel, 1 = maximaal geschud (default 0.5)",
    )
    gen.add_argument("--tolerance", type=float, default=0.04,
                     help="toegestane afwijking van de gemiddelde score (default 4%%)")
    gen.add_argument("--field-tolerance", type=float, default=12.0,
                     help="max verschuiving per kleurveld in punten (default 12)")
    gen.add_argument("--count", type=int, default=1,
                     help="aantal verschillende bladen (default 1)")
    gen.add_argument("--attempts", type=int, default=12)
    gen.add_argument("--screen-games", type=int, default=600,
                     help="potjes per kandidaat tijdens het zoeken")
    gen.add_argument("--games", type=int, default=2500,
                     help="potjes voor de eindmeting")
    gen.add_argument("--seed", type=int, default=None)
    gen.add_argument("--id", default="blad")
    gen.add_argument("--out", default="out")
    gen.add_argument("--no-back", action="store_true",
                     help="sla de scoreblad-achterzijde over")
    gen.set_defaults(func=cmd_generate)

    ana = sub.add_parser("analyse", help="meet een bestaand blad")
    ana.add_argument("sheet")
    ana.add_argument("--games", type=int, default=2000)
    ana.add_argument("--seed", type=int, default=7)
    ana.set_defaults(func=cmd_analyse)

    org = sub.add_parser("original", help="meet en teken het originele blad")
    org.add_argument("--games", type=int, default=2000)
    org.add_argument("--seed", type=int, default=7)
    org.add_argument("--out", default=None)
    org.add_argument("--no-back", action="store_true",
                     help="sla de scoreblad-achterzijde over")
    org.set_defaults(func=cmd_original)

    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
