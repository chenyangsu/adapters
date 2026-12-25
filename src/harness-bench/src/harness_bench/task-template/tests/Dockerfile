FROM {base_image}

# Verifier image: the hidden Harness-Bench oracle and the vendored upstream
# grading library on the base image, git version and hash-locked PyYAML of the
# upstream grader container (docker/grader/Dockerfile). The agent never sees
# this image.
{extra_packages}COPY requirements.lock /opt/harness-bench/requirements.lock
RUN python3 -m pip install --no-cache-dir --disable-pip-version-check \
        --only-binary=:all: --require-hashes \
        --requirement /opt/harness-bench/requirements.lock

# /workspace starts empty here: the agent's final workspace arrives as an
# uploaded artifact, so deletions it made are not masked by a seeded copy.
RUN mkdir -p /workspace /runtime /logs/verifier

COPY . /tests/
{prepare_workspace}WORKDIR /
