// Adapted from oleg-koval/veto .github/scripts/contributor-governance.js.
const fs = require('node:fs');

const MARKER = '<!-- goose-owner-contributor-governance -->';

const normalize = (value) => String(value || '').trim().toLowerCase();
const stripComments = (text) => String(text || '').replace(/<!--[\s\S]*?(?:-->|$)/g, '');
const escapeRegExp = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

function classifyContributor(policy, login) {
  const blocked = policy.blacklist.find((entry) => normalize(entry.login) === normalize(login));
  if (blocked) return { classification: 'blacklisted', reason: blocked.reason };
  if (policy.whitelist.some((entry) => normalize(entry) === normalize(login))) {
    return { classification: 'whitelisted' };
  }
  return { classification: 'grey' };
}

function trustedAutomationEntry(policy, pullRequest) {
  const { user, head, base } = pullRequest;
  // head.repo is null when a fork was deleted, which must not count as this repository.
  if (!head.repo || normalize(head.repo.full_name) !== normalize(base.repo.full_name)) return undefined;
  return policy.settings.trusted_automation.find((entry) => (
    normalize(entry.login) === normalize(user.login) && head.ref.startsWith(entry.head_prefix)
  ));
}

// Returns the issue the PR closes, else the first one it mentions, in this repository only.
function linkedIssue(body, owner, repo) {
  const text = stripComments(body);
  const slug = `${escapeRegExp(owner)}/${escapeRegExp(repo)}`;
  const reference = `(?:https?://github\\.com/${slug}/issues/|(?<![\\w./-])${slug}#|(?<![\\w/&-])#)(\\d+)\\b`;
  const closing = new RegExp(`\\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\\s+${reference}`, 'i').exec(text);
  const match = closing || new RegExp(reference, 'i').exec(text);
  return match ? Number(match[1]) : undefined;
}

// Preserve line positions so evidence can include literal command output.
function markdownOutsideFences(lines) {
  let fence;
  return lines.map((line) => {
    if (fence) {
      const marker = line.trim();
      if (marker.startsWith(fence) && [...marker].every((ch) => ch === fence[0])) fence = undefined;
      return '';
    }
    const opening = /^\s*(`{3,}|~{3,})/.exec(line);
    if (!opening) return line;
    fence = opening[1];
    return '';
  });
}

function extractAcceptanceCriteria(body) {
  const text = markdownOutsideFences(stripComments(body).split(/\r?\n/)).join('\n');
  const header = /^#{1,6}[ \t]+acceptance criteria[ \t]*\r?$/im.exec(text);
  if (!header) return [];
  const rest = text.slice(header.index + header[0].length);
  const nextHeading = /^#{1,6}\s/m.exec(rest);
  const section = nextHeading ? rest.slice(0, nextHeading.index) : rest;
  return section.split(/\r?\n/)
    .map((line) => /^\s*[-*]\s+(.*)$/.exec(line))
    .map((match) => (match ? match[1].replace(/^\[[ xX]?\]/, '').trim() : ''))
    .filter(Boolean);
}

function missingEvidence(criteria, pullRequestBody) {
  const lines = stripComments(pullRequestBody).split(/\r?\n/);
  const markdown = markdownOutsideFences(lines);
  return criteria.filter((criterion) => {
    const start = markdown.findIndex((line) => {
      const heading = /^#{2,6}\s+criterion:(.*)$/i.exec(line);
      return heading && heading[1].trim() === criterion;
    });
    if (start === -1) return true;
    for (let i = start + 1; i < markdown.length; i++) {
      if (/^#{1,6}\s/.test(markdown[i])) return true;
      if (!/^\s*evidence:/i.test(markdown[i])) continue;
      if (markdown[i].replace(/^\s*evidence:/i, '').trim()) return false;
      for (let j = i + 1; j < lines.length; j++) {
        if (/^#{1,6}\s/.test(markdown[j])) return true;
        if (lines[j].trim()) return false;
      }
    }
    return true;
  });
}

async function lookupReputation(github, owner, repo, login) {
  const [user, history] = await Promise.all([
    github.rest.users.getByUsername({ username: login }),
    github.rest.search.issuesAndPullRequests({ q: `repo:${owner}/${repo} author:${login}`, per_page: 1 }),
  ]);
  return {
    account_age_days: Math.floor((Date.now() - Date.parse(user.data.created_at)) / 86400000),
    followers: user.data.followers,
    public_repositories: user.data.public_repos,
    prior_items_here: history.data.total_count,
  };
}

async function upsertComment(github, owner, repo, number, message) {
  const body = `${MARKER}\n${message}`;
  const comments = await github.paginate(github.rest.issues.listComments, {
    owner, repo, issue_number: number, per_page: 100,
  });
  const existing = comments.find((comment) => (
    comment.user && comment.user.login === 'github-actions[bot]' && String(comment.body || '').startsWith(MARKER)
  ));
  if (existing) await github.rest.issues.updateComment({ owner, repo, comment_id: existing.id, body });
  else await github.rest.issues.createComment({ owner, repo, issue_number: number, body });
}

async function checkIssueAndEvidence(github, owner, repo, pullRequest) {
  const number = linkedIssue(pullRequest.body, owner, repo);
  if (!number) return 'Link an issue in this repository, for example `Closes #123`.';
  let issue;
  try {
    issue = (await github.rest.issues.get({ owner, repo, issue_number: number })).data;
  } catch (error) {
    return `Linked issue #${number} could not be read (${error.status || error.message}).`;
  }
  if (issue.pull_request) return `#${number} is a pull request. Link an issue with acceptance criteria.`;
  const criteria = extractAcceptanceCriteria(issue.body);
  if (!criteria.length) return `Linked issue #${number} has no list under an "Acceptance criteria" heading.`;
  const missing = missingEvidence(criteria, pullRequest.body);
  if (missing.length) {
    return `These acceptance criteria have no evidence in the PR description:\n${missing.map((item) => `- ${item}`).join('\n')}`;
  }
  return '';
}

async function otherCommitAuthors(github, owner, repo, pullRequest) {
  const commits = await github.paginate(github.rest.pulls.listCommits, {
    owner, repo, pull_number: pullRequest.number, per_page: 100,
  });
  const names = commits
    .filter((commit) => normalize(commit.author && commit.author.login) !== normalize(pullRequest.user.login))
    // Backticks avoid notifying people who did not open this PR.
    .map((commit) => `\`${commit.author ? commit.author.login : 'an unlinked git identity'}\``);
  return [...new Set(names)];
}

async function run({ github, context, core, policyPath }) {
  const { owner, repo } = context.repo;
  const pullRequest = context.payload.pull_request;
  const { login } = pullRequest.user;
  const policy = JSON.parse(fs.readFileSync(policyPath, 'utf8'));
  const contributor = classifyContributor(policy, login);

  if (contributor.classification === 'blacklisted') {
    const message = `This PR is blocked by the contributor policy. Reason: ${contributor.reason}`;
    core.setFailed(message);
    await upsertComment(github, owner, repo, pullRequest.number, message);
    return;
  }
  if (contributor.classification === 'whitelisted') {
    core.notice(`Whitelisted contributor ${login}; governance checks skipped by policy.`);
    return;
  }
  const automation = trustedAutomationEntry(policy, pullRequest);
  if (automation) {
    core.notice(`Trusted automation ${login}: ${automation.reason}`);
    return;
  }

  const failure = await checkIssueAndEvidence(github, owner, repo, pullRequest);
  // Fail before commenting, so an API error while commenting cannot hide the result.
  if (failure) core.setFailed(failure);

  const reputation = await lookupReputation(github, owner, repo, login);
  core.notice(`Advisory reputation for ${login}: ${JSON.stringify(reputation)}`);
  await github.rest.issues.addLabels({
    owner, repo, issue_number: pullRequest.number, labels: [policy.settings.maintainer_review_label],
  });

  const authors = await otherCommitAuthors(github, owner, repo, pullRequest);
  const result = failure
    ? `**Not ready for review.** ${failure}\n\nEdit the PR description and this check runs again. See [CONTRIBUTING.md](https://github.com/${owner}/${repo}/blob/${context.payload.repository.default_branch}/CONTRIBUTING.md#pull-requests).`
    : '**Ready for maintainer review.** The linked issue and evidence are present. This check does not judge whether the evidence is correct.';
  const attribution = authors.length
    ? `\n\nSome commits were not authored by the PR account: ${authors.join(', ')}. Please explain this in the PR description.`
    : '';
  await upsertComment(github, owner, repo, pullRequest.number, `${result}${attribution}`);
}

module.exports = {
  classifyContributor,
  trustedAutomationEntry,
  linkedIssue,
  extractAcceptanceCriteria,
  missingEvidence,
  run,
};
