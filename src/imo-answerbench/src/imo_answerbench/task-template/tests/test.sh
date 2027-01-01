#!/bin/bash
# grade.py writes /logs/verifier/reward.txt. If the judge fails, it writes no reward
# and exits with an error, so that Harbor reports an error and not a wrong answer.
set -euo pipefail
rm -f /logs/verifier/reward.txt
python3 -I /tests/grade.py
test -s /logs/verifier/reward.txt
