"""Ordinary Harbor agents. Never run the reference solution to create a control."""

import shlex

from harbor.agents.nop import NopAgent
from oracle_check import answer_path


class EmptySubmission(NopAgent):
    @staticmethod
    def name():
        return "empty-submission"

    def payload(self, path):
        return ""

    async def run(self, instruction, environment, context):
        path = answer_path(instruction)
        if not path:
            raise ValueError("No unambiguous supported answer file")
        result = await environment.exec(
            command=f"printf %s {shlex.quote(self.payload(path))} > {shlex.quote(path)}",
            timeout_sec=15,
        )
        if result.return_code != 0:
            raise RuntimeError("Could not write control submission")


class InvalidSubmission(EmptySubmission):
    @staticmethod
    def name():
        return "invalid-submission"

    def payload(self, path):
        if path.endswith(".jsonl"):
            return '{"id":"0","answer":"invalid submission"}\n'
        if path.endswith(".py"):
            return "raise NotImplementedError\n"
        return "invalid submission\n"
