#!/usr/bin/env python3
"""Apply the upstream Harness-Bench reference workspace (oracle solution).

Upstream demonstrates every task at reward 1.0 by overlaying
``tests/reference`` on the seed workspace and, where a task ships one, running
``setup_reference.apply_reference``. This mirrors
``copy_reference_artifacts`` + the reference branch of
``tools/task_maintenance/validate_oracle_quality.py``.
"""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path

REFERENCE = Path("/solution/reference")
WORKSPACE = Path("/workspace")
RUNTIME = Path("/runtime")
SKIP_NAMES = {"setup_reference.py", ".DS_Store"}
SKIP_PARTS = {"__pycache__"}


def overlay() -> int:
    written = 0
    for source in sorted(REFERENCE.rglob("*")):
        relative = source.relative_to(REFERENCE)
        if source.name in SKIP_NAMES or SKIP_PARTS.intersection(relative.parts):
            continue
        target = WORKSPACE / relative
        if source.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            written += 1
    return written


def run_setup() -> bool:
    setup_path = REFERENCE / "setup_reference.py"
    if not setup_path.is_file():
        return False
    spec = importlib.util.spec_from_file_location("hb_setup_reference", setup_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load setup_reference.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    apply_reference = getattr(module, "apply_reference", None)
    if not callable(apply_reference):
        raise RuntimeError("setup_reference.py lacks apply_reference")
    RUNTIME.mkdir(parents=True, exist_ok=True)
    apply_reference(WORKSPACE, RUNTIME, {})
    return True


def main() -> int:
    if not REFERENCE.is_dir():
        print("no reference workspace shipped with this task", file=sys.stderr)
        return 1
    written = overlay()
    used_setup = run_setup()
    print(
        f"applied reference workspace: {written} file(s)"
        + (", plus setup_reference.apply_reference" if used_setup else "")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
