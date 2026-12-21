// Only this job has write access. It never checks out the contributor's code.
// A bare comment only asks for a plan. Execution always names the reviewed commit.
const command = /^\/check-adapter-oracle(?: dataset=([1-9]\d{0,8}))?(?: (sha|resolve)=([a-f0-9]{40})((?: [a-z]+=[A-Za-z0-9_.-]{1,64})*))?$/;

function parseOptions(input) {
  const settings = {};
  for (const part of input.trim().split(" ").filter(Boolean)) {
    const [key, value] = part.split("=");
    if (Object.hasOwn(settings, key)) return null;
    if (key === "expected" && /^\d{1,6}(?:\.\d{1,8})?$/.test(value) && Number(value) > 0) {
      settings.expected = Number(value);
    } else if (["split", "language", "surface", "metric"].includes(key) &&
        /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(value)) {
      settings[key] = value;
    } else return null;
  }
  return settings;
}
const dataset = "https://github.com/harbor-framework/harbor-datasets";

function references(text) {
  const pattern = /https:\/\/github\.com\/(?:harbor-framework|laude-institute)\/harbor-datasets\/(pull\/[1-9]\d{0,8}|tree\/[a-f0-9]{40})(?=[\s>)#/?.,]|$)/g;
  return [...new Set(Array.from(text.matchAll(pattern), match => match[1]))];
}

function candidates(readme, body, parity) {
  const direct = references(readme + "\n" + body);
  if (direct.length) return direct;
  let rows;
  try {
    rows = JSON.parse(parity);
  } catch {
    return [];
  }
  return references([rows].flat().flatMap(row => row?.dataset_pr ?? [])
    .filter(value => typeof value === "string").join("\n"));
}

async function handle({ github, context, core }) {
  const { issue, comment, action } = context.payload;
  const match = command.exec(comment.body);
  if (!issue?.pull_request || action !== "created" || !match ||
      comment.user.type !== "User" || comment.user.login !== context.actor ||
      process.env.GITHUB_RUN_ATTEMPT !== "1") return;

  const { owner, repo } = context.repo;
  const { repos, pulls, issues } = github.rest;
  const { data: access } = await repos.getCollaboratorPermissionLevel({
    owner, repo, username: context.actor
  });
  if (!["write", "maintain", "admin"].includes(access.permission)) return;

  const params = { owner, repo, pull_number: issue.number };
  const { data: pr } = await pulls.get(params);
  if (pr.state !== "open" || pr.base.ref !== context.payload.repository.default_branch) return;
  const files = await github.paginate(pulls.listFiles, { ...params, per_page: 100 });
  const paths = new Set(files.filter(f => f.status !== "removed")
    .map(f => f.filename.match(/^src\/([^/]+)\//)?.[1]).filter(Boolean));
  const reply = body => issues.createComment({ owner, repo, issue_number: issue.number, body });
  const [name] = paths;
  if (paths.size !== 1 || !/^[a-zA-Z0-9][a-zA-Z0-9_-]*$/.test(name) || files.length !== pr.changed_files) {
    return reply("Please request a check on a PR with one adapter under src/<name>. No trials started.");
  }
  const sha = pr.head.sha;
  if (!/^[0-9a-f]{40}$/.test(sha)) throw Error("Missing PR commit");
  const [, datasetNumber, mode, pin, input = ""] = match;
  const settings = parseOptions(input);
  if (!settings) return reply("Use split, language, surface, metric or a positive expected score once each. No trials started.");
  if (pin && pin !== sha) return reply("The PR changed. Check the new commit before running it.");
  if (mode === "resolve" && process.env.ALLOW_RESOLUTION !== "true") {
    return reply("Dependency resolution is disabled. No trials started.");
  }
  async function read(file) {
    try {
      const { data } = await repos.getContent({
        owner, repo, path: `src/${name}/${file}`, ref: sha, mediaType: { format: "raw" }
      });
      return typeof data === "string" ? data : "";
    } catch (error) {
      if (error.status !== 404) throw error;
      return "";
    }
  }
  let choices = datasetNumber ? ["pull/" + datasetNumber] : [];
  if (!choices.length) {
    const readme = await read("README.md");
    const body = pr.body || "";
    choices = candidates(readme, body, "");
    if (!choices.length) choices = candidates(readme, body, await read("parity_experiment.json"));
  }
  const link = choices.length === 1 ? choices[0] : null;
  let revision = "";
  if (link?.startsWith("pull/")) {
    const { data } = await pulls.get({
      owner: "harbor-framework", repo: "harbor-datasets", pull_number: Number(link.split("/")[1])
    });
    if (data.state !== "closed" || data.merged) revision = data.head.sha;
  } else if (link) {
    revision = link.split("/")[1];
  }
  if (revision && !/^[0-9a-f]{40}$/.test(revision)) throw Error("Invalid dataset commit");
  const multiple = choices.length > 1 && choices.length <= 6 &&
    choices.every(c => c.startsWith("pull/"));
  if (multiple) {
    const target = {owner: "harbor-framework", repo: "harbor-datasets"};
    const history = await Promise.all(choices.map(async ref =>
      (await pulls.get({...target, pull_number: Number(ref.split("/")[1])})).data
    ));
    if (history.every(item => item.merged)) {
      const {data: main} = await repos.getCommit({...target, ref: "main"});
      const {data: folders} = await repos.getContent({...target, ref: main.sha, path: "datasets"});
      if (folders.some(folder => folder.type === "dir" && folder.name === name)) {
        revision = main.sha;
      }
    }
  }
  const current = await pulls.get(params);
  if (current.data.head.sha !== sha || current.data.state !== "open" ||
      current.data.base.ref !== context.payload.repository.default_branch) {
    throw Error("PR changed. Request a new check on the current revision.");
  }
  if (multiple && revision) core.setOutput("baseline", "true");
  if (multiple && !revision) {
    core.setOutput("choices", choices.map(c => c.split("/")[1]).join(","));
  }
  if (mode === "resolve") core.setOutput("resolve", sha);
  if (pin) core.setOutput("approved", JSON.stringify(settings));
  if (datasetNumber) core.setOutput("datasetNumber", datasetNumber);
  core.setOutput("name", name);
  core.setOutput("sha", sha);
  core.setOutput("dataset", revision);
  const run = "https://github.com/" + owner + "/" + repo + "/actions/runs/" + context.runId;
  const label = multiple ? "Registry baseline (please confirm the revision)" : "Dataset";
  const status = revision ? "[" + label + "](" + dataset + "/tree/" + revision + ")" :
    "Dataset comparison pending. A reviewer can select a PR with `/check-adapter-oracle dataset=NUMBER`.";
  const labelRun = pin ? "oracle run" : "review plan";
  const next = pin ? "" : " No contributor code will run. Check the linked settings before posting the run command.";
  await reply(`[${name} ${labelRun}](` + run + ") for " + sha + ". " + status + next);
}

module.exports = { handle, candidates };
