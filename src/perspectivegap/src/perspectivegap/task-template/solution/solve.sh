#!/bin/bash
# Oracle: the scenario's own answer key, as the upstream renderer labelled the
# fragments for this shuffle seed.
set -euo pipefail
cat > /app/answer.txt <<'{heredoc}'
{answer}
{heredoc}
