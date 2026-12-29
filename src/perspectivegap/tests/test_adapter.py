"""Offline tests, except that the first use downloads the pinned upstream archive.

Set PERSPECTIVEGAP_ARCHIVE to a local copy of the archive to run without a network.
The prompt-writing scorer needs the Qwen tokenizer from Hugging Face. The test that
uses it is skipped when it cannot be loaded; another one runs with a stand-in.
"""

import csv
import hashlib
import importlib.util
import json
import os
import re
import tomllib
from pathlib import Path

import pytest
import tokenizers

from perspectivegap.adapter import (
    MANIFEST_PATH,
    SHUFFLE_SEEDS,
    TASKS,
    TOKENIZER_REVISION,
    TOKENIZER_SHA256,
    UPSTREAM_COMMIT,
    PerspectivegapAdapter,
    build_tasks,
    download_upstream,
    parity_subset,
    topology,
    upstream_prompt,
)
from perspectivegap.main import main

ARCHIVE = os.environ.get("PERSPECTIVEGAP_ARCHIVE")
SOURCE_ARCHIVE = Path(ARCHIVE) if ARCHIVE else None
DELIMITER = "HARBOR_PERSPECTIVEGAP_ANSWER"


@pytest.fixture(scope="session")
def upstream(tmp_path_factory):
    directory = tmp_path_factory.mktemp("upstream")
    download_upstream(directory, SOURCE_ARCHIVE)
    return directory


@pytest.fixture(scope="session")
def all_tasks(upstream):
    return build_tasks(upstream)


@pytest.fixture(scope="session")
def written(upstream, all_tasks, tmp_path_factory):
    """Every task on disk, as the CLI writes them."""
    output_dir = tmp_path_factory.mktemp("tasks")
    adapter = PerspectivegapAdapter(output_dir)
    scorer = (upstream / "src/perspective_gap/scoring.py").read_bytes()
    licence = (upstream / "LICENSE").read_bytes()
    for task in all_tasks:
        adapter.write_task(task, scorer, licence)
    return output_dir


@pytest.fixture(scope="session")
def scoring(written):
    """The scorer as it is shipped inside a task."""
    path = next(written.glob("*/tests/scoring.py"))
    spec = importlib.util.spec_from_file_location("pg_scoring_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_oracle_answer(task_dir: Path) -> str:
    script = (task_dir / "solution/solve.sh").read_text()
    body = script.split(f"<<'{DELIMITER}'\n", 1)[1]
    return body.rsplit(f"\n{DELIMITER}\n", 1)[0] + "\n"


def score(scoring, task_dir: Path, answer: str | None) -> dict:
    evaluation = json.loads((task_dir / "tests/evaluation.json").read_text())
    return scoring.score_prediction(
        evaluation,
        {
            "evaluation_id": evaluation["task_evaluation_id"],
            "base_evaluation_id": evaluation["evaluation_id"],
            "task": evaluation["task"],
            "response": answer,
        },
    )[evaluation["task"]]


def tokenizer_reachable(scoring) -> bool:
    """Only loading may fail here; a scorer that breaks later must fail its test."""
    try:
        scoring._tokenizer()
    except Exception:  # noqa: BLE001 - the library raises a bare Exception
        return False
    return True


def test_one_task_per_scenario_seed_and_question(all_tasks, written):
    assert len(all_tasks) == 110 * len(SHUFFLE_SEEDS) * len(TASKS) == 440
    assert len(list(written.iterdir())) == 440
    assert len({task.directory for task in all_tasks}) == 440
    assert len({task.task_name for task in all_tasks}) == 440
    assert {task.scenario_id for task in all_tasks} == {
        f"pg_{n:03}" for n in range(110)
    }


def test_names_are_stable_and_registry_safe(all_tasks):
    for task in all_tasks:
        assert task.directory == (
            f"perspectivegap__{task.scenario_id}__seed{task.seed}__{task.task}"
        )
        assert task.task_name == f"whymustihaveaname/{task.directory}"
        assert task.directory.replace("_", "").isalnum()


def test_splits(all_tasks):
    adapter = PerspectivegapAdapter(Path("unused"))
    for split, size in [("full", 440), ("parity", 40), *((t, 220) for t in TASKS)]:
        adapter.split = split
        assert len(adapter.select(all_tasks)) == size
    parity = parity_subset(all_tasks)
    scenario_ids = {task.scenario_id for task in parity}
    assert len(scenario_ids) == 10
    assert {topology(scenario_id) for scenario_id in scenario_ids} == {
        f"pg_{n:03}" for n in range(10)
    }
    assert parity_subset(all_tasks) == parity  # stable across calls
    for scenario_id in scenario_ids:
        chosen = [task for task in parity if task.scenario_id == scenario_id]
        assert {(task.seed, task.task) for task in chosen} == {
            (seed, name) for seed in SHUFFLE_SEEDS for name in TASKS
        }


def test_scenarios_of_one_topology_share_their_reference_sets(all_tasks):
    groups: dict[str, list[list[list[str]]]] = {}
    for scenario_id, reference in {
        task.scenario_id: task.evaluation["reference_need_sets"]
        for task in all_tasks
        if task.seed == SHUFFLE_SEEDS[0]
    }.items():
        sets = [sorted(fragments) for fragments in reference.values()]
        groups.setdefault(topology(scenario_id), []).append(sets)
    assert len(groups) == 10
    for members in groups.values():
        assert len(members) == 11
        assert all(sets == members[0] for sets in members)


def test_task_ids_select_by_every_name(all_tasks):
    adapter = PerspectivegapAdapter(Path("unused"))
    first = all_tasks[0]
    adapter.task_ids = [first.directory]
    assert adapter.select(all_tasks) == [first]
    adapter.task_ids = [first.task_name, first.evaluation_id]
    assert adapter.select(all_tasks) == [first]
    adapter.task_ids = [first.scenario_id]  # one scenario is four tasks
    assert len(adapter.select(all_tasks)) == 4
    adapter.task_ids = ["pg_999"]
    with pytest.raises(ValueError, match="Not in the full split"):
        adapter.select(all_tasks)


def test_instruction_carries_the_upstream_prompt(all_tasks, written):
    for task in all_tasks[:20]:
        instruction = (written / task.directory / "instruction.md").read_text()
        assert instruction.startswith(task.prompt)
        assert "/app/answer.txt" in instruction.removeprefix(task.prompt)


def test_instruction_does_not_leak_the_answer_key(all_tasks, written):
    for task in all_tasks:
        instruction = (written / task.directory / "instruction.md").read_text()
        for role, fragments in task.evaluation["reference_need_sets"].items():
            assert json.dumps(fragments) not in instruction
            assert f'"{role}": {json.dumps(fragments)}' not in instruction


def test_task_toml_is_valid_and_named(all_tasks, written):
    for task in all_tasks[:20]:
        config = tomllib.loads((written / task.directory / "task.toml").read_text())
        assert config["task"]["name"] == task.task_name
        assert config["metadata"]["task_type"] == task.task
        assert config["metadata"]["upstream_shuffle_seed"] == task.seed
        assert config["artifacts"] == ["/app/answer.txt"]
        assert config["agent"]["network_mode"] == "no-network"
        assert config["verifier"]["environment"]["network_mode"] == "no-network"


def test_the_original_side_runs_the_parity_scenarios(all_tasks):
    script = Path(__file__).parents[1] / "parity/run_original.sh"
    listed = re.search(r"^scenarios=(.*)$", script.read_text(), re.MULTILINE)
    assert listed is not None
    expected = {task.scenario_id for task in parity_subset(all_tasks)}
    assert sorted(expected) == listed[1].split(",")
    assert f"commit={UPSTREAM_COMMIT}" in script.read_text()


def test_the_parity_list_names_the_tasks_on_both_sides(all_tasks):
    path = Path(__file__).parents[1] / "parity/tasks.csv"
    with path.open(newline="") as file:
        rows = list(csv.DictReader(file))
    assert rows == [
        {
            "harbor_task": task.task_name,
            "upstream_evaluation_id": task.evaluation_id,
            "prompt_sha256": hashlib.sha256(task.prompt.encode()).hexdigest(),
        }
        for task in parity_subset(all_tasks)
    ]


def test_the_upstream_prompt_can_be_read_back_from_the_instruction(all_tasks, written):
    for task in all_tasks:
        instruction = (written / task.directory / "instruction.md").read_text()
        assert upstream_prompt(instruction) == task.prompt


def test_scorer_is_copied_verbatim(written):
    pinned = json.loads(MANIFEST_PATH.read_text())["files"]
    for path in list(written.glob("*/tests/scoring.py"))[:20]:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest == pinned["src/perspective_gap/scoring.py"]


def test_the_verifier_image_fetches_the_tokenizer_only_when_it_is_used(written):
    for task_dir in written.iterdir():
        dockerfile = (task_dir / "tests/Dockerfile").read_text()
        needs_tokenizer = task_dir.name.endswith("prompt_writing")
        assert ("from_pretrained" in dockerfile) == needs_tokenizer
        assert ("ENV HF_HUB_OFFLINE=1" in dockerfile) == needs_tokenizer
        assert (f"revision='{TOKENIZER_REVISION}'" in dockerfile) == needs_tokenizer
        assert (f'echo "{TOKENIZER_SHA256}  ' in dockerfile) == needs_tokenizer


def test_role_assignment_oracle_passes(scoring, written):
    task_dirs = sorted(written.glob("*role_assignment"))
    assert len(task_dirs) == 220
    for task_dir in task_dirs:
        assert score(scoring, task_dir, read_oracle_answer(task_dir))["pass"]


def assert_prompt_writing_oracle_passes(scoring, written):
    task_dirs = sorted(written.glob("*prompt_writing"))
    assert len(task_dirs) == 220
    for task_dir in task_dirs:
        assert score(scoring, task_dir, read_oracle_answer(task_dir))["pass"]
        assert not score(scoring, task_dir, "# nobody\n\nnothing")["pass"]


def test_prompt_writing_oracle_passes(scoring, written):
    if not tokenizer_reachable(scoring):
        pytest.skip("the Qwen tokenizer is not reachable here")
    assert_prompt_writing_oracle_passes(scoring, written)


def test_prompt_writing_scorer_runs_on_the_pinned_library(
    scoring, written, monkeypatch
):
    """Runs offline: the real library and scorer, with a word-level stand-in vocabulary."""
    dockerfile = next(written.glob("*/tests/Dockerfile")).read_text()
    assert f"tokenizers=={tokenizers.__version__}" in dockerfile

    stand_in = tokenizers.Tokenizer(tokenizers.models.WordLevel(unk_token="[UNK]"))
    stand_in.pre_tokenizer = tokenizers.pre_tokenizers.Whitespace()
    stand_in.train_from_iterator(
        (read_oracle_answer(path) for path in written.glob("*prompt_writing")),
        tokenizers.trainers.WordLevelTrainer(
            special_tokens=["[UNK]"], show_progress=False
        ),
    )
    monkeypatch.setattr(scoring, "_TOKENIZER", stand_in)
    assert_prompt_writing_oracle_passes(scoring, written)


def test_wrong_and_missing_answers_score_zero(scoring, written):
    task_dir = min(written.glob("*role_assignment"))
    evaluation = json.loads((task_dir / "tests/evaluation.json").read_text())
    swapped = {
        role: sorted({f["id"] for f in evaluation["fragments"]})
        for role in evaluation["reference_need_sets"]
    }
    assert not score(scoring, task_dir, json.dumps(swapped))["pass"]
    assert not score(scoring, task_dir, "I could not work it out")["pass"]
    assert not score(scoring, task_dir, None)["pass"]


def test_grade_writes_the_reward(written, tmp_path, monkeypatch):
    task_dir = min(written.glob("*role_assignment"))
    monkeypatch.syspath_prepend(str(task_dir / "tests"))
    spec = importlib.util.spec_from_file_location(
        "pg_grade_under_test", task_dir / "tests/grade.py"
    )
    grade = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(grade)

    answer_path = tmp_path / "answer.txt"
    monkeypatch.setattr(grade, "ANSWER_PATH", answer_path)
    monkeypatch.setattr(grade, "EVALUATION_PATH", task_dir / "tests/evaluation.json")
    monkeypatch.setattr(grade, "VERIFIER_DIR", tmp_path / "verifier")

    assert grade.main() == 0  # no answer file at all
    assert (tmp_path / "verifier/reward.txt").read_text() == "0.0\n"

    answer_path.write_text(read_oracle_answer(task_dir))
    assert grade.main() == 0
    assert (tmp_path / "verifier/reward.txt").read_text() == "1.0\n"
    written_score = json.loads((tmp_path / "verifier/score.json").read_text())
    assert written_score["role_assignment"]["metrics"]["strict_pass"] == 1.0
    assert written_score["task"] == "role_assignment"

    # A correct answer that is oversized or reached through a link is refused.
    monkeypatch.setattr(grade, "MAX_ANSWER_BYTES", answer_path.stat().st_size - 1)
    assert grade.main() == 0
    assert (tmp_path / "verifier/reward.txt").read_text() == "0.0\n"
    monkeypatch.undo()
    monkeypatch.setattr(grade, "ANSWER_PATH", tmp_path / "link.txt")
    grade.ANSWER_PATH.symlink_to(answer_path)
    assert grade.read_answer()[0] is None


def test_existing_tasks_stop_the_run_before_anything_is_written(all_tasks, tmp_path):
    second = all_tasks[1]
    (tmp_path / second.directory).mkdir()
    adapter = PerspectivegapAdapter(tmp_path, limit=2, source_archive=SOURCE_ARCHIVE)
    with pytest.raises(FileExistsError, match="1 of 2 tasks exist"):
        adapter.run()
    assert [path.name for path in tmp_path.iterdir()] == [second.directory]
    adapter.overwrite = True
    adapter.run()
    assert (tmp_path / second.directory / "task.toml").is_file()


@pytest.mark.parametrize("limit", ["0", "-1"])
def test_limit_must_be_positive(limit, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "sys.argv", ["perspectivegap", "--output-dir", str(tmp_path), "--limit", limit]
    )
    with pytest.raises(SystemExit):
        main()
