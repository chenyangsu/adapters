# PerspectiveGap for Harbor

## Overview

This adapter turns 110 scenarios into 440 Harbor tasks. Each scenario has two questions, each shuffled with seeds 1 and 42. The agent writes one answer per task to `/app/answer.txt`.

## What is PerspectiveGap?

[PerspectiveGap](https://github.com/WhymustIhaveaname/PerspectiveGap) tests whether a model can give each sub-agent just the information it needs. Each scenario includes a brief, 2–6 roles and 7–13 labeled fragments, including one distractor.

- **Role assignment** — Return a JSON object mapping each role to its fragment IDs.
- **Prompt writing** — Write one Markdown section per role, copying the required fragments verbatim.

A task earns 1 only if every role gets exactly the right fragments. A single missing or extra fragment drops the reward to 0. See `/logs/verifier/score.json` for detailed scores.

## Adapter Features

The generator verifies 116 files against SHA-256 hashes from a [pinned revision](https://github.com/WhymustIhaveaname/PerspectiveGap/tree/274659be9cbbbd4a68215181d29ddd3f80f54340). It uses the original prompt renderer and scorer. Grading is deterministic and needs no API key.

## Generated Task Structure

- `task.toml` and `instruction.md` define the task and prompt.
- `environment/Dockerfile` sets up the agent container.
- `solution/solve.sh` supplies the oracle answer.
- `tests/` holds the separate verifier, upstream scorer, MIT license and answer key.

## Run Evaluation / Harness

From the repository root, generate and run the full benchmark.

```bash
cd src/perspectivegap
uv sync
uv run perspectivegap --output-dir ../../datasets/perspectivegap
cd ../..
harbor run -c src/perspectivegap/perspectivegap.yaml

# Claude Code with a Claude subscription token
harbor run -c src/perspectivegap/perspectivegap.yaml -a claude-code -m anthropic/claude-opus-5-6 --allow-agent-host api.anthropic.com
```

## Usage: Create Task Directories

To generate a smaller set, add `--split role_assignment` or `--split prompt_writing` (220 tasks each), or `--split parity` (40 tasks). Use `--task-ids pg_000` for all four tasks in one scenario.

## Comparison with Original Benchmark (Parity)

The comparison is pending. The plan is to run the same 40 tasks three times in each setup, keeping the model fixed.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- |
| TBD | TBD | Strict pass rate | 3 planned per setup | 40 | Pending | Pending |

## Notes & Caveats

The answer keys are public, so the agent runs offline. Choose a Harbor backend that supports network isolation.

The benchmark grades the prompts without running the sub-agents. The scorer checks for distinctive word sequences, so a faithful paraphrase can still lose credit.

## Installation / Prerequisites

Use Python 3.12+, uv, Docker and Harbor 0.31.0+. The generator downloads the pinned archive from GitHub unless you provide a local copy with `--source-archive`. The prompt-writing verifier downloads the Qwen tokenizer from Hugging Face at build time and runs offline.

## Troubleshooting

- **SHA-256 mismatch** — Check the archive against the pinned revision before updating any hashes.
- **Tokenizer download fails** — Check that the Docker build can reach `huggingface.co`.
- **Parse error in score.json** — For role assignment, write only the JSON object to `/app/answer.txt`. Leave out commentary and Markdown fences.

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

Youran Sun, Xingyu Ren, Kejia Zhang, Xinpeng Liu and Jiaxuan Guo created PerspectiveGap. [Chen-Yang Su](mailto:cysu@stanford.edu) built the Harbor adapter.
