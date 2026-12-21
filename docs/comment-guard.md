# Review comment guard

The guard helps maintainers compare reviews and follow up on reports. It runs after publication. It cannot prevent a GitHub notification or stop someone submitting a review.

## Contributors

Read the existing discussion before posting. If a problem is already covered, reply in that thread with the smallest new piece of evidence. For a new problem, name the revision and the failing task or code path. Include what happened, what you expected, and what would show that it is fixed. Link long logs and put optional details under a collapsed heading. The same advice applies to authors replying to feedback.

If a comment needs attention, start a new comment in the PR conversation. The reason may span multiple lines. Replace the example with the copied permalink and a concrete reason of at least 12 characters.

    /report-review https://github.com/OWNER/adapters/pull/42#issuecomment-123456 The claim was corrected in the earlier reproduction.

Reports are public. For sensitive concerns or an appeal, contact a maintainer privately with the permalink. A report is a request for review. It cannot hide a comment, change approvals, or revoke credit. For a routine disagreement, first try a short reply with the evidence. Do not repost a report to get attention.

## Maintainers

Open **Actions → Review comment guard → Summary**. The scheduled run checks up to 100 recently updated open PRs every 30 minutes with a 90-minute lookback. Overlapping runs can show the same finding. GitHub can delay scheduled jobs. A PR timestamp alone may miss edits or review activity. For a missed report or an older PR, use **Run workflow** on the default branch, select **inspect**, enter the PR number and leave the URL empty.

The scan reads the last 100 conversation comments, 100 formal reviews, and 60 inline threads with their last 20 comments. A warning identifies partial windows. Read older or missing threads on GitHub. The scan does not publish replies, use a model, download PR code, change a label, or infer authorship.

1. **Reports and revisions.** Check what was visible at the time. A declared SHA can differ from the submitted revision after a concurrent push. Compare both before asking for a correction. When a bot report follows approved reviews by three distinct visible accounts on the same revision, compare the scope of their checks. These are historical events and may include maintainers or superseded approvals. Use the existing review labels for the actual queue. A top-level reply linking two distinct discussions on one other PR in this repository may be in the wrong thread. Check the destination before asking the writer to cross-link it.
2. **Overlaps.** The summary links the earlier reference with the most shared line locations on the same commit. The matcher uses base filenames and up to 11 lines per range, so directory collisions are possible. A quotation longer than half the body and at least 2,000 characters is a candidate for a permalink. Reused prose and location matches are navigation aids. Retain independent reproductions, corrections and evidence about different failure modes.
3. **Reading load.** The collapsed list flags approximately 5,000 or more prose characters after removing simple block quotes, commands and fenced logs. This is a prompt to look for a shorter summary. Length, tone and formatting alone never justify hiding feedback.

## Correct, minimize, or restore

Start with the oldest reproducible claim, the author's response and the latest verification. Preserve relevant evidence even when another part of the comment is wrong. Ask the writer to edit a mixed comment in place. Where a decision is disputed, have another maintainer check the original revision before acting. Keep the permalink, reason, reviewer and action run in your moderation record. Recheck the thread after edits.

For a wholly redundant or clearly unhelpful post, inspect its current version first.

1. In **Run workflow**, enter the PR number and exact GitHub comment permalink. Select **inspect**. Read the comment in context. Copy the confirmation fingerprint from the run summary.
2. Repeat with the same inputs, paste the fingerprint into the confirmation field and choose **DUPLICATE** or **LOW_QUALITY**. The workflow checks the snapshot again. If the text or state changed, inspect again. Check the original thread after the run. GitHub does not offer an atomic conditional minimize operation.
3. To undo, inspect the hidden comment again, then select **restore** with the new fingerprint. If a double post is still in the automatic window, disable automatic handling first. GitHub's own moderation UI is also available for older comments or insufficient workflow permissions.

Manual changes are disabled until an administrator sets the repository variable `COMMENT_GUARD_MODERATORS` to a comma-separated list of trusted GitHub logins without the @ sign. Both the original workflow actor and anyone rerunning the job must be on that list and have workflow dispatch access. Protect the default branch and workflow files separately. This list cannot restrict what someone who can rewrite the workflow can do. Minimize and restore require GitHub moderation rights for the workflow token. A failure leaves the decision with a maintainer. Hiding a review does not dismiss its formal decision. Handle any approval or contribution dispute separately.

## Rollout

Leave the repository variable `COMMENT_GUARD_DUPLICATES_SINCE` unset for scheduled audit mode. Review a sample with another maintainer before enabling automatic handling. To opt in, set that variable to the UTC rollout time in `YYYY-MM-DDTHH:mm:ssZ` format. Clear the variable to return to audit mode.

The only automatic action is to fold the later of two consecutive, identical top-level PR comments by the same user, at most two minutes apart, with at least 240 prose characters. Both must be unedited and visible. The second must be at or after rollout and no older than 30 minutes. The job checks the live PR again, skips partial windows and limits automatic changes to three per run. Reviews, inline threads and commands are excluded from automatic actions.

A failed automatic recheck or mutation pauses further writes for that run. Inspect the linked comment before retrying. Runs are serialized. A new pending run can replace an older pending run, so verify that a manual run completed before relying on it.

Test locally with `node --test .github/scripts/comment-guard.test.cjs`. Use a disposable test PR to verify inspect, minimize and restore permissions before enabling automatic changes. For historical cleanup inspect one PR at a time. Avoid mass changes based on scores.
