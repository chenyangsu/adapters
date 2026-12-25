#!/bin/bash
# grade.py writes /logs/verifier/reward.txt. If scoring itself fails it writes no
# reward and exits with an error, so that Harbor reports an error rather than a
# wrong answer.
exec python3 /tests/grade.py
