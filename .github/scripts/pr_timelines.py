"""Generate metadata for V2 adapter PR timelines. Never publish review text or code."""
import json, subprocess, time, re, pathlib, datetime
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
P = pathlib.Path

def get(q):
    for i in range(4):
        r = subprocess.run(['gh', 'api', 'graphql', '-f', 'query=' + q], capture_output=True, timeout=90)
        if not r.returncode:
            return json.loads(r.stdout)['data']
        time.sleep(2 ** i)
    raise RuntimeError(r.stderr[:220])

def conn(k, c=''):
    return k + '(first:60' + (',after:' + json.dumps(c) if c else '') + '){pageInfo{endCursor hasNextPage} nodes{' + fields[k] + '}}'
comment = 'author{login} createdAt url'
fields = {'commits': 'commit{url committedDate author{user{login}}}', 'comments': comment, 'reviews': 'author{login} submittedAt state url', 'reviewThreads': 'id isResolved resolvedBy{login} comments(first:60){pageInfo{endCursor hasNextPage} nodes{' + comment + '}}'}

def run(group):
    owner = group[0][0]

    def pr(n, f):
        return ' p' + n + ':pullRequest(number:' + n + '){' + f + '}'

    def query(body):
        return get('{repository(owner:"' + owner + '",name:"adapters"){' + body + '}}')['repository']
    result = {}
    try:
        body = 'author{login} createdAt mergedAt closedAt ' + ' '.join((conn(k) for k in fields))
        batch = query(''.join((pr(n, body) for (o, n) in group)))
        for (o, n) in group:
            a = batch['p' + n]

            def pages(x, fetch):
                arr = x['nodes']
                while x['pageInfo']['hasNextPage']:
                    x = fetch(x['pageInfo']['endCursor'])
                    arr.extend(x['nodes'])
                return arr
            for k in fields:
                a[k] = pages(a[k], lambda c: query(pr(n, conn(k, c)))['p' + n][k])
            for th in a['reviewThreads']:
                th['comments'] = pages(th['comments'], lambda c: get('{node(id:"' + th['id'] + '"){... on PullRequestReviewThread{' + conn('comments', c) + '}}}')['node'])
            result[o + '-' + n] = a
        return result
    except (RuntimeError, subprocess.TimeoutExpired):
        if len(group) > 1:
            for item in group:
                result.update(run([item]))
            return result
        raise

def summarize(r, a):
    events = []
    base = 'https://github.com/' + r['repo'] + '/adapters/pull/' + str(r['n'])

    def add(at, title, x=None, thread=0):
        if not at:
            return
        user = (x.get('author') or {}).get('login', 'Unknown') if x else r['by']
        if not thread and user in ['github-actions', 'dependabot', 'chatgpt-codex-connector', 'copilot-pull-request-reviewer']:
            return
        url = (x or {}).get('url', base)
        if not url.startswith('https://github.com/'):
            url = base
        events.append([at, title, user, url, '', thread])
    add(a['createdAt'], 'Opened')
    for (at, k) in r['events']:
        if k not in ['MergedEvent', 'ClosedEvent']:
            add(at, {'ReadyForReviewEvent': 'Ready', 'ConvertToDraftEvent': 'Draft', 'ReopenedEvent': 'Reopened'}.get(k, k), {'url': base})
        elif k == 'ClosedEvent' and at[:10] != (r['end'] or '')[:10]:
            add(at, 'Closed', {'url': base})
    if a['mergedAt'] or a['closedAt']:
        add(a['mergedAt'] or a['closedAt'], 'Merged' if a['mergedAt'] else 'Closed', {'url': base})
    for c in a['commits']:
        x = c['commit']
        add(x['committedDate'], 'Commit', dict(x, author=x['author']['user']))
    for c in a['comments']:
        add(c['createdAt'], 'Comment', c)
    for c in a['reviews']:
        if c['state'] == 'PENDING':
            continue
        add(c['submittedAt'], {'APPROVED': 'Approved', 'CHANGES_REQUESTED': 'Changes requested', 'COMMENTED': 'Review'}.get(c['state'], 'Review dismissed'), c)
    threads = {}
    for (i, th) in enumerate(a['reviewThreads'], 1):
        for (j, c) in enumerate(th['comments']):
            add(c['createdAt'], 'Reply' if j else 'Inline comment', c, i)
        if any((e[5] == i for e in events)):
            threads[i] = (th['resolvedBy'] or {}).get('login') or 'Unknown' if th['isResolved'] else ''
    events.sort(key=lambda e: datetime.datetime.fromisoformat(e[0].replace('Z', '+00:00')))
    return [events, threads]

def main():
    source = 'repos/harbor-index/bench-pool/contents/web/data/v2/adapter.json'
    catalog = json.loads(subprocess.check_output(['gh', 'api', source, '-H', 'Accept: application/vnd.github.raw+json']))
    ids = set()
    for row in catalog['rows']:
        if row['sheet'] != 'v2.0' or row['status'] != 'Working':
            continue
        m = re.fullmatch('https://github.com/(harbor-index|harbor-framework)/adapters/pull/([0-9]+)/?(?:[?#].*)?', (row['pr'] or '').strip().lower())
        if m:
            ids.add(m.groups())
    rows = {r['repo'] + '-' + str(r['n']): r for r in json.loads(P('latest.json').read_text())['rows']}
    groups = []
    for owner in ['harbor-index', 'harbor-framework']:
        prs = [(o, n) for (o, n) in sorted(ids) if o == owner and o + '-' + n in rows]
        if not prs:
            raise ValueError('Missing snapshot coverage for ' + owner)
        groups.extend((prs[i:i + 4] for i in range(0, len(prs), 4)))
    items = {}
    with ThreadPoolExecutor(2) as pool:
        for batch in pool.map(run, groups):
            for (key, a) in batch.items():
                items[key] = summarize(rows[key], a)
    at = datetime.datetime.now(ZoneInfo('America/Los_Angeles')).strftime('%Y-%m-%d %H:%M')
    print(len(items), 'PRs,', sum((len(e) for (e, t) in items.values())), 'events,', len(ids) - len(items), 'awaiting snapshot')
    P('timelines.json').write_text(json.dumps(dict(at=at, items=items), separators=(',', ':')))
if __name__ == '__main__':
    main()
