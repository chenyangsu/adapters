# Review comment guard

The guard helps maintainers compare reviews and follow up on reports. It runs after publication. It cannot prevent a GitHub notification or stop someone submitting a review.

## Contributors

Read the existing discussion before posting. If a problem is already covered, reply in that thread with the smallest new piece of evidence. For a new problem, name the revision and the failing task or code path. Include what happened, what you expected, and what would show that it is fixed. Quote at most two nonempty lines relevant to the point. For longer context, paste the original comment permalink outside the quote and trim the excerpt. Link long logs and put optional details under a collapsed heading. The same advice applies to authors replying to feedback.

If a comment needs attention, start a new comment in the PR conversation. The reason may span multiple lines. Replace the example with the copied permalink and a concrete reason of at least 12 characters.

    /report-review https://github.com/OWNER/adapters/pull/42#issuecomment-123456 The claim was corrected in the earlier reproduction.

Reports are public. For sensitive concerns or an appeal, contact a maintainer privately with the permalink. A report is a request for review. It cannot hide a comment, change approvals, or revoke credit. For a routine disagreement, first try a short reply with the evidence. Do not repost a report to get attention.

## Maintainers

Open **Actions → Review comment guard → Summary**. The scheduled run checks up to 100 recently updated open PRs every 30 minutes with a 90-minute lookback. Overlapping runs can show the same finding. GitHub can delay scheduled jobs. A PR timestamp alone may miss edits or review activity. For a missed report or an older PR, use **Run workflow** on the default branch, select **inspect**, enter the PR number and leave the URL empty.

The scan reads the last 100 conversation comments, 100 formal reviews, and 60 inline threads with their last 20 comments. A warning identifies partial windows. Read older or missing threads on GitHub. The scan can read small excerpts of cited source files. It never checks out or executes PR code, publishes replies, changes a label or infers authorship.

## Model checks

The scheduled workflow starts after merge to the default branch. It runs in audit mode unless you enable a folding rule below. Use **Run workflow → inspect → Include model checks** to check a whole PR. Single-comment inspection and manual moderation never call models.

- Configure `OPENAI_API_KEY` for `gpt-6-luna` on the [Responses API](https://developers.openai.com/api/docs/models/gpt-6-luna). Requests set `store: false`.
- Configure `ANTHROPIC_API_KEY` for `claude-sonnet-5-5` on the [Messages API](https://platform.claude.com/docs/en/api/messages/create). If set, the `ANTHROPIC_BASE_URL` variable must be an approved HTTPS gateway prefix without the final `/v1/messages`. The gateway must support `output_config.format`.
- Without the Luna key the workflow sends up to eight candidates directly to Sonnet for inspection only. Without the Sonnet key it runs rules only. Check the summary for missing credentials, incomplete evidence and deferred reviews.
- Set the variable `COMMENT_GUARD_SONNET=off` to disable both models, or `overlap` to skip model calls for length and quote warnings alone. Confirm both destinations and set provider spending limits before rollout.

### Which comments get compared

The workflow looks at top-level posts, review bodies and inline comments from visible user accounts, including PR authors. It excludes pending reviews, minimized targets and bots. A GitHub Actions bot post beginning with `Adapter review of commit` followed by 40 lowercase hex digits can be used as evidence. Only distinct reasons on the same URL add points. Higher totals go first, then more recent signals. A single scored reason qualifies. Scores allocate calls and never measure contribution.

| Points | Condition |
| --- | --- |
| 6 | First valid report for a visible comment on this PR. A different account must paste the exact permalink followed by at least 12 trimmed characters. No self-reports or votes by repeated reporting. The target goes to triage. |
| 4 | The same writer revisits an open checklist. Require at least three list or table lines and a phrase such as “still open” or “following up”. Both messages must have at least 240 cleaned characters. |
| 1 | The same writer follows up on earlier feedback. Match a follow-up or recheck phrase in the first 300 cleaned characters. Both messages must have at least 240 cleaned characters. |
| 3 | A source link names the reviewed revision and line in this repository, or GitHub supplies an inline location. |
| 3 | A claim about every case or full coverage follows mention of a mock, stub or limited test. Check whether the evidence supports the conclusion. |
| 2 | At least 600 cleaned characters follow a substantial message from another writer. Compare meanings even if no words overlap. A known target SHA requires a matching source SHA. |
| 5 | Identical cleaned prose of at least 240 characters, or at least 600 characters and at least half of the cleaned body copied in exact blank-line-separated blocks of 160 or more characters. |
| 4 | At least 400 cleaned characters on each side. Compare distinct consecutive groups of four lowercased words to the previous 12 eligible user messages. At least 12 groups and at least 20% of the later message's groups match one earlier message. Skip known unequal revisions. Tokenization favors space-separated prose. |
| 3 | A formal review references at least one common filename and line on the same SHA as a different account's earlier review or bot report. Ignore directory and case, consider up to 11 lines per range and stop after reaching 300 locations. The parser recognizes py, sh, js, ts, md, json, toml, yaml and yml. This can conflate files with the same name. |
| 3 | The first matching line in the first 600 cleaned characters declares a 7–40 digit hex prefix after Reviewed SHA, Reviewed commit, Reviewed at, Review at, Head or Head SHA that differs from the submitted review commit. Check concurrent pushes. |
| 3 | A top-level post contains at least two distinct recognized discussion permalinks to exactly one other PR in this repository and none to the current PR. Check deliberate cross-references. |
| 3 or 2 | More than two nonempty Markdown blockquote lines across the message, or at least 2,000 quoted characters including markers and separators. Without a GitHub discussion permalink outside the quote, suggest linking and trimming (3). With a link, suggest trimming (2). The check recognizes link syntax, not whether the target matches the quoted passage. |
| 2 | At least 3,000 cleaned characters, unless already matched as identical prose or reused paragraphs. |
| Rule only | A bot report follows approved reviews by at least three distinct visible accounts on the same SHA. These are historical events, potentially including maintainers or superseded approvals. Use the existing review labels for the actual queue. |
| Rule only | Verbatim copies detected by the prose rule skip model review. Only qualifying double posts can fold automatically under the deterministic rule. |

Lengths use JavaScript UTF-16 units. Quote lines count Markdown source lines, excluding blank quote separators and fenced code. Soft wrapping in the browser does not change the count. Prose checks omit simple fenced blocks and lines starting with a quote marker or slash after whitespace. The word matcher uses consecutive letters, numbers and underscores. Raw message comparison for exact double posts preserves formatting and code.

### Evidence and limits

The target and up to two earlier messages share 32,768 UTF-16 units. Each short message gives its unused share to longer ones. When the combined text exceeds the budget, the request includes the beginning of each message and marks any cuts. The model receives raw Markdown, message type, SHA when known, edit and truncation flags, whether the author is replying, the source selection reason and whether the same person wrote each source. Mentions can identify people even though the prompt has no separate login field. The model has no tools or PR checkout. The summary links each input and records its range, SHA, edits, truncation and why each source was selected. A missing comparison is explicit.

1. Skip sources edited after the target was posted. Fill the two slots in order from the same inline thread, a quoted source, the writer’s earlier message for an explicit follow-up, a rule match, a linked source, a same-SHA bot report, remaining matches and links, then recent context. Match the first eight quoted lines of at least 40 characters against unquoted source lines. When the target has a SHA, prefer links to that revision and require it for rule matches and recent context. Never fill spare slots with unrelated inline comments.
2. Luna can clear a complete, validated `keep`. Always escalate scope claims, reports, SHA or destination warnings, copied prose or paragraphs, repeated checklists and excessive quotes. Send mixed, uncertain, invalid and other non-keep answers to Sonnet. Sonnet sees the same inputs without Luna’s answer.
3. Require continuous 12–240 character excerpts from the supplied text. A claim about new work must come from the writer’s words outside blockquotes. Duplicate findings need two non-overlapping pairs of excerpts from the target and one earlier source. Compare the failure, consequence and remedy. Keep independent reproduction, new evidence, precise inline locations and requests for action.
4. Code checks use GitHub’s original inline location or an unquoted link into `src/` at the reviewed commit. The workflow queries GitHub for the blob, never follows the supplied URL and skips binary, truncated or oversized files. It sends up to two additional excerpts of at most 25 lines and 3,000 UTF-16 units each to the configured providers. Review the linked lines in the summary. An excerpt cannot establish that something is absent elsewhere.
5. Inspect disputed conclusions and code conflicts against the original revision. Disagreement with a reviewer or bot cannot prove a claim false. Send questionable inferences to a maintainer except for the single opt-in case below. Sonnet can suggest shortening at 0.90. These scores are uncalibrated. No model changes votes or credit.

Two advisory checks can suggest shortening part of a message. For an excessive quote and an acknowledgment of at most 120 characters, suggest trimming the quote when the model suggests compression or duplication, or its evidence fails validation. For a mixed review, keep the new evidence. Suggest shortening just the overlap if Luna suggests compression at 0.90 or above and Sonnet cites two passages with at least four shared groups of four words. If the writer’s own words check out but the comparison fails, mark it unverified. Neither check can minimize anything.

The model queue covers the previous complete UTC half hour. Per repository and run, inspect up to 48 targets, six per PR, with at most 32 Sonnet calls. Calls run serially. Each has a 25-second timeout and an output cap of 1,024 tokens for Luna or 600 for Sonnet. Stop starting requests after 12 minutes. Two consecutive request errors pause that provider for the run. If Luna pauses, the fallback cap includes Sonnet calls already made.

The summary lists reported token counts. A failed request may still incur charges. Delayed jobs can miss a slot. A rerun can repeat calls. There is no persistent queue or daily spending cap. Inspect deferred items manually.

## Correct, minimize, or restore

Start with the oldest reproducible claim, the author's response and the latest verification. Preserve relevant evidence even when another part of the comment is wrong. Ask the writer to edit a mixed comment in place. Where a decision is disputed, have another maintainer check the original revision before acting. Keep the permalink, reason, reviewer and action run in your moderation record. Recheck the thread after edits.

For a wholly redundant or clearly unhelpful post, inspect its current version first.

1. In **Run workflow**, enter the PR number and exact GitHub comment permalink. Select **inspect**. Read the comment in context. Copy the confirmation fingerprint from the run summary.
2. Repeat with the same inputs, paste the fingerprint into the confirmation field and choose **DUPLICATE** or **LOW_QUALITY**. The workflow checks the snapshot again. If the text or state changed, inspect again. Check the original thread after the run. GitHub does not offer an atomic conditional minimize operation.
3. To undo, inspect the hidden comment again, then select **restore** with the new fingerprint. If a double post is still in the automatic window, disable automatic handling first. GitHub's own moderation UI is also available for older comments or insufficient workflow permissions.

Manual changes are disabled until an administrator sets the repository variable `COMMENT_GUARD_MODERATORS` to a comma-separated list of trusted GitHub logins without the @ sign. Both the original workflow actor and anyone rerunning the job must be on that list and have workflow dispatch access. Protect the default branch and workflow files separately. This list cannot restrict what someone who can rewrite the workflow can do. Minimize and restore require GitHub moderation rights for the workflow token. A failure leaves the decision with a maintainer. Hiding a review does not dismiss its formal decision. Handle any approval or contribution dispute separately.

## Rollout

Leave both variables unset for audit mode. Each variable enables one independent rule for scheduled runs. Set it to a UTC start time in `YYYY-MM-DDTHH:mm:ssZ` format. Clear it to disable the rule. Disable both before restoring a recent post.

- `COMMENT_GUARD_DUPLICATES_SINCE` covers consecutive, visible, unedited, verbatim conversation posts by one user. Require 240 prose characters within two minutes or 600 within 30 minutes. Only fold the later post if it is at most 30 minutes old. This rule needs no model.
- `COMMENT_GUARD_SEMANTIC_SINCE` separately enables the three cases below. Both models must return valid evidence and agree the whole message qualifies. A single vote cannot trigger a change. The earlier draft variable `COMMENT_GUARD_MODEL_FOLD_SINCE` has no effect.

**Paraphrases.** Both models must give at least 0.90 for a duplicate and map two distinct paragraphs to the same two paragraphs in an earlier message from another person. Each paragraph must be identifiable from a unique excerpt and at most 1,500 characters long. Require at least 600 cleaned target characters, the same current head on both messages and an unedited source. A conversation post must explicitly identify the head. Never fold inline comments as paraphrases.

**Fact errors.** Require two scores of at least 0.95 for a false claim with overlapping excerpts of the assertion and the same code. The complete cited line must directly assign a different integer or boolean to the same name. The check only accepts a standalone assertion such as `MAX_RETRIES is set to 7.` when the actual line reads `MAX_RETRIES = 3`. Send complex cases to a maintainer.

**Unsupported conclusions.** Both models must give at least 0.95, cite the same claim and find no other contribution. The entire message must match a narrow English pattern such as “One mocked run proves that all 800 real tasks will pass.” Retain accounts of testing, qualifications and mixed comments for human judgment.

The semantic rule excludes author replies, edited targets, approvals, change requests, reviews with inline comments, partial inputs, reports, excessive quotes, SHA and destination warnings. It requires the current head and a target at most an hour old. Inline facts require a current standalone thread. Re-read GitHub and skip changed inputs or subsequent replies. Both rules require an open PR, a complete window and a target posted at or after rollout. They share a three-change limit per run.

A failed automatic recheck or mutation pauses further writes for that run. Inspect the linked comment before retrying. Runs are serialized. A new pending run can replace an older pending run, so verify that a manual run completed before relying on it.

Test locally with `node --test .github/scripts/comment-*.test.cjs`. Use a disposable test PR to verify inspect, minimize and restore permissions before enabling automatic changes. For historical cleanup inspect one PR at a time. Avoid mass changes based on scores.
