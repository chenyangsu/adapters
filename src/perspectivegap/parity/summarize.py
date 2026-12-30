"""Compare both sides of the parity runs.

python parity/summarize.py --original out/original/run* --harbor jobs/parity-run*

Each --original directory holds the predictions.jsonl and scores.jsonl of
parity/run_original.sh, and each --harbor directory is one Harbor job. A run counts
only when all 40 questions were answered and scored: a failed request stops the
comparison, because upstream would count it as a wrong answer and Harbor would leave
it out. Empty replies do count, as wrong answers, and are listed: a question that hits
the output token limit on both sides would otherwise look like agreement.
"""

import argparse
import json
import statistics
from pathlib import Path

QUESTIONS = 40


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def original_run(directory: Path) -> tuple[dict[str, bool], set[str]]:
    """Whether each question passed, and the questions with an empty reply."""
    rows = read_jsonl(directory / "scores.jsonl")
    failed = [row["evaluation_id"] for row in rows if row.get("status") != "ok"]
    if failed:
        raise SystemExit(f"{directory}: failed requests: {', '.join(failed)}")
    empty = {
        row["evaluation_id"]
        for row in read_jsonl(directory / "predictions.jsonl")
        if not row["response"].strip()
    }
    return {row["evaluation_id"]: row[row["task"]]["pass"] for row in rows}, empty


def harbor_run(directory: Path) -> tuple[dict[str, bool], set[str]]:
    """Whether each question passed, and the questions with an empty reply."""
    passes: dict[str, bool] = {}
    empty = set()
    for result_path in directory.glob("*/result.json"):
        trial = result_path.parent
        result = json.loads(result_path.read_text())
        if result.get("exception_info"):
            raise SystemExit(f"{trial}: {result['exception_info']['exception_type']}")
        score = json.loads((trial / "verifier/score.json").read_text())
        passed = score[score["task"]]["pass"]
        if result["verifier_result"]["rewards"]["reward"] != float(passed):
            raise SystemExit(f"{trial}: the reward and score.json disagree")
        if score["evaluation_id"] in passes:
            raise SystemExit(f"{directory}: {score['evaluation_id']} was run twice")
        passes[score["evaluation_id"]] = passed
        if not (trial / "agent/answer.txt").read_text(encoding="utf-8").strip():
            empty.add(score["evaluation_id"])
    return passes, empty


def percent(passes: dict[str, bool], task: str = "") -> float:
    chosen = [passed for name, passed in passes.items() if name.endswith(task)]
    return 100 * sum(chosen) / len(chosen)


def mean_and_sem(values: list[float]) -> str:
    if len(values) < 2:
        return f"{values[0]:.2f} (one run)"
    sem = statistics.stdev(values) / len(values) ** 0.5
    return f"{statistics.mean(values):.2f} ± {sem:.2f}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--original", type=Path, nargs="+", required=True)
    parser.add_argument("--harbor", type=Path, nargs="+", required=True)
    args = parser.parse_args()

    loaded = {
        "original": [original_run(directory) for directory in args.original],
        "harbor": [harbor_run(directory) for directory in args.harbor],
    }
    sides = {name: [passes for passes, _ in runs] for name, runs in loaded.items()}
    questions = set(sides["original"][0])
    for name, runs in sides.items():
        for number, run in enumerate(runs, 1):
            if set(run) != questions or len(run) != QUESTIONS:
                raise SystemExit(
                    f"{name} run {number} holds {len(run)} questions, or other ones"
                )

    print("Strict pass (%), mean ± sample SEM")
    for label, task in [
        ("both", ""),
        ("role assignment", "role_assignment"),
        ("prompt writing", "prompt_writing"),
    ]:
        for name, runs in sides.items():
            values = [percent(run, task) for run in runs]
            listed = ", ".join(f"{value:.2f}" for value in values)
            print(f"  {label:16} {name:9} {mean_and_sem(values):18} runs: {listed}")

    scores = {name: [percent(run) for run in runs] for name, runs in sides.items()}
    overlap = max(map(min, scores.values())) <= min(map(max, scores.values()))
    print(f"Run ranges overlap: {'yes' if overlap else 'NO'}")

    print("Empty replies, counted as wrong answers:")
    for name, runs in loaded.items():
        print(f"  {name:9} per run: {', '.join(str(len(empty)) for _, empty in runs)}")
    both = set.intersection(
        *(set().union(*(empty for _, empty in runs)) for runs in loaded.values())
    )
    print(f"  on both sides: {', '.join(sorted(both)) or 'none'}")

    print("Questions whose pass counts differ between the sides:")
    for question in sorted(questions):
        counts = {n: sum(run[question] for run in runs) for n, runs in sides.items()}
        if counts["original"] / len(sides["original"]) != counts["harbor"] / len(
            sides["harbor"]
        ):
            print(
                f"  {question}: original {counts['original']}/{len(sides['original'])}"
                f", harbor {counts['harbor']}/{len(sides['harbor'])}"
            )


if __name__ == "__main__":
    main()
