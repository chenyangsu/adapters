"""Offline tests, except that the first use downloads the pinned upstream file."""

import json
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from imo_answerbench import main as cli_main
from imo_answerbench.adapter import (
    TEMPLATE_DIR,
    ImoAnswerbenchAdapter,
    fill,
    load_problems,
    parity_subset,
)

sys.path.insert(0, str(TEMPLATE_DIR / "tests"))
import grade

PARITY = {
    "algebra": "004 009 010 037 052 056 059 077 078 090",
    "combinatorics": "015 025 028 040 042 047 054 059 078 080",
    "geometry": "001 004 025 027 038 043 047 048 068 096",
    "number-theory": "015 032 042 049 072 086 093 095 097 098",
}


@pytest.fixture(scope="session")
def problems():
    return load_problems()


@pytest.fixture(scope="session")
def tasks(problems, tmp_path_factory):
    output_dir = tmp_path_factory.mktemp("tasks")
    adapter = ImoAnswerbenchAdapter(output_dir)
    for problem in problems:
        adapter.write_task(problem)
    return output_dir


def test_names_are_unique_and_stable(problems, tasks):
    assert len({p.directory for p in problems}) == len(list(tasks.iterdir())) == 400
    assert {p.directory for p in problems} == {
        f"imo-answerbench-{category}-{number:03}"
        for category in PARITY
        for number in range(1, 101)
    }


def test_broken_upstream_rows_are_repaired(problems):
    assert all(all(vars(p).values()) for p in problems)
    by_id = {p.problem_id: p for p in problems}
    broken = by_id["imo-bench-algebra-036"]
    assert broken.problem.endswith("\\]\n")
    assert broken.answer == r"$Y(x)=A+\frac{B}{x}-x$"
    assert (broken.category, broken.source) == ("Algebra", "Iran 2002")
    assert by_id["imo-bench-geometry-004"].answer == "4, 5"


def test_agent_sees_the_problem_and_nothing_else(problems, tasks):
    template = (TEMPLATE_DIR / "instruction.md").read_text()
    additions = template.removeprefix("{problem}")
    dockerfile = (TEMPLATE_DIR / "environment/Dockerfile").read_text()
    for p in problems:
        task = tasks / p.directory
        # The rest of the file is the same for all tasks, so it cannot hold an answer.
        assert (task / "instruction.md").read_text() == p.problem + additions
        assert [f.name for f in (task / "environment").iterdir()] == ["Dockerfile"]
        assert (task / "environment/Dockerfile").read_text() == dockerfile


def test_task_files_hold_the_upstream_values(problems, tasks):
    # Importing grade.py above leaves a __pycache__ in the template.
    assert not list(tasks.rglob("__pycache__"))
    for p in problems:
        task = tasks / p.directory
        config = tomllib.loads((task / "task.toml").read_text())
        assert config["task"]["name"] == p.task_name
        assert config["metadata"]["upstream_problem_id"] == p.problem_id
        data = json.loads((task / "tests/task.json").read_text())
        assert data == {"problem": p.problem, "answer": p.answer}


def test_oracle_writes_the_exact_answer(problems, tasks, tmp_path):
    for p in problems:
        script = (tasks / p.directory / "solution/solve.sh").read_text()
        output = tmp_path / "answer.txt"
        script = script.replace("/app/answer.txt", str(output))
        subprocess.run(["bash", "-c", script], check=True)
        assert output.read_bytes() == p.answer.encode()


def test_parity_split(problems):
    expected = [f"imo-answerbench-{c}-{n}" for c in PARITY for n in PARITY[c].split()]
    assert [p.directory for p in parity_subset(problems)] == expected
    assert [p.directory for p in parity_subset(problems[::-1])] == expected[::-1]


def test_select_task_ids(problems, tmp_path):
    ids = [
        "imo-answerbench-algebra-001",
        "google-deepmind/imo-answerbench-geometry-002",
        "imo-bench-number_theory-003",
    ]
    chosen = ImoAnswerbenchAdapter(tmp_path, task_ids=ids).select(problems)
    assert [p.problem_id[10:] for p in chosen] == [
        "algebra-001",
        "geometry-002",
        "number_theory-003",
    ]
    with pytest.raises(ValueError, match="algebra-999"):
        ImoAnswerbenchAdapter(tmp_path, task_ids=["algebra-999"]).select(problems)


def test_filling_is_one_pass():
    assert fill("{a} {b} {c}", {"a": "{b}", "b": r"\1 {a}"}) == r"{b} \1 {a} {c}"
    prompt = grade.build_prompt("P", "{problem} {expected_answer} {0}", "{problem}")
    assert prompt.endswith(
        "\nProblem: P\nModel Solution: {problem} {expected_answer} {0}\n"
        "Golden Answer: {problem}\n"
    )


@pytest.mark.parametrize(
    ("reply", "verdict"),
    [
        (r"\boxed{Correct}", 1),
        (r"\boxed{Incorrect}", 0),
        (r"\boxed{ correct }", 1),
        (r"<thinking>\boxed{Correct}</thinking> \boxed{Incorrect}", 0),
        ("Correct", None),
        (r"\boxed{42}", None),
        ("", None),
    ],
)
def test_parse_verdict(reply, verdict):
    assert grade.parse_verdict(reply) == verdict


@pytest.fixture
def run_grader(tmp_path, monkeypatch):
    """Run grade.main() with a fake judge. Return the reward, the log and the calls."""
    (tmp_path / "task.json").write_text('{"problem": "P", "answer": "7"}')
    (tmp_path / "judge_prompt.txt").write_text("{predicted_answer}={expected_answer}")
    monkeypatch.setattr(grade, "TESTS", tmp_path)
    monkeypatch.setattr(grade, "LOGS", tmp_path)
    monkeypatch.setattr(grade, "ANSWER", tmp_path / "answer.txt")
    monkeypatch.setattr(grade, "FIRST_WAIT_SEC", 0)
    monkeypatch.setenv("JUDGE_MODEL", "fake-judge")

    def run(content, replies=()):
        if content is not None:
            grade.ANSWER.write_bytes(content)
        remaining, calls = list(replies), []

        def create(**kwargs):
            calls.append(kwargs)
            reply = remaining.pop(0)
            if isinstance(reply, Exception):
                raise reply
            message = SimpleNamespace(content=reply)
            choices = [SimpleNamespace(message=message)]
            return SimpleNamespace(model="fake-served", choices=choices)

        chat = SimpleNamespace(completions=SimpleNamespace(create=create))
        monkeypatch.setattr(grade, "OpenAI", lambda **_: SimpleNamespace(chat=chat))
        try:
            grade.main()
        except SystemExit as error:
            assert error.code
        reward = tmp_path / "reward.txt"
        log = json.loads((tmp_path / "judge.json").read_text())
        return reward.read_text() if reward.exists() else None, log, calls

    return run


@pytest.mark.parametrize(
    "content",
    [None, b"", b" \n", b"\xff\xfe7", b"7\x007", b"7" * 2_001, b"7" * 10**6],
)
def test_unusable_answers_score_0_without_a_judge(run_grader, content):
    reward, log, calls = run_grader(content)
    assert (reward, calls) == ("0\n", [])
    assert log["reason"]


def test_answer_that_is_a_directory(run_grader):
    grade.ANSWER.mkdir()
    assert run_grader(None)[0] == "0\n"


def test_symlink_answer_scores_0_without_a_judge(run_grader, tmp_path):
    target = tmp_path / "secret.txt"
    target.write_text("7")
    grade.ANSWER.symlink_to(target)
    reward, log, calls = run_grader(None, [r"\boxed{Correct}"])
    assert (reward, calls) == ("0\n", [])
    assert "symlink" in log["reason"]


def test_dockerfiles_pin_base_image_by_digest(tasks):
    task_dir = next(tasks.iterdir())
    for rel in ("environment/Dockerfile", "tests/Dockerfile"):
        first_line = (task_dir / rel).read_text().splitlines()[0]
        assert first_line.startswith("FROM python:3.12-slim@sha256:")


def test_test_sh_runs_isolated_and_checks_reward(tasks):
    task_dir = next(tasks.iterdir())
    script = (task_dir / "tests/test.sh").read_text()
    assert "set -euo pipefail" in script
    assert "rm -f /logs/verifier/reward.txt" in script
    assert "python3 -I /tests/grade.py" in script
    assert "test -s /logs/verifier/reward.txt" in script


def test_judge_is_retried_and_recorded(run_grader):
    replies = ["no box", grade.OpenAIError("secret"), r"\boxed{Correct}"]
    reward, log, calls = run_grader(b"7\n", replies)
    assert reward == "1\n"
    message = {"role": "user", "content": "7=7"}
    assert calls == [{"model": "fake-judge", "messages": [message]}] * 3
    assert (log["requested_model"], log["reasoning_effort"]) == ("fake-judge", None)
    assert log["attempts"][2]["served_model"] == "fake-served"
    assert "secret" not in json.dumps(log)


def test_reasoning_effort_is_sent_and_recorded(run_grader, monkeypatch):
    monkeypatch.setenv("JUDGE_REASONING_EFFORT", "medium")
    _, log, calls = run_grader(b"7", [r"\boxed{Correct}"])
    assert calls[0]["reasoning_effort"] == log["reasoning_effort"] == "medium"


def test_failed_regrade_removes_the_old_reward(run_grader):
    assert run_grader(b"7", [r"\boxed{Correct}"])[0] == "1\n"
    assert run_grader(b"7", ["no box"] * grade.ATTEMPTS)[0] is None


def test_longest_allowed_answer_reaches_the_judge(run_grader):
    reward, _, calls = run_grader(b"7" * 2_000 + b"\n", [r"\boxed{Incorrect}"])
    assert (reward, len(calls)) == ("0\n", 1)


@pytest.mark.parametrize("reply", ["no box", None, grade.OpenAIError("down")])
def test_judge_failure_writes_no_reward(run_grader, reply):
    reward, log, calls = run_grader(b"7", [reply] * grade.ATTEMPTS)
    assert reward is None
    assert (len(calls), log["reason"]) == (grade.ATTEMPTS, "judge failed")


def test_missing_api_key_writes_judge_json_and_no_reward(tmp_path, monkeypatch):
    (tmp_path / "task.json").write_text('{"problem": "P", "answer": "7"}')
    (tmp_path / "judge_prompt.txt").write_text("{predicted_answer}={expected_answer}")
    answer = tmp_path / "answer.txt"
    answer.write_text("7")
    monkeypatch.setattr(grade, "TESTS", tmp_path)
    monkeypatch.setattr(grade, "LOGS", tmp_path)
    monkeypatch.setattr(grade, "ANSWER", answer)
    monkeypatch.setenv("JUDGE_MODEL", "fake-judge")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(SystemExit) as exc_info:
        grade.main()

    assert exc_info.value.code
    assert not (tmp_path / "reward.txt").exists()
    log = json.loads((tmp_path / "judge.json").read_text())
    assert log["requested_model"] == "fake-judge"
    assert log["reason"] == "judge failed"
    assert len(log["attempts"]) == 1
    assert log["attempts"][0]["error"] == "OpenAIError"
    assert log["attempts"][0]["detail"] == "OPENAI_API_KEY is not set"


def test_missing_judge_model_writes_judge_json_and_no_reward(tmp_path, monkeypatch):
    (tmp_path / "task.json").write_text('{"problem": "P", "answer": "7"}')
    (tmp_path / "judge_prompt.txt").write_text("{predicted_answer}={expected_answer}")
    answer = tmp_path / "answer.txt"
    answer.write_text("7")
    monkeypatch.setattr(grade, "TESTS", tmp_path)
    monkeypatch.setattr(grade, "LOGS", tmp_path)
    monkeypatch.setattr(grade, "ANSWER", answer)
    monkeypatch.delenv("JUDGE_MODEL", raising=False)

    with pytest.raises(SystemExit) as exc_info:
        grade.main()

    assert exc_info.value.code
    assert not (tmp_path / "reward.txt").exists()
    log = json.loads((tmp_path / "judge.json").read_text())
    assert log["requested_model"] is None
    assert log["reason"] == "judge failed"
    assert log["attempts"][0]["detail"] == "JUDGE_MODEL is not set"


def test_run_prechecks_existing_directories_before_writing(
    problems, tmp_path, monkeypatch
):
    first, second = problems[0], problems[1]
    (tmp_path / second.directory).mkdir()
    monkeypatch.setattr(
        "imo_answerbench.adapter.load_problems", lambda _source=None: problems
    )
    adapter = ImoAnswerbenchAdapter(
        tmp_path, task_ids=[first.directory, second.directory]
    )

    with pytest.raises(FileExistsError, match=second.directory):
        adapter.run()

    assert not (tmp_path / first.directory).exists()


@pytest.mark.parametrize("bad_limit", [0, -1, -10, False])
def test_limit_must_be_positive(tmp_path, bad_limit):
    with pytest.raises(ValueError, match="positive integer"):
        ImoAnswerbenchAdapter(tmp_path, limit=bad_limit)


@pytest.mark.parametrize("raw_limit", ["0", "-2"])
def test_cli_rejects_non_positive_limit(tmp_path, monkeypatch, raw_limit):
    monkeypatch.setattr(
        sys,
        "argv",
        ["imo-answerbench", "--output-dir", str(tmp_path), "--limit", raw_limit],
    )
    with pytest.raises(SystemExit) as exc_info:
        cli_main.main()
    assert exc_info.value.code == 2


def test_load_problems_network_error_mentions_source_csv(monkeypatch):
    def fail(*_args, **_kwargs):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    with pytest.raises(RuntimeError, match="--source-csv"):
        load_problems()
