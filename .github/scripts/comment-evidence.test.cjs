'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { citations, sourceReader } = require('./comment-evidence.cjs');
const { candidates, validate } = require('./comment-cascade.cjs');
const { prose } = require('./comment-guard.cjs');

const sha = 'a'.repeat(40);
const row = { url: 'https://github.com/example/adapters/pull/4#pullrequestreview-5',
  kind: 'review', commit: { oid: sha }, author: { login: 'user' }, time: 3 };
const link = 'https://github.com/example/adapters/blob/' + sha + '/src/demo/check.py#L12';

test('use only reviewed source, never a URL-controlled host, path traversal or a quoted link', () => {
  for (const body of ['> ' + link, link.replace(sha, 'b'.repeat(40)), link.replace('example/', 'other/'),
    link.replace('src/demo/', 'src/../'), link.replace('src/', 'private/'), link.replace('demo', '.secret')]) {
    assert.deepEqual(citations({ ...row, body }), []);
  }
  const hits = citations({ ...row, body: [link, link, link.replace('L12', 'L13'),
    link.replace('check.py', 'run.py'), link.replace('check.py', 'other.py')].join('\n') });
  assert.deepEqual(hits.map(h => h.path), ['src/demo/check.py', 'src/demo/run.py']);
});

test('source reads share a commit cache and include the actual cited line', async () => {
  let calls = 0;
  const read = sourceReader({ graphql: async (_, args) => {
    calls++;
    assert.equal(args.name, 'adapters');
    assert.equal(args.expression, sha + ':src/demo/check.py');
    const text = Array.from({ length: 70 }, (_, i) => 'value = ' + (i + 1)).join('\n');
    return { repository: { object: { text, isBinary: false, isTruncated: false } } };
  } }, { owner: 'example', name: 'adapters' });
  const [a, b] = await read({ ...row, body: link + ' ' + link.replace('L12', 'L50') });
  assert.equal(calls, 1);
  assert.equal(a.start, 1);
  assert.equal(b.start, 38);
  assert.equal(b.text.split('\n')[12], 'value = 50');
  assert.deepEqual(await read({ ...row, body: link.replace('L12', 'L80') }), []);
});

test('a review or another revision cannot substitute for code evidence', () => {
  const quote = 'MAX_RETRIES is set to 7.';
  const evidence = 'MAX_RETRIES = 3';
  const vote = { verdict: 'false_claim', confidence: 1, whole: true, quote, evidence,
    code: 0, prior: -1, quote2: '', evidence2: '' };
  const data = { target: { text: quote, sha }, prior: [{ text: evidence }], code: [] };
  assert.throws(() => validate(vote, data));
  assert.throws(() => validate({ ...vote, code: -1, prior: 0 }, data));
  data.code.push({ sha: 'other', text: evidence });
  assert.throws(() => validate(vote, data));
});

test('a broad conclusion from limited checks can be escalated without another comment', () => {
  const body = 'I checked one task locally. That proves parity for all 100 examples.';
  const [item] = candidates({}, 4, [{ ...row, body }], [], prose, 0, 5);
  assert.deepEqual(item.reasons, ['scope claim']);
});
