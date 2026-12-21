import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
import review_snapshot as s


class Snapshot(unittest.TestCase):
    def test_scope_and_history(self):
        def review(user):
            return dict(author=dict(login=user,__typename="User"),state="COMMENTED",
                        body="LGTM",comments=dict(totalCount=0),submittedAt="2026-12-18T01:00:00Z")
        def page(nodes):
            return dict(nodes=nodes,pageInfo=dict(hasNextPage=False))
        pr = dict(author=dict(login="me"),number=7,title="[Ready for Review] Example",
                  labels=page([]),isDraft=False,createdAt="2026-12-17T01:00:00Z",
                  state="OPEN",closedAt=None, timelineItems=page([]),
                  reviews=page([review(x) for x in ["me","audreina17","peer","peer"]]))
        row = s.record("demo",pr)
        self.assertEqual((len(row["rev"]),len(row["core"])),(2,1))
        self.assertEqual(row["rev"][0][1],"2026-12-17")
        self.assertNotIn("LGTM",json.dumps(row))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for day in [17,18,18]:
                s.save(root,[row],dt.datetime(2026,12,day))
            self.assertEqual(len(list((root/"daily").glob("*.json"))),2)
            self.assertEqual(json.loads((root/"daily/2026-12-17.json").read_text())["rows"][0]["reviewers"],1)

    def test_critical_scope_and_duplicates(self):
        from critical import shortlist
        def candidate(name):
            return dict(name=name,level="critical",done=False,adapter_eligible=True,links=[],id=name)
        prs=[dict(t="[WIP] Adapter: ifbench",repo="harbor-index",n=1,s="OPEN",start="2026-12-18")]
        data=shortlist([candidate("IFBench"),candidate("FrontierScience"),candidate("ZeroBench"),
                        dict(candidate("Complete"),done=True)],[],prs)
        self.assertEqual({r["name"]:r["group"] for r in data},
                         {"IFBench":"In progress","FrontierScience":"Check scope","ZeroBench":"Needs adapter"})

    def test_priority_date_persists(self):
        from critical import export
        pool=[dict(name='Example', level='critical', id='test', done=False, adapter_eligible=True, links=[])]
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            export(folder,[],pool,[],'2026-12-17')
            result=export(folder,[],pool,[],'2026-12-18')
            self.assertEqual(result['critical'][0]['criticalSince'],'2026-12-17')
            self.assertEqual(len((folder/'critical.csv').read_text().strip().split(',')),7)

class Progress(unittest.TestCase):
    def test_discussion_and_reminders_are_separate(self):
        def page(nodes):
            return dict(nodes=nodes,pageInfo=dict(hasNextPage=False))
        def at(day):
            return f"2026-12-{day:02}T17:00:00Z"
        def note(day,body):
            return dict(__typename="IssueComment",author=dict(login="peer",__typename="User"),createdAt=at(day),body=body)
        pr=dict(author=dict(login="owner"),number=1,title="[WIP] demo",labels=page([]),
                isDraft=True,createdAt=at(1),state="OPEN",closedAt=None,reviews=page([]),
                timelineItems=page([dict(__typename="PullRequestCommit",commit=dict(committedDate=at(2))),
                                    note(10,"private text"),note(12,"<!-- harbor-wip-check -->")]))
        row=s.record("demo",pr,[("Owner",at(3)),("other",at(11))])
        for key,day in dict(lastCommit=2,lastAuthor=3,lastReply=3,lastDiscussion=11,lastReminder=12,last=3).items():
            self.assertEqual(row[key],s.stamp(at(day)))
        self.assertEqual(row["rev"],[])
        self.assertNotIn("private text",json.dumps(row))
