'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { analyze, fingerprint, scan } = require('./comment-guard.cjs');

const now = Date.parse('2026-12-19T19:05:00Z');
const autoSince = '2026-12-19T19:00:00Z';
const text = 'Check the saved run again. '.repeat(30);
function comment(id, extra = {}) {
  return {
    id, url: 'https://github.com/x/adapters/pull/1#issuecomment-' + id,
    body: text, author: { login: 'writer', __typename: 'User' },
    isMinimized: false, viewerCanMinimize: true, viewerCanUnminimize: true,
    createdAt: new Date(Date.parse(autoSince) + id * 1000).toISOString(), ...extra,
  };
}
const list = nodes => ({ nodes, totalCount: nodes.length });
function pr(posts = [comment(1), comment(2)], reviews = [], inline = []) {
  return { state: 'OPEN', comments: list(posts), reviews: list(reviews),
    reviewThreads: list([{ comments: list(inline) }]) };
}

function harness(data, inputs, since = autoSince) {
  const writes = [];
  const log = [];
  const warnings = [];
  const github = {
    rest: { pulls: { list: async () => ({ data: [{ number: 1, updated_at: autoSince }] }) } },
    graphql: async (query, args) => {
      if (query.startsWith('query')) return { repository: { pullRequest: data.shift() } };
      writes.push(args);
      return { minimizeComment: { minimizedComment: { isMinimized: true } },
        unminimizeComment: { unminimizedComment: { isMinimized: false } } };
    },
  };
  const summary = { addLink() { return this; }, addRaw() { return this; },
    addBreak() { return this; }, async write() { log.push("summary"); } };
  const context = { actor: 'owner', repo: { owner: 'x', repo: 'adapters' }, ref: 'refs/heads/main',
    eventName: inputs ? 'workflow_dispatch' : 'schedule',
    payload: { inputs, repository: { default_branch: 'main' } } };
  return { github, warnings, log, writes, run: (moderators = 'owner', triggeredBy = 'owner', options = {}) =>
    scan({ github, context, core: { summary, warning(message) { warnings.push(message); }, info(message) { log.push(message); } }, now, autoSince: since, moderators, triggeredBy, ...options }) };
}

test('a genuine double post is audited by default and only the later copy is eligible', async () => {
  for (const since of ['', 'invalid', '2026-12-19T19:04:00Z']) {
    const h = harness([pr()], null, since);
    await h.run();
    assert.deepEqual(h.writes, []);
  }
  const h = harness([pr(), pr()]);
  await h.run();
  assert.deepEqual(h.writes, [{ id: 2, reason: 'DUPLICATE' }]);
});

test('never automatically moderate different people, bots, edits, delayed copies or decisions', () => {
  for (const extra of [{ author: { login: 'other', __typename: 'User' } }, { author: null },
    { author: { login: 'writer', __typename: 'Bot' } }, { lastEditedAt: autoSince },
    { createdAt: new Date(now + 31 * 60_000).toISOString() }, { isMinimized: true }]) {
    assert.ok(!analyze(pr([comment(1), comment(2, extra)])).some(x => x.reason === 'double post'));
  }
  const reviews = [comment(3, { state: 'APPROVED' }), comment(4, { state: 'CHANGES_REQUESTED' })];
  const hits = analyze(pr([comment(1)], reviews, [comment(5)]));
  assert.deepEqual(hits.map(x => x.reason), ['same prose', 'same prose', 'same prose']);
});

test('long or repeated prose is advisory, quotes and fenced logs do not count', () => {
  const long = 'e'.repeat(6000);
  const post = body => analyze(pr([comment(1, { body })]));
  assert.equal(post(long)[0].reason, 'long prose');
  assert.equal(post('> ' + long + '\n~~~\n' + long + '\n~~~')[0].reason, 'quote needs permalink');
  const hits = analyze(pr([comment(1), comment(2, { body: text + '\n\nA new thought.' })]));
  assert.equal(hits[0].reason, 'reused paragraphs');
});

test('reports need a local permalink and a reason, and are deduplicated per target', async () => {
  const target = comment(1);
  const report = (id, url) => comment(id, { author: { login: 'reader', __typename: 'User' },
    body: '/report-review ' + url + ' repeats previous comment' });
  const p = pr([target, report(2, 'https://example.org'), report(3, target.url), report(4, target.url)]);
  assert.deepEqual(analyze(p).map(x => x.reason), ['reported']);
  const h = harness([p]);
  await h.run();
  assert.deepEqual(h.writes, []);
});

test('recheck omissions, edits, permissions and closed PRs fail safe', async () => {
  const partial = pr();
  partial.comments.totalCount++;
  for (const fresh of [partial, { ...pr(), state: 'CLOSED' }, pr([comment(1)]),
    pr([comment(1), comment(2, { body: text + 'edited' })]),
    pr([comment(1), comment(2, { viewerCanMinimize: false })])]) {
    const h = harness([pr(), fresh]);
    await h.run();
    assert.deepEqual(h.writes, []);
  }
});

test('manual actions use exact URLs and reject stale content, then allow restoration', async () => {
  const row = comment(1);
  const input = { url: row.url, action: 'LOW_QUALITY', number: '1', token: fingerprint(row) };
  for (const args of [{ ...input, url: row.url + '9' }, { ...input, token: '' }, { ...input, action: 'delete' }]) {
    await assert.rejects(harness([pr()], args).run());
  }
  await assert.rejects(harness([pr([{ ...row, body: 'rewritten' }])], input).run());
  const h = harness([pr()], input);
  await h.run();
  assert.deepEqual(h.writes, [{ id: 1, reason: 'LOW_QUALITY' }]);
  const hidden = { ...row, isMinimized: true };
  const undo = harness([pr([hidden])], { ...input, action: 'restore', token: fingerprint(hidden) });
  await undo.run();
  assert.deepEqual(undo.writes, [{ id: 1 }]);
});

test('a declared review revision is compared with its own commit, not today’s head', () => {
  const review = comment(3, { body: 'Reviewed SHA: abcdef0', commit: { oid: 'bcdef01' } });
  assert.equal(analyze(pr([], [review]))[0].reason, 'check reviewed revision');
  review.commit.oid = 'abcdef012';
  assert.deepEqual(analyze(pr([], [review])), []);
});

test('a run can hide at most three copies even across a burst', async () => {
  const many = pr(Array.from({ length: 9 }, (_, i) => comment(i + 1)));
  const h = harness([many, many, many, many]);
  await h.run();
  assert.equal(h.writes.length, 3);
});

test('link overlapping source ranges only on the same revision and across people', () => {
  const commit = { oid: 'f'.repeat(40) };
  const earlier = comment(1, { body: 'See src/grade.py:7-11', commit });
  const second = comment(2, { author: { login: 'other', __typename: 'User' },
    body: 'Checked grade.py#L10-L13', commit });
  const later = comment(3, { ...second, commit: { oid: 'a'.repeat(40) } });
  const hits = analyze(pr([], [earlier, second, later]));
  assert.equal(hits.length, 1);
  assert.equal(hits[0].source.id, 1);
  assert.equal(hits[0].reason, 'same revision, filename and line as earlier review');
});

test('automated review is a read-only reference even when ranges overlap', () => {
  const oid = 'b'.repeat(40);
  const bot = comment(1, { author: { login: 'github-actions', __typename: 'Bot' },
    body: 'Adapter review of commit ' + oid + '\nREADME.md:38' });
  const row = comment(2, { body: 'README.md L38', commit: { oid } });
  assert.equal(analyze(pr([bot], [row]))[0].reason, 'same revision, filename and line as earlier bot');
});

test('an extensive quotation suggests a permalink but cannot trigger a moderation action', async () => {
  const body = '> ' + 'prior report '.repeat(300) + '\nNew evidence in the fix.';
  const data = pr([comment(1, { body }), comment(2, { body })]);
  assert.deepEqual(analyze(data).map(x => x.reason), ['quote needs permalink', 'quote needs permalink']);
  const h = harness([data]);
  await h.run();
  assert.deepEqual(h.writes, []);
});

test('a possible misplaced reply links two distinct discussions on one other PR', async () => {
  const here = comment(1).url;
  const other = here.replace('/pull/1', '/pull/99');
  const second = other.replace('issuecomment-1', 'discussion_r2');
  const make = (...urls) => pr([comment(1, { body: urls.join(' ') })]);
  const candidate = make(other, second);
  assert.deepEqual(analyze(candidate).map(x => x.reason), ['check reply destination']);
  for (const data of [make(other, other), make(other, second, here),
    make(other, second.replace('/99', '/98')), make(other, second.replace('/x/', '/y/'))]) {
    assert.deepEqual(analyze(data), []);
  }
  const h = harness([candidate]);
  await h.run();
  assert.deepEqual(h.writes, []);
});

test('manual writes require an opted-in moderator on the original run and any rerun', async () => {
  const row = comment(1);
  const input = { url: row.url, action: 'DUPLICATE', number: '1', token: fingerprint(row) };
  for (const users of [['', 'owner'], ['other', 'other'], ['Owner, someone', 'other']]) {
    const h = harness([pr()], input);
    await assert.rejects(h.run(...users), /authorized moderator/);
    assert.deepEqual(h.writes, []);
  }
  const h = harness([pr()], input);
  await h.run('Owner, other', 'other');
  assert.deepEqual(h.writes, [{ id: 1, reason: 'DUPLICATE' }]);
});

test('retain the audit record if a later lookup fails', async () => {
  const data = pr([comment(1), comment(2), comment(3)]);
  const h = harness([data, data, null]);
  await h.run();
  assert.equal(h.warnings.length, 1);
  assert.deepEqual(h.writes, [{ id: 2, reason: 'DUPLICATE' }]);
  assert.deepEqual(h.log, ['Minimized · DUPLICATE · ' + comment(2).url, 'summary']);
});

test('later bot reports give context without blaming earlier reviewers', () => {
  const oid = 'b'.repeat(40);
  const bot = comment(4, { author: { login: 'github-actions', __typename: 'Bot' },
    body: 'Adapter review of commit ' + oid });
  const reviews = [1, 2, 3].map(id => comment(id, { body: '', state: 'APPROVED',
    author: { login: 'r' + id, __typename: 'User' }, commit: { oid } }));
  const hits = analyze(pr([bot], reviews));
  assert.deepEqual(hits.map(x => x.reason), ['bot report after 3+ approvals on this revision']);
  assert.equal(hits[0].source.id, 3);
  for (const extra of [{ author: reviews[0].author }, { state: 'COMMENTED' },
    { commit: { oid: 'other' } }, { submittedAt: bot.createdAt }]) {
    assert.deepEqual(analyze(pr([bot], [...reviews.slice(0, 2), { ...reviews[2], ...extra }])), []);
  }
});

test('a multiline report reaches the queue but never triggers a write', async () => {
  const target = comment(1);
  const report = comment(2, { author: { login: 'reader', __typename: 'User' },
    body: '/report-review ' + target.url + '\nRechecked the revision.\nThe fixture has changed.' });
  const data = pr([target, report]);
  assert.deepEqual(analyze(data).map(x => x.reason), ['reported']);
  const h = harness([data]);
  await h.run();
  assert.deepEqual(h.writes, []);
});

test('a rejected mutation pauses automatic writes but the next PR is still scanned', async () => {
  const data = [pr(), pr(), pr()];
  const h = harness(data);
  h.github.rest.pulls.list = async () => ({ data: [1, 2].map(number => ({ number, updated_at: autoSince })) });
  const request = h.github.graphql;
  h.github.graphql = async (...args) => {
    const result = await request(...args);
    if (result.minimizeComment) result.minimizeComment.minimizedComment.isMinimized = false;
    return result;
  };
  await h.run();
  assert.equal(data.length, 0);
  assert.equal(h.writes.length, 1);
  assert.match(h.warnings[0], /read-only/);
  assert.deepEqual(h.log, ['summary']);
});

test('enabled automation preserves overlapping reviews, repeated evidence, SHA drift and quotes', async () => {
  const oid = 'b'.repeat(40);
  const bot = comment(1, { author: { login: 'github-actions', __typename: 'Bot' },
    body: 'Adapter review of commit ' + oid + '\ncache.py:44' });
  const reviews = [2, 3, 4].map(id => comment(id, { commit: { oid },
    author: { login: 'r' + id, __typename: 'User' },
    body: 'Reviewed SHA: abcdef0\ncache.py:44 isolation.py:7\n\n' + text + '\n\nTrial ' + id }));
  const quote = comment(5, { body: '> ' + 'quoted '.repeat(400) + '\nNew result.' });
  const data = pr([bot, quote], reviews);
  const reasons = analyze(data).map(x => x.reason);
  for (const reason of ['same revision, filename and line as earlier bot',
    'reused paragraphs', 'check reviewed revision', 'quote needs permalink']) {
    assert.ok(reasons.includes(reason));
  }
  assert.equal(analyze(pr([], reviews)).filter(x => x.reason.endsWith('earlier review')).length, 2);
  for (const sample of [data, pr([], reviews)]) {
    const h = harness([sample]);
    await h.run();
    assert.deepEqual(h.writes, []);
  }
});

test('third nonempty quote line requires a permalink outside the quoted material', () => {
  const check = body => analyze(pr([comment(1, { body })])).map(x => x.reason);
  const two = '> first\r\n>\r\n>> second\n~~~\n> fenced example\n~~~';
  const three = two + '\n> third';
  assert.deepEqual(check(two), []);
  assert.deepEqual(check(three + ' ' + comment(2).url), ['quote needs permalink']);
  assert.deepEqual(check(three + '\n' + comment(2).url), ['shorten linked quote']);
  assert.deepEqual(check('x'.repeat(2999)), []);
  assert.deepEqual(check('x'.repeat(3000)), ['long prose']);
});

test('a long verbatim repost after two minutes needs no model calls', async () => {
  const data = pr([comment(1), comment(2, { createdAt: new Date(now - 1000).toISOString() })]);
  const h = harness([data, data]);
  let calls = 0;
  const ask = async () => { calls++; };
  await h.run('owner', 'owner', { now: now + 30 * 60_000 - 1000, cascade: { screen: ask, ask } });
  assert.equal(calls, 0);
  assert.deepEqual(h.writes, [{ id: 2, reason: 'DUPLICATE' }]);
});

const sha = 'a'.repeat(40);
const start = '2026-12-19T18:30:00Z';
const original = ['On recovery pending jobs are lost.', 'Reading the partial result can break parsing.'];
const rewrite = ['Restart skips outstanding work.', 'Consumers can observe incomplete JSON.'];

function review(id, paragraphs) {
  const submittedAt = new Date(Date.parse(start) + id * 300_000).toISOString();
  return comment(id, {
    submittedAt, createdAt: submittedAt, state: 'COMMENTED', comments: list([]), commit: { oid: sha },
    author: { login: 'r' + id, __typename: 'User' },
    url: 'https://github.com/x/adapters/pull/1#pullrequestreview-' + id,
    body: paragraphs.map((s, i) => s + ' Details ' + (i ? 'on readers. ' : 'on workers. ').repeat(26)).join('\n\n'),
  });
}

test('different wording can fold only with two consistent mappings and fresh GitHub evidence', async () => {
  const vote = { verdict: 'duplicate', confidence: 0.93, prior: 0, whole: true, code: -1,
    quote: rewrite[0], quote2: rewrite[1], evidence: original[0], evidence2: original[1] };
  const screen = async () => vote;
  for (const mode of ['enable', 'off', 'manual', 'author', 'low', 'partial claim', 'fallback', 'invalid',
    'late', 'partial', 'edit', 'new commit', 'new reply', 'permission', 'hidden', 'closed', 'same writer',
    'vote', 'threads', 'wrong pair', 'same point', 'new test', 'stale sha']) {
    const before = { ...pr([], [review(1, original), review(2, rewrite)]),
      author: { login: 'author' }, headRefOid: sha };
    const target = before.reviews.nodes[1];
    if (mode === 'author') before.author.login = 'r2';
    if (mode === 'same writer') target.author.login = 'r1';
    if (mode === 'vote') target.state = 'APPROVED';
    if (mode === 'threads') target.comments.totalCount = 1;
    if (mode === 'stale sha') before.headRefOid = 'b'.repeat(40);
    const after = structuredClone(before);
    if (mode === 'partial') after.reviews.totalCount = 3;
    if (mode === 'edit') after.reviews.nodes[0].body += ' correction';
    if (mode === 'new commit') after.headRefOid = 'b'.repeat(40);
    if (mode === 'new reply') after.comments = list([comment(3)]);
    if (mode === 'permission') after.reviews.nodes[1].viewerCanMinimize = false;
    if (mode === 'hidden') after.reviews.nodes[0].isMinimized = true;
    if (mode === 'closed') after.state = 'CLOSED';
    const answer = { ...vote };
    if (mode === 'low') answer.confidence = 0.89;
    if (mode === 'partial claim') answer.whole = false;
    if (mode === 'wrong pair') [answer.evidence, answer.evidence2] = [answer.evidence2, answer.evidence];
    if (mode === 'same point') answer.quote2 = answer.quote;
    if (mode === 'invalid') answer.quote = 'invented evidence';
    if (mode === 'new test') Object.assign(answer, { verdict: 'mixed', whole: false, quote2: '', evidence2: '' });
    const options = {
      now: Date.parse(start) + 43 * 60_000,
      modelSince: mode === 'off' ? '' : mode === 'late' ? autoSince : start,
      cascade: { screen: mode === 'fallback' ? undefined : screen, ask: async () => answer },
    };
    const h = harness([before, after], mode === 'manual' ?
      { number: '1', action: 'inspect', semantic: 'true' } : null, '');
    await h.run('owner', 'owner', options);
    assert.deepEqual(h.writes, mode === 'enable' ? [{ id: 2, reason: 'DUPLICATE' }] : [], mode);
  }
});

test('an incorrect literal claim needs independent votes and the exact source line', async () => {
  const evidence = 'MAX_RETRIES = 3';
  const quote = 'MAX_RETRIES is set to 7.';
  const vote = { verdict: 'false_claim', confidence: 0.95, prior: -1, whole: true,
    code: 0, quote, quote2: '', evidence, evidence2: '' };
  for (const mode of ['enable', 'unavailable', 'wrong SHA', 'partial line', 'same value', 'opinion',
    'different topic', 'new check', 'reply', 'outdated', 'conflict']) {
    const row = comment(1, { createdAt: new Date(Date.parse(start) + 60_000).toISOString(),
      originalCommit: { oid: sha }, path: 'src/demo/config.py', originalLine: 1, outdated: false, body: quote });
    if (mode === 'reply') row.replyTo = { id: 42 };
    if (mode === 'outdated') row.outdated = true;
    if (mode === 'new check') row.body += '\nI also found a rounding problem.';
    if (mode === 'wrong SHA') row.originalCommit.oid = 'c'.repeat(40);
    const data = { ...pr([], [], [row]), author: { login: 'author' }, headRefOid: sha };
    const h = harness([data, data], null, '');
    const graphql = h.github.graphql;
    let codeCalls = 0;
    h.github.graphql = async (q, args) => {
      if (!q.includes('... on Blob')) return graphql(q, args);
      codeCalls++;
      for (const [, key] of q.matchAll(/\$(\w+):String!/g)) {
        if (!args[key]) throw Error('Missing query variable ' + key);
      }
      if (mode === 'unavailable') throw Error('no file');
      const text = mode === 'partial line' ? evidence + '0' : mode === 'different topic' ?
        'MIN_RETRIES = 3' : mode === 'same value' ? 'MAX_RETRIES = 7' : evidence;
      return { repository: { object: { isTruncated: false, isBinary: false, text } } };
    };
    const answer = { ...vote };
    if (mode === 'opinion') Object.assign(answer, { verdict: 'judgment', code: -1, evidence: '' });
    if (mode === 'conflict') Object.assign(answer, { verdict: 'conflict', code: -1, evidence: '' });
    await h.run('owner', 'owner', { modelSince: start, now: Date.parse(start) + 43 * 60_000,
      cascade: { screen: async () => vote, ask: async () => answer } });
    assert.equal(codeCalls, 1);
    assert.deepEqual(h.writes, mode === 'enable' ? [{ id: 1, reason: 'LOW_QUALITY' }] : [], mode);
  }
});

test('only a standalone blanket inference with two high-confidence votes qualifies', async () => {
  const claim = 'One mocked run proves that all 800 real tasks will pass.';
  const vote = { verdict: 'judgment', confidence: 0.95, prior: -1, whole: true, code: -1,
    quote: claim, quote2: '', evidence: '', evidence2: '' };
  for (const mode of ['enable', 'partial', 'low', 'context', 'correction', 'invalid rollout']) {
    const row = { ...review(1, []), body: claim };
    if (mode === 'context') row.body += ' I also reproduced the stuck job.';
    if (mode === 'correction') row.body = 'This reasoning is wrong. ' + claim;
    const data = { ...pr([], [row]), author: { login: 'author' }, headRefOid: sha };
    const answer = { ...vote, whole: mode !== 'partial', confidence: mode === 'low' ? 0.94 : 0.95 };
    const h = harness([data, data], null, '');
    await h.run('owner', 'owner', { modelSince: mode === 'invalid rollout' ? '' : start,
      now: Date.parse(start) + 43 * 60_000, cascade: { screen: async () => vote, ask: async () => answer } });
    assert.deepEqual(h.writes, mode === 'enable' ? [{ id: 1, reason: 'LOW_QUALITY' }] : [], mode);
  }
});
