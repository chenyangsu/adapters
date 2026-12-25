#!/bin/bash
# grade.py writes /logs/verifier/reward.txt. If the judge fails, it writes no reward
# and exits with an error, so that Harbor reports an error and not a wrong answer.
exec python3 /tests/grade.py
