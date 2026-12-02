const MENTION = /(?<![\w-])@kodi-review(?![\w-])/i;
const REVIEW_ASK = /^[\s,:.!]*(?:review\b|$)/i;
const FORMAT_ASK = /^[\s,:.!]*(?:clang-format|clang|format)[\s,:.!]*$/i;
const HELP_ASK = /^[\s,:.!]*help[\s,:.!?]*$/i;
const SKIN_ASK = /^[\s,:.!]*skin\b/i;
const ADDON_ASK = /^[\s,:.!]*addon\b/i;
const AGAIN = /\bagain\b/i;
const QUOTED = /```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`|<!--[\s\S]*?-->|^[ \t]*>[^\n]*/gm;

/** Return a comment's own words, without code, quoted lines or HTML comments. */
export function spoken(body) {
  return body.replace(QUOTED, " ");
}
const STRANGERS = new Set(["NONE", "FIRST_TIMER", "FIRST_TIME_CONTRIBUTOR", "MANNEQUIN"]);
const OPEN_MODES = new Set(["format", "skin", "addon", "help"]);
const SKIN_REPO_MODES = new Set(["skin", "help"]);
const ADDON_REPO_MODES = new Set(["review", "addon", "help"]);
const CHECK_ACTIONS = new Set(["opened", "reopened", "synchronize"]);
const AUTO_ACTIONS = new Set(["opened", "reopened", "ready_for_review"]);
const BOT = "kodi-review[bot]";
const FINDING = /^\*\*(Serious|Moderate|Minor)\b/;
const SUMMARY = /^<!-- kodi-review sha=/;
const SKIN_CHECK = /^<!-- kodi-review skin /;
const OPEN_PROBLEMS = /^### [^\n]* · \d+ problems?\b/m;

/** Verify GitHub's HMAC signature of the raw request body. */
export async function verify(secret, body, signature) {
  const hex = /^sha256=([0-9a-f]{64})$/.exec(signature || "");
  if (!secret || !hex) return false;
  const encoder = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", encoder.encode(secret),
    { name: "HMAC", hash: "SHA-256" }, false, ["verify"]);
  const digest = Uint8Array.from(hex[1].match(/../g), (pair) => parseInt(pair, 16));
  return crypto.subtle.verify("HMAC", key, digest, encoder.encode(body));
}

const ASKS = [["format", FORMAT_ASK], ["help", HELP_ASK], ["skin", SKIN_ASK],
  ["addon", ADDON_ASK], ["review", REVIEW_ASK]];

/** Return the thread a comment event is on, the comment's kind and whether it is an issue. */
function commentThread(event, payload) {
  if (event === "issue_comment") {
    return { pr: payload.issue, kind: "issue", onIssue: !payload.issue?.pull_request };
  }
  if (event === "pull_request_review_comment") {
    return { pr: payload.pull_request, kind: "review", onIssue: false };
  }
  return null;
}

/** Return the command the text after an opening mention asks for, else answer for a question. */
function askedCommand(after) {
  const asked = ASKS.find(([, pattern]) => pattern.test(after));
  return asked ? asked[0] : "answer";
}

/** Whether the repository, or an issue thread in it, rules the command out. */
function repoRefuses(mode, onIssue, skinRepo, addonRepo) {
  const repoRule = addonRepo ? onIssue || !ADDON_REPO_MODES.has(mode) : mode === "addon";
  return repoRule || ((onIssue || skinRepo) && (!SKIN_REPO_MODES.has(mode) || !skinRepo));
}

/** Return a new mention's inputs, or null; mode refuse when repo, page or asker rules it out. */
export function trigger(event, payload, allowed, skinRepos = [], addonRepos = []) {
  if (payload.action !== "created" || !allowed.includes(payload.repository?.full_name)) return null;
  const comment = payload.comment;
  const words = spoken(comment?.body || "");
  if (!comment || comment.user?.type === "Bot" || !MENTION.test(words)) return null;
  const thread = commentThread(event, payload);
  if (!thread?.pr) return null;
  const { pr, kind, onIssue } = thread;
  const at = MENTION.exec(words).index;
  const after = words.slice(at + "@kodi-review".length);
  const mode = words.slice(0, at).trim() ? "answer" : askedCommand(after);
  const repo = payload.repository.full_name;
  const again = (mode === "skin" || mode === "addon") && AGAIN.test(after.split("\n", 1)[0]);
  const refused = pr.state !== "open"
    || repoRefuses(mode, onIssue, skinRepos.includes(repo), addonRepos.includes(repo))
    || ((!OPEN_MODES.has(mode) || again) && STRANGERS.has(comment.author_association));
  return { pr: String(pr.number), repo, comment: `${kind}/${comment.id}`,
    mode: refused ? "refuse" : mode, source: onIssue ? "issue" : "mention" };
}

/** Return the bot's newest review summary and newest skin check on a pull request, null if none. */
async function latestChecks(repo, number, get) {
  const found = { summary: null, skin: null };
  for (let page = 1; page <= 5; page++) {
    const items = await get(`/repos/${repo}/issues/${number}/comments?per_page=100&page=${page}`);
    if (!Array.isArray(items)) return found;
    for (const c of items.filter((item) => item.user?.login === BOT)) {
      if (SUMMARY.test(c.body || "")) found.summary = c;
      if (SKIN_CHECK.test(c.body || "")) found.skin = c;
    }
    if (items.length < 100) return found;
  }
  return found;
}

/** Return the runs a pull request opening, push, base change or leaving draft starts, or null. */
async function prRuns(payload, get, skinRepo, addonRepo, autoRepo) {
  const repo = payload.repository.full_name;
  const pr = payload.pull_request;
  const run = (mode) => ({ pr: String(pr.number), repo, comment: "", mode, source: "push" });
  const retargeted = payload.action === "edited" && Boolean(payload.changes?.base);
  const checked = CHECK_ACTIONS.has(payload.action) || retargeted;
  if (skinRepo) return checked ? [run("skin")] : null;
  const runs = addonRepo && checked ? ["addon"] : [];
  if (autoRepo && AUTO_ACTIONS.has(payload.action) && !pr.draft && pr.user?.type !== "Bot") {
    runs.push("review");
  }
  if (payload.action === "synchronize") {
    const { summary, skin } = await latestChecks(repo, pr.number, get);
    if (summary && OPEN_PROBLEMS.test(summary.body)) runs.push("review");
    if (skin) runs.push("skin");
  }
  return runs.length ? runs.map(run) : null;
}

/** Return the answer run for a non-stranger's reply to one of the bot's findings, else null. */
async function replyRuns(event, payload, get) {
  const comment = payload.comment;
  if (event !== "pull_request_review_comment" || payload.action !== "created"
      || !comment?.in_reply_to_id || comment.user?.type === "Bot"
      || STRANGERS.has(comment.author_association)) return null;
  const repo = payload.repository.full_name;
  const parent = await get(`/repos/${repo}/pulls/comments/${comment.in_reply_to_id}`);
  return parent?.user?.login === BOT && FINDING.test(parent.body || "")
    ? [{ pr: String(payload.pull_request.number), repo, comment: `review/${comment.id}`,
      mode: "answer", source: "reply" }] : null;
}

/** Return the runs for a pull request event or a finding's reply, null if none. */
export async function followUp(event, payload, allowed, get, skinRepos = [], addonRepos = [],
  autoRepos = []) {
  const repo = payload.repository?.full_name;
  const pr = payload.pull_request;
  if (!allowed.includes(repo) || !pr || pr.state !== "open") return null;
  const addonRepo = addonRepos.includes(repo);
  if (event === "pull_request") {
    return prRuns(payload, get, skinRepos.includes(repo), addonRepo, autoRepos.includes(repo));
  }
  return addonRepo ? null : replyRuns(event, payload, get);
}

/** Read a public GitHub API path as JSON, without the token if it is refused; null on failure. */
async function readGitHub(path, token) {
  const headers = { Accept: "application/vnd.github+json", "User-Agent": "kodi-review-relay",
    "X-GitHub-Api-Version": "2022-11-28" };
  let reply = await fetch(`https://api.github.com${path}`,
    { headers: { ...headers, Authorization: `Bearer ${token}` } });
  if ([401, 403, 404].includes(reply.status)) {
    reply = await fetch(`https://api.github.com${path}`, { headers });
  }
  return reply.ok ? reply.json() : null;
}

/** Dispatch a bot repo workflow on main; return GitHub's reply. */
function dispatch(env, workflow, inputs) {
  const url = `https://api.github.com/repos/${env.BOT_REPO}/actions/workflows/${workflow}`;
  return fetch(`${url}/dispatches`, {
    method: "POST",
    headers: { Authorization: `Bearer ${env.DISPATCH_TOKEN}`,
      Accept: "application/vnd.github+json", "User-Agent": "kodi-review-relay",
      "X-GitHub-Api-Version": "2022-11-28" },
    body: JSON.stringify(inputs ? { ref: "main", inputs } : { ref: "main" }),
  });
}

export default {
  /** Start the redelivery job on the relay's cron, every ten minutes. */
  async scheduled(controller, env) {
    const reply = await dispatch(env, "redeliver.yml");
    console.log(reply.ok ? "redelivery job started"
      : `redelivery job not started: ${reply.status} ${(await reply.text()).slice(0, 300)}`);
  },

  /** Handle a fetch: dispatch runs for a signed mention, reply or pull request event. */
  async fetch(request, env) {
    if (request.method !== "POST" || new URL(request.url).pathname !== "/github") {
      return new Response("Not found", { status: 404 });
    }
    const body = await request.text();
    const delivery = request.headers.get("x-github-delivery") || "no id";
    if (!(await verify(env.WEBHOOK_SECRET, body, request.headers.get("x-hub-signature-256")))) {
      console.log(`${delivery}: bad signature`);
      return new Response("Bad signature", { status: 401 });
    }
    const event = request.headers.get("x-github-event");
    const payload = JSON.parse(body);
    const number = payload.pull_request?.number ?? payload.issue?.number ?? "-";
    const repo = payload.repository?.full_name;
    const label = `${delivery} ${event}.${payload.action} ${repo}#${number}`;
    const allowed = env.ALLOWED_REPOS.split(/\s+/);
    const skinRepos = (env.SKIN_REPOS || "").split(/\s+/);
    const addonRepos = (env.ADDON_REPOS || "").split(/\s+/);
    const autoRepos = (env.AUTO_REVIEW_REPOS || "").split(/\s+/);
    const asked = trigger(event, payload, allowed, skinRepos, addonRepos);
    const runs = asked ? [asked] : await followUp(event, payload, allowed,
      (path) => readGitHub(path, env.DISPATCH_TOKEN), skinRepos, addonRepos, autoRepos);
    if (!runs) {
      console.log(`${label}: ignored`);
      return new Response("Ignored", { status: 202 });
    }
    const replies = await Promise.all(runs.map((inputs) => dispatch(env, "review.yml", inputs)));
    const failed = replies.find((reply) => !reply.ok);
    const modes = runs.map((inputs) => inputs.mode).join(", ");
    console.log(failed ? `${label}: ${modes} not dispatched, ${failed.status} `
      + (await failed.text()).slice(0, 300) : `${label}: dispatched ${modes}`);
    return new Response(failed ? `Dispatch failed: ${failed.status}` : "Dispatched",
      { status: failed ? 502 : 202 });
  },
};
