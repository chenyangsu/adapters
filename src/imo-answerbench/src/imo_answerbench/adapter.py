"""Generate one Harbor task for each IMO-AnswerBench problem."""

import csv
import hashlib
import http.client
import io
import json
import re
import shlex
import shutil
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

SOURCE_URL = (
    "https://raw.githubusercontent.com/google-deepmind/superhuman/"
    "40c1a885f5c9a8fee7fd857fce1d661ceb8210d9/imobench/answerbench_v2.csv"
)
SOURCE_SHA256 = "275877a9d988d85278fad3a5f8a41d7f83393a60bf259531ec0a5161e6b21cf9"
TEMPLATE_DIR = Path(__file__).parent / "task-template"
PARITY_TASKS_PER_CATEGORY = 10


@dataclass(frozen=True)
class Problem:
    problem_id: str  # upstream ID, for example "imo-bench-number_theory-001"
    problem: str
    answer: str
    category: str
    subcategory: str
    source: str

    @property
    def directory(self) -> str:
        suffix = self.problem_id.removeprefix("imo-bench-").replace("_", "-")
        return f"imo-answerbench-{suffix}"

    @property
    def task_name(self) -> str:
        return f"google-deepmind/{self.directory}"

    @property
    def names(self) -> set[str]:
        """All names that --task-ids accepts."""
        return {self.directory, self.task_name, self.problem_id}


def load_problems(source_csv: Path | None = None) -> list[Problem]:
    """Read the pinned upstream file, from a local copy if one is given."""
    if source_csv is None:
        try:
            with urllib.request.urlopen(SOURCE_URL, timeout=60) as response:
                data = response.read()
        except (urllib.error.URLError, http.client.HTTPException, OSError) as error:
            raise RuntimeError(
                f"Failed to download {SOURCE_URL}: {error}. "
                "Check network access or pass a local copy with --source-csv."
            ) from error
    else:
        data = source_csv.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != SOURCE_SHA256:
        raise ValueError(f"answerbench_v2.csv has SHA-256 {digest}, not the pinned one")

    # In imo-bench-algebra-036 the quote that closes the problem is missing. A CSV
    # reader would put the answer into the problem and shift the other columns.
    text = data.decode("utf-8").replace('\\]\n,"$Y(x)=', '\\]\n","$Y(x)=')
    # In imo-bench-geometry-004 the answer "4, 5" was turned into a spreadsheet date,
    # 45752 = 5 April 2025. The first version of the file still has "4, 5".
    text = text.replace('",45752,Geometry,', '","4, 5",Geometry,')
    _header, *rows = csv.reader(io.StringIO(text, newline=""), strict=True)
    return [Problem(*row) for row in rows]


def parity_subset(problems: list[Problem]) -> list[Problem]:
    """Take the problems with the lowest SHA-256 of their upstream ID per category."""
    ranked = sorted(
        problems, key=lambda p: hashlib.sha256(p.problem_id.encode()).hexdigest()
    )
    chosen: dict[str, list[Problem]] = {}
    for problem in ranked:
        group = chosen.setdefault(problem.problem_id.rsplit("-", 1)[0], [])
        if len(group) < PARITY_TASKS_PER_CATEGORY:
            group.append(problem)
    ids = {problem.problem_id for group in chosen.values() for problem in group}
    return [problem for problem in problems if problem.problem_id in ids]


def fill(template: str, values: dict[str, str]) -> str:
    """Replace each {key} in one pass, so that inserted text is never searched."""
    return re.sub(
        r"\{(" + "|".join(values) + r")\}", lambda match: values[match[1]], template
    )


class ImoAnswerbenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        source_csv: Path | None = None,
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
        self.source_csv = source_csv

    def run(self) -> None:
        problems = self.select(load_problems(self.source_csv))
        if not self.overwrite:
            existing = [
                self.output_dir / problem.directory
                for problem in problems
                if (self.output_dir / problem.directory).exists()
            ]
            if existing:
                if len(existing) == 1:
                    raise FileExistsError(f"{existing[0]} exists; use --overwrite")
                preview = ", ".join(str(path) for path in existing[:5])
                more = f" (+{len(existing) - 5} more)" if len(existing) > 5 else ""
                raise FileExistsError(
                    f"{len(existing)} target directories already exist "
                    f"({preview}{more}); use --overwrite"
                )
        for problem in problems:
            self.write_task(problem)
        print(f"Wrote {len(problems)} tasks to {self.output_dir}")

    def select(self, problems: list[Problem]) -> list[Problem]:
        if self.split == "parity":
            problems = parity_subset(problems)
        if self.task_ids:
            wanted = set(self.task_ids)
            unknown = wanted.difference(*(p.names for p in problems))
            if unknown:
                raise ValueError(
                    f"Not in the {self.split} split: {', '.join(sorted(unknown))}"
                )
            problems = [p for p in problems if p.names & wanted]
        return problems[: self.limit]

    def write_task(self, problem: Problem) -> None:
        task_dir = self.output_dir / problem.directory
        if task_dir.exists():
            if not self.overwrite:
                raise FileExistsError(f"{task_dir} exists; use --overwrite")
            shutil.rmtree(task_dir)
        shutil.copytree(
            TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__")
        )

        # A JSON string is also a valid TOML string.
        metadata = {
            "problem_id": problem.problem_id,
            "category": problem.category,
            "subcategory": problem.subcategory,
            "source": problem.source,
        }
        self._fill_file(
            task_dir / "task.toml",
            {"task_name": problem.task_name}
            | {k: json.dumps(v, ensure_ascii=False) for k, v in metadata.items()},
        )
        self._fill_file(task_dir / "instruction.md", {"problem": problem.problem})
        self._fill_file(
            task_dir / "solution/solve.sh", {"answer": shlex.quote(problem.answer)}
        )
        (task_dir / "tests/task.json").write_text(
            json.dumps({"problem": problem.problem, "answer": problem.answer}, indent=2)
            + "\n"
        )

    @staticmethod
    def _fill_file(path: Path, values: dict[str, str]) -> None:
        text = fill(path.read_text(encoding="utf-8"), values)
        path.write_text(text, encoding="utf-8")
