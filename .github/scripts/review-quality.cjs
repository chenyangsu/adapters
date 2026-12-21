// Read-only triage. Never run PR code or echo user-provided text into Markdown.
const { CORE, ready } = require('./review-labels.cjs');

function inspect(pr, reviews, comments) {
  const threads = new Map();
  for (const c of comments) {
    if (c.in_reply_to_id || !c.body?.trim()) continue;
    const id = c.pull_request_review_id;
    if (!threads.has(id)) threads.set(id, []);
    threads.get(id).push(c);
  }
  const rows = [];
  for (const r of reviews) {
    const login = r.user?.login?.toLowerCase();
    if (!login || r.user.type !== 'User' || CORE.has(login) ||
        login === pr.user?.login?.toLowerCase() || !r.submitted_at ||
        !['COMMENTED','APPROVED','CHANGES_REQUESTED'].includes(r.state)) continue;
    const notes = (threads.get(r.id) || []).filter(c => c.user?.login?.toLowerCase() === login);
    const body = (r.body || '').trim();
    if (r.state === 'COMMENTED' && !body && !notes.length) continue;
    const text = [body, ...notes.map(c => c.body)].join('\n');
    const command = /\b(?:harbor (?:run|check|review|tasks)|pytest|npm test|uv run|python -m|docker run|cargo test)\b/i.test(text);
    const result = /\b(?:passed|failed|exit code|traceback|stderr|reward|score|expected|observed|actual)\b/i.test(text);
    const brief = !notes.length && /^(?:lgtm|looks good(?: to me)?|approved?|\+1|👍)?[.!\s]*$/iu.test(body);
    rows.push({pr:pr.number, id:r.id, login, state:r.state, inline:notes.length,
      evidence:command && result, brief, template:body.toLowerCase().replace(/\s+/g,' ')});
  }
  return rows;
}

function summarize(rows, full, repo) {
  const repeated = new Map();
  if (full) for (const r of rows) {
    if (r.template.length < 120) continue;
    const key = r.login + '\n' + r.template;
    if (!repeated.has(key)) repeated.set(key, new Set());
    repeated.get(key).add(r.pr);
  }
  const lines = ['## Review quality · manual checks',
    full ? 'Open Ready for Review PRs in this repository.' : 'Current PR only. The daily scan checks for repeated summaries across PRs.',
    '', 'Review the linked feedback for correctness, reproducible evidence, a concrete next step and reasonable maintainer effort. These signals do not establish quality or AI use.',
    '', 'Review | Decision | Command + result terms | Inline threads | Empty / brief only | Repeated summary',
    '---|---|---|---:|---|---'];
  let repeats = 0;
  for (const r of rows) {
    const repeat = repeated.get(r.login + '\n' + r.template)?.size > 1;
    if (repeat) repeats++;
    const url = 'https://github.com/' + repo.owner + '/' + repo.repo + '/pull/' + r.pr + '#pullrequestreview-' + r.id;
    lines.push('[#' + r.pr + ' · ' + r.id + '](' + url + ') | ' + r.state +
      ' | ' + (r.evidence?'Yes':'—') + ' | ' + r.inline + ' | ' + (r.brief?'Yes':'—') +
      ' | ' + (full ? (repeat?'Yes':'—') : 'Not checked'));
  }
  const count = key => rows.filter(r=>r[key]).length;
  lines.splice(2,0,'',rows.length + ' reviews by ' + new Set(rows.map(r=>r.login)).size +
    ' reviewers · ' + count('evidence') + ' with command and result terms · ' +
    count('inline') + ' with inline feedback · ' + count('brief') + ' empty or brief' +
    (full ? ' · ' + repeats + ' with repeated summaries' : ''));
  return lines.join('\n');
}

async function report({github,context,core}) {
  const repo = context.repo;
  const api = github.rest.pulls;
  const list = (method,params) => github.paginate(method,{...repo,per_page:100,...params});
  const number = context.payload.pull_request?.number;
  const prs = number ? [(await api.get({...repo,pull_number:number})).data] :
    await list(api.list,{state:'open'});
  const rows = [];
  for (const pr of prs) {
    if (pr.state !== 'open' || !ready(pr)) continue;
    const params = {pull_number:pr.number};
    const reviews = await list(api.listReviews,params);
    if (!reviews.length) continue;
    const comments = await list(api.listReviewComments,params);
    rows.push(...inspect(pr,reviews,comments));
  }
  const markdown = summarize(rows,!number,repo);
  // Stay below GitHub's 1 MiB step summary limit, keeping the full counts.
  const prefix = markdown.slice(0,800000);
  await core.summary.addRaw(prefix.length === markdown.length ? markdown :
    prefix.slice(0,prefix.lastIndexOf('\n')) + '\n\nDetail rows truncated.').write();
}
module.exports = {inspect,summarize,report};
