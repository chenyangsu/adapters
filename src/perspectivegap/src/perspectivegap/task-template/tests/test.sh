#!/bin/bash
# grade.py writes /logs/verifier/reward.txt. If scoring itself fails it writes no
# reward and this script exits with an error, so that Harbor reports an error
# rather than a wrong answer.
set -euo pipefail
rm -f /logs/verifier/reward.txt
python3 -I /tests/grade.py
test -s /logs/verifier/reward.txt
