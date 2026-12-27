FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
# scoring.py imports tokenizers at module level.
RUN pip install --no-cache-dir tokenizers==0.23.1
{tokenizer_setup}COPY . /tests/
