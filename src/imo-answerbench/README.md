# IMO-AnswerBench for Harbor

## Overview

This Python package generates 400 Harbor tasks from `answerbench_v2.csv`, 100 each in algebra, combinatorics, geometry, and number theory. Only the judge prompt ships with the package.

The agent writes one short answer to `/app/answer.txt`. An LLM judge compares it with the reference and scores it 0 or 1. The metric is accuracy.

## What is IMO-AnswerBench?

Google DeepMind introduced the short-answer track of [IMO-Bench](https://github.com/google-deepmind/superhuman/tree/main/imobench) in [Towards Robust Mathematical Reasoning](https://arxiv.org/abs/2511.01846) (EMNLP 2025). On February 12, 2026, v2 replaced v1 to fix ambiguous questions and incorrect answers. The [upstream README](https://github.com/google-deepmind/superhuman/blob/main/imobench/README.md) licenses the data under CC BY 4.0 and the code under Apache-2.0.

The paper used Gemini 2.5 Pro with one AnswerAutoGrader prompt (Appendix A.5). Upstream provides no evaluation code.

## Adapter Features

Standard Harbor agents have public network access during installation and `no-network` during execution. Only `/app/answer.txt` passes from the agent workspace to the separate verifier container.

- **Invalid answers** score 0 without a judge call. This covers missing files, directories, empty or whitespace-only content, invalid UTF-8, NUL bytes, and answers over 2,000 characters. The instruction states this limit, and the longest reference answer has 115 characters.
- **Valid answers** go to the judge after trimming, even on exact matches.
- **Judge failures** trigger retries after 5, 10, and 20 seconds. After four failed attempts (or a client setup failure such as a missing `OPENAI_API_KEY`), the verifier writes `judge.json` and exits nonzero without a reward file. In Harbor 0.31.0, this raises `RewardFileNotFoundError` (`should_retry=False`, `has_valid_reward=False`). The job finishes without crashing, records the trial under `n_errors` and `exception_stats`, and excludes it from both the numerator and denominator of the mean reward. Confirm `n_errors == 0` when reading reported accuracy.

`/logs/verifier/judge.json` records the requested model and reasoning effort, each response’s model ID, raw replies, and the reason for the result.

## Generated Task Structure

Task names follow `google-deepmind/imo-answerbench-<category>-<nnn>`. Directories omit the organization.

```text
imo-answerbench-<category>-<nnn>/
├── task.toml
├── instruction.md
├── environment/
│   └── Dockerfile
├── solution/
│   └── solve.sh
└── tests/
    ├── Dockerfile
    ├── test.sh
    ├── grade.py
    ├── judge_prompt.txt
    └── task.json
```

`task.toml` stores `upstream_problem_id`, `upstream_category`, `upstream_subcategory`, and `upstream_source` under `[metadata]`. The problem and reference answer live in `tests/task.json`.

## Run Evaluation / Harness

The planned registry command will work after publication.

```bash
harbor run -d google-deepmind/imo-answerbench
```

Configure the judge on the host. Any OpenAI-compatible Chat Completions endpoint works.

```bash
export OPENAI_API_KEY='replace-with-your-key'
# Optional overrides
# export OPENAI_BASE_URL='https://your-provider.example/v1'
# export JUDGE_MODEL='your-judge-model'
# export JUDGE_REASONING_EFFORT='low'  # set to '' for models without this parameter
```

The proposed default judge is `gpt-5.4` with `medium` reasoning effort. [Its API default is `none`](https://developers.openai.com/api/docs/models/gpt-5.4). After generating tasks locally, use the supplied configuration or specify an agent and model.

```bash
harbor run -c src/imo-answerbench/run_imo-answerbench.yaml

# Alternatively, replace both placeholders
harbor run -p datasets/imo-answerbench -a <agent> -m <model>
```

## Usage: Create Task Directories

```bash
(
  cd src/imo-answerbench &&
  uv run imo-answerbench --output-dir ../../datasets/imo-answerbench
)
```

The generator checks the SHA-256 digest of both [the pinned download](https://github.com/google-deepmind/superhuman/blob/40c1a885f5c9a8fee7fd857fce1d661ceb8210d9/imobench/answerbench_v2.csv) and local copies.

| Option | Purpose |
| --- | --- |
| `--output-dir PATH` | Destination (required) |
| `--limit N` | Generate at most N tasks |
| `--overwrite` | Replace existing task directories |
| `--task-ids` | Select by directory name, full name, or upstream ID |
| `--split full`, `--split parity` | All 400 tasks or the 40-task comparison set |
| `--source-csv PATH` | Use a local CSV |

Unknown IDs and existing task directories without `--overwrite` stop generation.

## Comparison with Original Benchmark (Parity)

**Not run.** The proposed comparison uses 10 problems per category, selected by the lowest SHA-256 hashes of upstream problem IDs.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- |
| TBD | TBD | Accuracy | 0 | 40 | Not run | Not run |

Generate the subset separately.

```bash
(
  cd src/imo-answerbench &&
  uv run imo-answerbench --split parity --output-dir ../../datasets/imo-answerbench-parity
)
```

Use [NeMo-Skills](https://github.com/NVIDIA-NeMo/Skills/tree/b123c1ac994f105a0624c099725229bfd1fd19d8) as the reference with dataset `imo-answerbench`, prompt `generic/math`, and judge `judge/imo_answerbench`. Match solver and judge models across runs, verify returned model IDs, and resolve or document these differences.

| Case | NeMo-Skills | Harbor adapter |
| --- | --- | --- |
| Solver prompt and answer extraction | Uses `generic/math` (`\boxed{}` format) and extracts the boxed answer before judging | Uses `instruction.md` (`/app/answer.txt`, "A proof is not needed") and passes the entire trimmed file to the judge |
| Extracted answer matches the reference text | Awards 1 immediately | Calls the judge |
| Judge returns multiple `\boxed` verdicts | Reads the first | Reads the last |
| Judge returns no verdict | Counts the answer as wrong | Treats grading as a failure |
| Solver tools | No tools | Shell with Python |
| `algebra-036` (outside the parity subset) | Reads the malformed row | Restores the missing quote |
| `geometry-004` (in the parity subset) | Reads `45752` | Restores `4, 5` |

Before running the 40-task comparison, change the reference answer for `geometry-004` to `4, 5` in NeMo-Skills so both runs use the same answer.

## Notes & Caveats

### Two CSV repairs

In `answerbench_v2.csv`, line 154 lacks the closing quote on the problem for `imo-bench-algebra-036`. CSV readers then expose the reference answer in the question and read “Algebra” as the answer.

After verifying the digest, the generator restores the quote in memory. The row matches v1 except for an extra newline in the v1 answer. [Issue #13](https://github.com/google-deepmind/superhuman/issues/13) reported the bug in March. [PR #18](https://github.com/google-deepmind/superhuman/pull/18) proposes the same fix and remains unmerged.

For `geometry-004`, v2 lists the spreadsheet date serial `45752` as the answer. The adapter restores the original v1 answer, `4, 5`. See [issue #14](https://github.com/google-deepmind/superhuman/issues/14).

Issue #14 also questions `number_theory-048`, because v2 reversed the inequality from v1. The v2 answer, $ab \leq e^3$, is correct, so the adapter leaves it unchanged.

Other quirks remain unchanged, including stray quotes around `number_theory-055`, a missing closing `$` in the `geometry-096` answer, and surrounding whitespace in some answers.

### Reproducing the paper’s grading

Each problem includes instructions to write to `/app/answer.txt`, the sentence “A proof is not needed.”, and the 2,000-character limit. The paper’s judge saw the full solution. This judge sees only the trimmed final answer.

[Google’s deprecation notice](https://ai.google.dev/gemini-api/docs/deprecations#gemini-2.5-pro-deprecated-models) says that since December 1, 2026, the Gemini API has routed `gemini-2.5-pro` requests to `gemini-3.8-flash`. Requesting the paper’s model by name no longer reproduces its judge.

Verdicts can vary. Answers may contain instructions that influence the judge. The 2,000-character limit leaves less room for that, and the adapter has no other defense against prompt injection.

The adapter uses the NeMo-Skills prompt verbatim. Compared with Appendix A.5, it changes `Output exmaple:` to `# Output example:` and renames all three placeholders. It keeps the upstream NeMo-Skills numbering jump from section 1 to section 3 and its reference to an absent "Extraction Protocol".

### Network support

Harbor 0.31.0 rejects environments that can’t switch network policy after startup. Runloop, SkyPilot, Kernel, Blaxel, and Mosaic don’t support this switch. On Novita, the restriction applies only in Docker Compose mode.

Agents outside Harbor’s “installed agents” category that call a model API from the container need `--allow-agent-host` for that host.

## Installation / Prerequisites

Use Python 3.12+, uv, Docker, and Harbor. Install Harbor with `uv tool install harbor`. Tested with Harbor 0.31.0 and Docker.

Run commands from the repository root. Generation needs raw GitHub access unless you supply a CSV. Builds need Docker Hub and PyPI. The verifier needs the judge API.

## Troubleshooting

| Message | What to check |
| --- | --- |
| `RewardFileNotFoundError` | After four judge failures or a client setup error (such as a missing `OPENAI_API_KEY`), check `/logs/verifier/judge.json` for the error type, HTTP status, provider code, and detail. |
| `has SHA-256 ..., not the pinned one` | Use the unedited CSV from the pinned commit. |
| `harbor run` lists `OPENAI_API_KEY` in the **Missing Environment Variables** table | Export `OPENAI_API_KEY` in the host shell and rerun the command. |

## Citation

If you use IMO-AnswerBench, cite the [EMNLP 2025 paper](https://aclanthology.org/2025.emnlp-main.1794/).

```bibtex
@inproceedings{luong-etal-2025-towards,
  title = {Towards Robust Mathematical Reasoning},
  author = {Luong, Thang and Hwang, Dawsen and Nguyen, Hoang H and
            Ghiasi, Golnaz and Chervonyi, Yuri and Seo, Insuk and
            Kim, Junsu and Bingham, Garrett and Lee, Jonathan and
            Mishra, Swaroop and Zhai, Alex and Hu, Huiyi and
            Michalewski, Henryk and Kim, Jimin and Ahn, Jeonghyun and
            Bae, Junhwi and Song, Xingyou and Trinh, Trieu Hoang and
            Le, Quoc V and Jung, Junehyuk},
  booktitle = {Proceedings of the 2025 Conference on Empirical Methods in Natural Language Processing},
  year = {2025},
  publisher = {Association for Computational Linguistics},
  pages = {35418--35442},
  doi = {10.18653/v1/2025.emnlp-main.1794},
  url = {https://aclanthology.org/2025.emnlp-main.1794/}
}
```

## Authors & Contributions

Chen-Yang Su built the Harbor adapter. The copy of the judge prompt comes from [NVIDIA NeMo-Skills](https://github.com/NVIDIA-NeMo/Skills) under Apache-2.0.
