// Review leads only. Never infer authorship or execute untrusted content.
function scan(rows) {
  const seen = new Map();
  const results = [];
  const byWriter = new Map();
  for (const row of rows) {
    if (!row.body?.trim()) continue;
    const prose = row.body.replace(/^```[^\n]*\n[\s\S]*?^```.*$/gm, '')
      .replace(/^\s*>.*$/gm, '').replace(/https?:\/\/\S+/g, '').trim();
    const words = prose.toLowerCase().match(/[\p{L}\p{N}_]+/gu) || [];
    const flags = new Set();
    if (/\bas an ai (?:language )?model\b|\b(?:generated|written|drafted) (?:by|with) (?:an? )?(?:chatgpt|claude|codex|gemini|llm|ai)\b/i.test(prose))
      flags.add('Tool reference');
    if (words.length >= 100 && !/[\d/\x60]|\b(?:test|expected|observed|reproduce|function|class|line|file|command|verifier|grader)\b/i.test(prose))
      flags.add('Long text with few concrete references');
    // Workload and attribution cues for inspection, never automatic verdicts.
    if (row.kind === 'review' && row.type !== 'Bot') {
      if (prose.split(/\s+/u).length >= 1000) flags.add('Long review (1000+ words)');
      if ((prose.match(/^ *\|.*\| *$/gm) || []).length >= 10) flags.add('Extended review table');
      if (/\b(?:already (?:raised|flagged|reported)|agree with (?:the )?(?:existing|open|prior)|echoing (?:the|@))\b/i.test(prose))
        flags.add('References previous feedback');
    }
    // Only group formal reviews. A common layout or a single long report is insufficient.
    if (row.kind === 'review' && row.type !== 'Bot' && row.login && row.pr && !row.isAuthor) {
      const key = row.login.toLowerCase();
      if (!byWriter.has(key)) byWriter.set(key, {agreements:[], audits:[]});
      const writer = byWriter.get(key);
      if (/\b(?:agree with|echoing|already (?:raised|flagged|reported))\b|(?:^|\s)\+1\s/i.test(prose))
        writer.agreements.push({pr:row.pr,flags});
      if (flags.has('Long review (1000+ words)') &&
          (flags.has('Extended review table') ||
           /\b(?:unverified|did not run|not (?:run|executed|tested)|static (?:read|only|analysis))\b/i.test(prose)))
        writer.audits.push(flags);
    }
    const entry = {row,flags};
    results.push(entry);
    if (row.type === 'Bot') continue;
    for (let i=0; i+35<=words.length; i++) {
      const key = words.slice(i,i+35).join(' ');
      const prev = seen.get(key);
      if (!prev) seen.set(key,entry);
      else if (prev.row.repo !== row.repo || prev.row.pr !== row.pr) {
        flags.add('Shared passage across PRs');
        prev.flags.add('Shared passage across PRs');
        entry.match ??= prev.row.url;
        prev.match ??= row.url;
      }
    }
  }
  for (const {agreements,audits} of byWriter.values()) {
    if (new Set(agreements.map(x=>x.pr)).size >= 3)
      for (const {flags} of agreements) flags.add('Endorsements across 3+ PRs — check added evidence');
    if (audits.length >= 2)
      for (const flags of audits) flags.add('Repeated long audits — check verification burden');
  }
  return results;
}

async function feedback({github,context,core}) {
  const repo = context.repo;
  const event = context.payload;
  if (event.issue && !event.issue.pull_request) return;
  const number = event.pull_request?.number || event.issue?.number;
  const api = github.rest.pulls;
  const list = (method,params) => github.paginate(method,{...repo,per_page:100,...params});
  const prs = number ? [{number}] : await list(api.list,{state:'all'});
  const rows = [];
  for (const pr of prs) {
    const pull_number = pr.number;
    const add = (c,kind) => rows.push({pr:pull_number,body:c.body,type:c.user?.type,kind,
      login:number ? undefined : c.user?.login, isAuthor:c.user?.id != null && c.user.id === pr.user?.id});
    for (const c of await list(github.rest.issues.listComments,{issue_number:pull_number})) add(c,'conversation');
    for (const c of await list(api.listReviewComments,{pull_number})) add(c,c.in_reply_to_id?'reply':'inline');
    for (const r of await list(api.listReviews,{pull_number})) if (r.submitted_at && r.state!=='PENDING' && r.state!=='DISMISSED') add(r,'review');
  }
  const results = scan(rows);
  const counts = new Map();
  for (const e of results) for (const flag of e.flags) counts.set(flag,(counts.get(flag)||0)+1);
  const summary = ['## Feedback checks', results.length+' non-empty messages checked across '+prs.length+' PRs.',
    'Signals need human verification. They cannot establish AI authorship.',
    number ? 'Cross-PR matching runs during the daily sweep.' : 'Includes closed, draft and WIP PRs. Recurring signals count messages, not people. Check for independent evidence before acting.'];
  for (const [key,n] of counts) summary.push('- '+key+' — '+n);
  await core.summary.addRaw(summary.join('\n\n')).write();
}
module.exports={scan,feedback};
