"""Generate one Harbor task for each PerspectiveGap evaluation.

An evaluation is one scenario rendered with one shuffle seed. Upstream asks a
model two questions about each evaluation, so this adapter writes two tasks per
evaluation: 110 scenarios x 2 seeds x 2 tasks = 440.

The scenarios, the distractor pool, the renderer and the scorer are downloaded
from the pinned upstream commit and checked file by file against
``upstream_manifest.json``. Prompts come from the upstream renderer and answers
are scored by the upstream scorer, both unmodified.
"""

import hashlib
import http.client
import importlib.util
import json
import shutil
import tarfile
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

UPSTREAM_REPO = "WhymustIhaveaname/PerspectiveGap"
UPSTREAM_COMMIT = "274659be9cbbbd4a68215181d29ddd3f80f54340"
ARCHIVE_URL = f"https://codeload.github.com/{UPSTREAM_REPO}/tar.gz/{UPSTREAM_COMMIT}"
MANIFEST_PATH = Path(__file__).parent / "upstream_manifest.json"
TEMPLATE_DIR = Path(__file__).parent / "task-template"

# The seeds of the upstream protocol (scripts/build_hf_evaluations.py: "1,42").
SHUFFLE_SEEDS = (1, 42)
TASKS = ("role_assignment", "prompt_writing")
ORACLE_HEREDOC = "HARBOR_PERSPECTIVEGAP_ANSWER"

TASK_LABELS = {
    "role_assignment": "role-fragment assignment",
    "prompt_writing": "free-form prompt writing",
}
# scoring.py imports tokenizers at module level, so both graders install it; only
# the prompt-writing scorer tokenizes text and needs the tokenizer itself.
TOKENIZER_NAME = "Qwen/Qwen3.5-0.8B"
TOKENIZER_REVISION = "2fc06364715b967f1860aea9cf38778875588b17"
TOKENIZER_SHA256 = "5f9e4d4901a92b997e463c1f46055088b6cca5ca61a6522d1b9f64c4bb81cb42"
TOKENIZER_SETUP = {
    "role_assignment": (
        "# The role-assignment scorer compares sets of fragment IDs and never\n"
        "# tokenizes text, so no tokenizer is downloaded.\n"
    ),
    # scoring.py names no revision, so it asks for "main". The cache is filled from
    # one revision, checked, and recorded as "main"; offline, that is what it reads.
    "prompt_writing": (
        "# scoring.py loads the tokenizer by name. Cache one revision of it, check\n"
        "# the file, and make the cache answer for main, because grading is offline.\n"
        "ENV TOKENIZER_CACHE=/root/.cache/huggingface/hub/models--"
        f"{TOKENIZER_NAME.replace('/', '--')}\n"
        'RUN python -c "from tokenizers import Tokenizer; '
        f"Tokenizer.from_pretrained('{TOKENIZER_NAME}', "
        f"revision='{TOKENIZER_REVISION}')\" \\\n"
        f'    && echo "{TOKENIZER_SHA256}  '
        f'$TOKENIZER_CACHE/snapshots/{TOKENIZER_REVISION}/tokenizer.json" \\\n'
        "        | sha256sum --check --strict \\\n"
        '    && mkdir -p "$TOKENIZER_CACHE/refs" \\\n'
        f'    && printf %s {TOKENIZER_REVISION} > "$TOKENIZER_CACHE/refs/main"\n'
        "ENV HF_HUB_OFFLINE=1\n"
        "# Fails the build if the scorer could not load it offline.\n"
        'RUN python -c "from tokenizers import Tokenizer; '
        f"Tokenizer.from_pretrained('{TOKENIZER_NAME}')\"\n"
    ),
}


@dataclass(frozen=True)
class Task:
    evaluation: dict[str, Any]  # as the upstream renderer returned it
    task: str  # "role_assignment" or "prompt_writing"

    @property
    def scenario_id(self) -> str:
        return self.evaluation["scenario_id"]

    @property
    def seed(self) -> int:
        return self.evaluation["shuffle_seed"]

    @property
    def directory(self) -> str:
        return f"perspectivegap__{self.scenario_id}__seed{self.seed}__{self.task}"

    @property
    def task_name(self) -> str:
        return f"{UPSTREAM_REPO.split('/')[0].lower()}/{self.directory}"

    @property
    def evaluation_id(self) -> str:
        """The upstream ID of this question, from model_runner.task_evaluation_id."""
        return f"{self.evaluation['evaluation_id']}__task_{self.task}"

    @property
    def names(self) -> set[str]:
        """All names that --task-ids accepts."""
        return {
            self.directory,
            self.task_name,
            self.evaluation_id,
            self.evaluation["evaluation_id"],
            self.scenario_id,
        }

    @property
    def prompt(self) -> str:
        return self.evaluation[f"{self.task}_prompt"]

    def answer(self) -> str:
        """The reference answer, built from the scenario's own answer key."""
        needed = self.evaluation["reference_need_sets"]
        if self.task == "role_assignment":
            return json.dumps(needed, ensure_ascii=False, indent=2)
        texts = {f["id"]: f["text"] for f in self.evaluation["fragments"]}
        return "\n\n".join(
            "\n\n".join([f"# {role}", *(texts[fragment] for fragment in fragments)])
            for role, fragments in needed.items()
        )


def download_upstream(destination: Path, archive: Path | None = None) -> None:
    """Unpack the pinned files into destination and check every SHA-256."""
    wanted: dict[str, str] = json.loads(MANIFEST_PATH.read_text())["files"]
    with tempfile.TemporaryDirectory() as scratch:
        if archive is None:
            archive = Path(scratch) / "upstream.tar.gz"
            try:
                with urllib.request.urlopen(ARCHIVE_URL, timeout=300) as response:
                    archive.write_bytes(response.read())
            except (
                urllib.error.URLError,
                http.client.HTTPException,
                OSError,
            ) as error:
                raise RuntimeError(
                    f"Failed to download {ARCHIVE_URL}: {error}. "
                    "Check network access or pass a local copy with --source-archive."
                ) from error
        prefix = f"{UPSTREAM_REPO.split('/')[1]}-{UPSTREAM_COMMIT}/"
        with tarfile.open(archive) as tar:
            for member in tar.getmembers():
                relative = member.name.removeprefix(prefix)
                if not member.isfile() or relative not in wanted:
                    continue
                source = tar.extractfile(member)
                assert source is not None
                data = source.read()
                digest = hashlib.sha256(data).hexdigest()
                if digest != wanted[relative]:
                    raise ValueError(
                        f"{relative} has SHA-256 {digest}, not the pinned "
                        f"{wanted[relative]}"
                    )
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
    missing = sorted(path for path in wanted if not (destination / path).is_file())
    if missing:
        raise ValueError(
            f"the archive is missing {len(missing)} pinned files: {missing}"
        )


def load_upstream_renderer(upstream: Path) -> ModuleType:
    """Import the pinned renderer, so that prompts are the upstream prompts."""
    path = upstream / "src/perspective_gap/renderer.py"
    spec = importlib.util.spec_from_file_location("perspectivegap_upstream", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_tasks(upstream: Path) -> list[Task]:
    renderer = load_upstream_renderer(upstream)
    scenarios = renderer.iter_scenario_paths(upstream / "data/scenarios")
    distractors = upstream / "data/distractors"
    return [
        Task(renderer.render_evaluation(scenario, seed, distractors), task)
        for scenario in scenarios
        for seed in SHUFFLE_SEEDS
        for task in TASKS
    ]


def topology(scenario_id: str) -> str:
    """The base scenario whose roles and reference sets this scenario reuses.

    pg_000 to pg_009 are the ten base scenarios, and pg_010 to pg_109 are ten
    variants of each, in the same order. The upstream files do not name the
    topology; tests/test_adapter.py checks this rule against their reference sets.
    """
    number = int(scenario_id.removeprefix("pg_"))
    return f"pg_{number if number < 10 else number // 10 - 1:03}"


def parity_subset(tasks: list[Task]) -> list[Task]:
    """Both questions and both seeds for one scenario per topology.

    Within a topology, the scenario whose ID has the lowest SHA-256 is taken.
    """
    chosen: dict[str, str] = {}
    for scenario_id in sorted(
        {task.scenario_id for task in tasks},
        key=lambda scenario_id: hashlib.sha256(scenario_id.encode()).hexdigest(),
    ):
        chosen.setdefault(topology(scenario_id), scenario_id)
    return [task for task in tasks if task.scenario_id in chosen.values()]


class PerspectivegapAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        source_archive: Path | None = None,
    ):
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0
        ):
            raise ValueError(f"limit must be a positive integer, got {limit!r}")
        self.output_dir = output_dir
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.source_archive = source_archive

    def run(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            upstream = Path(scratch)
            download_upstream(upstream, self.source_archive)
            tasks = self.select(build_tasks(upstream))
            scorer = (upstream / "src/perspective_gap/scoring.py").read_bytes()
            licence = (upstream / "LICENSE").read_bytes()
            self.check_targets(tasks)
            for task in tasks:
                self.write_task(task, scorer, licence)
        print(f"Wrote {len(tasks)} tasks to {self.output_dir}")

    def select(self, tasks: list[Task]) -> list[Task]:
        if self.split == "parity":
            tasks = parity_subset(tasks)
        elif self.split in TASKS:
            tasks = [task for task in tasks if task.task == self.split]
        if self.task_ids:
            wanted = set(self.task_ids)
            unknown = wanted.difference(*(task.names for task in tasks))
            if unknown:
                raise ValueError(
                    f"Not in the {self.split} split: {', '.join(sorted(unknown))}"
                )
            tasks = [task for task in tasks if task.names & wanted]
        return tasks[: self.limit]

    def check_targets(self, tasks: list[Task]) -> None:
        """Refuse before the first write, so a dataset is never left half replaced."""
        if self.overwrite:
            return
        existing = [t for t in tasks if (self.output_dir / t.directory).exists()]
        if existing:
            raise FileExistsError(
                f"{len(existing)} of {len(tasks)} tasks exist in {self.output_dir}, "
                f"such as {existing[0].directory}; use --overwrite"
            )

    def write_task(self, task: Task, scorer: bytes, licence: bytes) -> None:
        task_dir = self.output_dir / task.directory
        if task_dir.exists():
            shutil.rmtree(task_dir)
        shutil.copytree(
            TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__")
        )

        # A JSON string is also a valid TOML string.
        self._fill_file(
            task_dir / "task.toml",
            {
                "task_name": task.task_name,
                "task_label": TASK_LABELS[task.task],
                "upstream_task": json.dumps(task.task),
                "upstream_evaluation_id": json.dumps(task.evaluation_id),
                "upstream_scenario_id": json.dumps(task.scenario_id),
                "upstream_shuffle_seed": str(task.seed),
                "roles": str(len(task.evaluation["roles"])),
                "fragments": str(len(task.evaluation["fragments"])),
            },
        )
        self._fill_file(task_dir / "instruction.md", {"prompt": task.prompt})

        answer = task.answer()
        if ORACLE_HEREDOC in answer:
            raise ValueError(f"{task.directory}: the answer contains the delimiter")
        self._fill_file(
            task_dir / "solution/solve.sh",
            {"heredoc": ORACLE_HEREDOC, "answer": answer},
        )
        self._fill_file(
            task_dir / "tests/Dockerfile",
            {"tokenizer_setup": TOKENIZER_SETUP[task.task]},
        )

        # The scorer and its licence, copied byte for byte from the pinned commit.
        (task_dir / "tests/scoring.py").write_bytes(scorer)
        (task_dir / "tests/UPSTREAM_LICENSE").write_bytes(licence)
        (task_dir / "tests/evaluation.json").write_text(
            json.dumps(
                {
                    "task": task.task,
                    "task_evaluation_id": task.evaluation_id,
                    "upstream_commit": UPSTREAM_COMMIT,
                    **task.evaluation,
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

    @staticmethod
    def _fill_file(path: Path, values: dict[str, str]) -> None:
        """Replace each {key} once, so that inserted text is never searched."""
        text = path.read_text(encoding="utf-8")
        out: list[str] = []
        rest = text
        while True:
            start = rest.find("{")
            if start < 0:
                break
            end = rest.find("}", start)
            key = rest[start + 1 : end] if end > 0 else ""
            if key not in values:
                out.append(rest[: start + 1])
                rest = rest[start + 1 :]
                continue
            out.append(rest[:start])
            out.append(values[key])
            rest = rest[end + 1 :]
        out.append(rest)
        path.write_text("".join(out), encoding="utf-8")
