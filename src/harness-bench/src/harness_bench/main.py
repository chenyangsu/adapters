"""CLI entry point for the Harness-Bench Harbor adapter."""

from __future__ import annotations

import argparse
import logging
import subprocess
import sys
import tempfile
from pathlib import Path

if __package__ in (None, ""):
    package_src = Path(__file__).resolve().parents[1]
    if str(package_src) not in sys.path:
        sys.path.insert(0, str(package_src))
    from harness_bench.adapter import HarnessBenchAdapter  # noqa: E402
else:
    from .adapter import HarnessBenchAdapter

#: Upstream benchmark repository and the revision this adapter was built and
#: verified against.
HARNESS_BENCH_REPO_URL = "https://github.com/Qihoo360/harness-bench.git"
HARNESS_BENCH_COMMIT = "4b68fac5826615b235aa4499af545d94d9d8fb8d"

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


def _default_output_dir() -> Path:
    return Path("datasets") / "harness-bench"


def _clone_repo(destination: Path, commit: str) -> Path:
    """Fetch the pinned upstream revision into ``destination``."""
    repo_path = destination / "harness-bench"
    repo_path.mkdir(parents=True, exist_ok=True)
    logger.info("fetching %s at %s", HARNESS_BENCH_REPO_URL, commit)
    subprocess.run(["git", "init", "--quiet"], cwd=repo_path, check=True)
    subprocess.run(
        ["git", "fetch", "--depth", "1", HARNESS_BENCH_REPO_URL, commit],
        cwd=repo_path,
        check=True,
    )
    subprocess.run(
        ["git", "checkout", "--quiet", "FETCH_HEAD"], cwd=repo_path, check=True
    )
    return repo_path


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks from Harness-Bench task packages",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=_default_output_dir(),
        help="directory to write generated tasks (default: datasets/harness-bench)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="convert at most this many tasks",
    )
    parser.add_argument(
        "--task-ids",
        nargs="*",
        default=None,
        help="upstream task ids to convert, e.g. 001-meeting-summary",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace task directories that already exist",
    )
    parser.add_argument(
        "--split",
        choices=("full", "parity"),
        default="full",
        help="full dataset, or the stratified parity subset",
    )
    parser.add_argument(
        "--source-repo",
        type=Path,
        default=None,
        help="path to an existing harness-bench checkout (cloned when omitted)",
    )
    parser.add_argument(
        "--commit",
        default=HARNESS_BENCH_COMMIT,
        help="upstream revision to convert when cloning",
    )
    parser.add_argument(
        "--include-excluded",
        action="store_true",
        help=(
            "also convert tasks that need upstream trusted controller hooks or a "
            "service sidecar; these do not reach oracle 1.0 in Harbor yet"
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    temporary: tempfile.TemporaryDirectory[str] | None = None
    try:
        if args.source_repo is not None:
            source_repo = args.source_repo
        else:
            temporary = tempfile.TemporaryDirectory(prefix="harness-bench-")
            source_repo = _clone_repo(Path(temporary.name), args.commit)

        adapter = HarnessBenchAdapter(
            source_repo=source_repo,
            output_dir=args.output_dir,
            task_ids=args.task_ids,
            limit=args.limit,
            overwrite=args.overwrite,
            split=args.split,
            include_excluded=args.include_excluded,
        )
        written = adapter.run()
    finally:
        if temporary is not None:
            temporary.cleanup()

    print(f"generated {len(written)} task(s) in {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
