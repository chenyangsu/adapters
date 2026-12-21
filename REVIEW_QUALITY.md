# Feedback checks

New and edited PR conversations, inline comments, replies and submitted reviews
refresh the current PR. Deletions refresh the remaining messages. The initial
push, daily and manual runs cover all PRs including closed, draft and WIP.
Fork event approval rules may delay a refresh. Deleted text is unavailable.
The rule scan reports aggregate counts. The separate model step links to individual feedback.

A shared passage is at least 35 consecutive normalized words in different PRs
in this repository. This comparison runs on full sweeps only. Tool mentions
and long passages with few technical references are prompts for manual review.
Common checklists, quotations and routine replies can match. These checks
cannot identify AI authorship or verify whether a claimed test actually ran.
These rule checks do not need an API key. No credit or merge decisions are made.

## Feedback context on new and edited messages

After Review quality succeeds, Feedback context uses the default branch and
fetches the current message from GitHub. It checks the upstream workflow path,
event, numeric IDs, PR membership and author. It never reads fork artifacts
or executes a PR checkout. GitHub can delay or restrict runs on forks.

This check uses the existing adapter bot's PP API credential only when
`ANTHROPIC_BASE_URL` is exactly `https://app.ppapi.ai` (optional trailing slash).
The only model destination is `https://app.ppapi.ai/v1/messages`. The
`ANTHROPIC_API_KEY` secret must be a PP API token with access to
Claude Sonnet 5.5 (`claude-sonnet-5-5`). If the host changes or
the secret is missing, inference is skipped with a warning. There is no fallback
to another provider. The existing Claude adapter review stays unchanged.
Disable Feedback context to pause spending.

Each eligible event can make one paid Messages API call, including edits
and reruns. Public comments can trigger costs. Monitor project usage and set
provider limits before enabling. No model call runs for historical sweeps,
bots, blank feedback, deleted messages or dismissed reviews. Conversation,
inline, reply and review text are eligible on draft and WIP PRs too. Text
edited by someone other than its author is skipped. Rapid edits can cause
more than one check of the latest version.

PP API receives up to 16,000 characters of the target and six 1,000-character
context excerpts with role labels, length and rule signals. Links and direct
mentions are masked, but identifying details may remain. The model gets
no tools, code checkout or independent test
results. A reported reproduction still needs verification against the revision.

See Actions → Feedback context → Summary for a direct comment link and fixed categories
covering the five dimensions below, evidence, contribution, focus and a suggested check. Public runs can
be correlated with comments. No raw output, names, excerpts or personal
ratings are printed by the model step. Check the original discussion before
drawing conclusions. A failed API call produces no assessment.
After merge, check the first eligible Feedback context run for these fields
and confirm model usage in PP API. A 401 or 403 warrants checking the token and
model permissions. A 429 warrants checking quota and rate limits.

### How to read a feedback assessment

| Dimension | What the model can assess from the message and nearby discussion |
| --- | --- |
| Execution evidence | A reported run with a result, static reasoning, or unclear evidence. |
| Technical support | A mechanism, impact and example, or a contradiction visible in context. Check the code to establish accuracy. |
| Actionability | Whether the author can tell what to do next. |
| Curation | Whether the comment prioritizes findings or repeats unfiltered material. This cannot establish AI use. |
| Maintainer Burden | Avoidable time spent reading, sorting and verifying claims. Necessary work to fix real bugs is excluded. |

Burden runs from **Very Low** (immediately usable) through **Low** (little sorting),
**Low-Medium** (some optional noise), **Medium** (needs trimming), **High** (extensive
triage), **Very High** (noise obscures findings) and **Extreme** (almost a full
re-audit). Routine discussion and author updates receive **not applicable**.
Truncated feedback and insufficient context receive **unclear**. A long, useful
review can have very low burden. Burden alone never triggers a quality flag.

### Comment-level review flag

A **Low quality · needs review** marker in the public Actions summary asks a
maintainer to check one message. It links to that message and gives a fixed
reason. It does not label the whole PR, edit or hide feedback, post a reply,
or affect credit. Old runs are snapshots. Check the latest text before acting.

A model concern must agree with other signals from the same assessment.

- Repetition requires prior context, overlap and repetitive material without a new test or example.
- An unsupported blocker requires unclear evidence and a technical premise worth checking.
- Boilerplate requires a length or table cue, poor prioritization, unclear evidence and no new finding.

PR author messages, ordinary discussion, verification follow-ups, truncated targets and
insufficient context do not qualify. Length, style and AI mentions alone never qualify.
Historical rule scans do not apply this marker.

## Existing peer review report

Open Actions → Review quality → Summary. Submitted, edited and dismissed reviews
refresh one PR. The daily 08:43 UTC scan, initial push and manual runs cover
open, non-draft Ready for Review PRs in this repository. Scheduled scans also
cover forks when GitHub restricts event runs.

Each row links to a submitted peer review. Authors, core reviewers, bots,
pending or dismissed reviews, ordinary conversation and reply-only comments
are excluded. Counts measure submissions, including re-reviews, not credit.

- Command + result means both kinds of terms appear in the review or its
  original inline threads. This cannot verify execution. Static reasoning can be valid.
- Inline threads count original code comments. Volume does not establish quality.
- Empty / brief marks an empty decision or a short acknowledgement without inline feedback.
- Repeated means an identical summary of at least 120 characters after case
  and whitespace normalization by one reviewer across different eligible PRs.
  Shared checklists can match. The threshold is a triage heuristic.

For a manual sample, open the review and inspect the revision it addressed.
Check whether the reported problem exists, whether the reasoning or test
supports it, whether the author can act on it, and whether the important
findings are easy to identify. Check subsequent corrections and avoid treating
a later commit as evidence of adoption. A concise approval can be appropriate.
Keep individual assessments in a private review log.

The report does not infer AI use, score people, write comments, change labels,
assign credit or enforce a merge rule. Public summaries include review links
and signal counts. No submitted code, commands or review text are executed.

## Private local model pass

The event workflow counts long reviews, extended tables and explicit references to earlier feedback. These are reading workload cues. A table, second opinion or detailed report can be useful. The daily scan publishes aggregate counts. The separate Feedback context summary covers individual messages.

For private semantic review, run the following locally with GitHub CLI and Ollama serving qwen3:4b on loopback. Replace OWNER/REPO and the PR numbers. The output path must be new.

```sh
python3 .github/scripts/review_semantics.py OWNER/REPO /tmp/my-private-review.jsonl --pr 12 34
```

Alternatively pass a JSON list of records as the first argument without --pr. Each record has pr, kind, login, type, body and url. Filter to the desired participants and PRs first. Live collection includes all non-bot participants including authors, so separate discussion roles before interpreting results. A large review history should be split into smaller samples.

The model sees grouped text with login fields omitted, direct mentions and links masked. Text may still contain identifying details. It measures reported evidence, technical support, added value, actionability and reading burden. It does not execute commands or see diffs. Check the original revision and previous threads before acting. An unmatched excerpt requires manual inspection. Treat model output as untrusted. Never use it to award credit, identify AI use or automatically remove participants. Keep the JSONL outside the repository.
