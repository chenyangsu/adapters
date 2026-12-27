#!/usr/bin/env bash
# One run of the original side: upstream's own runner and scorer on the 11 parity
# scenarios, both seeds and both questions (44 requests).
#
#   parity/run_original.sh <upstream checkout> <provider> <model> <output directory> [runner options]
#
# Runner options are passed on, for example --base-url and --api-key-env.
set -euo pipefail

upstream=$1 provider=$2 model=$3 out=$4
shift 4

commit=274659be9cbbbd4a68215181d29ddd3f80f54340
if [[ "$(git -C "$upstream" rev-parse HEAD)" != "$commit" ]]; then
    echo "the upstream checkout is not at $commit" >&2
    exit 1
fi
if [[ -e "$out/predictions.jsonl" ]]; then
    echo "$out already holds a run; use a new directory for each run" >&2
    exit 1
fi

# The scenarios of --split parity; tests/test_adapter.py checks this list.
scenarios=pg_003,pg_014,pg_031,pg_035,pg_079,pg_084,pg_085,pg_087,pg_097,pg_105,pg_109
mkdir -p "$out"
python "$upstream/scripts/run_model_predictions.py" \
    --provider "$provider" --model "$model" --out "$out/predictions.jsonl" \
    --tasks both --shuffle-seed 1 --shuffle-seed 42 --scenario-id "$scenarios" "$@"
python "$upstream/scripts/score_predictions.py" \
    --predictions "$out/predictions.jsonl" --out "$out/scores.jsonl"
