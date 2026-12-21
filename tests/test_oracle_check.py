import argparse
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.oracle_check import (
    answer_path,
    control_report,
    diff,
    evaluate,
    generate,
    inventory,
    plan,
    run_controls,
    sample,
    settings,
    summarize,
    validate_task,
    write_json,
)


class OracleTests(unittest.TestCase):
    def test_selection(self):
        for size in [1, 210, 500, 501, 2301]:
            ids = list(map(str, range(size)))
            result = sample(ids, "abcd")
            self.assertEqual(len(set(result)), min(500, size))
            self.assertEqual(result, sample(reversed(ids), "abcd"))
        with self.assertRaises(ValueError):
            sample(["x", "x"], "seed")

    def test_diff(self):
        self.assertEqual(
            diff({"a": 1, "b": 3}, {"b": 2, "c": 1}),
            {"extra": ["a"], "missing": ["c"], "changed": ["b"]},
        )

    def test_refuse_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "link").symlink_to("elsewhere")
            with self.assertRaises(ValueError):
                inventory(Path(tmp))

    def test_scores(self):
        for score, expected, status in [
            (0, 1, "short"),
            (1, 2, "short"),
            (2, 2, "full"),
            (1, None, "needs review"),
            (None, 1, "unscored"),
            (float("nan"), 1, "unscored"),
            (2, 1, "needs review"),
        ]:
            data = {"verifier_result": {"rewards": {"reward": score}}}
            self.assertEqual(evaluate(data, expected)[0], status)
            data["exception_info"] = {"exception_type": "TimeoutError"}
            self.assertEqual(evaluate(data, expected)[0], "unscored")

    def test_interruption_and_truncated_trial_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            trial = out / "job" / "trunc__abc"
            trial.mkdir(parents=True)
            write_json(
                trial / "config.json", {"task": {"path": "input/truncated-name"}}
            )
            write_json(
                out / "plan.json",
                {
                    "ids": ["truncated-name", "second"],
                    "expected": 1,
                    "adapter": "a",
                    "sha": "a",
                    "upstream": "s",
                    "dataset": None,
                    "comparison": "pending",
                    "files": 1,
                    "harbor": "0.30.0",
                    "metric": "accuracy",
                    "judge": "tests",
                    "tasks": 2,
                },
            )
            self.assertFalse(summarize(out, out / "job"))
            rows = json.loads((out / "scores.json").read_text())
            self.assertEqual([r["status"] for r in rows], ["unscored", "not started"])

    def test_duplicate_trials_do_not_inflate_the_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            write_json(out / "plan.json", {"ids": ["x"], "expected": 1})
            for name in ["x__first", "x__again"]:
                trial = out / "job" / name
                trial.mkdir(parents=True)
                write_json(trial / "result.json", {"task_id": {"path": "tasks/x"}})
            with self.assertRaisesRegex(ValueError, "duplicate"):
                summarize(out, out / "job")


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / "tiny"
        self.project.mkdir()
        (self.project / "uv.lock").touch()
        self.spec = self.project / "pyproject.toml"
        self.spec.write_text('[project.scripts]\nmake-tasks = "tiny:main"\n')
        self.task = self.root / "generated" / "case.1"
        for file in (
            "task.toml",
            "instruction.md",
            "environment/Dockerfile",
            "solution/solve.sh",
            "tests/test.sh",
        ):
            path = self.task / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

    @patch("scripts.oracle_check.subprocess.run")
    def test_resolution_needs_approval_for_this_commit(self, run):
        (self.project / "uv.lock").unlink()
        sha = "a" * 40
        dest = self.root / "export"
        for value in ["", "a", "b" * 40]:
            with (
                patch.dict(os.environ, HEAD_SHA=sha, APPROVED_RESOLUTION=value),
                self.assertRaisesRegex(ValueError, "explicit approval"),
            ):
                generate(self.project, dest)
        run.assert_not_called()
        with patch.dict(os.environ, HEAD_SHA=sha, APPROVED_RESOLUTION=sha):
            generate(self.project, dest)
        cmd = run.call_args.args[0]
        self.assertIn("--read-only", cmd)
        self.assertIn("uv lock --no-build", " ".join(cmd))
        self.assertNotIn("-e GITHUB", " ".join(cmd))

    @patch("scripts.oracle_check.subprocess.run")
    def test_control_selection(self, run):
        run.return_value.returncode = 0
        write_json(self.root / "plan.json", {"ids": [self.task.name]})
        for instruction, expected in [
            ("Write to /app/answer.jsonl.", ["empty", "invalid"]),
            ("Write to /workspace/output.md or /app/answer.txt", ["missing"]),
            ("Output a patch.", ["missing"]),
        ]:
            (self.task / "instruction.md").write_text(instruction)
            run_controls(self.root, self.task.parent, self.root / "jobs")
            probes = json.loads((self.root / "controls.json").read_text())["probes"]
            self.assertEqual(probes, expected)
        self.assertIsNone(answer_path("/tmp/app/answer.txt"))
        self.assertIsNone(answer_path("/app/answer.txt.bak"))
        self.assertEqual(answer_path("Use `/app/solution.py`"), "/app/solution.py")

    def test_controls_must_be_scored_below_the_reference_and_receive_zero(self):
        name = self.task.name
        trial = self.root / "jobs/empty/result"
        trial.mkdir(parents=True)
        (trial / "exception.txt").write_text("build failed")
        (trial / "trial.log").symlink_to(self.spec)
        settings = {"expected": None, "metric": "reward"}
        ref = {name: {"observed": 1}}
        for score, code, label in [
            (0, 0, "zero credit"),
            (1, 0, "unexpected credit"),
            (0.25, 0, "review partial credit"),
            (None, 0, "unscored"),
            (0, 1, "trial interrupted or failed"),
        ]:
            write_json(
                self.root / "controls.json",
                {"task": name, "probes": ["empty"], "exit_codes": {"empty": code}},
            )
            write_json(
                trial / "result.json",
                {
                    "task_id": {"path": name},
                    "verifier_result": {"rewards": {"reward": score}},
                },
            )
            ok, summary = control_report(self.root, self.root / "jobs", settings, ref)
            self.assertEqual(ok, label == "zero credit")
            self.assertIn(label, summary)
        copied = self.root / "controls/empty"
        self.assertEqual((copied / "exception.txt").read_text(), "build failed")
        self.assertFalse((copied / "trial.log").exists())

    def test_reviewer_options_reach_generation_and_scoring(self):
        options = {"split": "evaluation", "metric": "points", "expected": 2}
        with patch.dict(os.environ, REVIEW_OPTIONS=json.dumps(options)):
            config = settings(self.project)
        self.assertEqual(
            config["generator"],
            ["make-tasks", "--split", "evaluation", "--output-dir", "/tasks"],
        )
        self.assertEqual(config["reviewed"], options)
        data = {"verifier_result": {"rewards": {"points": 1, "reward": 1}}}
        self.assertEqual(
            evaluate(data, config["expected"], config["metric"])[0], "short"
        )

    def test_reviewer_options_cannot_override_the_project_or_inject_flags(self):
        self.spec.write_text(
            self.spec.read_text()
            + '[tool.harbor.oracle]\nargs=["--split=train"]\nexpected=2\n'
        )
        for options in [
            {"expected": 1},
            {"split": "test"},
            {"language": "--bad"},
            {"command": "other"},
            {"expected": True},
        ]:
            with (
                patch.dict(os.environ, REVIEW_OPTIONS=json.dumps(options)),
                self.assertRaises(ValueError),
            ):
                settings(self.project)

    def test_defaults_do_not_infer_a_pass(self):
        config = settings(self.project)
        self.assertEqual(config["generator"], ["make-tasks", "--output-dir", "/tasks"])
        self.assertIsNone(config["expected"])
        self.assertIsNone(config["upstream"])
        self.assertEqual(config["dataset_name"], "tiny")

    def test_different_generator_dataset_and_rubric(self):
        self.spec.write_text(self.spec.read_text() + 'other = "tiny:other"\n')
        with self.assertRaisesRegex(ValueError, "project script"):
            settings(self.project)
        self.spec.write_text(
            self.spec.read_text()
            + """
[tool.harbor.oracle]
command = "other"
args = ["generate", "--split", "all"]
expected = 2
metric = "points"
dataset = "tiny-v2"
"""
        )
        config = settings(self.project)
        self.assertEqual(
            config["generator"],
            ["other", "generate", "--split", "all", "--output-dir", "/tasks"],
        )
        self.assertEqual(config["dataset_name"], "tiny-v2")
        data = {"verifier_result": {"rewards": {"points": 2, "reward": 0}}}
        self.assertEqual(
            evaluate(data, config["expected"], config["metric"])[0], "full"
        )

    def test_standalone_separate_verifier(self):
        (self.task.parent / "metric.py").write_text("raise RuntimeError()")
        (self.task / "task.toml").write_text(
            '[verifier]\nenvironment_mode = "separate"'
        )
        plan(
            argparse.Namespace(
                project=self.project,
                tasks=self.task.parent,
                sha="a" * 40,
                dataset_sha=None,
                version="0.30.0",
                selected=self.root / "selected",
                out=self.root,
            )
        )
        result = json.loads((self.root / "plan.json").read_text())
        self.assertEqual(result["ids"], ["case.1"])
        self.assertEqual(result["files"], 6)
        self.assertEqual(result["comparison"], "pending")
        self.assertTrue((self.root / "selected/case.1/task.toml").is_file())

        trial = self.root / "jobs" / "case.1__trial"
        trial.mkdir(parents=True)
        write_json(
            trial / "result.json",
            {
                "task_id": {"path": "selected/case.1"},
                "verifier_result": {"rewards": {"reward": 0}},
            },
        )
        self.assertTrue(summarize(self.root, self.root / "jobs"))
        self.assertIn(
            "Reviewer decision pending", (self.root / "summary.md").read_text()
        )
        self.assertEqual(
            json.loads((self.root / "scores.json").read_text())[0]["status"],
            "needs review",
        )
        result["expected"] = 1
        write_json(self.root / "plan.json", result)
        self.assertFalse(summarize(self.root, self.root / "jobs"))
        result["expected"] = 0
        result["comparison"] = "different"
        write_json(self.root / "plan.json", result)
        self.assertFalse(summarize(self.root, self.root / "jobs"))

    def test_legacy_generator(self):
        self.spec.write_text('[project]\nrequires-python = ">=3.13"\n')
        script = self.project / "run_adapter.py"
        for flag in ("--task-dir", "--output-dir"):
            script.write_text(f'parser.add_argument(\n    "{flag}",\n)\n')
            config = settings(self.project)
            self.assertEqual(config["python"], "3.13")
            self.assertEqual(
                config["generator"], ["python", "run_adapter.py", flag, "/tasks"]
            )
        script.write_text('"--task-dir",\n"--output-dir",\n')
        with self.assertRaisesRegex(ValueError, "unique"):
            settings(self.project)

    def test_legacy_dependencies(self):
        (self.project / "uv.lock").unlink()
        self.assertEqual(settings(self.project)["dependencies"], "resolve")
        self.spec.unlink()
        runner = self.project / "run_adapter.py"
        runner.write_text('import argparse\np.add_argument(\n    "--output-path",\n)\n')
        self.assertEqual(settings(self.project)["dependencies"], "stdlib")
        self.assertEqual(settings(self.project)["generator"][-2], "--output-path")
        runner.write_text("import datasets\n" + runner.read_text())
        with self.assertRaisesRegex(ValueError, "dependency environment"):
            settings(self.project)

    def test_unsupported_runtime(self):
        spec = self.task / "task.toml"
        for config in (
            "[environment]\ngpus=1",
            '[verifier.env]\nKEY="${KEY}"',
            "[verifier.environment]\ngpus=1",
            'artifacts=[{source="/log",destination="../bad"}]',
        ):
            spec.write_text(config)
            with self.assertRaises(ValueError):
                validate_task(self.task)
        spec.write_text("")
        (self.task / "environment/docker-compose.yaml").touch()
        with self.assertRaisesRegex(ValueError, "Compose"):
            validate_task(self.task)
