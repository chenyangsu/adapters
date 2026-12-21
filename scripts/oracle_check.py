"""Compare an export and report Harbor oracle results. All paths are local."""

import argparse
import ast
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def fingerprint(path):
    data = path.read_bytes()
    return hashlib.sha1(
        b"blob %d\0" % len(data) + data, usedforsecurity=False
    ).hexdigest()


def inventory(root):
    files = {}
    for path in root.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("Unsafe path in export")
        if path.is_file():
            files[path.relative_to(root).as_posix()] = fingerprint(path)
    return files


def published(repo, revision, name):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Expected a pinned dataset SHA")
    folders = subprocess.check_output(
        ["git", "-C", repo, "ls-tree", "-dz", "--name-only", f"{revision}:datasets"]
    ).split(b"\0")
    if name.encode() not in folders:
        return None
    data = subprocess.check_output(
        ["git", "-C", repo, "ls-tree", "-rz", f"{revision}:datasets/{name}"]
    )
    result = {}
    for entry in data.split(b"\0"):
        if entry:
            info, path = entry.decode().split("\t", 1)
            mode, kind, oid = info.split()
            if kind != "blob" or mode == "120000":
                raise ValueError("Unsupported dataset entry")
            if path != "dataset.toml":
                result[path] = oid
    if not result:
        raise ValueError("Empty dataset tree")
    return result


def diff(actual, expected):
    return {
        "missing": sorted(expected.keys() - actual.keys()),
        "extra": sorted(actual.keys() - expected.keys()),
        "changed": sorted(
            p for p in expected.keys() & actual.keys() if expected[p] != actual[p]
        ),
    }


def sample(ids, seed):
    names = sorted(ids)
    if len(names) != len(set(names)) or not names:
        raise ValueError("Expected distinct task IDs")
    return (
        names if len(names) <= 500 else sorted(random.Random(seed).sample(names, 500))
    )


def standalone(project):
    """Recognize old CLI scripts with no declared third-party dependencies."""
    for name in ("run_adapter.py", "adapter.py"):
        path = project / name
        if path.is_symlink():
            raise ValueError("Unexpected script symlink")
        if not path.exists():
            continue
        imports = set()
        for node in ast.walk(ast.parse(path.read_bytes())):
            if isinstance(node, ast.Import):
                imports.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.add((node.module or "").split(".")[0])
        if imports - sys.stdlib_module_names - {"adapter"}:
            raise ValueError("Standalone generator needs a dependency environment")


def review_options():
    """Only explicit reviewer inputs may fill in missing run settings."""
    values = json.loads(os.environ.get("REVIEW_OPTIONS", "{}"))
    if not isinstance(values, dict) or values.keys() - {
        "split",
        "language",
        "surface",
        "metric",
        "expected",
    }:
        raise ValueError("Unknown reviewer option")
    for key, value in values.items():
        if key == "expected":
            if type(value) not in (float, int) or not 0 < value < 1_000_000:
                raise ValueError("Invalid expected score")
        elif not isinstance(value, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", value
        ):
            raise ValueError(f"Invalid reviewer option: {key}")
    return values


def settings(project):
    """Read data only. Never import an adapter in the runner process."""
    spec = project / "pyproject.toml"
    if project.is_symlink() or project.parent.is_symlink():
        raise ValueError("Unexpected project symlink")
    lock = project / "uv.lock"
    if spec.is_symlink() or lock.is_symlink():
        raise ValueError("Unexpected dependency symlink")
    if spec.is_file():
        data = tomllib.loads(spec.read_text())
        environment = "frozen" if lock.is_file() else "resolve"
    else:
        standalone(project)
        data = {}
        environment = "stdlib"
    options = data.get("tool", {}).get("harbor", {}).get("oracle", {})
    unknown = options.keys() - {
        "command",
        "args",
        "dataset",
        "upstream",
        "metric",
        "expected",
    }
    if unknown:
        raise ValueError("Unknown [tool.harbor.oracle] setting")
    scripts = data.get("project", {}).get("scripts", {})
    default = project.name if project.name in scripts else None
    if len(scripts) == 1:
        default = next(iter(scripts))
    command = options.get("command", default)
    if not scripts and command is None:
        runner = project / "run_adapter.py"
        invocation = ["python", "run_adapter.py"]
        if not runner.exists() and project.name.isidentifier():
            runner = project / "src" / project.name / "main.py"
            invocation = ["python", "-m", f"{project.name}.main"]
        if (
            not runner.is_file()
            or runner.is_symlink()
            or not runner.resolve().is_relative_to(project.resolve())
        ):
            raise ValueError("No project script or run_adapter.py")
        flags = set(
            re.findall(
                r"""^\s*["'](--output-dir|--task-dir|--output-path|--output_dir)["']\s*,""",
                runner.read_text(),
                re.MULTILINE,
            )
        )
        if len(flags) != 1:
            raise ValueError("Cannot identify a unique output flag for run_adapter.py")
        output_flag = flags.pop()
    elif command and command in scripts:
        invocation = [command]
        output_flag = "--output-dir"
    else:
        raise ValueError("Select one project script in [tool.harbor.oracle].command")
    dataset = options.get("dataset", project.name)
    reviewed = review_options()
    for key in ("metric", "expected"):
        if key in reviewed and key in options and reviewed[key] != options[key]:
            raise ValueError(f"Reviewer and adapter disagree on {key}")
    metric = reviewed.get("metric", options.get("metric", "reward"))
    for name in (project.name, invocation[0], dataset, metric):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name):
            raise ValueError("Invalid identifier in adapter settings")
    args = options.get("args", [])
    if not isinstance(args, list) or not all(
        isinstance(a, str) and "\0" not in a for a in args
    ):
        raise ValueError("Expected a list of generator arguments")
    for key in ("split", "language", "surface"):
        if key in reviewed:
            flag = f"--{key}"
            if any(arg.split("=", 1)[0] == flag for arg in args):
                raise ValueError(f"Generator already specifies {flag}")
            args.extend([flag, reviewed[key]])
    upstream = options.get("upstream")
    if upstream is not None and not re.fullmatch("[a-f0-9]{40}", upstream):
        raise ValueError("Provide a full upstream commit")
    expected = reviewed.get("expected", options.get("expected"))
    if expected is not None and (
        type(expected) not in (int, float)
        or not math.isfinite(expected)
        or expected <= 0
    ):
        raise ValueError("The pilot requires a positive full-credit score")
    return {
        "reviewed": reviewed,
        "dependencies": environment,
        "python": "3.13"
        if data.get("project", {}).get("requires-python") == ">=3.13"
        else "3.12",
        "generator": [*invocation, *args, output_flag, "/tasks"],
        "dataset_name": dataset,
        "upstream": upstream,
        "metric": metric,
        "expected": expected,
    }


# Multi-platform digests for ghcr.io/astral-sh/uv:python<version>-bookworm.
UV_IMAGES = {
    "3.12": "sha256:85d4cb1afa769a7338e095b927bee941cf5ec92266c7424b3f6c0f2748567248",
    "3.13": "sha256:47965cdc9d53a515f68f78241161c901e70051ce428f12e791bd7fe19f6a631a",
}


def generate(project, tasks):
    config = settings(project)
    if config["dependencies"] == "resolve":
        approved = os.environ.get("APPROVED_RESOLUTION", "")
        if not re.fullmatch("[a-f0-9]{40}", approved) or approved != os.environ.get(
            "HEAD_SHA"
        ):
            raise ValueError(
                "Missing uv.lock. Dependency resolution needs explicit approval for this commit."
            )
    tasks.mkdir()
    command = "cp -R /source project; cd project; "
    if config["dependencies"] == "resolve":
        command += "uv lock --no-build && sha256sum uv.lock || exit 1; "
    if config["dependencies"] != "stdlib":
        command += 'exec uv run --frozen "$@"'
    else:
        command += 'exec "$@"'
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,exec,nosuid,nodev,size=4g,mode=1777",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--pids-limit",
            "512",
            "--memory",
            "5g",
            "--cpus",
            "2",
            "-e",
            "HOME=/tmp",
            "-e",
            "UV_PROJECT_ENVIRONMENT=/tmp/venv",
            "-v",
            f"{project.resolve()}:/source:ro",
            "-v",
            f"{tasks.resolve()}:/tasks",
            "-w",
            "/tmp",
            f"ghcr.io/astral-sh/uv@{UV_IMAGES[config['python']]}",
            "sh",
            "-ec",
            command,
            "generate",
            *config["generator"],
        ],
        check=True,
    )


def validate_task(task):
    """Limit the hosted pilot to standalone CPU tasks without injected services."""
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", task.name):
        raise ValueError("Invalid task ID")
    for path in (
        "task.toml",
        "instruction.md",
        "environment/Dockerfile",
        "solution/solve.sh",
        "tests/test.sh",
    ):
        if not (task / path).is_file():
            raise ValueError(f"{task.name} missing {path}")
    if any(
        "compose" in p.name.lower() and p.suffix.lower() in {".yaml", ".yml"}
        for p in task.rglob("*")
    ):
        raise ValueError(f"{task.name} needs separate review for Compose")
    raw = (task / "task.toml").read_text()
    cfg = tomllib.loads(raw)
    verifier = cfg.get("verifier", {})
    environments = [cfg.get("environment", {}), verifier.get("environment", {})]
    sections = [*environments, verifier, cfg.get("agent", {}), cfg.get("solution", {})]
    if (
        "$" in json.dumps({k: v for k, v in cfg.items() if k != "metadata"})
        or cfg.get("steps")
        or verifier.get("collect")
        or any(section.get("env") for section in sections)
        or any(
            env.get(k)
            for env in environments
            for k in (
                "gpus",
                "tpu",
                "mcp_servers",
                "skills_dir",
                "docker_image",
                "healthcheck",
            )
        )
    ):
        raise ValueError(f"{task.name} needs a runtime outside the CPU pilot")
    for artifact in cfg.get("artifacts", []):
        if isinstance(artifact, str):
            artifact = {"source": artifact}
        source = Path(artifact["source"])
        destination = Path(artifact.get("destination", ""))
        if (
            artifact.get("service")
            or destination.is_absolute()
            or ".." in (*source.parts, *destination.parts)
        ):
            raise ValueError(f"{task.name} needs review of artifact paths")


def plan(args):
    config = settings(args.project)
    root = args.tasks
    files = inventory(root)
    files.pop("dataset.toml", None)
    names = []
    for task in sorted(root.iterdir()):
        # Keep dataset-level files such as metric.py in the diff, outside the sample.
        if task.is_file():
            continue
        if not task.is_dir() or not (task / "task.toml").is_file():
            raise ValueError("Expected a directory per generated task")
        names.append(task.name)
    selected = sample(names, args.sha)
    result = {
        **config,
        "adapter": args.project.name,
        "sha": args.sha,
        "dataset": args.dataset_sha or None,
        "registry_baseline": os.environ.get("REGISTRY_BASELINE") == "true",
        "tasks": len(names),
        "files": len(files),
        "seed": args.sha,
        "ids": selected,
        "judge": "task default",
        "harbor": args.version,
        "comparison": "pending",
    }
    expected = (
        published(args.repo, args.dataset_sha, config["dataset_name"])
        if args.dataset_sha
        else None
    )
    if expected is not None:
        changes = diff(files, expected)
        expected_ids = {p.split("/")[0] for p in expected if p.endswith("/task.toml")}
        changes["missing_ids"] = sorted(expected_ids - set(names))
        changes["extra_ids"] = sorted(set(names) - expected_ids)
        result["comparison"] = "different" if any(changes.values()) else "match"
        result["differences"] = {key: len(paths) for key, paths in changes.items()}
        write_json(args.out / "diff.json", changes)
    write_json(args.out / "plan.json", result)
    # Preserve the dataset comparison even when this runner cannot run the task.
    for name in selected:
        validate_task(root / name)
    if args.selected:
        args.selected.mkdir()
        for task in selected:
            # Both directories share the CI workspace. Avoid duplicating large exports.
            shutil.copytree(root / task, args.selected / task, copy_function=os.link)


def evaluate(data, expected, metric="reward"):
    rewards = (data.get("verifier_result") or {}).get("rewards") or {}
    score = rewards.get(metric)
    error = data.get("exception_info") or {}
    if error or data.get("reward_valid") is False:
        return "unscored", None, error.get("exception_type") or "invalid reward"
    if type(score) not in (float, int) or not math.isfinite(score):
        return "unscored", None, "missing or nonnumeric reward"
    if expected is None:
        return "needs review", score, "unknown expectation"
    if score > expected:
        return "needs review", score, "outside rubric"
    return ("full" if score == expected else "short"), score, ""


def answer_path(instruction):
    paths = set(
        re.findall(
            r"(?<![\w./-])/(?:app|workspace)/(?:answer\.jsonl|answer\.txt|output\.md|solution\.py)(?![\w/-]|\.\w)",
            instruction,
        )
    )
    return paths.pop() if len(paths) == 1 else None


def run_controls(out, selected, jobs):
    """Test one selected task with ordinary agents, without using solve.sh."""
    plan = json.loads((out / "plan.json").read_text())
    chosen = plan["ids"][0]
    probes = {"missing": "nop"}
    for name in plan["ids"]:
        if answer_path((selected / name / "instruction.md").read_text()):
            chosen = name
            probes = {
                "empty": "oracle_controls:EmptySubmission",
                "invalid": "oracle_controls:InvalidSubmission",
            }
            break
    manifest = {"task": chosen, "probes": list(probes), "exit_codes": {}}
    write_json(out / "controls.json", manifest)
    for probe, agent in probes.items():
        # A failed trial must still appear in the report, even if Harbor exits early.
        result = subprocess.run(
            [
                "harbor",
                "run",
                "-p",
                str(selected / chosen),
                "-a",
                agent,
                "-n",
                "1",
                "-r",
                "0",
                "--jobs-dir",
                str(jobs),
                "--job-name",
                probe,
                "--quiet",
            ],
            check=False,
        )
        manifest["exit_codes"][probe] = result.returncode
        write_json(out / "controls.json", manifest)
        if result.returncode:
            print(f"{probe} control exited with status {result.returncode}", flush=True)


def copy_logs(trial, target):
    target.mkdir(parents=True, exist_ok=True)
    for name in (
        "trial.log",
        "exception.txt",
        "verifier/test-stdout.txt",
        "verifier/reward.txt",
        "verifier/reward.json",
        "verifier/structured_output.json",
    ):
        src = trial / name
        if (
            src.is_file()
            and not src.is_symlink()
            and src.resolve().is_relative_to(trial.resolve())
        ):
            shutil.copyfile(src, target / src.name)


def control_report(out, jobs, run, rows):
    manifest = out / "controls.json"
    if not manifest.is_file():
        return False, "Negative controls did not run."
    controls = json.loads(manifest.read_text())
    name = controls["task"]
    reference = rows[name]["observed"]
    results = []
    for probe in controls["probes"]:
        paths = list((jobs / probe).glob("*/result.json"))
        score = None
        reason = "missing or ambiguous trial"
        if (
            len(paths) == 1
            and not paths[0].is_symlink()
            and not paths[0].parent.is_symlink()
        ):
            copy_logs(paths[0].parent, out / "controls" / probe)
            try:
                trial = json.loads(paths[0].read_text())
                if Path(trial["task_id"]["path"]).name == name:
                    _, score, reason = evaluate(trial, run["expected"], run["metric"])
            except (OSError, KeyError, TypeError, ValueError):
                reason = "invalid trial result"
        if controls.get("exit_codes", {}).get(probe) != 0:
            status = "trial interrupted or failed"
        elif score is None:
            status = "unscored"
        elif reference is None:
            status = "reference unavailable"
        elif score >= reference or (
            run["expected"] is not None and score >= run["expected"]
        ):
            status = "unexpected credit"
        elif score != 0:
            status = "review partial credit"
        else:
            status = "zero credit"
        results.append(
            {
                "probe": probe,
                "score": score,
                "status": status,
                "reason": reason if score is None else "",
            }
        )
    controls.update(reference=reference, results=results)
    write_json(manifest, controls)
    label = f"Negative controls on {name} · reference {reference if reference is not None else 'unscored'}"
    for row in results:
        score = row["score"]
        label += (
            f" · {row['probe']} {score if score is not None else '—'} ({row['status']})"
        )
    return bool(results) and all(
        row["status"] == "zero credit" for row in results
    ), label


def summarize(out, job, controls=False):
    run = json.loads((out / "plan.json").read_text())
    rows = {
        name: {
            "task": name,
            "expected": run["expected"],
            "status": "not started",
            "observed": None,
            "reason": "",
            "log": None,
        }
        for name in run["ids"]
    }
    seen = set()
    for trial in sorted(job.glob("*/")):
        if trial.is_symlink():
            raise ValueError("Unexpected symlink in trial directory")
        # A trial directory can exist even if the runner stopped before result.json.
        path = trial / "result.json"
        config = trial / "config.json"
        if path.is_symlink() or config.is_symlink():
            raise ValueError("Unexpected trial file symlink")
        if not (path.exists() or config.exists()):
            continue
        try:
            data = json.loads(path.read_text())
            task = Path(data["task_id"]["path"]).name
            status, score, reason = evaluate(
                data, run["expected"], run.get("metric", "reward")
            )
        except (OSError, ValueError, TypeError, KeyError):
            if not config.is_file():
                raise ValueError("Cannot identify incomplete trial") from None
            task = Path(json.loads(config.read_text())["task"]["path"]).name
            status, score, reason = "unscored", None, "missing or incomplete result"
        if task not in rows or task in seen:
            raise ValueError(
                "Unexpected or duplicate trial. Check retries and task selection."
            )
        seen.add(task)
        target = out / "trials" / trial.name
        copy_logs(trial, target)
        rows[task].update(
            status=status,
            observed=score,
            reason=reason,
            log=str(target.relative_to(out)),
        )
        write_json(target / "score.json", rows[task])
    counts = Counter(item["status"] for item in rows.values())
    write_json(out / "scores.json", list(rows.values()))
    table = [
        "| Task | Expected | Observed | Status | Evidence |",
        "|---|---:|---:|---|---|",
    ]
    for row in rows.values():
        log = row["log"]
        link = f"[trial]({log}/)" if log else "—"
        observed = row["observed"] if row["observed"] is not None else "—"
        expected = row["expected"] if row["expected"] is not None else "unknown"
        table.append(
            f"| {row['task']} | {expected} | {observed} | {row['status']} | {link} |"
        )
    (out / "tasks.md").write_text("\n".join(table) + "\n")
    expected = (
        run["expected"] if run["expected"] is not None else "unknown (review needed)"
    )
    # Separate successful collection from an actual full-credit check.
    complete = counts["full"] == len(rows) or (
        run["expected"] is None and counts["needs review"] == len(rows)
    )
    ok = complete and run["comparison"] != "different"
    control_summary = ""
    if controls:
        controls_ok, control_summary = control_report(out, job.parent, run, rows)
        ok = ok and controls_ok
    pending = []
    if run.get("registry_baseline"):
        pending.append("registry baseline revision")
    if run.get("dependencies") == "resolve":
        pending.append("dependencies resolved for this run (no committed lock)")
    if not run["upstream"]:
        pending.append("upstream revision")
    if run["expected"] is None:
        pending.append("expected score")
    if run["comparison"] == "pending":
        pending.append("dataset comparison")
    if not ok:
        verdict = "Check incomplete or results differ. Inspect the task table and diff."
        if pending:
            verdict += " Review needed for " + ", ".join(pending) + "."
    elif pending:
        verdict = "**Evidence collected. Reviewer decision pending** — " + ", ".join(
            pending
        )
        print("::warning::Reviewer decision pending for " + ", ".join(pending))
    else:
        verdict = (
            "All selected scores match the declared target and the full export matches."
        )
    summary = [
        f"## {run['adapter']} · oracle · {run.get('scope', 'selection')}",
        verdict,
        control_summary,
        f"Reviewer settings: `{json.dumps(run['reviewed'], sort_keys=True)}`"
        if run.get("reviewed")
        else "",
        f"Adapter {run['sha']} · Declared upstream {run['upstream'] or 'unconfirmed'} · Dataset {run['dataset'] or 'pending'}",
        f"Comparison **{run['comparison']}** · {run['files']} files",
        " · ".join(f"{k} {v}" for k, v in run.get("differences", {}).items()),
        f"Harbor {run['harbor']} · {run['judge']} · {run['metric']} · expected {expected}",
        f"Selected {len(rows)} of {run['tasks']} · "
        + " · ".join(
            f"{counts[k]} {k}"
            for k in ["full", "short", "unscored", "not started", "needs review"]
        ),
        "Download oracle-evidence for the selection, file comparison when available, scores and trial logs.",
    ]
    (out / "summary.md").write_text("\n\n".join(filter(None, summary)) + "\n")
    return ok


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    commands = parser.add_subparsers(required=True, dest="command")
    prepare = commands.add_parser("plan")
    prepare.add_argument("--tasks", type=Path, required=True)
    prepare.add_argument("--project", type=Path, required=True)
    gen = commands.add_parser("generate")
    gen.add_argument("--project", type=Path, required=True)
    gen.add_argument("--tasks", type=Path, required=True)
    prepare.add_argument("--sha", required=True)
    prepare.add_argument("--dataset-sha")
    prepare.add_argument("--repo", type=Path)
    prepare.add_argument("--version", required=True)
    prepare.add_argument("--selected", type=Path)
    controls = commands.add_parser("controls")
    controls.add_argument("--selected", type=Path, required=True)
    controls.add_argument("--jobs", type=Path, required=True)
    report = commands.add_parser("report")
    report.add_argument("--job", type=Path, required=True)
    report.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.command == "generate":
        generate(args.project, args.tasks)
    elif args.command == "plan":
        plan(args)
    elif args.command == "controls":
        run_controls(args.out, args.selected, args.jobs)
    else:
        raise SystemExit(0 if summarize(args.out, args.job, args.controls) else 1)


if __name__ == "__main__":
    main()
