"""Join public BenchPool priorities to both adapter repositories, never assign people."""
import csv
import json
import re
import subprocess


def key(name):
    return re.sub('[^a-z0-9]', '', name.lower().replace('*', 'star'))


def bench(name):
    return json.loads(subprocess.check_output([
        'gh', 'api', 'repos/harbor-index/bench-pool/contents/web/data/v2/'+name+'.json',
        '-H', 'Accept: application/vnd.github.raw+json']))


def shortlist(pool, adapters, prs):
    related = {'frontierscience': 'frontierscienceresearch', 'charxivreasoning': 'charxiv',
               'healthbench': 'healthbenchprofessional'}
    by_name = {}
    for p in prs:
        title = re.sub(r'^\s*(?:\[[^]]*\]\s*)?(?:adapter\s*:\s*)?', '', p['t'], flags=re.I)
        by_name.setdefault(key(title.split(' (')[0]), []).append(p)
    tracked = {key(a['name']): a for a in adapters}
    out = []
    for item in pool:
        if item['level'] != 'critical' or item['done']:
            continue
        name = item['name']
        k = key(name)
        a = item.get('adapter') or tracked.get(k) or {}
        state = a.get('status') or ''
        matches = by_name.get(k, [])
        partial = not matches and k in related
        if partial:
            matches = by_name.get(related[k], [])
        pr = a.get('pr') or ''
        if matches:
            best = max(matches, key=lambda x: (x['s']=='MERGED', x['s']=='OPEN', x['start']))
            pr = f"https://github.com/{best['repo']}/adapters/pull/{best['n']}"
        if partial:
            group = 'Check scope'
        elif matches:
            group = {'OPEN':'In progress','MERGED':'Merged','CLOSED':'Check scope'}[best['s']]
        elif state in ('Not adaptable right now','Already harbor format, analysis only'):
            group = 'On hold'
        elif a.get('pr_state') == 'closed':
            group = 'Check scope'
        elif state in ('Working','Under Review') or a.get('pr_state')=='open':
            group = 'In progress'
        elif not item.get('adapter_eligible') or (a and state != 'To be taken'):
            group = 'Check scope'
        else:
            group = 'Needs adapter'
        links = [l['url'] for l in item['links'] if l['url'].startswith(('https://github.com/','https://arxiv.org/'))]
        out.append(dict(name=name, priority='Critical', group=group, status=state, pr=pr,
                        link=next(iter(links),''), id=item['id']))
    order=['Needs adapter','Check scope','In progress','On hold','Merged']
    return sorted(out, key=lambda r:(order.index(r['group']),r['name'].lower()))


def add_links(pool, load=bench):
    """BenchPool keeps links in per-item evidence files, fetch only the ones Critical needs."""
    files = {}
    for item in pool:
        if item['level'] != 'critical' or item['done'] or 'links' in item:
            continue
        name = item['detail_file'].removesuffix('.json')
        if name not in files:
            files[name] = load(name)
        item['links'] = files[name][item['id']]['links']
    return pool


def export(folder, rows, pool, adapters, asof):
    entries = shortlist(pool, adapters, rows)
    if not entries:
        raise ValueError('Missing BenchPool priorities')
    with (folder/'critical.csv').open('w',newline='',encoding='utf8') as f:
        writer = csv.writer(f)
        for r in entries:
            writer.writerow(["'"+v if v.lstrip().startswith(('=','+','-','@')) else v for v in r.values()])
    # Keep the seven-column Adapter List feed stable. Dates live in the dashboard JSON.
    path = folder / 'critical-dates.json'
    dates = json.loads(path.read_text()) if path.exists() else {}
    for item in pool:
        if item['level'] == 'critical':
            dates.setdefault(item['id'], asof)
    path.write_text(json.dumps(dates, sort_keys=True))
    for entry in entries:
        entry['criticalSince'] = dates[entry['id']]
    return dict(critical=entries,benchDate=asof)
