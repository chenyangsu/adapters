FROM {base_image}

# Verifier image: the hidden Harness-Bench oracle, the vendored upstream
# grading library and the same pinned task toolchain the agent image carries,
# so grader-side subprocesses behave identically on both sides. The agent never
# sees this image.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        git \
        sqlite3 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.lock /opt/harness-bench/requirements.lock
RUN python -m pip install --no-cache-dir --disable-pip-version-check \
        --requirement /opt/harness-bench/requirements.lock

# /workspace starts empty here: the agent's final workspace arrives as an
# uploaded artifact, so deletions it made are not masked by a seeded copy.
RUN mkdir -p /workspace /runtime /logs/verifier

COPY . /tests/
WORKDIR /
