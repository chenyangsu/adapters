# Review comment guard

The guard helps maintainers compare reviews and follow up on reports. It runs after publication. It cannot prevent a GitHub notification or stop someone submitting a review.

## Contributors

Read the existing discussion before posting. If a problem is already covered, reply in that thread with the smallest new piece of evidence. For a new problem, name the revision and the failing task or code path. Include what happened, what you expected, and what would show that it is fixed. Quote at most two nonempty lines relevant to the point. For longer context, paste the original comment permalink outside the quote and trim the excerpt. Link long logs and put optional details under a collapsed heading. The same advice applies to authors replying to feedback.

If a comment needs attention, start a new comment in the PR conversation. The reason may span multiple lines. Replace the example with the copied permalink and a concrete reason of at least 12 characters.

    /report-review https://github.com/OWNER/adapters/pull/42#issuecomment-123456 The claim was corrected in the earlier reproduction.

Reports are public. For sensitive concerns or an appeal, contact a maintainer privately with the permalink. A report is a request for review. It cannot hide a comment, change approvals, or revoke credit. For a routine disagreement, first try a short reply with the evidence. Do not repost a report to get attention.

## Maintainers

Open **Actions → Review comment guard → Summary**. The scheduled run checks up to 100 recently updated open PRs every 30 minutes with a 90-minute lookback. Overlapping runs can show the same finding. GitHub can delay scheduled jobs. A PR timestamp alone may miss edits or review activity. For a missed report or an older PR, use **Run workflow** on the default branch, select **inspect**, enter the PR number and leave the URL empty.

The scan reads the last 100 conversation comments, 100 formal reviews, and 60 inline threads with their last 20 comments. A warning identifies partial windows. Read older or missing threads on GitHub. The scan does not publish replies, download PR code, change a label, or infer authorship.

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
| 5 | Identical cleaned prose of at least 240 characters, or at least 600 characters and at least half of the cleaned body copied in exact blank-line-separated blocks of 160 or more characters. |
| 4 | At least 400 cleaned characters on each side. Compare distinct consecutive groups of four lowercased words to the previous 12 eligible user messages. At least 12 groups and at least 20% of the later message's groups match one earlier message. Skip known unequal revisions. Tokenization favors space-separated prose. |
| 3 | A formal review references at least one common filename and line on the same SHA as a different account's earlier review or bot report. Ignore directory and case, consider up to 11 lines per range and stop after reaching 300 locations. The parser recognizes py, sh, js, ts, md, json, toml, yaml and yml. This can conflate files with the same name. |
| 3 | The first matching line in the first 600 cleaned characters declares a 7–40 digit hex prefix after Reviewed SHA, Reviewed commit, Reviewed at, Review at, Head or Head SHA that differs from the submitted review commit. Check concurrent pushes. |
| 3 | A top-level post contains at least two distinct recognized discussion permalinks to exactly one other PR in this repository and none to the current PR. Check deliberate cross-references. |
| 3 or 2 | More than two nonempty Markdown blockquote lines across the message, or at least 2,000 quoted characters including markers and separators. Without a GitHub discussion permalink outside the quote, suggest linking and trimming (3). With a link, suggest trimming (2). The check recognizes link syntax, not whether the target matches the quoted passage. |
| 2 | At least 3,000 cleaned characters, unless already matched as identical prose or reused paragraphs. |
| Rule only | A bot report follows approved reviews by at least three distinct visible accounts on the same SHA. These are historical events, potentially including maintainers or superseded approvals. Use the existing review labels for the actual queue. |
| Rule only | Consecutive exact double posts are handled separately as described under Rollout. |

Lengths use JavaScript UTF-16 units. Quote lines count Markdown source lines, excluding blank quote separators and fenced code. Soft wrapping in the browser does not change the count. Prose checks omit simple fenced blocks and lines starting with a quote marker or slash after whitespace. The word matcher uses consecutive letters, numbers and underscores. Raw message comparison for exact double posts preserves formatting and code.

### Evidence and limits

The target and up to two earlier messages share 32,768 UTF-16 units. Each short message gives its unused share to longer ones. When the combined text exceeds the budget, the request includes the beginning of each message and marks any cuts. The model receives raw Markdown, message type, SHA when known, edit and truncation flags, whether the author is replying, the source selection reason and whether the same person wrote each source. Mentions can identify people even though the prompt has no separate login field. The model has no tools or PR checkout. The summary links each input and records its range, SHA, edits, truncation and why each source was selected. A missing comparison is explicit.

1. Skip sources edited after the target was posted. Fill the two slots in order from the same inline thread, a quoted source, the writer’s earlier message for an explicit follow-up, a rule match, a linked source, a same-SHA bot report, remaining matches and links, then recent context. Match the first eight quoted lines of at least 40 characters against unquoted source lines. When the target has a SHA, prefer links to that revision and require it for rule matches and recent context. Never fill spare slots with unrelated inline comments.
2. Luna can clear a complete, validated `keep`. Always escalate reports, SHA or destination warnings, copied prose or paragraphs, repeated checklists and excessive quotes. Send mixed, uncertain, invalid and other non-keep answers to Sonnet. Sonnet sees the same inputs without Luna’s answer.
3. Require exact, continuous excerpts of 12–240 characters. For keep or mixed decisions the excerpt must occur outside quoted lines. Duplicate and conflict require a source excerpt. Missing or invalid evidence goes to manual inspection. No model can grant credit or change approval state.
4. Sonnet can suggest shortening or checking a conflict at 0.90. A likely duplicate review needs the same source and duplicate votes at 0.90 for Luna and 0.95 for Sonnet, matching known SHAs, unedited and complete target and source, and a stronger link than recency. Exclude author replies and declared revision mismatches. These scores are uncalibrated. Formal reviews always stay visible unless manually moderated.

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

- `COMMENT_GUARD_DUPLICATES_SINCE` covers consecutive verbatim double posts from one user within two minutes. Require at least 240 prose characters and a second post no older than 30 minutes.
- `COMMENT_GUARD_MODEL_FOLD_SINCE` covers substantial reposts by a reviewer within 30 minutes. Require at least 600 prose characters, matching bodies after trimming outer whitespace, no intervening review or reply, and two duplicate votes of at least 0.98 pointing at the same rule match. Only the last two conversation posts qualify. Author replies, truncated inputs, other warning types and changed PR heads since the scan are ineligible. The later copy must be no older than an hour. A shortened version, paraphrase or long quotation alone never qualifies.

Both rules require two visible, unedited top-level posts by the same user and only minimize the later one. The later post must be at or after rollout. Recheck the live PR first and skip incomplete windows. At most three automatic changes are allowed per run across both rules. Inspect the run summary to find the post and restore it if necessary.

A failed automatic recheck or mutation pauses further writes for that run. Inspect the linked comment before retrying. Runs are serialized. A new pending run can replace an older pending run, so verify that a manual run completed before relying on it.

Test locally with `node --test .github/scripts/comment-*.test.cjs`. Use a disposable test PR to verify inspect, minimize and restore permissions before enabling automatic changes. For historical cleanup inspect one PR at a time. Avoid mass changes based on scores.
