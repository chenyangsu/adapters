# PerspectiveGap for Harbor

## Overview

This adapter turns 110 scenarios into 440 Harbor tasks. Each scenario has two questions, each shuffled with seeds 1 and 42. The agent writes one answer per task to `/app/answer.txt`.

## What is PerspectiveGap?

[PerspectiveGap](https://github.com/WhymustIhaveaname/PerspectiveGap) tests whether a model can give each sub-agent just the information it needs. Each scenario includes a brief, 2 to 6 roles, and 7 to 13 labeled fragments, including one distractor.

- **Role assignment:** Return a JSON object mapping each role to its fragment IDs.
- **Prompt writing:** Write one Markdown section per role, copying the required fragments verbatim.

A task earns 1 only if every role gets exactly the right fragments. A single missing or extra fragment drops the reward to 0. See `/logs/verifier/score.json` for detailed scores.

## Adapter Features

The generator verifies 116 files against SHA-256 hashes from a [pinned revision](https://github.com/WhymustIhaveaname/PerspectiveGap/tree/274659be9cbbbd4a68215181d29ddd3f80f54340). It imports the original prompt renderer and copies the upstream scorer (`scoring.py`) verbatim into each task's `tests/` directory. Grading is deterministic, runs offline in a separate verifier container, and needs no API key.

## Generated Task Structure

Task names follow `whymustihaveaname/perspectivegap__<scenario_id>__seed<1|42>__<task_type>`.

- `task.toml` and `instruction.md` define the task configuration and prompt.
- `environment/Dockerfile` sets up the agent container (`python:3.12-slim` pinned by digest).
- `solution/solve.sh` supplies the oracle answer.
- `tests/` holds the separate verifier, pinned `Dockerfile`, upstream `scoring.py`, MIT license (`UPSTREAM_LICENSE`), `grade.py`, `test.sh`, and `evaluation.json`.

## Run Evaluation / Harness

The planned registry command will work after publication:

```bash
harbor run -d whymustihaveaname/perspectivegap
```

From the repository root, run generated local tasks with the reference config:

```bash
harbor run -c src/perspectivegap/perspectivegap.yaml

# Claude Code with a Claude subscription token
harbor run -c src/perspectivegap/perspectivegap.yaml -a claude-code -m anthropic/claude-opus-5-6 --allow-agent-host api.anthropic.com
```

## Usage: Create Task Directories

From the repository root, generate all 440 tasks:

```bash
cd src/perspectivegap
uv sync
uv run perspectivegap --output-dir ../../datasets/perspectivegap
```

| Option | Purpose |
| --- | --- |
| `--output-dir PATH` | Destination directory (required) |
| `--limit N` | Write at most N tasks |
| `--overwrite` | Replace existing task directories |
| `--task-ids` | Select by directory name, full task name, evaluation ID, or scenario ID (e.g., `pg_000` writes all four tasks for that scenario) |
| `--split` | `full` (440), `parity` (40), `role_assignment` (220), or `prompt_writing` (220) |
| `--source-archive PATH` | Use a local copy of the pinned upstream tar.gz archive |

## Comparison with Original Benchmark (Parity)

**Oracle verification:** 440 of 440 tasks passed on Harbor 0.31.0 (Docker) at commit `555601bb` with mean reward 1.000 and 0 exceptions (220 of 220 `role_assignment`, 220 of 220 `prompt_writing`). All 440 generated tasks remain byte-identical since `555601bb`.

**Parity status:** Pending maintainer sign-off on the parity model and API access. The planned comparison runs the 40-task `--split parity` subset three times per side using the model's default reasoning effort (upstream's runner cannot set effort), recording exact model IDs and run dates.

The 40-task parity subset picks the lowest SHA-256 scenario ID in each of the 10 topologies (`pg_003`, `pg_014`, `pg_027`, `pg_031`, `pg_051`, `pg_060`, `pg_079`, `pg_087`, `pg_097`, `pg_109`), with both shuffle seeds (1 and 42) and both questions (`10 x 2 x 2 = 40`, matching the full benchmark's topology weights).

```bash
cd src/perspectivegap
uv run perspectivegap --split parity --output-dir ../../datasets/perspectivegap-parity
```

Failed API requests stop a parity run from being counted and require rerunning, because upstream keeps an error row, never retries it on resume, and scores it as a fail. Empty replies (including responses cut off by upstream's 16,000-token limit) count as wrong answers and are reported separately.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- |
| TBD | TBD | Strict pass rate | 3 planned per side | 40 (9.1%) | Pending | Pending |

**Standard-agent run (separate from parity):** Claude Code 2.1.358 with `claude-opus-5-6` at default effort ran once on all 40 parity tasks on Harbor 0.31.0 (December 30, 2026), passing 19 of 40 with 0 exceptions (10 of 20 role assignment, 9 of 20 prompt writing; 18 of 37 excluding 3 `pg_003` trials where safeguards switched the answering model to `claude-opus-4-8`). In 2 of the 40 trials Claude Code read its own session log and in 9 it generated the answer with a small script, which lets a CLI agent copy fragments verbatim in a way upstream's single-turn runner cannot. Saved answers and `score.json` files are archived at [`oracle-results/perspectivegap/standard-agent`](https://github.com/chenyangsu/adapters/tree/oracle-results/perspectivegap/standard-agent).

## Notes & Caveats

- **Prompt deviation:** The only addition to upstream prompts is the `/app/answer.txt` output instruction in `instruction.md`. Upstream sends one prompt with no tools and grades a single reply.
- **Network isolation and model API access:** The answer keys are public, so agents run with `network_mode = "no-network"` (and Harbor disables built-in web tools). Choose a Harbor backend that supports network isolation. Verified on Harbor 0.31.0: with an API key Harbor allows the model's API host automatically, whereas a Claude subscription token requires `--allow-agent-host api.anthropic.com` (or `extra_allowed_hosts: [api.anthropic.com]` in `perspectivegap.yaml`).
- **Pinned tokenizer:** Prompt-writing grading pins `Qwen/Qwen3.5-0.8B` at revision `2fc06364715b967f1860aea9cf38778875588b17`, verifies its SHA-256 during Docker build, and sets `HF_HUB_OFFLINE=1` at runtime. Role-assignment grading does not download the tokenizer.
- **Repeated role-assignment keys (inherited):** Within each topology, all 11 scenarios share the same reference fragment sets up to role names, and upstream reuses seeds 1 and 42, leaving 18 distinct answer keys across the 220 role-assignment tasks. Isolated trials cannot exploit this, though methods that carry state across tasks (memory, prompt tuning, or training) could.
- **Scorer and generator behavior:** The benchmark grades prompts without running sub-agents; the prompt-writing scorer checks distinctive word sequences, so faithful paraphrases can lose credit. `download_upstream` reads the upstream archive into memory without retry and `write_task` is not atomic, so rerun with `--overwrite` if generation is interrupted.

## Installation / Prerequisites

Use Python 3.12+, uv, Docker, and Harbor 0.31.0+. The generator downloads the pinned archive from GitHub unless you provide a local copy with `--source-archive`. The prompt-writing verifier downloads the pinned Qwen tokenizer from Hugging Face at build time and runs offline.

To run the adapter test suite offline with a local copy of the pinned archive:

```bash
cd src/perspectivegap
PERSPECTIVEGAP_ARCHIVE=/path/to/perspectivegap-274659be.tar.gz uv run pytest
```

## Troubleshooting

- **SHA-256 mismatch:** Check the archive against the pinned revision before updating any hashes.
- **Tokenizer download fails:** Check that the Docker build can reach `huggingface.co`.
- **Parse error in `score.json`:** For role assignment, write only the JSON object to `/app/answer.txt` without commentary. The pinned scorer's `parse_json_response` strips a ```` ```json ```` fence, so fenced JSON can still parse, though leaving out fences avoids extra text.

## Citation

```bibtex
@misc{sun2026perspectivegapbenchmarkmultiagentorchestration,
  title={PerspectiveGap: A Benchmark for Multi-Agent Orchestration Prompting},
  author={Youran Sun and Xingyu Ren and Kejia Zhang and Xinpeng Liu and Jiaxuan Guo},
  year={2026},
  eprint={2606.08878},
  archivePrefix={arXiv},
  primaryClass={cs.CL},
  url={https://arxiv.org/abs/2606.08878}
}
```

## Authors & Contributions

Youran Sun, Xingyu Ren, Kejia Zhang, Xinpeng Liu, and Jiaxuan Guo created PerspectiveGap. [Chen-Yang Su](mailto:cysu@stanford.edu) built the Harbor adapter.
