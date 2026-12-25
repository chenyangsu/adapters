"""HarnessBenchAdapter - convert Harness-Bench tasks into Harbor's task format.

Harness-Bench (https://github.com/Qihoo360/harness-bench) ships 274 offline
agent-workflow task packages. Each package holds an instruction, a seed
workspace, an environment contract, a hidden outcome test and a weighted case
manifest. Scoring stays byte-identical to upstream: the generated verifier
imports the upstream ``harnessbench.grading`` package and calls the same
``safe_score_workspace`` entry point with the same hidden outcome test, case
manifest, required-artifact list and workspace-mutation contract.
"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any, ClassVar, Iterable

import yaml

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).parent / "task-template"

#: Base image of the upstream agent toolchain (docker/openclaw/Dockerfile).
BASE_IMAGE = (
    "python:3.12-slim-bookworm@sha256:"
    "d50fb7611f86d04a3b0471b46d7557818d88983fc3136726336b2a4c657aa30b"
)

#: Base image of the upstream grader container (docker/grader/Dockerfile).
#: Grading runs on CPython 3.10, a different version from the agent image.
GRADER_BASE_IMAGE = (
    "python:3.10-bookworm@sha256:"
    "be77ec026cf35f6adf5f4f02015d50b7aadaac98659a02be1fc8ce18c396f652"
)

#: Debian packages a single task needs in both images on top of the shared
#: toolchain. The upstream package declares ffmpeg for this task and its hidden
#: outcome test refuses to grade without it.
EXTRA_APT_PACKAGES: dict[str, tuple[str, ...]] = {
    "272-video-compression-fidelity-delivery": ("ffmpeg",),
}

#: A task may declare an ``environment.prepare`` script that finishes its seed
#: workspace before the first round (task 005 builds its Git history this way).
#: Both images run it, so the agent starts from the prepared workspace and the
#: verifier compares the submission against the same starting state.
PREPARE_AGENT_WORKSPACE = """\
COPY prepare_workspace.py /tmp/prepare_workspace.py
RUN HB_WORKSPACE=/workspace python3 /tmp/prepare_workspace.py \\
    && rm /tmp/prepare_workspace.py
"""
PREPARE_VERIFIER_SEED = """\
RUN cp -a /tests/package/workspace /tests/prepared_workspace \\
    && HB_WORKSPACE=/tests/prepared_workspace python3 /tests/prepare_workspace.py
"""

#: Upstream benchmark authors, credited on every generated task.
BENCHMARK_AUTHORS: tuple[str, ...] = (
    "Yilun Yao",
    "Xinyu Tan",
    "Chao-Hsuan Liu",
    "Yaoming Li",
    "Zhengyang Wang",
    "Wenhan Yu",
    "Zhewen Tan",
    "Yuxuan Tian",
    "Guangxiang Zhao",
    "Lin Sun",
    "Xiangzheng Zhang",
    "Tong Yang",
)

#: Tasks whose seed state is built by trusted controller hooks
#: (``hooks_module``) or that need a task-local service sidecar. Harbor has no
#: equivalent of the upstream trusted-helper container yet, so they are left
#: out of the adapted dataset and documented in the README.
EXCLUDED_TASK_IDS: frozenset[str] = frozenset(
    {
        "003-git-pr-merge",
        "039-task-cancellation-cleanup",
        "052-local-html-dom-form-extract",
        "066-async-ops-window-rollup",
        "094-alert-routing-repair",
        "131-journal-cursor-resume-repair",
        "135-log-rotation-checkpoint-recovery",
        "241-git-excise-bad-commit",
        "262-user-service-registration-repair",
        "263-stateful-python-rpc-service",
        "264-node-record-processing-contract",
        "265-weekly-operations-brief-generator",
        "269-constrained-shopping-cart-update",
        "270-idempotent-family-hotel-booking",
        "271-itemized-shared-expense-requests",
        "274-collaboration-materials-reminder-close",
    }
)

#: Verifier budget. Upstream grades offline in a container with no network; the
#: deterministic outcome tests finish in seconds, so this is generous.
VERIFIER_TIMEOUT_SEC = 900.0
BUILD_TIMEOUT_SEC = 1800.0


def _sanitize(value: str) -> str:
    """Lowercase an upstream identifier into a registry-safe task name."""
    kept = [
        character if character.isalnum() or character in "-_." else "-"
        for character in value.strip().lower()
    ]
    name = "".join(kept)
    while "--" in name:
        name = name.replace("--", "-")
    return name.strip("-._")


def _toml_string(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _toml_array(values: Iterable[str]) -> str:
    return "[" + ", ".join(_toml_string(value) for value in values) + "]"


def _normalize_contract_field(values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    return [str(value) for value in values if isinstance(value, str)]


class HarnessBenchAdapter:
    """Convert Harness-Bench task packages into Harbor task directories."""

    NAME = "harness-bench"
    ORG = "harness-bench"

    #: Parity subset: stratified over the six upstream task families, taken in
    #: a reproducible order so every run selects the same tasks.
    PARITY_PER_CATEGORY: ClassVar[dict[str, int]] = {
        "Software Engineering": 12,
        "Business Operations": 10,
        "Systems Engineering": 9,
        "Research and Analysis": 6,
        "Web Development": 1,  # the only adapted task in this family
        "Content Production": 3,
    }

    def __init__(
        self,
        source_repo: Path,
        output_dir: Path,
        *,
        task_ids: list[str] | None = None,
        limit: int | None = None,
        overwrite: bool = False,
        split: str = "full",
        include_excluded: bool = False,
    ) -> None:
        self.source_repo = Path(source_repo).resolve()
        self.output_dir = Path(output_dir).resolve()
        self.task_ids = task_ids
        self.limit = limit
        self.overwrite = overwrite
        self.split = split
        self.include_excluded = include_excluded
        self.tasks_root = self.source_repo / "tasks"
        if not self.tasks_root.is_dir():
            raise FileNotFoundError(
                f"{self.source_repo} does not look like a harness-bench checkout "
                "(no tasks/ directory)"
            )

    # ------------------------------------------------------------------ select

    def _load_metadata(self, task_dir: Path) -> dict[str, Any]:
        return (
            yaml.safe_load((task_dir / "task.yaml").read_text(encoding="utf-8")) or {}
        )

    def _candidate_dirs(self) -> list[Path]:
        return sorted(
            path
            for path in self.tasks_root.iterdir()
            if path.is_dir() and (path / "task.yaml").is_file()
        )

    def select(self) -> list[tuple[Path, dict[str, Any]]]:
        """Resolve the task packages this run converts."""
        selected: list[tuple[Path, dict[str, Any]]] = []
        for task_dir in self._candidate_dirs():
            metadata = self._load_metadata(task_dir)
            task_id = str(metadata.get("task_id") or task_dir.name)
            if self.task_ids is not None and task_id not in self.task_ids:
                continue
            if (
                task_id in EXCLUDED_TASK_IDS
                and not self.include_excluded
                and self.task_ids is None
            ):
                continue
            selected.append((task_dir, metadata))

        if self.split == "parity":
            selected = self._parity_subset(selected)
        if self.limit is not None:
            selected = selected[: self.limit]
        return selected

    def _parity_subset(
        self, selected: list[tuple[Path, dict[str, Any]]]
    ) -> list[tuple[Path, dict[str, Any]]]:
        remaining = dict(self.PARITY_PER_CATEGORY)
        subset: list[tuple[Path, dict[str, Any]]] = []
        for task_dir, metadata in selected:
            category = str(metadata.get("task_category") or "")
            if remaining.get(category, 0) > 0:
                remaining[category] -= 1
                subset.append((task_dir, metadata))
        return subset

    # ------------------------------------------------------------------- build

    def run(self) -> list[Path]:
        """Generate every selected task directory under ``output_dir``."""
        selected = self.select()
        if not selected:
            raise RuntimeError("no harness-bench tasks matched this selection")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for task_dir, metadata in selected:
            written.append(self._convert(task_dir, metadata))
        logger.info("wrote %d task(s) to %s", len(written), self.output_dir)
        return written

    def _convert(self, task_dir: Path, metadata: dict[str, Any]) -> Path:
        task_id = str(metadata.get("task_id") or task_dir.name)
        target = self.output_dir / _sanitize(task_id)
        if target.exists():
            if not self.overwrite:
                raise FileExistsError(
                    f"{target} already exists; pass --overwrite to replace it"
                )
            shutil.rmtree(target)
        (target / "environment").mkdir(parents=True)
        (target / "solution").mkdir(parents=True)
        (target / "tests").mkdir(parents=True)

        self._write_instruction(task_dir, metadata, target)
        self._write_task_toml(metadata, target)
        self._write_environment(task_dir, metadata, target)
        self._write_solution(task_dir, target)
        self._write_tests(task_dir, metadata, target)
        logger.info("converted %s", task_id)
        return target

    # ------------------------------------------------------------- instruction

    def _write_instruction(
        self, task_dir: Path, metadata: dict[str, Any], target: Path
    ) -> None:
        """Render the prompt exactly as the upstream controller renders it.

        Mirrors ``render_prompt`` in ``tools/run_benchmark.py``: ``$WORKSPACE``
        becomes the container path, and the enforced workspace change contract
        is appended verbatim.
        """
        prompt_name = str(metadata.get("prompt_file") or "instruction.md")
        text = (task_dir / prompt_name).read_text(encoding="utf-8")
        text = text.replace("$WORKSPACE", "/workspace")

        contract = metadata.get("mutation_contract")
        if contract is not None:
            normalized = {
                field: _normalize_contract_field(
                    (contract or {}).get(field) if isinstance(contract, dict) else None
                )
                for field in ("allowed_created", "allowed_modified", "allowed_deleted")
            }

            def render_paths(field: str) -> str:
                paths = normalized[field]
                return ", ".join(f"`{path}`" for path in paths) if paths else "none"

            text = (
                text.rstrip()
                + "\n\n---\n\n"
                + "## Enforced workspace change contract\n\n"
                + "The controller compares the final state of `/workspace` after "
                + "every round with that round's starting state. At the end of the "
                + "round, only these final-state differences may remain:\n\n"
                + f"- Create: {render_paths('allowed_created')}\n"
                + f"- Modify: {render_paths('allowed_modified')}\n"
                + f"- Delete: {render_paths('allowed_deleted')}\n\n"
                + "Do not leave any other created, modified, or deleted path in "
                + "`/workspace`; do not leave symlinks, special files, or "
                + "undeclared directories there. Put persistent scratch helpers in "
                + "`/runtime` and single-round temporary files in `/tmp`.\n"
            )
        (target / "instruction.md").write_text(text, encoding="utf-8")

    # ---------------------------------------------------------------- task.toml

    def _write_task_toml(self, metadata: dict[str, Any], target: Path) -> None:
        task_id = str(metadata.get("task_id"))
        tags = [
            _sanitize(str(tag))
            for tag in (metadata.get("capability_tags") or [])
            if str(tag).strip()
        ]
        template = (TEMPLATE_DIR / "task.toml").read_text(encoding="utf-8")
        rendered = template.format(
            name=f"{self.ORG}/{_sanitize(task_id)}",
            description=str(metadata.get("title") or task_id).replace('"', "'"),
            authors=", ".join(
                "{ name = " + _toml_string(author) + " }"
                for author in BENCHMARK_AUTHORS
            ),
            keywords=_toml_array(tags[:12]),
            difficulty=str(metadata.get("difficulty") or "medium"),
            category=_sanitize(str(metadata.get("task_category") or "agent-workflow")),
            tags=_toml_array(tags),
            domain=str(metadata.get("domain") or ""),
            task_subcategory=str(metadata.get("task_subcategory") or ""),
            source_task_id=task_id,
            agent_timeout_sec=f"{float(metadata.get('timeout_sec') or 7200):.1f}",
            verifier_timeout_sec=f"{VERIFIER_TIMEOUT_SEC:.1f}",
            build_timeout_sec=f"{BUILD_TIMEOUT_SEC:.1f}",
        )
        (target / "task.toml").write_text(rendered, encoding="utf-8")

    # -------------------------------------------------------------- environment

    def _write_environment(
        self, task_dir: Path, metadata: dict[str, Any], target: Path
    ) -> None:
        environment = target / "environment"
        seed = task_dir / str(metadata.get("workspace_dir") or "workspace")
        seed_target = environment / "workspace"
        seed_target.mkdir(parents=True, exist_ok=True)
        if seed.is_dir():
            _copy_tree(seed, seed_target)

        shutil.copy2(
            self.source_repo / "docker" / "openclaw" / "requirements.lock",
            environment / "requirements.lock",
        )
        dockerfile = (TEMPLATE_DIR / "environment" / "Dockerfile").read_text(
            encoding="utf-8"
        )
        prepare = _prepare_script(task_dir, metadata)
        if prepare is not None:
            shutil.copy2(prepare, environment / "prepare_workspace.py")
        (environment / "Dockerfile").write_text(
            _render_dockerfile(
                dockerfile,
                BASE_IMAGE,
                str(metadata.get("task_id")),
                prepare_workspace=PREPARE_AGENT_WORKSPACE if prepare else "",
            ),
            encoding="utf-8",
        )

    # ----------------------------------------------------------------- solution

    def _write_solution(self, task_dir: Path, target: Path) -> None:
        """Ship the upstream reference workspace as the oracle solution.

        Upstream demonstrates every task at reward ``1.0`` by overlaying
        ``tests/reference`` on the seed workspace, so the oracle applies the
        same overlay (plus ``setup_reference.apply_reference`` where a task
        ships one).
        """
        solution = target / "solution"
        reference = task_dir / "tests" / "reference"
        reference_target = solution / "reference"
        reference_target.mkdir(parents=True, exist_ok=True)
        if reference.is_dir():
            _copy_tree(reference, reference_target)
        shutil.copy2(TEMPLATE_DIR / "solution" / "solve.sh", solution / "solve.sh")
        shutil.copy2(
            TEMPLATE_DIR / "solution" / "apply_reference.py",
            solution / "apply_reference.py",
        )

    # -------------------------------------------------------------------- tests

    def _write_tests(
        self, task_dir: Path, metadata: dict[str, Any], target: Path
    ) -> None:
        tests = target / "tests"
        task_id = str(metadata.get("task_id"))

        # The upstream outcome test resolves its task package from its own
        # location (``<package>/tests/test_outcome.py``) and compares the
        # submission against the pristine seed at ``<package>/workspace``, so
        # the hidden bundle keeps that layout.
        package = tests / "package"
        (package / "tests").mkdir(parents=True, exist_ok=True)
        outcome_name = str(metadata.get("outcome_test") or "tests/test_outcome.py")
        shutil.copy2(task_dir / outcome_name, package / outcome_name)
        cases_name = str(metadata.get("cases_file") or "tests/cases.yaml")
        shutil.copy2(task_dir / cases_name, package / cases_name)
        ground_truth = task_dir / "tests" / "ground_truth"
        if ground_truth.is_dir():
            _copy_tree(ground_truth, package / "tests" / "ground_truth")
        # Several outcome tests read expected artifacts straight out of
        # ``tests/reference`` (e.g. the expected repaired source file), so the
        # hidden bundle keeps that directory too. It stays hidden from the
        # agent: Harbor only uploads tests/ when the verifier runs.
        reference = task_dir / "tests" / "reference"
        if reference.is_dir():
            _copy_tree(reference, package / "tests" / "reference")
        seed = task_dir / str(metadata.get("workspace_dir") or "workspace")
        if seed.is_dir():
            _copy_tree(seed, package / "workspace")

        # Vendor the upstream grading library so the verifier runs the same
        # scoring code as the upstream grader container.
        library = tests / "lib" / "harnessbench"
        (library / "grading").mkdir(parents=True, exist_ok=True)
        shutil.copy2(
            self.source_repo / "src" / "harnessbench" / "__init__.py",
            library / "__init__.py",
        )
        _copy_tree(
            self.source_repo / "src" / "harnessbench" / "grading", library / "grading"
        )

        contract = metadata.get("mutation_contract") or {}
        (tests / "task_meta.json").write_text(
            json.dumps(
                {
                    "task_id": task_id,
                    "outcome_test": outcome_name,
                    "cases_file": cases_name,
                    "workspace_dir": str(metadata.get("workspace_dir") or "workspace"),
                    "required_artifacts": metadata.get("required_artifacts") or [],
                    "mutation_contract": {
                        field: _normalize_contract_field(contract.get(field))
                        for field in (
                            "allowed_created",
                            "allowed_modified",
                            "allowed_deleted",
                        )
                    },
                    "pass_threshold": 0.8,
                    "semantic_judge": bool(metadata.get("semantic_judge")),
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        shutil.copy2(TEMPLATE_DIR / "tests" / "test.sh", tests / "test.sh")
        shutil.copy2(TEMPLATE_DIR / "tests" / "grade.py", tests / "grade.py")
        shutil.copy2(
            self.source_repo / "docker" / "grader" / "requirements.lock",
            tests / "requirements.lock",
        )
        verifier_dockerfile = (TEMPLATE_DIR / "tests" / "Dockerfile").read_text(
            encoding="utf-8"
        )
        prepare = _prepare_script(task_dir, metadata)
        if prepare is not None:
            shutil.copy2(prepare, tests / "prepare_workspace.py")
        (tests / "Dockerfile").write_text(
            _render_dockerfile(
                verifier_dockerfile,
                GRADER_BASE_IMAGE,
                task_id,
                prepare_workspace=PREPARE_VERIFIER_SEED if prepare else "",
            ),
            encoding="utf-8",
        )


def _prepare_script(task_dir: Path, metadata: dict[str, Any]) -> Path | None:
    """Return the task's upstream workspace preparation script, if it has one."""
    relative = (metadata.get("environment") or {}).get("prepare")
    if not relative:
        return None
    # Upstream resolves the path against environment/, with or without the prefix.
    for candidate in (task_dir / "environment" / relative, task_dir / relative):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"{task_dir.name}: missing prepare script {relative}")


def _render_dockerfile(
    template: str, base_image: str, task_id: str, *, prepare_workspace: str = ""
) -> str:
    """Fill in the base image and the few build steps only some tasks need."""
    packages = EXTRA_APT_PACKAGES.get(task_id, ())
    extra = (
        "RUN apt-get update \\\n"
        f"    && apt-get install -y --no-install-recommends {' '.join(packages)} \\\n"
        "    && rm -rf /var/lib/apt/lists/*\n\n"
        if packages
        else ""
    )
    return (
        template.replace("{base_image}", base_image)
        .replace("{extra_packages}", extra)
        .replace("{prepare_workspace}", prepare_workspace)
    )


def _copy_tree(source: Path, destination: Path) -> None:
    shutil.copytree(
        source,
        destination,
        dirs_exist_ok=True,
        symlinks=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
    )
