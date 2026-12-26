"""Command line entry point: uv run imo-answerbench --output-dir PATH"""

import argparse
from pathlib import Path

from imo_answerbench.adapter import ImoAnswerbenchAdapter


def positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"invalid int value: {value!r}") from error
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the IMO-AnswerBench tasks")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--limit", type=positive_int, help="write at most this many tasks"
    )
    parser.add_argument("--overwrite", action="store_true", help="replace tasks")
    parser.add_argument(
        "--task-ids",
        nargs="+",
        help="directory names, full task names or upstream problem IDs",
    )
    parser.add_argument("--split", choices=["full", "parity"], default="full")
    parser.add_argument(
        "--source-csv", type=Path, help="local copy of the pinned answerbench_v2.csv"
    )
    ImoAnswerbenchAdapter(**vars(parser.parse_args())).run()


if __name__ == "__main__":
    main()
