# Feedback checks

New and edited PR conversations, inline comments, replies and submitted reviews
refresh the current PR. Deletions refresh the remaining messages. The initial
push, daily and manual runs cover all PRs including closed, draft and WIP.
Fork event approval rules may delay a refresh. Deleted text is unavailable.
The public summary reports aggregate counts only for the new checks.

A shared passage is at least 35 consecutive normalized words in different PRs
in this repository. This comparison runs on full sweeps only. Tool mentions
and long passages with few technical references are prompts for manual review.
Common checklists, quotations and routine replies can match. These checks
cannot identify AI authorship or verify whether a claimed test actually ran.
No external model or API key is used. No credit or merge decisions are made.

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

The event workflow counts long reviews, extended tables and explicit references to earlier feedback. These are reading workload cues. A table, second opinion or detailed report can be useful. The public workflow runs offline tests of the model interface and never publishes individual judgments.

For private semantic review, run the following locally with GitHub CLI and Ollama serving qwen3:4b on loopback. Replace OWNER/REPO and the PR numbers. The output path must be new.

```sh
python3 .github/scripts/review_semantics.py OWNER/REPO /tmp/my-private-review.jsonl --pr 12 34
```

Alternatively pass a JSON list of records as the first argument without --pr. Each record has pr, kind, login, type, body and url. Filter to the desired participants and PRs first. Live collection includes all non-bot participants including authors, so separate discussion roles before interpreting results. A large review history should be split into smaller samples.

The model sees grouped text with login fields omitted, direct mentions and links masked. Text may still contain identifying details. It measures reported evidence, technical support, added value, actionability and reading burden. It does not execute commands or see diffs. Check the original revision and previous threads before acting. An unmatched excerpt requires manual inspection. Treat model output as untrusted. Never use it to award credit, identify AI use or automatically remove participants. Keep the JSONL outside the repository.
