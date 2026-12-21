"""Generate public review metadata only. Never persist review bodies or PR code."""
import datetime as dt
import json
import pathlib
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

PT = ZoneInfo("America/Los_Angeles")
CORE = {"xiangninglin", "audreina17", "crystalxyz"}
PAGE = "pageInfo{hasNextPage endCursor}"
REV = "author{login __typename} submittedAt state body comments{totalCount}"
EVENT = """__typename ... on RenamedTitleEvent{actor{login} createdAt previousTitle currentTitle}
 ... on ReadyForReviewEvent{actor{login} createdAt} ... on ConvertToDraftEvent{actor{login} createdAt}
 ... on ReopenedEvent{actor{login} createdAt} ... on ClosedEvent{createdAt}
 ... on IssueComment{author{login __typename} createdAt body} ... on MergedEvent{createdAt} ... on PullRequestCommit{commit{committedDate}}"""
TYPES = "itemTypes:[ISSUE_COMMENT,RENAMED_TITLE_EVENT,READY_FOR_REVIEW_EVENT,CONVERT_TO_DRAFT_EVENT,REOPENED_EVENT,CLOSED_EVENT,MERGED_EVENT,PULL_REQUEST_COMMIT],"


def stamp(value):
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(PT).isoformat() if value else None


def query(owner, body):
    q = '{repository(owner:"' + owner + '",name:"adapters"){' + body + '}}'
    raw = subprocess.check_output(["gh", "api", "graphql", "-f", "query=" + q])
    result = json.loads(raw)
    if result.get("errors"):
        raise ValueError(result["errors"])
    return result["data"]["repository"]


def connection(key, cursor=None):
    fields = REV if key == "reviews" else EVENT
    args = "" if key == "reviews" else TYPES
    return f"{key}({args}first:100,after:{json.dumps(cursor)}){{{PAGE} nodes{{{fields}}}}}"


def items(org, pr, key):
    page = pr[key]
    while True:
        yield from page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        part = connection(key, page["pageInfo"]["endCursor"])
        page = query(org, f"pullRequest(number:{pr['number']}){{{part}}}")["pullRequest"][key]


def stage(title):
    if re.search(r"\bwip\b", title, re.I):
        return "WIP"
    if re.search(r"\bready\s+for\s+review\b", title, re.I):
        return "Ready"
    return "Other"


def inline_activity(org):
    # Only timestamps and logins leave gh. Include replies, never count them as reviews.
    fields = '.[] | select(.user.type=="User") | [.pull_request_url,.user.login,.created_at] | @tsv'
    raw = subprocess.check_output(["gh", "api", "--paginate",
        f"repos/{org}/adapters/pulls/comments?per_page=100", "--jq", fields], text=True)
    result = {}
    for line in raw.splitlines():
        url, user, at = line.split("\t")
        result.setdefault(int(url.rsplit("/",1)[1]), []).append((user,at))
    return result


def record(org, pr, inline_notes=()):
    owner = (pr["author"] or {}).get("login", "")
    reviews, events, commits = [], [], []
    activity = [pr["createdAt"]]
    author = [pr["createdAt"]]
    discussion, reminders, replies = [], [], []

    def comment(login, at):
        if login.lower() == owner.lower():
            author.append(at)
            replies.append(at)
            activity.append(at)
        else:
            discussion.append(at)

    for login, at in inline_notes:
        comment(login, at)
    for e in items(org, pr, "timelineItems"):
        kind = e["__typename"]
        if kind == "IssueComment":
            actor = e["author"] or {}
            login = actor.get("login","")
            if login and login.lower() != owner.lower() and owner and (
                    "<!-- harbor-wip-check -->" in e.get("body","") or
                    e.get("body","").startswith(f"@{owner} Hi! Are you still working on this adapter?")):
                reminders.append(e["createdAt"])
            elif login and actor.get("__typename") == "User":
                comment(login,e["createdAt"])
            continue
        if kind == "PullRequestCommit":
            commits.append(e["commit"]["committedDate"])
            continue
        if kind == "RenamedTitleEvent":
            before, after = stage(e["previousTitle"]), stage(e["currentTitle"])
            if before == after:
                continue
            kind = before + " → " + after
        activity.append(e["createdAt"])
        if (e.get("actor") or {}).get("login","").lower() == owner.lower() and owner:
            author.append(e["createdAt"])
        events.append([stamp(e["createdAt"]), kind])
    for r in items(org, pr, "reviews"):
        a = r["author"]
        if not a or a["__typename"] != "User" or not r["submittedAt"] or r["state"] == "PENDING":
            continue
        user = a["login"]
        if user.lower() == owner.lower():
            comment(user,r["submittedAt"])
            continue
        discussion.append(r["submittedAt"])
        text = re.sub(r"[^a-z]", "", (r["body"] or "").lower())
        inline = r["comments"]["totalCount"]
        brief = not inline and text in {"lgtm", "looksgoodtome", "approved", "approve", "looksgood"}
        time = stamp(r["submittedAt"])
        reviews.append([user, time[:10], r["state"], time, inline, brief,
                        any(d > r["submittedAt"] for d in commits), user.lower() in CORE])
    reviews.sort(key=lambda x: x[3])
    return dict(lastCommit=stamp(max(commits,default=None)), lastAuthor=stamp(max(author)),
                lastDiscussion=stamp(max(discussion,default=None)),
                lastReminder=stamp(max(reminders,default=None)), lastReply=stamp(max(replies,default=None)),
                last=stamp(max(activity+commits)), repo=org, n=pr["number"], t=pr["title"], by=owner, s=pr["state"],
                draft=pr["isDraft"], start=stamp(pr["createdAt"])[:10], opened=stamp(pr["createdAt"]),
                end=(stamp(pr["closedAt"]) or "")[:10], labels=[l["name"] for l in pr["labels"]["nodes"]],
                rev=[r for r in reviews if not r[7]], core=[r for r in reviews if r[7]], events=events)


def collect(org):
    notes = inline_activity(org)
    cursor = None
    while True:
        body = 'pullRequests(first:15,after:' + json.dumps(cursor) + '){' + PAGE + '''
          nodes{number title state isDraft createdAt closedAt author{login} labels(first:100){nodes{name}}
          ''' + connection("reviews") + connection("timelineItems") + '}}'
        page = query(org, body)["pullRequests"]
        for pr in page["nodes"]:
            yield record(org, pr, notes.get(pr["number"], ()))
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]


def save(folder, rows, now, extra=None):
    folder.mkdir(exist_ok=True, parents=True)
    history = folder / "daily"
    history.mkdir(exist_ok=True)
    day = str(now.date())
    latest = dict(asOf=now.isoformat(), at=now.strftime("%Y-%m-%d %H:%M"), rows=rows)
    latest.update(extra or {})
    daily = dict(at=latest["at"], rows=[{k: r[k] for k in ("repo","n","s","draft","labels")} |
                 {"titleStage": stage(r["t"]), "reviewers": len({v[0] for v in r["rev"]})} for r in rows])
    (history / (day + ".json")).write_text(json.dumps(daily, separators=(",", ":")))
    totals = {}
    for f in sorted(history.glob("*.json")):
        totals[f.stem] = {}
        for r in json.loads(f.read_text())["rows"]:
            counts = totals[f.stem].setdefault(r["repo"], [0,0,0,0])
            if r["s"] == "OPEN":
                counts[0] += 1
                counts[1] += r["titleStage"] == "Ready" and not r["draft"]
                counts[2] += "waiting on author" in r["labels"]
                counts[3] += "ready for final review" in r["labels"]
    latest["daily"] = totals
    (folder / "latest.json").write_text(json.dumps(latest, separators=(",", ":")))


if __name__ == "__main__":
    rows = []
    for org in ("harbor-index", "harbor-framework"):
        batch = list(collect(org))
        if not batch or len({r["n"] for r in batch}) != len(batch):
            raise ValueError(org)
        rows.extend(batch)
        print(org, len(batch), flush=True)
    from critical import bench, export
    folder = pathlib.Path(sys.argv[1])
    folder.mkdir(exist_ok=True, parents=True)
    source = bench('adapter')
    extra = export(folder, rows, bench('candidates'), source['rows'], source['as_of'])
    save(folder, rows, dt.datetime.now(PT), extra)
