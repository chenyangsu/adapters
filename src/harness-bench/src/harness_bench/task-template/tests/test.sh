#!/bin/bash
# Harbor verifier entry point for Harness-Bench tasks.
#
# Scoring happens in grade.py, which runs the upstream hidden outcome test
# through the upstream grading library. The reward is always (re)written here,
# on every code path, so a crash inside grading cannot leave a stale reward
# behind.

set -uo pipefail

mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json

# The submitted workspace arrives as an artifact and may keep another owner; the
# upstream controller sets the same option so Git still reads its repositories.
export GIT_CONFIG_COUNT=1
export GIT_CONFIG_KEY_0=safe.directory
export GIT_CONFIG_VALUE_0='*'

python3 /tests/grade.py
status=$?

if [ ! -s /logs/verifier/reward.json ]; then
    echo "harness-bench: grading produced no reward; recording 0" >&2
    printf '{"reward": 0.0, "outcome_score": 0.0, "task_success": 0.0}\n' \
        > /logs/verifier/reward.json
    printf '0.000000\n' > /logs/verifier/reward.txt
fi

exit "$status"
