import json
import unittest
from unittest.mock import patch
from review_semantics import assess,groups_for,packet,read_pr

ROW=dict(pr=7,login='TestPeer',kind='review',body='@other TestPeer ran 14 checks on https://example.org',url='link')
class ReviewTests(unittest.TestCase):
    def test_minimal_packet(self):
        entry=packet([ROW])[0]
        self.assertEqual(set(entry),{'pr','kind','message','text'})
        self.assertEqual(entry['text'],'[mention] [reviewer] ran 14 checks on [link]')
    def test_accounts(self):
        self.assertEqual(len(groups_for([ROW,dict(ROW,login='testpeer'),dict(ROW,type='Bot'),dict(ROW,body=' ')])['testpeer']),2)
    @patch('subprocess.check_output')
    def test_read_only(self,fetch):
        c=dict(user=dict(login='TestPeer',type='User'),body='x',html_url='url')
        fetch.side_effect=[json.dumps([[c]]),json.dumps([[dict(c,in_reply_to_id=2)]]),json.dumps([[dict(c,state='PENDING')],[dict(c,submitted_at='now')]])]
        self.assertEqual([r['kind'] for r in read_pr('org/repo',1)],['conversation','reply','review'])
    @patch('urllib.request.build_opener')
    def test_unmatched_quote(self,opener):
        result=dict(rating='OK',execution='Reported',burden='Low',support='Mixed',actionability='Clear',added_value='Mixed',reason='test',message=1,excerpt='not in the original')
        response=opener.return_value.open.return_value.__enter__.return_value
        response.read.return_value=json.dumps(dict(message=dict(content=json.dumps(result)),prompt_eval_count=123))
        self.assertFalse(assess([ROW],'qwen3:4b')['citation_verified'])
