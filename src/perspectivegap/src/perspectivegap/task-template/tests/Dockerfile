FROM python:3.12-slim
# scoring.py imports tokenizers at module level.
RUN pip install --no-cache-dir tokenizers==0.23.1
{tokenizer_setup}COPY . /tests/
