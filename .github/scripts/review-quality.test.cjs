const test = require('node:test');
const assert = require('node:assert/strict');
const {inspect,summarize,report} = require('./review-quality.cjs');
const user = login => ({login,type:'User'});
const pr = {number:35,state:'open',title:'[Ready for Review] Adapter: example',user:user('author')};
const review = {id:7,user:user('peer'),submitted_at:'2026-12-20',state:'COMMENTED',body:''};
const comment = {pull_request_review_id:7,user:review.user,body:'pytest tests: 2 failed'};
const repo = {owner:'example',repo:'adapters'};

test('only submitted peer reviews and original inline threads',()=>{
  const skipped = ['author','Audreina17','CrystalXYZ','XiangningLin'].map(login=>({...review,user:user(login)}));
  skipped.push({...review,user:{type:'Bot',login:'bot'}},{...review,state:'DISMISSED'},
    {...review,state:'PENDING'},{...review,submitted_at:null});
  assert.equal(inspect(pr,skipped,[comment]).length,0);
  assert.equal(inspect(pr,[review],[{...comment,in_reply_to_id:4}]).length,0);
  const [r] = inspect(pr,[review],[comment,{...comment,in_reply_to_id:4}]);
  assert.equal(r.inline,1);
  assert.equal(r.evidence,true);
  assert.equal(r.brief,false);
});
test('empty approvals and LGTM are signals, not judgments',()=>{
  const result = inspect(pr,[{...review,state:'APPROVED'},{...review,body:'LGTM!'},
    {...review,body:'Run pytest to confirm.'}],[]);
  assert.deepEqual(result.map(r=>r.brief),[true,true,false]);
  assert.equal(result[2].evidence,false);
});
test('repeat requires same reviewer across distinct PRs; no untrusted text is rendered',()=>{
  const [r] = inspect(pr,[{...review,body:'<script> confidential '.repeat(10)}],[]);
  const output = other=>summarize([r,other],true,repo);
  assert.match(output(r),/0 with repeated/);
  assert.match(output({...r,pr:8,login:'other'}),/0 with repeated/);
  assert.match(output({...r,pr:8}),/2 with repeated/);
  assert.doesNotMatch(output(r),/confidential|peer|<script>/);
});
test('full scan skips drafts, WIP, closed and unrelated PRs, paginates and only reads',async()=>{
  const pulls={list:1,listReviews:2,listReviewComments:3};
  const calls=[];
  const github={rest:{pulls},paginate:async(method,p)=>{
    calls.push(method);
    assert.equal(p.per_page,100);
    if(method===1)return [pr,{...pr,draft:true},{...pr,title:'WIP Ready for Review'},
      {...pr,state:'closed'},{...pr,title:'fix docs'}];
    return method===2?[review]:[comment];
  }};
  let output;
  const core={summary:{addRaw(s){output=s;return {write:async()=>{}}}}};
  await report({github,context:{repo,payload:{}},core});
  assert.deepEqual(calls,[1,2,3]);
  assert.match(output,/pull\/35#pullrequestreview-7/);
  pulls.get=async()=>({data:pr});
  await report({github,context:{repo,payload:{pull_request:pr}},core});
  assert.match(output,/Not checked/);
});
