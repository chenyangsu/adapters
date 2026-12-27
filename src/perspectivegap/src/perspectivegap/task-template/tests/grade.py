#!/usr/bin/env python3
"""Score one answer with the upstream PerspectiveGap scorer.

tests/scoring.py is the scorer of the pinned upstream commit, copied byte for
byte (MIT, see tests/UPSTREAM_LICENSE). The reward is the upstream primary
metric, strict pass: 1.0 when every role's fragment set is exactly right and no
fragment leaks into a role that must not see it, 0.0 otherwise. The other
upstream metrics are written to /logs/verifier/score.json.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, "/tests")

from scoring import score_prediction  # noqa: E402  (after sys.path)

ANSWER_PATH = Path("/app/answer.txt")
EVALUATION_PATH = Path("/tests/evaluation.json")
VERIFIER_DIR = Path("/logs/verifier")
MAX_ANSWER_BYTES = 1_000_000


def read_answer() -> tuple[str | None, str]:
    """The answer, or None and the reason why it is scored as an empty one."""
    if ANSWER_PATH.is_symlink() or not ANSWER_PATH.is_file():
        return None, "/app/answer.txt is missing or not a regular file"
    if ANSWER_PATH.stat().st_size > MAX_ANSWER_BYTES:
        return None, f"/app/answer.txt is larger than {MAX_ANSWER_BYTES} bytes"
    return ANSWER_PATH.read_text(encoding="utf-8", errors="replace"), ""


def main() -> int:
    evaluation = json.loads(EVALUATION_PATH.read_text(encoding="utf-8"))
    task = evaluation["task"]
    response, problem = read_answer()

    result = score_prediction(
        evaluation,
        {
            "evaluation_id": evaluation["task_evaluation_id"],
            "base_evaluation_id": evaluation["evaluation_id"],
            "task": task,
            "response": response,
        },
    )
    scored = result[task]
    reward = 1.0 if scored["pass"] else 0.0

    VERIFIER_DIR.mkdir(parents=True, exist_ok=True)
    (VERIFIER_DIR / "score.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (VERIFIER_DIR / "reward.txt").write_text(f"{reward}\n", encoding="utf-8")

    if response is None:
        print(f"{problem}; scored as an empty answer")
    print(f"{task}: strict_pass={scored['pass']} reward={reward}")
    print(json.dumps(scored["metrics"], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
