"""Command line entry point: uv run perspectivegap --output-dir PATH"""

import argparse
from pathlib import Path

from perspectivegap.adapter import TASKS, PerspectivegapAdapter


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"{value} is not a positive number")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the PerspectiveGap tasks")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--limit", type=positive_int, help="write at most this many tasks"
    )
    parser.add_argument("--overwrite", action="store_true", help="replace tasks")
    parser.add_argument(
        "--task-ids",
        nargs="+",
        help="directory names, full task names, upstream evaluation IDs or scenario IDs",
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity", *TASKS],
        default="full",
        help="full (440 tasks), parity (44), role_assignment (220), prompt_writing (220)",
    )
    parser.add_argument(
        "--source-archive",
        type=Path,
        help="local copy of the pinned upstream tar.gz, instead of downloading it",
    )
    PerspectivegapAdapter(**vars(parser.parse_args())).run()


if __name__ == "__main__":
    main()
