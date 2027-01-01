"""Grade /app/answer.txt with AnswerAutoGrader, the LLM judge of the IMO-Bench paper.

judge_prompt.txt is the prompt of Appendix A.5 of the paper (arXiv 2511.01846), copied
from nemo_skills/prompt/config/judge/imo_answerbench.yaml in NVIDIA-NeMo/Skills at
b123c1ac994f105a0624c099725229bfd1fd19d8 (Apache-2.0). Doubled braces are escapes for
str.format.
"""

import json
import os
import re
import sys
import time
from pathlib import Path

from openai import OpenAI, OpenAIError

ANSWER = Path("/app/answer.txt")
TESTS = Path(__file__).parent
LOGS = Path("/logs/verifier")

MAX_CHARS = 2_000
ATTEMPTS = 4
FIRST_WAIT_SEC = 5
MALFORMED_RESPONSE = (AttributeError, IndexError, TypeError, ValueError)
VERDICT = re.compile(r"\\boxed\s*\{\s*(correct|incorrect)\s*\}", re.IGNORECASE)


def read_answer(path: Path) -> str:
    """Return the agent's answer, or raise ValueError if there is nothing to judge."""
    if path.is_symlink():
        raise ValueError("answer is a symlink")
    if not path.is_file():
        raise ValueError("no answer file")
    with path.open("rb") as file:
        data = file.read(4 * MAX_CHARS + 1)  # a UTF-8 character has at most 4 bytes
    text = data.decode("utf-8").strip()  # UnicodeDecodeError is a ValueError
    if not text:
        raise ValueError("empty answer")
    if len(text) > MAX_CHARS:
        raise ValueError(f"answer longer than {MAX_CHARS} characters")
    if "\0" in text:
        raise ValueError("answer is not text")
    return text


def build_prompt(problem: str, answer: str, golden_answer: str) -> str:
    template = (TESTS / "judge_prompt.txt").read_text(encoding="utf-8")
    # str.format fills everything in one pass. Braces in the values stay as they are.
    return template.format(
        problem=problem, predicted_answer=answer, expected_answer=golden_answer
    )


def parse_verdict(reply: str) -> int | None:
    """Return 1 or 0 from the last verdict in the reply, or None without a verdict."""
    verdicts = VERDICT.findall(reply)
    return int(verdicts[-1].lower() == "correct") if verdicts else None


def ask_judge(prompt: str, details: dict) -> int | None:
    """Return the verdict, or None if no attempt gave one. Add a record to details."""
    model = os.environ.get("JUDGE_MODEL") or ""
    effort = os.environ.get("JUDGE_REASONING_EFFORT") or None
    details.update(requested_model=model or None, reasoning_effort=effort, attempts=[])
    if not model:
        details["attempts"].append(
            {
                "error": "ValueError",
                "codes": [None, None],
                "detail": "JUDGE_MODEL is not set",
            }
        )
        return None
    try:
        client = OpenAI(
            base_url=os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1",
            max_retries=0,
            timeout=240,
        )
    except (OpenAIError, ValueError) as error:
        codes = [getattr(error, name, None) for name in ("status_code", "code")]
        entry: dict = {"error": type(error).__name__, "codes": codes}
        if not os.environ.get("OPENAI_API_KEY"):
            entry["detail"] = "OPENAI_API_KEY is not set"
        details["attempts"].append(entry)
        return None
    options = {"reasoning_effort": effort} if effort else {}
    for attempt in range(ATTEMPTS):
        if attempt:
            time.sleep(FIRST_WAIT_SEC * 2 ** (attempt - 1))
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                **options,
            )
            reply = response.choices[0].message.content or ""
        except (OpenAIError, *MALFORMED_RESPONSE) as error:
            # Keep only the type and the codes: a message could repeat the API key.
            codes = [getattr(error, name, None) for name in ("status_code", "code")]
            details["attempts"].append({"error": type(error).__name__, "codes": codes})
            continue
        details["attempts"].append({"served_model": response.model, "reply": reply})
        verdict = parse_verdict(reply)
        if verdict is not None:
            return verdict
    return None


def main() -> None:
    task = json.loads((TESTS / "task.json").read_text(encoding="utf-8"))
    details: dict = {}
    LOGS.mkdir(parents=True, exist_ok=True)
    # A regrade must not keep the old reward if the judge fails.
    (LOGS / "reward.txt").unlink(missing_ok=True)
    try:
        answer = read_answer(ANSWER)
    except ValueError as error:
        reward = 0
        details["reason"] = str(error)
    else:
        prompt = build_prompt(task["problem"], answer, task["answer"])
        reward = ask_judge(prompt, details)
        details["reason"] = "judge failed" if reward is None else "judge verdict"

    (LOGS / "judge.json").write_text(json.dumps(details, indent=2) + "\n")
    if reward is None:
        sys.exit("The judge gave no verdict, so there is no reward. See judge.json.")
    (LOGS / "reward.txt").write_text(f"{reward}\n")


if __name__ == "__main__":
    main()
