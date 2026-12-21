'use strict';

const { candidates, triage, sonnet, luna, contextFor, WINDOW } = require('./comment-cascade.cjs');
const { sourceReader } = require('./comment-evidence.cjs');
const { createHash } = require('node:crypto');

const fields = 'id url body author { login __typename } createdAt lastEditedAt isMinimized viewerCanMinimize viewerCanUnminimize';
const query = `query($owner:String!, $name:String!, $number:Int!) {
  repository(owner:$owner, name:$name) {
    pullRequest(number:$number) {
      url state headRefOid author { login }
      comments(last:100) { totalCount nodes { ${fields} } }
      reviews(last:100) { totalCount nodes { ${fields} state submittedAt commit { oid } comments(first:1) { totalCount } } }
      reviewThreads(last:60) {
        totalCount nodes {
          comments(last:20) { totalCount nodes { ${fields} originalCommit { oid } path originalLine outdated replyTo { id } } }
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
  function add(connection, kind, thread) {
    for (const item of connection.nodes) {
      if (item.author?.__typename !== 'User' || item.state === 'PENDING') continue;
      const details = kind === 'inline' ? { commit: item.originalCommit, threadSize: connection.totalCount } : {};
      result.push({ ...item, ...details, kind, thread, time: Date.parse(item.submittedAt || item.createdAt) });
    }
  }
  add(pr.comments, 'post');
  add(pr.reviews, 'review');
  for (const thread of pr.reviewThreads.nodes) add(thread.comments, 'inline', thread.comments.nodes[0]?.id);
  return result.sort((a, b) => a.time - b.time);
}

function truncated(pr) {
  return [pr.comments, pr.reviews, pr.reviewThreads, ...pr.reviewThreads.nodes.map(t => t.comments)]
    .some(c => c.totalCount > c.nodes.length);
}

// Keep code, quotations and command invocations out of prose heuristics.
function withoutFences(body) {
  return body.replace(/^(?: {0,3})(?:```|~~~)[^\n]*\n[\s\S]*?^(?: {0,3})(?:```|~~~).*$/gm, '')
    .trimEnd();
}

function prose(body) {
  return withoutFences(body).split('\n').filter(line => !/^\s*(>|\/)/.test(line)).join('\n').trim();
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

function botReports(pr) {
  return pr.comments.nodes.filter(x => x.author?.__typename === 'Bot' &&
    x.author.login === 'github-actions' && /^Adapter review of commit [a-f0-9]{40}/.test(x.body))
    .map(x => ({ ...x, kind: 'bot', time: Date.parse(x.createdAt), commit: { oid: x.body.slice(25, 65) } }));
}

function overlaps(pr, rows) {
  const index = new Map();
  const hits = [];
  const approvals = new Map();
  for (const row of [...rows, ...botReports(pr)].sort((a, b) => a.time - b.time)) {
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

function isStyleSignal(reason) {
  return ['long prose', 'quote needs permalink', 'shorten linked quote'].includes(reason);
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
    const lines = withoutFences(row.body).split('\n');
    const quotes = lines.filter(line => /^\s*>/.test(line) && line.replace(/^[>\s]+/, ''));
    if (quotes.length > 2 || quotes.join('\n').length >= 2000) {
      const link = /https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/(?:pull|issues)\/\d+#(?:issuecomment-|discussion_r|pullrequestreview-)\d+\b/;
      const linked = lines.some(line => !/^\s*>/.test(line) && link.test(line));
      findings.push({ row, reason: linked ? 'shorten linked quote' : 'quote needs permalink', at: row.time });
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
      } else if (text.length >= 3000) {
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
        Date.parse(row.createdAt) - Date.parse(previous.createdAt) <= (prose(row.body).length >= 600 ? WINDOW : 120_000) &&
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

function rollout(value) {
  const time = Date.parse(value);
  return Number.isFinite(time) && new Date(time).toISOString() === value?.replace(/Z$/, '.000Z') ? time : Infinity;
}

function referencesHead(row, head) {
  if (row.commit?.oid) return row.commit.oid === head;
  // Conversation posts have no review commit. Require an explicit, unambiguous head reference.
  const ids = prose(row.body).match(/\b[a-f0-9]{7,40}\b/gi) || [];
  return ids.length > 0 && ids.every(id => head.startsWith(id.toLowerCase()));
}

function overlapsText(text, left, right) {
  const a = text.indexOf(left);
  const b = text.indexOf(right);
  return a >= 0 && b >= 0 && Math.min(a + left.length, b + right.length) - Math.max(a, b) >= 12;
}

// Two models pointing at the same line is insufficient. Check the actual named constant too.
function literalError(body, clip, first, second) {
  const line = clip.text.split('\n')[clip.line - clip.start]?.trim();
  if (!line || !first.evidence.includes(line) || !second.evidence.includes(line)) return false;
  const binding = /^(?:(?:export|const|let|var)\s+)?([A-Za-z_]\w{2,})\s*=\s*(true|false|0|[1-9]\d*)\s*;?$/i.exec(line);
  if (!binding) return false;
  const claim = body.replace(/https:\/\/github\.com\/[^\s)]+/g, '').replaceAll('`', '').trim();
  const match = /^([A-Za-z_]\w{2,})\s*(?:=|is set to|defaults to|is)\s*(true|false|0|[1-9]\d*)[.!]?$/i.exec(claim);
  return match?.[1] === binding[1] && match[2].toLowerCase() !== binding[2].toLowerCase();
}

function semanticAction(entry, first, second, data) {
  const { row, refs, reasons, head } = entry;
  if (!first?.whole || !second?.whole || first.verdict !== second.verdict ||
      !head || entry.authorReply || row.lastEditedAt || data.target.partial || data.prior.some(p => p.partial) ||
      !referencesHead(row, head) || reasons.some(r => ['reported', 'check reviewed revision',
        'check reply destination', 'quote needs permalink', 'shorten linked quote'].includes(r))) return;
  if (row.kind === 'review' && (row.state !== 'COMMENTED' || row.comments?.totalCount !== 0)) return;
  if (row.kind === 'inline' && (row.outdated !== false || row.replyTo || row.threadSize !== 1)) return;
  if (first.verdict === 'judgment') {
    // Only a standalone implication from one simulated case to every real case.
    // Keep reports of actual runs, questions, qualifications and mixed contributions.
    if (!reasons.includes('scope claim') || first.confidence < 0.95 || second.confidence < 0.95 ||
        !overlapsText(row.body, first.quote, second.quote)) return;
    const blanket = /^(?:a single|one) (?:mocked|stubbed) (?:task|case|test|run) (?:proves|guarantees|confirms|establishes) (?:that )?all (?:[2-9]\d*|1\d+)?\s*(?:real |live )?(?:tasks|cases|tests) (?:pass|will pass|are equivalent)[.!]?$/i;
    if (blanket.test(row.body.trim())) return 'LOW_QUALITY';
    return;
  }
  if (first.verdict === 'false_claim') {
    const clip = data.code[first.code];
    if (first.confidence < 0.95 || second.confidence < 0.95 || first.code !== second.code ||
        clip?.sha !== head || !overlapsText(row.body, first.quote, second.quote) ||
        !overlapsText(clip.text, first.evidence, second.evidence)) return;
    if (literalError(row.body, clip, first, second)) return 'LOW_QUALITY';
    return;
  }
  if (first.verdict !== 'duplicate' || first.confidence < 0.90 || second.confidence < 0.90 ||
      first.prior !== second.prior || prose(row.body).length < 600 || row.kind === 'inline') return;
  const source = refs[first.prior];
  if (!source || source.lastEditedAt || source.author.login === row.author.login ||
      source.kind === 'bot' || source.time >= row.time || !referencesHead(source, head)) return;
  // One model can cite the symptom and the other the fix in the same paragraph.
  // Match two distinct target/source paragraphs, independent of order.
  function passages(text, quote) {
    const parts = text.split(/\n\s*\n/);
    const i = parts.findIndex(p => p.includes(quote));
    if (i < 0 || parts[i].length > 1500 || parts.some((p, j) => j !== i && p.includes(quote))) return -1;
    return i;
  }
  function anchors(v) {
    const a = passages(row.body, v.quote);
    const b = passages(row.body, v.quote2);
    const c = passages(source.body, v.evidence);
    const d = passages(source.body, v.evidence2);
    if (Math.min(a, b, c, d) < 0 || a === b || c === d) return;
    return [a + '/' + c, b + '/' + d].sort().join(',');
  }
  const matches = anchors(first);
  if (matches && matches === anchors(second)) return 'DUPLICATE';
}

async function scan({ github, context, core, now = Date.now(), autoSince = '',
  moderators = '', triggeredBy, cascade, modelSince = '' }) {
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
    if (url) {
      const pr = await load(Number(number));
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
  const enabled = Number.isFinite(rollout(autoSince));
  const modelStart = rollout(modelSince);
  if (autoSince && !enabled) core.warning('Invalid double post rollout. Double post folding disabled.');
  if (modelSince && !Number.isFinite(modelStart)) core.warning('Invalid model rollout. Model folding disabled.');
  const numbers = manual ? [Number(number)] : (await github.rest.pulls.list({
    ...context.repo, state: 'open', sort: 'updated', direction: 'desc', per_page: 100,
  })).data.filter(p => Date.parse(p.updated_at) >= since).map(p => p.number);
  if (numbers.length === 100) core.warning('Scan reached 100 PRs. Inspect older PRs individually.');
  const queue = [];
  let ruleOnly = 0;
  const until = manual ? now + 1 : Math.floor(now / WINDOW) * WINDOW;
  const useModel = cascade && (!manual || context.payload.inputs.semantic === 'true');
  let count = 0;
  let hidden = 0;
  let autoPaused = false;
  const long = [];
  let inspected = 0;
  try {
    for (const n of numbers) {
      const pr = await load(n);
      inspected++;
      const findings = analyze(pr);
      if (truncated(pr)) core.warning('Partial comment window on PR ' + n);
      else if (useModel && pr.state === 'OPEN') {
        const pending = candidates(pr, n, items(pr), findings, prose, manual ? 0 : until - WINDOW,
          until, botReports(pr));
        for (const entry of pending) {
          if (cascade.overlapOnly && entry.reasons.every(isStyleSignal)) ruleOnly++;
          else queue.push({ ...entry, head: pr.headRefOid });
        }
      }
      for (const hit of findings) {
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
    if (ruleOnly) summary.addRaw('Style only · skipped model for ' + ruleOnly + ' comments').addBreak();
    if (queue.length) {
      const screen = cascade.screen || (cascade.openaiKey && luna(cascade));
      const review = cascade.ask || (cascade.key && sonnet(cascade));
      if (!review) {
        core.warning('Sonnet key unavailable. Only rule checks ran.');
      } else {
        if (!screen) core.warning('Luna key unavailable. Limited Sonnet audit only.');
        summary.addBreak().addRaw('Semantic review').addBreak();
        const readCode = sourceReader(github, repo);
        await triage(queue, { screen, review, readCode }, core, async (entry, first, second, data) => {
          const reason = semanticAction(entry, first, second, data);
          if (!reason) return;
          const { row, number: n } = entry;
          summary.addLink('Folding candidate · ' + reason, row.url).addBreak();
          if (manual || autoPaused || hidden >= 3 || row.time < Math.max(modelStart, now - 2 * WINDOW)) return;
          try {
            const fresh = await load(n);
            if (truncated(fresh) || fresh.state !== 'OPEN' || fresh.headRefOid !== entry.head ||
                !fresh.author?.login || fresh.author.login === row.author.login) return;
            const rows = items(fresh);
            if (rows.some(r => r.time >= row.time && r.id !== row.id)) return;
            const check = candidates(fresh, n, rows, analyze(fresh), prose, row.time, now + 1, botReports(fresh))
              .find(e => e.row.id === row.id);
            if (!check || !check.row.viewerCanMinimize || fingerprint(check.row) !== fingerprint(row) ||
                check.row.author.login !== row.author.login ||
                check.refs.some((r, i) => r.id !== entry.refs[i]?.id)) return;
            check.head = fresh.headRefOid;
            // Code excerpts are keyed by immutable commit and path.
            const current = contextFor(check, await readCode(check.row));
            if (JSON.stringify(current) !== JSON.stringify(data) ||
                semanticAction(check, first, second, current) !== reason) return;
            await moderate(check.row, false, reason);
            hidden++;
          } catch {
            autoPaused = true;
            core.warning('Verify moderation on ' + row.url + '. Remaining scan is read-only.');
          }
        });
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

module.exports = { semanticAction, analyze, fingerprint, scan, query, items, prose };
