# Review quality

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
