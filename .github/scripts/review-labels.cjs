const CORE = new Set(['xiangninglin', 'audreina17', 'crystalxyz']);
const COLORS = {
  "0 reviewers": "ffe49e",
  "1 reviewer": "ddc6ff",
  "2 reviewers": "a7eaef",
  "3 reviewers": "ffd2dd",
  "4 reviewers": "ffbfcb",
  "5 reviewers": "ffaebb",
  "6 reviewers": "f99faa",
  "2 reviewers needed": "f6c9a8",
  "1 reviewer needed": "e9c7fa",
  "3 reviewers needed": "ffedb8",
  "no more reviewers needed": "bce8d6",
  "0/3 approved": "c5cdfc",
  "1/3 approved": "b6dbff",
  "2/3 approved": "a8e6cf",
  "3/3 approved ✅": "cdeb9f",
  "waiting on author": "ffd4ac",
  "waiting for re-review": "f3e2bc",
  "ready for final review": "f4c6f3",
  "final review ✅": "84dbbb"
};
const LEGACY = new Set([
  "more reviewers needed", "0/2 approved", "1/2 approved", "2/2 approved ✅",
  "first reviewer needed",
  "first reviewer commented",
  "first reviewer requested changes",
  "first reviewer ✅",
  "first reviewer dismissed",
  "second reviewer needed",
  "second reviewer commented",
  "second reviewer requested changes",
  "second reviewer ✅",
  "second reviewer dismissed",
  "waiting for first reviewer to approve",
  "waiting for second reviewer to approve",
  "waiting for both reviewers to approve",
  "reviewers: 3+",
  "waiting on reviewer"
]);
function managed(name) {
  return LEGACY.has(name) || Object.hasOwn(COLORS, name) || /^\d+ reviewers$/.test(name);
}
function color(name) {
  if (COLORS[name]) return COLORS[name];
  const n = parseInt(name, 10);
  return [175 + n * 37 % 80, 175 + n * 53 % 79, 175 + n * 71 % 77]
    .map(v => v.toString(16)).join('');
}

function ready(pr) {
  return !pr.draft && /\bready\s+for\s+review\b/i.test(pr.title)
    && !/\bWIP\b/i.test(pr.title);
}

function desiredLabels(pr, reviews) {
  if (!ready(pr)) return [];
  const people = new Set();
  const decisions = new Map();
  const ordered = [...reviews].sort((a, b) =>
    (a.submitted_at || '').localeCompare(b.submitted_at || '') || a.id - b.id);
  for (const [index, review] of ordered.entries()) {
    const login = review.user?.login?.toLowerCase();
    if (!login || review.user.type !== 'User' || login === pr.user.login.toLowerCase()
        || review.state === 'PENDING') continue;
    if (!CORE.has(login)) people.add(login);
    // Follow-up comments preserve a decision. Dismissal invalidates it.
    const previous = decisions.get(login);
    if (review.state === 'COMMENTED' && previous && previous.state !== 'DISMISSED') continue;
    decisions.set(login, {state: review.state, index});
  }
  const count = people.size;
  const approvals = [...people].map(login => decisions.get(login))
    .filter(d => d.state === 'APPROVED').sort((a, b) => a.index - b.index);
  const result = [count === 1 ? '1 reviewer' : count + ' reviewers',
    approvals.length >= 3 ? '3/3 approved ✅' : approvals.length + '/3 approved',
    ['3 reviewers needed', '2 reviewers needed', '1 reviewer needed'][count] ?? 'no more reviewers needed'];
  const blockers = [...decisions].filter(([, d]) => d.state === 'CHANGES_REQUESTED');
  if (blockers.length) {
    const requested = new Set((pr.requested_reviewers || []).map(u => u.login.toLowerCase()));
    result.push(blockers.every(([login]) => requested.has(login))
      ? 'waiting for re-review' : 'waiting on author');
  } else if (approvals.length >= 3) {
    const signedOff = [...CORE].some(login => {
      const decision = decisions.get(login);
      return decision?.state === 'APPROVED' && decision.index > approvals[2].index;
    });
    result.push(signedOff ? 'final review ✅' : 'ready for final review');
  }
  return result;
}

async function sync({github, context}) {
  const repo = context.repo;
  const labels = await github.paginate(github.rest.issues.listLabelsForRepo, {...repo, per_page: 100});
  const known = new Set(labels.map(l => l.name));
  const issue = context.payload?.issue;
  if (context.eventName === 'issue_comment' && !issue?.pull_request) return;
  const pulls = context.eventName === 'issue_comment'
    ? [(await github.rest.pulls.get({...repo, pull_number: issue.number})).data]
    : await github.paginate(github.rest.pulls.list, {...repo, state: 'open', per_page: 100});
  for (const pull of pulls) {
    if (pull.state === 'closed') continue;
    const reviews = ready(pull) ? await github.paginate(github.rest.pulls.listReviews,
      {...repo, pull_number: pull.number, per_page: 100}) : [];
    // Use the open-PR snapshot to keep ten-minute sweeps within API quotas.
    const pr = pull;
    const desired = desiredLabels(pr, reviews);
    for (const name of desired) {
      if (known.has(name)) continue;
      await github.rest.issues.createLabel({...repo, name, color: color(name),
        description: 'Adapter review progress based on submitted GitHub reviews.'});
      known.add(name);
    }
    const current = pr.labels.map(label => label.name);
    for (const name of current.filter(name => managed(name) && !desired.includes(name))) {
      try {
        await github.rest.issues.removeLabel({...repo, issue_number: pr.number, name});
      } catch (error) { if (error.status !== 404) throw error; }
    }
    const missing = desired.filter(name => !current.includes(name));
    if (missing.length) await github.rest.issues.addLabels({...repo, issue_number: pr.number, labels: missing});
  }
}
module.exports = {CORE, ready, desiredLabels, sync, managed, color};
