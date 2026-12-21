const { test } = require("node:test");
const assert = require("node:assert/strict");
const { handle, candidates } = require("../.github/scripts/oracle-request.cjs");
const url = "https://github.com/harbor-framework/harbor-datasets/pull/";
const sha = "a".repeat(40);

function fixture() {
  const outputs = {}, posted = [];
  const pr = { state: "open", base: {ref: "main"}, head: {sha}, changed_files: 1, body: "" };
  const context = {
    actor: "tester", repo: {owner: "harbor-framework", repo: "adapters"}, runId: 9,
    payload: {
      action: "created", repository: { default_branch: "main" },
      issue: { number: 8, pull_request: {} },
      comment: { body: "/check-adapter-oracle", user: { login: "tester", type: "User" } }
    }
  };
  const github = {
    paginate: async () => [{ filename: "src/tiny-demo/adapter.py" }],
    rest: {
      repos: {
        getCollaboratorPermissionLevel: async () => ({ data: {permission: "write"} }),
        getContent: async () => ({data: url + "238"})
      },
      pulls: {get: async ({repo}) => ({data: repo === "adapters" ? pr : {head: {sha: "b".repeat(40)}}})},
      issues: {createComment: async ({body}) => posted.push(body)}
    }
  };
  const core = { setOutput: (k, v) => {outputs[k] = v;} };
  return { context, github, core, outputs, posted, pr };
}

process.env.GITHUB_RUN_ATTEMPT = "1";

test("one trusted reply and two immutable pins", async () => {
  const f = fixture();
  await handle(f);
  assert.deepEqual(f.outputs, {name: "tiny-demo", sha, dataset: "b".repeat(40)});
  assert.equal(f.posted.length, 1);
  assert.match(f.posted[0], /actions\/runs\/9/);
});

test("ignore edits, non-PRs, command suffixes, closed PRs and unauthorized users", async () => {
  for (const edit of [
    f => f.context.payload.action = "edited",
    f => f.context.payload.issue.pull_request = null,
    f => f.context.payload.comment.body += " extra",
    f => f.context.actor = "other",
    f => f.pr.state = "closed",
    f => f.github.rest.repos.getCollaboratorPermissionLevel = async () => ({data:{permission:"read"}})
  ]) {
    const f = fixture();
    edit(f);
    await handle(f);
    assert.deepEqual(f.outputs, {});
    assert.deepEqual(f.posted, []);
  }
});

test("no guess when dataset links disagree", async () => {
  assert.deepEqual(candidates(url + "238", url + "238"), ["pull/238"]);
  assert.deepEqual(candidates("", ""), []);
  const f = fixture();
  f.pr.body = url + "123";
  await handle(f);
  assert.equal(f.outputs.dataset, "");
  assert.match(f.posted[0], /pending/);
});

test("a changed head triggers no run or post", async () => {
  const f = fixture();
  const fetch = f.github.rest.pulls.get;
  let calls = 0;
  f.github.rest.pulls.get = async params => {
    if (params.repo === "adapters" && ++calls === 2) f.pr.head.sha = "c".repeat(40);
    return fetch(params);
  };
  await assert.rejects(() => handle(f), /PR changed/);
  assert.deepEqual(f.outputs, {});
  assert.deepEqual(f.posted, []);
});

test("a rerun cannot reuse an old request", async () => {
  const f = fixture();
  process.env.GITHUB_RUN_ATTEMPT = "2";
  try {
    await handle(f);
    assert.deepEqual(f.outputs, {});
    assert.deepEqual(f.posted, []);
  } finally {
    process.env.GITHUB_RUN_ATTEMPT = "1";
  }
});

test("one changed project with a pinned tree", async () => {
  const f = fixture();
  f.github.paginate = async () => [{ filename: "src/other_project/pyproject.toml" }];
  f.github.rest.repos.getContent = async ({path}) => {
    assert.equal(path, "src/other_project/README.md");
    return {data: url.replace("pull/", "tree/") + sha + "/datasets/other_project"};
  };
  await handle(f);
  assert.deepEqual(f.outputs, {name: "other_project", sha, dataset: sha});
});

test("ambiguous, incomplete and unsafe paths start no trials", async () => {
  for (const names of [["a","b"], [".."], ["a b"], ["a\nb"], []]) {
    const f = fixture();
    f.github.paginate = async () => names.map(n => ({filename: "src/" + n + "/README.md"}));
    f.pr.changed_files = names.length;
    await handle(f);
    assert.deepEqual(f.outputs, {});
  }
});

test("angle brackets around a dataset PR are valid Markdown", () => {
  assert.deepEqual(candidates("<" + url + "232>", ""), ["pull/232"]);
});

test("fall back to structured dataset links, without treating notes as a pin", () => {
  const old = url.replace("harbor-framework", "laude-institute");
  const json = JSON.stringify([{dataset_pr: [old + 4], notes: url + 5}, {dataset_pr: url + 4}]);
  assert.deepEqual(candidates("", "", json), ["pull/4"]);
  assert.deepEqual(candidates("", url + 8, json), ["pull/8"]);
  assert.deepEqual(candidates("", "", "{"), []);
});

test("a reviewer can resolve a split explicitly", async () => {
  const f = fixture();
  f.context.payload.comment.body += " dataset=55";
  f.github.rest.repos.getContent = () => { throw Error("unexpected lookup"); };
  const get = f.github.rest.pulls.get;
  f.github.rest.pulls.get = async params => {
    if (params.repo === "harbor-datasets") assert.equal(params.pull_number, 55);
    return get(params);
  };
  await handle(f);
  assert.equal(f.outputs.dataset, "b".repeat(40));
});

test("only merged history with an exact directory uses a registry baseline", async () => {
  for (const folder of ["tiny-demo","different"]) {
    const f = fixture();
    const get = f.github.rest.pulls.get;
    f.github.rest.pulls.get = async p => p.repo === "adapters" ? get(p) : {data:{merged:true}};
    f.github.rest.repos.getContent = async p => ({data: p.path === "datasets" ?
      [{name:folder,type:"dir"}] : url+"1 "+url+"2"});
    f.github.rest.repos.getCommit = async () => ({data:{sha}});
    await handle(f);
    if (folder === "tiny-demo") {
      assert.equal(f.outputs.baseline,"true");
      assert.equal(f.outputs.dataset,sha);
      assert.equal(f.outputs.choices,undefined);
    } else {
      assert.equal(f.outputs.dataset,"");
      assert.equal(f.outputs.choices,"1,2");
    }
  }
});

const { recommend } = require("../.github/scripts/oracle-hint.cjs");

test("only ambiguous live choices with opt-in can use one advisory request", async () => {
  for (const mode of ["disabled", "closed", "valid", "invented", "timeout", "over-limit"]) {
    let calls = 0, summary = "";
    const core = {warning() {}, summary: {
      addHeading(){return this;}, addLink(){return this;}, addEOL(){return this;},
      addRaw(x){summary+=x;return this;}, addCodeBlock(x){summary+=x;return this;}, async write(){}
    }};
    const github = {rest:{pulls:{get:async p => ({data:{
      title: "public PR", body:"private notes", state:mode==="closed" && p.pull_number===2 ? "closed" : "open"
    }})}}};
    const env = {ADAPTER:"demo", CHOICES:mode==="over-limit"?"1,2,3,4,5,6,7":"1,2",
      ORACLE_HINT_MODEL:"demo", ORACLE_HINT_KEY:mode==="disabled"?"":"test"};
    await recommend({core,github}, env, async (url, options) => {
      calls++;
      assert.doesNotMatch(options.body,/private notes/);
      if (mode === "timeout") throw Error("timeout");
      return {ok:true,json:async()=>({stop_reason:"end_turn",content:[{text:JSON.stringify({dataset:mode==="valid"?2:99})}]})};
    });
    assert.equal(calls, ["valid","invented","timeout"].includes(mode)?1:0);
    assert.equal(summary.includes("dataset=2"),mode==="valid");
    assert.equal(summary.includes("dataset=1"),mode==="closed");
    assert.doesNotMatch(summary,/99/);
  }
});

test("resolution requires both repo opt-in and explicit approval of the current head", async () => {
  const previous = process.env.ALLOW_RESOLUTION;
  try {
    for (const [enabled, pin] of [["false",sha], ["true","b".repeat(40)], ["true",sha]]) {
      const f = fixture();
      process.env.ALLOW_RESOLUTION = enabled;
      f.context.payload.comment.body += " resolve=" + pin;
      await handle(f);
      if (enabled === "true" && pin === sha) assert.equal(f.outputs.resolve, sha);
      else assert.deepEqual(f.outputs, {});
    }
  } finally {
    if (previous === undefined) delete process.env.ALLOW_RESOLUTION;
    else process.env.ALLOW_RESOLUTION = previous;
  }
});

test("extract first and only ask about ambiguous evidence from the pinned source", async () => {
  for (const mode of ["off","unique","declared","pick","abstain","invented","interrupted"]) {
    let calls = 0, summary = "";
    const core = {warning() {}, summary: {
      addHeading(x){summary+=x;return this;}, addLink(x,y){summary+=y;return this;},
      addEOL(){return this;}, addRaw(x){summary+=x;return this;},
      addCodeBlock(x){summary+=x;return this;}, async write(){}
    }};
    const lines = ["demo generate --split all", "full credit for exact match",
      "API_KEY=private --split test","harbor run -a oracle --limit 3"];
    if (mode !== "unique") lines.push("demo --limit 2","reward = 0");
    const github = {rest:{git:{
      getTree: async p => {
        assert.equal(p.tree_sha,sha);
        return {data:{tree:[{type:"blob",path:"src/demo/README.md",size:123,sha:"file"},
          ...(mode==="declared" ? [{type:"blob",path:"src/demo/pyproject.toml",size:99,sha:"config"}] : []),
          {type:"blob",path:"src/other/test.py",size:42,sha:"ignored"}]}};
      },
      getBlob: async p => {
        if (p.file_sha==="config") {
          const spec = '[tool.harbor.oracle]\nexpected = 2\nargs = ["generate"]';
          return {data:{content:Buffer.from(spec).toString("base64")}};
        }
        assert.equal(p.file_sha,"file");
        return {data:{content:Buffer.from(lines.join("\n")).toString("base64")}};
      }
    }}};
    const env = {ADAPTER:"demo", HEAD_SHA:sha, GITHUB_REPOSITORY:"harbor-framework/adapters",
      ORACLE_HINT_MODEL:"test", ORACLE_HINT_KEY:mode==="off"?"":"example"};
    await recommend({core,github}, env, async (_, options) => {
      calls++;
      const input = JSON.parse(JSON.parse(options.body).messages[0].content);
      assert.equal(input.args.length,2);
      assert.equal(input.rubric.length,2);
      assert.doesNotMatch(options.body,/private|harbor run/);
      const text = JSON.stringify({args:mode==="invented"?[100]:[0],rubric:[0],extra:"untrusted prose"});
      return {ok:true,json:async()=>({stop_reason:mode==="interrupted"?"max_tokens":"end_turn",
        content:[{text:mode==="abstain"?"{}":text}]})};
    });
    assert.equal(calls,["off","unique","declared"].includes(mode)?0:1);
    assert.equal(summary.includes("includes AI suggestions"),mode==="pick");
    if (mode==="declared") assert.match(summary,/expected = 2/);
    assert.match(summary,/--split all/);
    assert.match(summary,/exact match/);
    assert.ok(summary.includes(sha + "/src/demo/README.md#L1"));
    assert.doesNotMatch(summary,/untrusted prose|private/);
    if (mode==="pick") assert.doesNotMatch(summary,/--limit 2|reward = 0/);
  }
});

test("the plan only becomes executable after a writer confirms the exact commit", async () => {
  const plan = fixture();
  await handle(plan);
  assert.equal(plan.outputs.approved, undefined);
  assert.match(plan.posted[0], /review plan/);
  for (const suffix of ["split=evaluation expected=1", ""]) {
    const f = fixture();
    f.context.payload.comment.body += (" sha=" + sha + " " + suffix).trimEnd();
    await handle(f);
    assert.deepEqual(JSON.parse(f.outputs.approved), suffix ? {split:"evaluation",expected:1} : {});
  }
  for (const extra of [" sha=" + "b".repeat(40), " expected=1", " sha=" + sha + " expected=0",
    " sha=" + sha + " split=all split=train", " sha=" + sha + " command=other",
    " sha=" + sha + " split=--other", " sha=" + sha + " language=../path"]) {
    const f = fixture();
    f.context.payload.comment.body += extra;
    await handle(f);
    assert.equal(f.outputs.approved, undefined);
  }
});

test("draft commands use only literal, bounded options from the cited sources", () => {
  const {evidence,runOptions} = require("../.github/scripts/oracle-hint.cjs");
  const files = {
    "README.md":"uv run demo generate --output-dir tasks --split evaluation",
    "tests/test.sh":"echo 0 > /logs/verifier/reward.txt\necho 1 > /logs/verifier/reward.txt"
  };
  assert.deepEqual(runOptions(evidence(files), {}), ["split=evaluation","expected=1"]);
  for (const arg of ["--split lite", "--split parity", "--split test --limit 3", "--language go"]) {
    assert.deepEqual(runOptions(evidence({"README.md":"demo --output-dir x " + arg}), {}), []);
  }
  const refs = evidence({"README.md":files["README.md"] + "\ndemo --output-dir t --split test\nFull credit is 2 points."});
  assert.deepEqual(runOptions(refs,{}),["expected=2"]);
  assert.deepEqual(runOptions(refs,{args:[refs.args[1]]}),["split=test","expected=2"]);
  assert.deepEqual(runOptions(evidence({...files,"tests/test.sh":files["tests/test.sh"]+"\necho 0.5 > /logs/verifier/reward.txt"}),{}),["split=evaluation"]);
});

test("a plan for Index produces a command the same repository accepts", async () => {
  const f = fixture();
  const commands = [];
  f.context.repo.owner = "harbor-index";
  f.core.summary = {
    addHeading(){return this;}, addLink(){return this;}, addEOL(){return this;},
    addRaw(){return this;}, addCodeBlock(x){commands.push(x);return this;}, async write(){}
  };
  f.github.rest.git = {
    getTree:async p => {
      assert.equal(p.owner,"harbor-index");
      return {data:{tree:[{type:"blob",path:"src/tiny-demo/README.md",size:100,sha:"file"}]}};
    },
    getBlob:async () => ({data:{content:Buffer.from("demo --output-dir tasks --split test\nFull credit is 2 points.").toString("base64")}})
  };
  await recommend(f,{ADAPTER:"tiny-demo",HEAD_SHA:sha,GITHUB_REPOSITORY:"harbor-index/adapters",DATASET_NUMBER:"123"});
  f.context.payload.comment.body = commands.at(-1);
  await handle(f);
  assert.equal(f.outputs.datasetNumber,"123");
  assert.deepEqual(JSON.parse(f.outputs.approved),{split:"test",expected:2});
});
