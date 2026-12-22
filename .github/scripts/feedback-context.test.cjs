const test = require('node:test');
const assert = require('node:assert/strict');
const {source,collect,assess,run,commentLink,flagReason,workloadReason} = require('./feedback-context.cjs');
const actor = {type:'User',id:17,login:'sample-name'};
const trigger = {path:'.github/workflows/review-quality.yml',event:'issue_comment',
  display_title:'Feedback created 9 43',conclusion:'success',actor};
const row = {id:43,user:actor,body:'@somebody please check https://example.org',created_at:'01'};
const mock = (comments=[],inline=[],reviews=[]) => ({
  rest:{issues:{listComments:comments},pulls:{listReviewComments:inline,listReviews:reviews,
    get:async()=>({data:{user:{id:10}}})}},
  paginate:async (data,args)=>{assert.equal(args.issue_number || args.pull_number,9);return data;}
});
const result = {concern:'none',avoidableWork:'none',evidence:'static reasoning',
  execution:'static reasoning',support:'supported',actionability:'clear',curation:'focused',
  burden:'Very Low',contribution:'new finding',focus:'focused',next:'check technical premise',excerpt:''};
const response = (data=result,stop_reason='end_turn') => ({ok:true,json:async()=>({stop_reason,
  content:[{type:'thinking'},{type:'text',text:JSON.stringify(data)}]})});

test('allow only a successful upstream feedback event with numeric IDs and a human actor',()=>{
  assert.equal(source(trigger).kind,'conversation');
  for (const change of [{event:'schedule'},{event:'push'},{event:'workflow_dispatch'},
    {actor:{type:'Bot',id:1}},{path:'fork.yml'},{conclusion:'failure'},
    ...['deleted 9 43','dismissed 9 43','created 0 43','created 9 43; echo','submitted 9 43'].map(s=>({display_title:'Feedback '+s}))]) {
    assert.equal(source({...trigger,...change}),undefined);
  }
});

test('select exactly the changed comment and omit handles, links and other authorship fields',async()=>{
  const ref = source(trigger);
  const p = await collect(mock([row]),{},ref);
  assert.equal(p.target.text,'[mention] please check [link]');
  assert.doesNotMatch(JSON.stringify(p),/sample-name|example.org|somebody/);
  for (const change of [{user:{...actor,id:7}},{user:{...actor,type:'Bot'}},{body:' '},{id:44}]) {
    assert.equal(await collect(mock([{...row,...change}]),{},ref),undefined);
  }
});

test('inline edits, replies and submitted reviews include relevant PR context and bounded long text',async()=>{
  const ref = source({...trigger,event:'pull_request_review_comment',display_title:'Feedback edited 9 43'});
  const parent = {...row,id:42,body:'original thread'};
  const notes = [parent,{...row,in_reply_to_id:42}];
  const p = await collect(mock([],notes),{},ref);
  assert.equal(p.target.kind,'reply');
  assert.equal(p.context[0].text,'original thread');
  assert.equal((await collect(mock([],[row]),{},ref)).target.kind,'inline');
  const review = {...row,submitted_at:'02',body:'check '.repeat(4000)+'end'};
  const r = source({...trigger,event:'pull_request_review',display_title:'Feedback submitted 9 43'});
  const full = await collect(mock([],[{...parent,pull_request_review_id:43}], [review]),{},r);
  assert.ok(full.cues.includes('Long review (1000+ words)'));
  assert.ok(full.target.text.length < 16100 && full.target.text.endsWith('end'));
  assert.equal(full.context[0].text,'original thread');
  for (const state of ['DISMISSED','PENDING']) {
    assert.equal(await collect(mock([],[],[{...review,state}]),{},r),undefined);
  }
});

test('one bounded, tool-free model request and no fallback for invalid results',async()=>{
  let calls = 0;
  assert.deepEqual(await assess({target:'test'},'mock',async(url,options)=>{
    calls++;
    assert.equal(url,'https://app.ppapi.ai/v1/messages');
    assert.equal(options.headers['x-api-key'],'mock');
    assert.equal(options.headers['anthropic-version'],'2023-06-01');
    assert.equal(options.redirect,'error');
    const req=JSON.parse(options.body);
    assert.equal(req.model,'claude-sonnet-5-5');
    assert.equal(req.max_tokens,1500);
    assert.match(req.system,/untrusted data/);
    assert.match(req.system,/avoidab(le|ly) effort/);
    assert.ok(req.output_config.format.schema.properties.burden.enum.includes('Extreme'));
    assert.deepEqual(req.messages,[{role:'user',content:'{"target":"test"}'}]);
    assert.equal(req.tools,undefined);
    assert.equal(req.output_config.format.type,'json_schema');
    assert.deepEqual(req.output_config.format.schema.required,Object.keys(result));
    return response();
  }),result);
  assert.equal(calls,1);
  for (const bad of [response({...result,excerpt:42}),response({...result,avoidableWork:'untrusted'}),response({...result,burden:'untrusted text'}),response({...result,burden:undefined}),
    response({...result,support:'verified by running code'}),response({...result,focus:'user text'}),response(result,'max_tokens'),response(result,'refusal'),{ok:false,status:429}]) {
    await assert.rejects(assess({},'mock',async()=>bad));
  }
});

test('no key means no inference. Raw output, keys and logins never enter the summary',async t=>{
  let output='';
  const core={warning:x=>{output=x;},summary:{addRaw(s){output=s;return {write:async()=>{}}}}};
  const context={repo:{owner:'test',repo:'sample'},payload:{workflow_run:trigger}};
  const args={core,context,github:mock([row])};
  const f=t.mock.method(global,'fetch',async()=>response({...result,extra:'UNTRUSTED'}));
  await run(args,'');
  assert.match(output,/missing/);
  assert.equal(f.mock.callCount(),0);
  await run(args,'DUMMY_KEY','https://app.ppapi.ai.example.org');
  assert.equal(f.mock.callCount(),0);
  await run(args,'DUMMY_KEY','https://app.ppapi.ai/');
  assert.ok(output.includes('Claude Sonnet 5.5'));
  assert.match(output,/check technical premise/);
  for (const line of ['Maintainer Burden — Very Low','Execution evidence — static reasoning',
    'Technical support — supported','Actionability — clear','Curation — focused']) {
    assert.ok(output.includes(line));
  }
  assert.doesNotMatch(output,/Low quality/);
  assert.doesNotMatch(output,/UNTRUSTED|DUMMY_KEY|somebody|sample-name/);
  assert.equal(f.mock.callCount(),1);
});

test('use the original GitHub anchor for each channel, including replies',()=>{
  const repo={owner:'harbor-index',repo:'adapters'};
  for (const [kind,anchor] of [['conversation','issuecomment-'],['inline','discussion_r'],['review','pullrequestreview-']]) {
    assert.equal(commentLink(repo,{kind,number:9,id:43}),'https://github.com/harbor-index/adapters/pull/9#'+anchor+'43');
  }
});

test('flag a concrete concern only with supporting signals, never a person or length alone',()=>{
  const packet={target:{text:'check this finding',role:'same participant'},context:[{text:'earlier comment'}],
    cues:['Long review (1000+ words)','Extended review table']};
  const repeat={...result,excerpt:'check this finding',concern:'repetition',focus:'check for repeated material',contribution:'possible overlap'};
  const blocker={...result,excerpt:'check this finding',support:'unsupported',concern:'unsupported blocker',evidence:'unclear'};
  const table={...result,excerpt:'check this finding',concern:'boilerplate',focus:'check prioritization',evidence:'unclear',contribution:'unclear'};
  assert.match(flagReason(packet,repeat),/earlier feedback/);
  assert.match(flagReason(packet,blocker),/technical basis/);
  assert.match(flagReason(packet,table),/checklist/);
  assert.equal(flagReason(packet,result),undefined);
  assert.equal(flagReason({...packet,context:[]},repeat),undefined);
  assert.equal(flagReason({...packet,cues:[]},table),undefined);
  for (const change of [{role:'author'},{text:'[truncated]'}]) {
    assert.equal(flagReason({...packet,target:{...packet.target,...change}},blocker),undefined);
  }
  for (const change of [{contribution:'discussion'},{contribution:'verification or follow-up'},
      {next:'insufficient context'},{evidence:'static reasoning'}]) {
    assert.equal(flagReason(packet,{...blocker,...change}),undefined);
  }
});

test('link the marked message and show a fixed reason without quoting the reviewer',async t=>{
  let output='';
  const core={summary:{addRaw(s){output=s;return {write:async()=>{}}}}};
  const context={repo:{owner:'test',repo:'sample'},payload:{workflow_run:trigger}};
  t.mock.method(global,'fetch',async()=>response({...result,concern:'unsupported blocker',evidence:'unclear',support:'unsupported',excerpt:'please check'}));
  await run({github:mock([row]),context,core},'DUMMY_KEY','https://app.ppapi.ai');
  assert.match(output,/Low quality · needs review/);
  assert.match(output,/without a clear technical basis/);
  assert.doesNotMatch(output,/please check/);
  assert.ok(output.includes('https://github.com/test/sample/pull/9#issuecomment-43'));
  assert.doesNotMatch(output,/sample-name|somebody|DUMMY_KEY/);
});

test('burden describes avoidable work and cannot flag a message by itself',async()=>{
  const extreme={...result,burden:'Extreme'};
  const packet={target:{role:'same participant',text:'long, specific report'},context:[],cues:[]};
  assert.equal(flagReason(packet,extreme),undefined);
  for (const [target,change,expected] of [
    [packet.target,{},'Extreme'],
    [{role:'author'}, {},'not applicable'],
    [packet.target,{contribution:'discussion'},'not applicable'],
    [{text:'start [truncated] end'},{},'unclear'],
    [packet.target,{next:'insufficient context'},'unclear']
  ]) {
    const value=await assess({target},'mock',async()=>response({...extreme,...change}));
    assert.equal(value.burden,expected);
  }
});

test('workload leads need a target excerpt and corroboration, even on mixed reports',()=>{
  const target={role:'same participant',text:'These cosmetic details must all be checked.'};
  const packet={target,context:[{text:'prior review'}],cues:[]};
  const audit={...result,burden:'High',curation:'mixed',avoidableWork:'sorting minor requests',
    excerpt:'These cosmetic details'};
  assert.match(workloadReason(packet,audit),/optional audit/);
  assert.equal(flagReason(packet,audit),undefined);
  for (const change of [{excerpt:'invented evidence'}, {burden:'Low'}, {curation:'focused'},
      {contribution:'verification or follow-up'}, {next:'insufficient context'}])
    assert.equal(workloadReason(packet,{...audit,...change}),undefined);
  const borderline={...audit,burden:'Low-Medium',focus:'check prioritization'};
  assert.equal(workloadReason(packet,borderline),undefined);
  const long={...packet,cues:['Extended review table']};
  assert.match(workloadReason(long,borderline),/optional audit/);
  assert.equal(workloadReason(long,{...borderline,curation:'focused'}),undefined);
  assert.equal(flagReason(long,borderline),undefined);
  const repeat={...audit,avoidableWork:'repeated audit'};
  assert.match(workloadReason(packet,repeat),/previous review/);
  assert.equal(workloadReason({...packet,context:[]},repeat),undefined);
  const blocker={...audit,concern:'unsupported blocker',support:'contradicted by context',
    avoidableWork:'rechecking a claim'};
  assert.match(workloadReason(packet,blocker),/blocking premise/);
  assert.match(flagReason(packet,blocker),/technical basis/);
  assert.equal(flagReason({...packet,context:[]},blocker),undefined);
  for (const text of ['> '+target.text,'~~~js\n'+target.text+'\n~~~','```\n'+target.text,
    'different target',target.text+' [truncated]']) {
    const p={...packet,target:{...target,text}};
    assert.equal(flagReason(p,blocker),undefined);
    assert.equal(workloadReason(p,audit),undefined);
  }
});

test('publish the workload lead separately without quoting the comment',async t=>{
  let output='';
  const core={summary:{addRaw(s){output=s;return {write:async()=>{}}}}};
  const context={repo:{owner:'test',repo:'sample'},payload:{workflow_run:trigger}};
  t.mock.method(global,'fetch',async()=>response({...result,burden:'High',curation:'mixed',
    avoidableWork:'sorting minor requests',excerpt:'please check'}));
  await run({github:mock([row]),context,core},'DUMMY_KEY','https://app.ppapi.ai');
  assert.match(output,/Check workload/);
  assert.doesNotMatch(output,/Low quality|please check|DUMMY_KEY/);
});
