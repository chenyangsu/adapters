# Check an adapter before parity

On an open PR for one adapter, comment `/check-adapter-oracle` to preview the settings. This reads public files without running the contributor's code. You need write access for both the preview and the run.

**Check the generator, dependencies and Dockerfiles before running.** The pilot runs contributor code on a fresh GitHub-hosted runner with network access. Use public CPU tasks only. Separate verifiers are supported. GPU tasks, paid judges, custom Compose services and injected credentials are outside this pilot.

Open the linked plan. Check the suggested command against the dataset and upstream scorer, then post it on the PR. If you already know the settings, skip the preview and post the run command directly.

```text
/check-adapter-oracle sha=<full PR head SHA> split=evaluation expected=1
```

For example, ARC-AGI-2 defaults to the training split. The published tasks use the evaluation split. The command above selects that split and compares each reference answer with a target of 1. A new commit needs a new command.

- Put an optional `dataset=238` before `sha=` to select a dataset PR. CI records the dataset revision at run time.
- After the SHA you can specify `split`, `language` or `surface` if the generator supports those flags. CI passes them as individual arguments. Verify the resulting coverage in the diff.
- For a named reward, use `metric=points expected=2`. Omit `expected` if the maximum varies by task. Conflicts with declared settings stop the run.

## What should I look for?

Download `oracle-evidence` within seven days.

- **Same tasks?** Check both commits. Open `diff.json` for missing, extra or changed files and task IDs. CI compares the full export except the registry's top-level `dataset.toml`.
- **Right scores?** Check the selection in `plan.json` and each reward in `tasks.md`. CI uses the latest stable Harbor CLI on up to 500 distinct tasks, seeded by the adapter commit. A score of 1 falls short if the rubric awards 2. Timeouts and tasks that never started are listed separately. The reference run has 85 minutes.
- **Does an empty answer get credit?** Open `controls.json` and the trial logs under `controls/`. On one selected task, two ordinary agents submit an empty file and an invalid answer in separate trials. This works when the instructions name one supported file under `/app` or `/workspace` (`answer.jsonl`, `answer.txt`, `output.md` or `solution.py`). Otherwise a no-op agent leaves the workspace untouched. Check which test ran.

File differences, wrong scores, interrupted trials and controls that earn credit or tie the reference fail the check. Look at the rubric before assuming a bug. Some graders give partial credit for work already in the workspace.

A green run can still need review. Check any missing upstream revision, expected score or dataset comparison. Try one to five tasks yourself before parity.

## How does CI choose the dataset?

CI looks for a public [dataset PR](https://github.com/harbor-framework/harbor-datasets/pulls) or a tree at a full commit SHA in the README and PR description, then checks `dataset_pr` in `parity_experiment.json`.

If two to six links all point to merged PRs and there is a matching registry directory, CI uses the current registry commit as a baseline. Confirm it covers the intended tasks. If the links disagree, specify the intended dataset PR in the command.

## Do authors need to edit pyproject.toml?

Usually you can try the existing console script, `run_adapter.py` or the package's `main.py`. The script should accept an output directory. CI also recognizes some older scripts that use only the Python standard library.

For a custom command or an automatic score check, these settings are optional. Include only the fields you need. Omit `expected` if tasks have different maximum scores.

```toml
[tool.harbor.oracle]
upstream = "0123456789abcdef0123456789abcdef01234567"
command = "export-tasks"
args = ["generate", "--split", "test"]
dataset = "example-v2"
metric = "points"
expected = 2
```

This runs `uv run --frozen export-tasks generate --split test --output-dir /tasks` and looks for 2 points. Check the generator's actual inputs and the upstream rubric before accepting either declaration.

## What if the project has no lockfile?

By default a project with `pyproject.toml` needs a committed `uv.lock`. If maintainers set `ORACLE_ALLOW_RESOLUTION=true`, a reviewer can approve a single commit with `/check-adapter-oracle resolve=<full PR head SHA>`. Put any `dataset=238` before `resolve=`. A new push needs fresh approval.

CI runs `uv lock --no-build`, logs the lock digest and flags the run for review. The build restriction applies to resolution. Installation and generation can still execute code. The generator runs as a non-root user with read-only source and root filesystem, temporary scratch space and a writable export directory.

## Can a model help find the command and rubric?

The summary links to candidate lines in the PR. For example, check whether `--limit 3` was only meant for a quick test. Explicit `args` and `expected` settings take precedence. A field with zero or one candidate needs no model.

For ambiguous fields, maintainers can set `ORACLE_HINT_ENABLED=true`, `ORACLE_HINT_MODEL` and a dedicated `ORACLE_HINT_KEY` secret. Set a spending limit with the provider. The default is off.

A read-only job can make one Anthropic request with a 15-second timeout and no retries. It sends the adapter name, up to 12 public excerpts each for generation and grading, and up to six candidate dataset PR numbers and titles. The model returns indexes into those sources. CI can use the selected lines to draft a split or score for your review. It never runs model text. Without a model response, CI still looks for a clear export command and literal scoring rules such as a verifier that writes only 0 or 1. The preview cannot start a run. Only the settings you post with the reviewed SHA take effect.

Only the job that posts the run link can write to the PR. The execution job has no repository token permissions or provider keys. Treat all generated files and logs as contributor-controlled.
