"""Harbor agent that asks the question the way upstream's model runner does.

Upstream (src/perspective_gap/model_runner.py) sends each prompt as one user
message, with no tools, and scores the reply. This agent sends the same request
through the client of the pinned upstream checkout, from the host, and saves the
reply as /app/answer.txt. It is for the parity runs.

    PYTHONPATH=src/perspectivegap/src harbor run -p datasets/perspectivegap-parity \\
      -a perspectivegap.parity_agent:SingleRequestAgent -m <model> \\
      --ak upstream_dir=<checkout> --ak provider=openai

For provider=openai-compatible, add --ak api_base_url=<URL> --ak api_key_env=<NAME>.

A failed request fails the trial. An empty reply is saved and scores 0, as it does
upstream.
"""

import argparse
import asyncio
import importlib
import json
import sys
from pathlib import Path
from types import ModuleType

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from perspectivegap.adapter import UPSTREAM_COMMIT, upstream_prompt


def load_model_runner(upstream_dir: Path) -> ModuleType:
    source = str(upstream_dir / "src")
    if source not in sys.path:
        sys.path.insert(0, source)
    return importlib.import_module("perspective_gap.model_runner")


class SingleRequestAgent(BaseAgent):
    def __init__(
        self,
        *args,
        upstream_dir: str,
        provider: str,
        api_base_url: str | None = None,
        api_key_env: str | None = None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.runner = load_model_runner(Path(upstream_dir).expanduser().resolve())
        self.client_args = argparse.Namespace(
            provider=provider,
            model=self.model_name,
            base_url=api_base_url,
            api_key_env=api_key_env,
        )

    @staticmethod
    def name() -> str:
        return "perspectivegap-single-request"

    def version(self) -> str:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        """Nothing to install: the request is sent from the host."""

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        if not self.model_name:
            raise ValueError("name the model with -m")
        prompt = upstream_prompt(instruction)
        client = self.runner.build_client(self.client_args)
        reply = await asyncio.to_thread(
            client.generate, prompt, self.runner.MAX_OUTPUT_TOKENS
        )

        answer = self.logs_dir / "answer.txt"
        answer.write_text(reply, encoding="utf-8")
        (self.logs_dir / "request.json").write_text(
            json.dumps(
                {
                    "upstream_commit": UPSTREAM_COMMIT,
                    "provider": self.client_args.provider,
                    "model": self.model_name,
                    "max_output_tokens": self.runner.MAX_OUTPUT_TOKENS,
                    "prompt": prompt,
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        await environment.upload_file(answer, "/app/answer.txt")
