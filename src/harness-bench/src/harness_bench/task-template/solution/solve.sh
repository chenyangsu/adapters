#!/bin/bash
# Harbor oracle solution for Harness-Bench tasks: apply the upstream reference
# workspace, which upstream demonstrates at reward 1.0 for every task.

set -euo pipefail

mkdir -p /runtime
python3 /solution/apply_reference.py
