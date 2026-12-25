FROM {base_image}

# Harness-Bench's agent image ships one shared, offline task toolchain for every
# task (docker/openclaw/Dockerfile upstream): the same digest-pinned CPython
# 3.12 Bookworm base, the same pinned Python packages, and sqlite3. The CLI
# tooling an agent needs to work in the sandbox is added on top; the tasks
# themselves never reach the network.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        ripgrep \
        sqlite3 \
        tmux \
        asciinema \
        nodejs \
        npm \
    && rm -rf /var/lib/apt/lists/*

{extra_packages}COPY requirements.lock /opt/harness-bench/requirements.lock
RUN python -m pip install --no-cache-dir --disable-pip-version-check \
        --requirement /opt/harness-bench/requirements.lock

# Persistent scratch space the instruction points agents at, and the verifier
# log directory Harbor mounts at runtime.
RUN mkdir -p /runtime /logs/verifier

# The seed workspace is the agent's unified working root, exactly as upstream
# mounts it at /workspace.
COPY workspace/ /workspace/
{prepare_workspace}WORKDIR /workspace

CMD ["bash"]
