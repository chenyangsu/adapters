'use strict';

// Only read text at the review's recorded commit. Never fetch a URL from the comment.
const fileQuery = `query($owner:String!, $name:String!, $expression:String!) {
  repository(owner:$owner, name:$name) {
    object(expression:$expression) { ... on Blob { isBinary isTruncated text } }
  }
}`;

function citations(row) {
  const sha = row.commit?.oid;
  if (!/^[a-f0-9]{40}$/.test(sha)) return [];
  const links = /https:\/\/github\.com\/([\w.-]+\/[\w.-]+)\/blob\/([a-f0-9]{7,40})\/(src\/[\w./-]{1,300}\.(?:py|sh|js|ts|toml|ya?ml|md|json))#L([1-9]\d{0,6})\b/g;
  const result = [];
  if (row.kind === 'inline' && Number.isSafeInteger(row.originalLine) && row.originalLine > 0 &&
      /^src\/[\w./-]{1,300}\.(?:py|sh|js|ts|toml|ya?ml|md|json)$/.test(row.path) &&
      !row.path.split('/').some(part => !part || part.startsWith('.'))) {
    result.push({ sha, path: row.path, line: row.originalLine });
  }
  for (const [, repo, prefix, path, line] of row.body.split('\n').filter(s => !/^\s*>/.test(s)).join('\n').matchAll(links)) {
    if (!row.url.startsWith('https://github.com/' + repo + '/pull/') || !sha.startsWith(prefix) ||
        path.split('/').some(part => !part || part.startsWith('.'))) continue;
    if (result.some(c => c.path === path && Math.abs(c.line - Number(line)) <= 12)) continue;
    result.push({ sha, path, line: Number(line) });
    if (result.length === 2) break;
  }
  return result;
}

function sourceReader(github, repo) {
  const cache = new Map();
  return async row => {
    const code = [];
    for (const citation of citations(row)) {
      const { sha, path, line } = citation;
      const expression = sha + ':' + path;
      if (!cache.has(expression)) {
        try {
          const res = await github.graphql(fileQuery, { ...repo, expression });
          const blob = res.repository.object;
          cache.set(expression, blob && !blob.isBinary && !blob.isTruncated &&
            typeof blob.text === 'string' && blob.text.length <= 250_000 ? blob.text : null);
        } catch {
          cache.set(expression, null);
        }
      }
      const text = cache.get(expression);
      if (!text) continue;
      const lines = text.split('\n');
      if (line > lines.length) continue;
      const start = Math.max(1, line - 12);
      const excerpt = lines.slice(start - 1, line + 12).join('\n');
      if (excerpt.trim() && excerpt.length <= 3000) code.push({ ...citation, start, text: excerpt });
    }
    return code;
  };
}

module.exports = { citations, sourceReader };
