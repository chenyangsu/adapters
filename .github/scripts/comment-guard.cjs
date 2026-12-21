'use strict';

const { createHash } = require('node:crypto');

const fields = 'id url body author { login __typename } createdAt lastEditedAt isMinimized viewerCanMinimize viewerCanUnminimize';
const query = `query($owner:String!, $name:String!, $number:Int!) {
  repository(owner:$owner, name:$name) {
    pullRequest(number:$number) {
      url state
      comments(last:100) { totalCount nodes { ${fields} } }
      reviews(last:100) { totalCount nodes { ${fields} state submittedAt commit { oid } } }
      reviewThreads(last:60) {
        totalCount nodes {
          comments(last:20) { totalCount nodes { ${fields} } }
        }
      }
    }
  }
}`;

function fingerprint(item) {
  return createHash('sha256').update(JSON.stringify([
    item.id, item.body, item.lastEditedAt, item.state, item.commit?.oid, item.isMinimized,
  ])).digest('hex').slice(0, 20);
}

function items(pr) {
  const result = [];
  function add(connection, kind) {
    for (const item of connection.nodes) {
      if (item.author?.__typename !== 'User' || item.state === 'PENDING') continue;
      result.push({ ...item, kind, time: Date.parse(item.submittedAt || item.createdAt) });
    }
  }
  add(pr.comments, 'post');
  add(pr.reviews, 'review');
  for (const thread of pr.reviewThreads.nodes) add(thread.comments, 'inline');
  return result.sort((a, b) => a.time - b.time);
}

function truncated(pr) {
  return [pr.comments, pr.reviews, pr.reviewThreads, ...pr.reviewThreads.nodes.map(t => t.comments)]
    .some(c => c.totalCount > c.nodes.length);
}

// Keep code, quotations and command invocations out of prose heuristics.
function prose(body) {
  return body.replace(/^(?: {0,3})(?:```|~~~)[^\n]*\n[\s\S]*?^(?: {0,3})(?:```|~~~).*$/gm, '')
    .split('\n').filter(line => !/^\s*(>|\/)/.test(line)).join('\n').trim();
}

// Same location is useful navigation, not proof that the two claims agree.
function locations(text) {
  const refs = new Set();
  const pattern = /([\w.-]{1,100}\.(?:py|sh|js|ts|md|json|toml|ya?ml))(?:#L|:L?| L)(\d+)(?:[-–]L?(\d+))?/gi;
  for (const [, file, start, end] of text.matchAll(pattern)) {
    const last = Math.min(Number(start) + 10, Number(end || start));
    for (let i = Number(start); Number.isSafeInteger(i) && i <= last; i++) {
      refs.add(file.toLowerCase() + ':' + i);
    }
    if (refs.size >= 300) break;
  }
  return refs;
}

function overlaps(pr, rows) {
  const index = new Map();
  const hits = [];
  const approvals = new Map();
  const bots = pr.comments.nodes.filter(x => x.author?.__typename === 'Bot' &&
    x.author.login === 'github-actions' && /^Adapter review of commit [a-f0-9]{40}/.test(x.body))
    .map(x => ({ ...x, kind: 'bot', time: Date.parse(x.createdAt), commit: { oid: x.body.slice(25, 65) } }));
  for (const row of [...rows, ...bots].sort((a, b) => a.time - b.time)) {
    if (row.isMinimized || !row.commit?.oid) continue;
    const oid = row.commit.oid;
    if (row.kind === 'review' && row.state === 'APPROVED') {
      if (!approvals.has(oid)) approvals.set(oid, new Map());
      approvals.get(oid).set(row.author.login, row);
    }
    // Preserve chronology when a late bot report follows several approved reviews.
    if (row.kind === 'bot' && approvals.get(oid)?.size >= 3) {
      const prior = [...approvals.get(oid).values()].filter(r => r.time < row.time);
      if (prior.length >= 3) {
        hits.push({ row, reason: 'bot report after 3+ approvals on this revision',
          source: prior.at(-1), at: row.time });
      }
    }
    const shared = new Map();
    for (const ref of locations(prose(row.body))) {
      const key = row.commit.oid + '/' + ref;
      const earlier = index.get(key);
      if (!earlier) index.set(key, row);
      else if (earlier.author.login !== row.author.login) {
        shared.set(earlier, (shared.get(earlier) || 0) + 1);
      }
    }
    if (row.kind !== 'review' || !shared.size) continue;
    const source = [...shared.keys()].sort((a, b) => shared.get(b) - shared.get(a))[0];
    hits.push({ row, reason: 'same revision, filename and line as earlier ' + source.kind, source, at: row.time });
  }
  return hits;
}

// Two distinct discussion links to a single sibling PR may indicate a misplaced reply.
function checkDestination(row) {
  const local = row.url.split('#')[0];
  const prefix = local.slice(0, local.lastIndexOf('/') + 1);
  const links = new Set();
  let other;
  for (const [url, pr] of row.body.matchAll(/(https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/\d+)#(?:issuecomment-|discussion_r|pullrequestreview-)\d+/g)) {
    if (!pr.startsWith(prefix)) continue;
    if (pr === local || (other && other !== pr)) return false;
    other = pr;
    links.add(url);
  }
  return links.size >= 2;
}

function analyze(pr) {
  const rows = items(pr);
  const targets = new Map(rows.map(r => [r.url, r]));
  const seen = new Map();
  const reports = new Set();
  const findings = overlaps(pr, rows);
  let previous;
  const paragraphs = new Map();
  for (const row of rows) {
    if (row.isMinimized || !row.body.trim()) continue;
    const report = row.kind === 'post' && /^\/report-review (\S+)\s+([\s\S]+)$/u.exec(row.body.trim());
    if (report) {
      const target = targets.get(report[1]);
      if (report[2].trim().length >= 12 && target && target.time <= row.time && !target.isMinimized &&
          target.author.login !== row.author.login && !reports.has(target.id)) {
        findings.push({ row: target, reason: 'reported', source: row, at: row.time });
        reports.add(target.id);
      }
      continue;
    }
    if (row.kind === 'post' && checkDestination(row)) {
      findings.push({ row, reason: 'check reply destination', at: row.time });
    }
    const text = prose(row.body);
    const quoted = row.body.split('\n').reduce((n, line) =>
      n + (/^\s*>/.test(line) ? line.length : 0), 0);
    if (quoted >= 2000 && quoted > row.body.length / 2) {
      findings.push({ row, reason: 'mostly quoted text', at: row.time });
    }
    // Version drift is a request for clarification, never a judgment about accuracy.
    const declared = /^(?:reviewed (?:sha|commit)|reviewed at|review at|head(?: sha)?)\s*:?\s+([a-f0-9]{7,40})\b/im
      .exec(text.slice(0, 600).replace(/[*_\x60]/g, ''));
    if (row.kind === 'review' && row.commit?.oid && declared &&
        !row.commit.oid.startsWith(declared[1].toLowerCase())) {
      findings.push({ row, reason: 'check reviewed revision', at: row.time });
    }
    if (text.length < 240) continue;
    // Only exact blocks are comparable. Never auto-hide a partial match.
    const blocks = text.split(/\n\s*\n/).map(s => s.trim()).filter(s => s.length >= 160);
    const repeats = blocks.filter(s => paragraphs.has(s));
    const copied = repeats.reduce((total, s) => total + s.length, 0);
    const original = seen.get(text);
    if (original) {
      findings.push({ row, reason: 'same prose', source: original, at: row.time });
    } else {
      seen.set(text, row);
      if (copied >= 600 && copied >= text.length / 2) {
        findings.push({ row, reason: 'reused paragraphs', source: paragraphs.get(repeats[0]), at: row.time });
      } else if (text.length >= 5000) {
        findings.push({ row, reason: 'long prose', at: row.time });
      }
      for (const s of blocks) if (!paragraphs.has(s)) paragraphs.set(s, row);
    }
  }
  // Only consecutive, verbatim double posts qualify. Other similarities need a human.
  for (const row of pr.comments.nodes) {
    if (previous && previous.author?.__typename === 'User' &&
        previous.author.login === row.author?.login && row.author.__typename === 'User' &&
        !previous.isMinimized && !row.isMinimized && !previous.lastEditedAt && !row.lastEditedAt &&
        row.body === previous.body && prose(row.body).length >= 240 && !row.body.trimStart().startsWith('/') &&
        Date.parse(row.createdAt) - Date.parse(previous.createdAt) <= 120_000 &&
        Date.parse(row.createdAt) > Date.parse(previous.createdAt)) {
      const match = findings.find(f => f.row.id === row.id && f.reason === 'same prose');
      if (match) {
        match.reason = 'double post';
        match.source = previous;
      }
    }
    previous = row;
  }
  return findings;
}

async function scan({ github, context, core, now = Date.now(), autoSince = '',
  moderators = '', triggeredBy }) {
  const repo = { owner: context.repo.owner, name: context.repo.repo };
  const manual = context.eventName === 'workflow_dispatch';
  const { number, url, action, token } = context.payload.inputs || {};
  const load = async n => (await github.graphql(query, { ...repo, number: n })).repository.pullRequest;
  const summary = core.summary;
  async function moderate(row, restore, reason) {
    if (restore ? !row.isMinimized || !row.viewerCanUnminimize : row.isMinimized || !row.viewerCanMinimize) {
      throw new Error('State or moderation permission changed. Inspect the comment again.');
    }
    const mutation = restore
      ? 'mutation($id:ID!){unminimizeComment(input:{subjectId:$id}){unminimizedComment{isMinimized}}}'
      : 'mutation($id:ID!,$reason:ReportedContentClassifiers!){minimizeComment(input:{subjectId:$id,classifier:$reason}){minimizedComment{isMinimized}}}';
    const result = await github.graphql(mutation, restore ? { id: row.id } : { id: row.id, reason });
    const hidden = restore ? result.unminimizeComment.unminimizedComment.isMinimized
      : result.minimizeComment.minimizedComment.isMinimized;
    if (hidden !== !restore) throw new Error('Unexpected moderation result');
    const actionLabel = restore ? 'Restored' : 'Minimized';
    core.info(actionLabel + ' · ' + reason + ' · ' + row.url);
    summary.addLink(actionLabel, row.url).addBreak();
  }
  if (manual) {
    if (context.ref !== 'refs/heads/' + context.payload.repository.default_branch ||
        !/^[1-9]\d{0,7}$/.test(number)) throw new Error('Select main and a PR number');
    const pr = await load(Number(number));
    if (url) {
      const row = items(pr).find(x => x.url === url);
      if (!row) throw new Error('No matching user comment in this PR window');
      if (action === 'inspect') {
        summary.addLink(row.isMinimized ? 'Hidden' : 'Visible', row.url)
          .addRaw(' · confirmation ' + fingerprint(row));
      } else {
        const allowed = new Set(moderators.toLowerCase().split(/[\s,]+/).filter(Boolean));
        if (![context.actor, triggeredBy].every(login => login && allowed.has(login.toLowerCase()))) {
          throw new Error('Manual moderation requires an authorized moderator.');
        }
        if (!['restore', 'DUPLICATE', 'LOW_QUALITY'].includes(action) || token !== fingerprint(row)) {
          throw new Error('Inspect the current comment and confirm its fingerprint');
        }
        await moderate(row, action === 'restore', action);
      }
      await summary.write();
      return;
    }
    if (action !== 'inspect') throw new Error('Supply one exact comment URL');
  } else if (context.eventName !== 'schedule') {
    throw new Error('Unsupported event');
  }
  const since = now - 90 * 60_000;
  const enabled = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(autoSince) &&
    Number.isFinite(Date.parse(autoSince)) && new Date(autoSince).toISOString() === autoSince.slice(0, -1) + '.000Z';
  if (autoSince && !enabled) core.warning('Invalid rollout timestamp. Audit only.');
  const numbers = manual ? [Number(number)] : (await github.rest.pulls.list({
    ...context.repo, state: 'open', sort: 'updated', direction: 'desc', per_page: 100,
  })).data.filter(p => Date.parse(p.updated_at) >= since).map(p => p.number);
  if (numbers.length === 100) core.warning('Scan reached 100 PRs. Inspect older PRs individually.');
  let count = 0;
  let hidden = 0;
  let autoPaused = false;
  const long = [];
  let inspected = 0;
  try {
    for (const n of numbers) {
      const pr = await load(n);
      inspected++;
      if (truncated(pr)) core.warning('Partial comment window on PR ' + n);
      for (const hit of analyze(pr)) {
        if (!manual && hit.at < since) continue;
        const { row, reason, source } = hit;
        count++;
        if (reason === 'long prose') {
          long.push({ n, row });
          continue;
        }
        summary.addLink('#' + n + ' ' + row.kind + ' · ' + reason, row.url);
        if (source) summary.addRaw(' · ').addLink(reason === 'reported' ? 'report' : 'earlier', source.url);
        summary.addBreak();
        if (!manual && enabled && !autoPaused && reason === 'double post' && hidden < 3 &&
            hit.at >= Math.max(Date.parse(autoSince), now - 30 * 60_000)) {
          try {
            const fresh = await load(n);
            const same = analyze(fresh).find(x => x.reason === reason && x.row.id === row.id &&
              x.source.id === source.id && fingerprint(x.row) === fingerprint(row));
            if (same && fresh.state === 'OPEN' && !truncated(fresh) && same.row.viewerCanMinimize) {
              await moderate(same.row, false, 'DUPLICATE');
              hidden++;
            }
          } catch {
            // A lost response may follow a successful write. Never retry it blindly.
            autoPaused = true;
            core.warning('Check ' + row.url + ' before retrying. Remaining scan is read-only.');
            summary.addLink('Unconfirmed moderation, verify manually', row.url).addBreak();
          }
        }
      }
    }
    if (long.length) {
      summary.addRaw('<details><summary>Reading load only (' + long.length + ')</summary>');
      for (const { n, row } of long) {
        summary.addLink('#' + n + ' ' + row.kind + ' · ' + row.body.length + ' characters', row.url).addBreak();
      }
      summary.addRaw('</details>');
    }
  } finally {
    summary.addRaw(inspected + ' PRs inspected · ' + count + ' signals · ' + hidden + ' minimized');
    await summary.write();
  }
}

module.exports = { analyze, fingerprint, scan, query };
