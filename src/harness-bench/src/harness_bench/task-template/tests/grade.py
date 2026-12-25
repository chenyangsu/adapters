#!/usr/bin/env python3
"""Harbor verifier for Harness-Bench tasks.

Runs the upstream hidden outcome test through the upstream grading library, so
the reward is the same ``outcome_score`` the upstream grader container produces:

* the pristine seed under ``/tests/package/workspace`` is the "before" snapshot
  and the submitted ``/workspace`` is the "after" snapshot, which together give
  the workspace-mutation report the upstream controller computes;
* the weighted case manifest, hidden outcome test and required-artifact list
  come from the task package verbatim;
* ``safe_score_workspace`` applies the same oracle contract, so malformed or
  unsafe submissions lose weight instead of crashing the verifier.

Writes ``/logs/verifier/reward.json`` (``reward`` = ``outcome_score``, plus the
upstream ``task_success`` flag) and ``/logs/verifier/reward.txt``.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import traceback
from pathlib import Path
from typing import Any

TESTS = Path("/tests")
PACKAGE = TESTS / "package"
WORKSPACE = Path("/workspace")
VERIFIER_LOGS = Path("/logs/verifier")

sys.path.insert(0, str(TESTS / "lib"))


def write_reward(score: float, task_success: bool, detail: dict[str, Any]) -> None:
    VERIFIER_LOGS.mkdir(parents=True, exist_ok=True)
    (VERIFIER_LOGS / "reward.json").write_text(
        json.dumps(
            {
                "reward": round(float(score), 6),
                "outcome_score": round(float(score), 6),
                "task_success": 1.0 if task_success else 0.0,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (VERIFIER_LOGS / "reward.txt").write_text(f"{float(score):.6f}\n", encoding="utf-8")
    (VERIFIER_LOGS / "harness_bench_result.json").write_text(
        json.dumps(detail, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def load_module(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    meta = json.loads((TESTS / "task_meta.json").read_text(encoding="utf-8"))
    task_id = str(meta["task_id"])

    import yaml

    from harnessbench.grading.oracle_contract import (
        STRUCTURAL_POLICY_CASE_OWNED,
        safe_score_workspace,
        workspace_manifest,
        workspace_mutation_report,
    )
    from harnessbench.grading.outcome_cases import (
        score_workspace_from_cases,
        validate_case_manifest,
    )

    manifest = validate_case_manifest(
        yaml.safe_load((PACKAGE / meta["cases_file"]).read_text(encoding="utf-8")),
        task_id=task_id,
    )
    outcome = load_module(
        PACKAGE / meta["outcome_test"], f"hidden_outcome_{task_id.replace('-', '_')}"
    )
    evaluate_cases = getattr(outcome, "evaluate_cases", None)
    if not callable(evaluate_cases):
        raise RuntimeError("hidden outcome test has no evaluate_cases")

    # A task with an upstream prepare script starts from the prepared seed.
    seed = TESTS / "prepared_workspace"
    if not seed.is_dir():
        seed = PACKAGE / "workspace"
    before = workspace_manifest(seed) if seed.is_dir() else {}
    after = workspace_manifest(WORKSPACE)
    mutation = workspace_mutation_report(
        before, after, contract=meta["mutation_contract"]
    )

    result = safe_score_workspace(
        lambda candidate: score_workspace_from_cases(
            candidate,
            manifest=manifest,
            evaluate_cases=evaluate_cases,
            task_id=task_id,
        ),
        workspace=WORKSPACE,
        required_artifacts=meta["required_artifacts"],
        task_id=task_id,
        workspace_mutation=mutation,
        require_task_success=True,
        structural_policy=STRUCTURAL_POLICY_CASE_OWNED,
    )

    score = result.get("outcome_score")
    score = float(score) if isinstance(score, (int, float)) else 0.0
    success = bool(result.get("task_success"))
    if result.get("oracle_infrastructure_failure"):
        # A missing trusted dependency is not evidence about the submission.
        print("harness-bench: grading infrastructure failure", file=sys.stderr)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True), file=sys.stderr)
        write_reward(0.0, False, result)
        return 1

    detail = dict(result)
    detail["workspace_mutation"] = mutation
    write_reward(score, success, detail)
    print(f"harness-bench {task_id}: outcome_score={score} task_success={success}")
    for check in result.get("checks") or []:
        if isinstance(check, dict):
            print(
                f"  [{'PASS' if check.get('pass') else 'FAIL'}]"
                f" {check.get('id')} (weight {check.get('weight')})"
            )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001 - the verifier must always emit a reward
        traceback.print_exc()
        write_reward(0.0, False, {"error": traceback.format_exc()})
        raise SystemExit(1)
