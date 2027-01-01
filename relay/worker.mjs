const MENTION = /(?<![\w-])@kodi-review(?![\w-])/i;
const REVIEW_ASK = /^[\s,:.!]*(?:review\b|$)/i;
const FORMAT_ASK = /^[\s,:.!]*commits?[\s,:.!]*$/i;
const HELP_ASK = /^[\s,:.!]*help[\s,:.!?]*$/i;
const STATUS_ASK = /^[\s,:.!]*status[\s,:.!?]*$/i;
const SKIN_ASK = /^[\s,:.!]*skin\b/i;
const ADDON_ASK = /^[\s,:.!]*addon\b/i;
const FULL_ASK = /^[\s,:.!]*full\b/i;
const FEEDBACK_ASK = /^[\s,:.!]*feedback\b/i;
const FEEDBACK_LATER = /^[ \t]*@kodi-review[\s,:.!]*feedback\b/im;
const AGAIN = /\bagain\b/i;
const QUOTED = /```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`|<!--[\s\S]*?-->|^[ \t]*>[^\n]*/gm;

/** Return a comment's own words, without code, quoted lines or HTML comments. */
export function spoken(body) {
  return body.replace(QUOTED, " ");
}
const STRANGERS = new Set(["NONE", "FIRST_TIMER", "FIRST_TIME_CONTRIBUTOR", "MANNEQUIN"]);
const OWNER_ID = 3333139;
const OPEN_MODES = new Set(["format", "skin", "addon", "help", "status", "feedback"]);
const SKIN_REPO_MODES = new Set(["skin", "help", "feedback"]);
const ADDON_REPO_MODES = new Set(["review", "answer", "full", "addon", "help", "status",
  "feedback"]);
const CHECK_ACTIONS = new Set(["opened", "reopened", "synchronize"]);
const AUTO_ACTIONS = new Set(["opened", "reopened", "ready_for_review"]);
const WEBLATE = "weblate";
const BOT = "kodi-review[bot]";
const FINDING = /^\*\*(Serious|Moderate|Minor)\b/;
const SETTLED = /^\*\*(Fixed in|Withdrawn:|Accepted by)[^\n]*\n\n\*\*(Serious|Moderate|Minor)\b/;
const STANDS = /^<!-- kodi-review stands -->/;
const SUMMARY = /^<!-- kodi-review sha=(\S*)/;
const CHECK_COMMENT = /^<!-- kodi-review (?:format sha=|skin |addon )/;
const FINISHED_SUMMARY = /^<!-- kodi-review sha=(\S*) -->\n### /;
const AFTER_MERGE =
  /^<!-- kodi-review sha=\S+ -->\n### (?:Found after the merge · (.+)|Review done\n)/;
const MASTERS = /<!-- kodi-review masters=([\d,]+) -->$/;
const LAYOUT = /<!-- kodi-review layout=(\d+) -->/;
const TIER_NEEDS = /^- \*\*Tier:\*\* .*\n((?: {2}- .*\n)*)/m;
const NAMED_DAY = new RegExp("\\b(?:January|February|March|April|May|June|July|August|September"
  + "|October|November|December) \\d{1,2}\\b", "g");
const SHOWN_BUILDS = new RegExp("^(?:- \\*\\*Test builds:\\*\\*|> \\*\\*Test builds) "
  + "(?<state>pending|not started|failing)(?:\\*\\*)?(?: at \\[[^\\]\\n]*\\]\\(\\S*?/commit/"
  + "(?<commit>[0-9a-f]{40})\\))?[^\\n]*?(?:\\[Jenkins\\]\\((?<url>\\S+?)\\)[^\\n]*)?$", "m");
const BUILDS_UNFINISHED = new Set(["PENDING", "EXPECTED"]);
const NOT_BUILDS = /^(?:CodeRabbit|Mergeable|rules|CodeQL|prune|Analyze \(.+\))$/;
const RULE_ACTIONS = new Set(["labeled", "unlabeled", "milestoned", "demilestoned"]);
const HIDDEN = /<!--[\s\S]*?-->/g;
const TIER_ANSWER = /proposed tier\W*([^\n]*)/i;
const OUTLINED = /^(?:#{1,6} |\*\*[^*]+\*\*:?$|[-*] *\[[ xX]{0,3}\])|breaking(?:[- ]change|:)/i;
const VERDICT_STATES = new Set(["approved", "changes_requested"]);
const SKIN_CHECK = /^<!-- kodi-review skin /;
const OPEN_PROBLEMS = /^### [^\n]* · \d+ problems?\b/m;
const LIMIT_NOTE = /^<!-- kodi-review refused (limit|queued) until=(\S+) -->/;
const LIMIT_BOX = /<!-- kodi-review limit until=(\S+) -->/;
const UNASKED = /<!-- kodi-review (?:refused )?unasked -->/;
const STOP_LABEL = "don't merge";
// review.py's UNASKED_LINES
const UNASKED_LINES = 1500;
const INSIDERS = new Set(["OWNER", "MEMBER", "COLLABORATOR"]);
const REVIEW_RUN = /^(\S+#\d+) (?:review|addon)$/;
const WAITING_STARTS = 3;
// time for a review in parts to finish
const REPORT_TIME = 90 * 60000;
const MINUTE = 60000;
const HOUR = 3600000;
const DAY = 24 * HOUR;
const CLOSES_WAIT = 2 * HOUR;
const CLAIMED_WAIT = 10 * MINUTE;
// for more replies by the same person: since the last one, and at most since the first
const REPLY_WAIT = MINUTE / 2;
const REPLY_MOST = 3 * MINUTE;
const RUN_REPLIES = 10;
// by re-reviews in the last day: hours without a push before the next, most after the first push
const SETTLE = [{ wait: 2, most: 6 }, { wait: 2, most: 6 }, { wait: 4, most: 12 },
  { wait: 8, most: 12 }, { wait: 12, most: 12 }];
const WEEK = 7 * DAY;
const POLL_CRON = "* * * * *";
const POLL_DISPATCHES = 20;
const OPEN_WAIT = "NOT EXISTS (SELECT 1 FROM threads WHERE threads.repo = waiting.repo "
  + "AND threads.pr = waiting.pr AND closed = 1)";
const SWEEP_CRON = "17 4 * * *";
const SWEEP_DAYS = 30;
// with its search pages, a run stays under the Workers free plan's 50 subrequests
const SWEEP_PAGES = 5;
const SWEEP_DISPATCHES = 30;
const SWEEP_QUERY = `query($q: String!, $after: String) {
  search(query: $q, type: ISSUE, first: 100, after: $after) {
    pageInfo { hasNextPage endCursor } nodes { ... on PullRequest { number headRefOid } } } }`;
const OIDC_ISSUER = "https://token.actions.githubusercontent.com";
const RECORDER = ".github/workflows/review.yml@refs/heads/main";
const SHA = /^[0-9a-f]{40}$/;
const REACTION_FIELDS = `
  down: reactions(content: THUMBS_DOWN, first: 50) { nodes { user { login } } }
  up: reactions(content: THUMBS_UP, first: 50) { nodes { user { login } } }`;
const REACTIONS_QUERY = `query($ids: [ID!]!) { nodes(ids: $ids) {
  ... on PullRequestReviewComment { ${REACTION_FIELDS} }
  ... on IssueComment { ${REACTION_FIELDS} } } }`;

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

/** Decode a base64url string to bytes. */
function base64url(text) {
  return Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")),
    (char) => char.charCodeAt(0));
}

/** Return the claims of an Actions OIDC token from the review workflow on main, else null. */
export async function actionsClaims(token, audience, botRepo, keys, now = Date.now() / 1000) {
  const parts = (token || "").split(".");
  if (parts.length !== 3) return null;
  let header, claims, signature;
  try {
    [header, claims] = parts.slice(0, 2)
      .map((part) => JSON.parse(new TextDecoder().decode(base64url(part))));
    signature = base64url(parts[2]);
  } catch {
    return null;
  }
  const jwk = header?.alg === "RS256" && (await keys())?.keys?.find((k) => k.kid === header.kid);
  if (!jwk) return null;
  const algorithm = { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" };
  const key = await crypto.subtle.importKey("jwk", jwk, algorithm, false, ["verify"]);
  const signed = await crypto.subtle.verify(algorithm, key, signature,
    new TextEncoder().encode(`${parts[0]}.${parts[1]}`));
  const trusted = signed && claims?.iss === OIDC_ISSUER && [claims.aud].flat().includes(audience)
    && claims.exp > now && (claims.nbf ?? 0) <= now + 60 && claims.repository === botRepo
    && claims.workflow_ref === `${botRepo}/${RECORDER}`;
  return trusted ? claims : null;
}

/** Fetch GitHub Actions' OIDC signing keys; null on an error reply. */
async function actionsKeys() {
  const reply = await fetch(`${OIDC_ISSUER}/.well-known/jwks`,
    { headers: { "User-Agent": "kodi-review-relay" } });
  return reply.ok ? reply.json() : null;
}

/** Whether the review workflow on main sent the request, and there is a store to keep it in. */
async function fromWorkflow(request, env) {
  const token = /^Bearer (\S+)$/.exec(request.headers.get("authorization") || "")?.[1];
  const audience = new URL(request.url).origin;
  return Boolean(env.DB && await actionsClaims(token, audience, env.BOT_REPO, actionsKeys));
}

/** Record the usage reading a run reports; refuse a bad one. */
async function recordReading(report, env, now = Date.now()) {
  if (!(report?.used >= 0) || !(report.reset > 0)) return new Response("Bad report", { status: 400 });
  const { used, reset } = report;
  await env.DB.prepare("INSERT OR REPLACE INTO plan (key, value) VALUES ('reading', ?)")
    .bind(JSON.stringify({ used, reset, at: now / 1000 })).run();
  return new Response("Recorded", { status: 201 });
}

/** Record a commits check a run reports; refuse a bad one. */
async function recordChecked(report, env) {
  if (!env.ALLOWED_REPOS.split(/\s+/).includes(report?.repo) || !Number.isInteger(report.pr)
      || !SHA.test(report.head ?? "") || !Number.isInteger(report.rules)) {
    return new Response("Bad report", { status: 400 });
  }
  await env.DB.prepare("INSERT INTO threads (repo, pr, commits_sha, commits_rules) "
    + "VALUES (?, ?, ?, ?) ON CONFLICT DO UPDATE SET commits_sha = excluded.commits_sha, "
    + "commits_rules = excluded.commits_rules")
    .bind(report.repo, report.pr, report.head, report.rules).run();
  console.log(`${report.repo}#${report.pr}: commits of ${report.head.slice(0, 12)} recorded`);
  return new Response("Recorded", { status: 201 });
}

/** Record a reply: say if a review on the shortest wait reads it; all fixes claimed start it. */
async function recordReply(report, env, now = Date.now()) {
  const { repo, pr, claimed } = report ?? {};
  if (!env.ALLOWED_REPOS.split(/\s+/).includes(repo) || !Number.isInteger(pr)
      || typeof claimed !== "boolean") {
    return new Response("Bad report", { status: 400 });
  }
  const row = await env.DB.prepare("SELECT 1 FROM waiting WHERE repo = ? AND pr = ? "
    + "AND latest IS NOT NULL").bind(repo, pr).first();
  if (!row || !await shortWait(repo, pr, env, now)) return new Response("Later");
  if (claimed) {
    await env.DB.prepare("UPDATE waiting SET due = min(due, ?) WHERE repo = ? AND pr = ?")
      .bind(noteTime(now + CLAIMED_WAIT), repo, pr).run();
    console.log(`${repo}#${pr}: every finding claimed fixed, review starts within 10 minutes`);
  }
  return new Response("Soon");
}

/** Whether a pull request's re-review has the shortest wait, by the day's count and the usage. */
async function shortWait(repo, pr, env, now) {
  const { recent } = await latestChecks(repo, pr,
    (path) => readGitHub(path, env.DISPATCH_TOKEN));
  const step = SETTLE[Math.min(recent, SETTLE.length - 1)];
  return step.wait === SETTLE[0].wait && await settleTimes(env.DB, step, now) === step;
}

const ASKS = [["format", FORMAT_ASK], ["help", HELP_ASK], ["status", STATUS_ASK],
  ["skin", SKIN_ASK], ["addon", ADDON_ASK], ["full", FULL_ASK], ["feedback", FEEDBACK_ASK],
  ["review", REVIEW_ASK]];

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
  const repoRule = addonRepo ? onIssue || !ADDON_REPO_MODES.has(mode)
    : mode === "addon" || mode === "full";
  return repoRule || ((onIssue || skinRepo) && (!SKIN_REPO_MODES.has(mode) || !skinRepo));
}

/** Return what a comment asks for and the text after its first mention, or null without one. */
function askIn(body) {
  const words = spoken(body || "");
  const at = MENTION.exec(words)?.index;
  if (at === undefined) return null;
  const after = words.slice(at + "@kodi-review".length);
  const opening = words.slice(0, at).trim() ? "answer" : askedCommand(after);
  const later = opening === "answer" && FEEDBACK_LATER.test(words);
  return { mode: later ? "feedback" : opening, after };
}

/** Whether the event brings an ask: a new comment, or its writer's edit to ask something else. */
function newAsk({ action, changes, comment, sender }) {
  return action === "created" || action === "edited" && changes?.body !== undefined
    && sender?.login === comment?.user?.login
    && askIn(changes.body.from)?.mode !== askIn(comment.body)?.mode;
}

/** Whether the pull request's author wrote the comment as a reply in a line comment's thread. */
function authorReply(comment, pr) {
  return Boolean(comment.in_reply_to_id && pr.user?.login) && comment.user?.login === pr.user.login;
}

/** Whether the commenter is new to the repository and isn't the bot's owner. */
function isStranger(comment) {
  return STRANGERS.has(comment.author_association) && comment.user?.id !== OWNER_ID;
}

/** Whether the asker lacks what the command needs; review.py checks real write access later. */
function askerRefused({ mode, after }, comment, pr) {
  const again = (mode === "skin" || mode === "addon") && AGAIN.test(after.split("\n", 1)[0]);
  return (!OPEN_MODES.has(mode) || again) && isStranger(comment)
    && !(mode === "answer" && authorReply(comment, pr));
}

/** Return a new ask's inputs, or null; mode refuse when repo, page or asker rules it out. */
export function trigger(event, payload, allowed, skinRepos = [], addonRepos = []) {
  if (!newAsk(payload) || !allowed.includes(payload.repository?.full_name)) return null;
  const comment = payload.comment;
  const asked = askIn(comment?.body);
  if (!asked || comment.user?.type === "Bot") return null;
  const thread = commentThread(event, payload);
  if (!thread?.pr) return null;
  const { pr, kind, onIssue } = thread;
  const { mode } = asked;
  const repo = payload.repository.full_name;
  // feedback on a finding stays useful after the merge
  const refused = pr.state !== "open" && mode !== "feedback"
    || repoRefuses(mode, onIssue, skinRepos.includes(repo), addonRepos.includes(repo))
    || askerRefused(asked, comment, pr);
  const run = { pr: String(pr.number), repo, comment: `${kind}/${comment.id}`,
    mode: refused ? "refuse" : mode, source: onIssue ? "issue" : "mention" };
  // a full review runs in the review queue
  return run.mode === "full" ? { ...run, mode: "review", full_addon: "true" } : run;
}

/** Return newest summary and skin check, whether reviews need an ask, and re-reviews in a day. */
async function latestChecks(repo, number, get) {
  const said = [];
  for (let page = 1; page <= 5; page++) {
    const items = await get(`/repos/${repo}/issues/${number}/comments?per_page=100&page=${page}`);
    if (!Array.isArray(items)) break;
    said.push(...items.filter((item) => item.user?.login === BOT));
    if (items.length < 100) break;
  }
  const summaries = said.filter((c) => SUMMARY.test(c.body || ""));
  const newest = summaries.at(-1) ?? said.find((c) => UNASKED.test(c.body || ""));
  return { summary: summaries.at(-1) ?? null, unasked: UNASKED.test(newest?.body || ""),
    skin: said.findLast((c) => SKIN_CHECK.test(c.body || "")) ?? null,
    recent: summaries.slice(1).filter((c) => Date.parse(c.created_at) > Date.now() - DAY).length };
}

/** Whether the bot has posted a finished review on the pull request. */
async function reviewed(db, repo, number) {
  const { results } = await db.prepare("SELECT 1 FROM threads WHERE repo = ? AND pr = ? "
    + "AND layout IS NOT NULL").bind(repo, number).all();
  return results.length > 0;
}

/** Return the runs a pull request event starts, or null; store the wait of a held review. */
async function prRuns(payload, get, skinRepo, autoRepo, db) {
  const repo = payload.repository.full_name;
  const pr = payload.pull_request;
  const run = pushRun(payload);
  const retargeted = edited(payload, "base");
  const retitled = edited(payload, "title");
  const checked = CHECK_ACTIONS.has(payload.action) || retargeted;
  if (skinRepo) return checked ? [run("skin")] : null;
  const runs = checkRuns(payload, checked);
  const ruled = RULE_ACTIONS.has(payload.action) || retitled || retiered(payload)
    || refilled(payload) || autoRepo && payload.action === "converted_to_draft";
  if (ruled && db && await reviewed(db, repo, pr.number)) runs.push("refresh");
  if (autoRepo) runs.push(...await openRuns(payload, get, db));
  if (payload.action === "synchronize") {
    runs.push(...await pushRuns(repo, pr, autoRepo, get, autoRepo ? db : null));
  }
  return runs.length ? runs.map(run) : null;
}

/** Whether the event takes the label off that kept a pull request's reviews waiting for an ask. */
async function unstopped({ action, label, pull_request: pr, repository }, get) {
  return action === "unlabeled" && label?.name?.toLowerCase() === STOP_LABEL
    && (await latestChecks(repository.full_name, pr.number, get)).unasked;
}

/** Return review an event starts on a person's PR, held on a large draft; store a reopen's wait. */
async function openRuns(payload, get, db) {
  const { action, pull_request: pr, repository: { full_name: repo } } = payload;
  if (AUTO_ACTIONS.has(action) && isLargeDraft(pr)) return [{ mode: "review", wait: "draft" }];
  if (noAutoReview(pr)) return [];
  if (await unstopped(payload, get)) return ["review"];
  if (edited(payload, "base")) return db && !await reviewed(db, repo, pr.number) ? ["review"] : [];
  if (action === "reopened" && db) return reopenRuns(repo, pr, get, db);
  return AUTO_ACTIONS.has(action) ? ["review"] : [];
}

/** Whether the pull request gets no automatic review: a draft, or opened by a bot or Weblate. */
function noAutoReview(pr) {
  return pr.draft || pr.user?.login === WEBLATE || pr.user?.type === "Bot";
}

/** Whether the PR is a large draft not by a member or bot, whose builds review.py may stop. */
function isLargeDraft(pr) {
  return pr.draft && pr.user?.type !== "Bot" && !INSIDERS.has(pr.author_association)
    && pr.additions + pr.deletions > UNASKED_LINES;
}

/** Whether the pull request is under an hour old, when its first review may still be running. */
function isNew(pr) {
  return Date.now() - Date.parse(pr.created_at) < HOUR;
}

/** Return the row naming the commit a pull request's stored wait is for, null without one. */
function waitRow(db, repo, pr) {
  return db.prepare("SELECT head FROM waiting WHERE repo = ? AND pr = ?")
    .bind(repo, pr.number).first();
}

/** Whether a stored wait is for the pull request's newest code; one naming no commit is. */
function covers(row, pr) {
  return Boolean(row) && (!row.head || row.head === pr.head.sha);
}

/** Return the review a reopened PR starts, none if a wait covers it; store newer code's wait. */
async function reopenRuns(repo, pr, get, db) {
  const row = await waitRow(db, repo, pr);
  if (covers(row, pr)) return [];
  const { summary, recent } = await latestChecks(repo, pr.number, get);
  const [, read] = SUMMARY.exec(summary?.body || "") || [];
  if (!row && (!read || read === pr.head.sha)) return ["review"];
  // a wait that ran out while closed is over, one still running keeps its latest time
  await db.prepare("DELETE FROM waiting WHERE repo = ? AND pr = ? AND latest <= ?")
    .bind(repo, pr.number, noteTime(Date.now())).run();
  return [{ mode: "review", wait: await holdPush(db, repo, pr, recent) }];
}

/** Whether the event edits that part of the pull request: its base, title or description. */
function edited(payload, field) {
  return payload.action === "edited" && Boolean(payload.changes?.[field]);
}

/** Whether the event edits the description's proposed tier. */
function retiered(payload) {
  const proposed = (body) => TIER_ANSWER.exec((body || "").replace(HIDDEN, ""))?.[1].trim();
  return edited(payload, "body")
    && proposed(payload.changes.body.from) !== proposed(payload.pull_request.body);
}

/** Return a description's headings, checkboxes and break lines, a mark wherever text stands. */
function outline(body) {
  return (body || "").replace(HIDDEN, "").split("\n").map((line) => line.trim())
    .map((line) => (OUTLINED.test(line) ? line : line && "text")).filter(Boolean)
    .filter((line, i, all) => line !== all[i - 1]).join("\n");
}

/** Whether a person's edit changes which parts of the description template are filled in. */
function refilled(payload) {
  return edited(payload, "body") && payload.sender?.type !== "Bot"
    && outline(payload.changes.body.from) !== outline(payload.pull_request.body);
}

/** Return a function giving the inputs an event dispatches a mode, or a held review, with. */
function pushRun(payload) {
  return (run) => ({ pr: String(payload.pull_request.number), repo: payload.repository.full_name,
    comment: "", source: "push", ...(run.wait ? run : { mode: run }) });
}

/** Return runs an add-on PR event starts, or null; on auto repos store a held review's wait. */
async function addonRuns(payload, get, autoRepo, db) {
  const checked = CHECK_ACTIONS.has(payload.action) || edited(payload, "base")
    || edited(payload, "title") || autoRepo && payload.action === "ready_for_review";
  const wait = checked && autoRepo && db ? await checkWait(payload, get, db) : "";
  const runs = checked ? [wait ? { mode: "addon", wait } : "addon"] : [];
  if (payload.action === "synchronize" && !autoRepo) {
    runs.push(...await pushRuns(payload.repository.full_name, payload.pull_request, false, get));
  }
  return runs.length ? runs.map(pushRun(payload)) : null;
}

/** Return an add-on check's review wait, stored if new: a time, "true" to start none, or "". */
async function checkWait(payload, get, db) {
  const { action, pull_request: pr, repository: { full_name: repo } } = payload;
  if (noAutoReview(pr)) return "";
  if (action === "synchronize") {
    const again = isNew(pr) || await reviewed(db, repo, pr.number);
    // the daily limit takes the place of the longer steps
    return again ? holdPush(db, repo, pr, 0) : "";
  }
  if (action === "reopened") {
    const [run] = await reopenRuns(repo, pr, get, db);
    return run ? run.wait ?? "" : "true";
  }
  if (covers(await waitRow(db, repo, pr), pr)) return "true";
  // the check may read a push made right after the new title
  const retitled = edited(payload, "title") && !edited(payload, "base");
  return retitled && await reviewed(db, repo, pr.number) ? "true" : "";
}

/** Return the commits check when a PR leaves draft, or off draft opens, is pushed or retargets. */
function checkRuns(payload, checked) {
  const ready = checked && !payload.pull_request.draft || payload.action === "ready_for_review";
  return ready ? ["format"] : [];
}

/** Return an event's runs; hold its review, storing the wait, while the PR has one running. */
async function oneReview(runs, payload, db, underWay) {
  const { action, pull_request: pr, repository: { full_name: repo } } = payload;
  const start = runs.find(({ mode, wait }) => !wait && (mode === "review" || mode === "addon"));
  // the running review's summary ends any wait for its commit, which a retarget keeps
  if (!start || action === "opened" || edited(payload, "base") || noAutoReview(pr)
      || !(await underWay()).has(`${repo}#${pr.number}`)) return runs;
  const wait = await holdPush(db, repo, pr, 0);
  return runs.map((run) => (run === start ? { ...run, wait } : run));
}

/** Return a push's review; with a store, held unless first, or needing an ask with none waiting. */
async function pushedReview(repo, pr, { summary, unasked, recent }, db) {
  // review.py looks at each push if its review still needs an ask, unless one asked for waits
  const held = db && (unasked ? await waitRow(db, repo, pr) : summary || isNew(pr));
  return held ? { mode: "review", wait: await holdPush(db, repo, pr, recent) } : "review";
}

/** Return modes a push starts by latest checks; a review on a draft waits for it to end. */
async function pushRuns(repo, pr, autoRepo, get, db = null) {
  const checks = await latestChecks(repo, pr.number, get);
  const { summary, skin } = checks;
  const modes = [];
  const auto = pr.user?.login !== WEBLATE
    && (summary || !pr.draft && pr.user?.type !== "Bot");
  if (autoRepo && pr.draft) {
    if (summary && auto || isLargeDraft(pr)) modes.push({ mode: "review", wait: "draft" });
  } else if (autoRepo ? auto : summary && OPEN_PROBLEMS.test(summary.body)) {
    modes.push(await pushedReview(repo, pr, checks, db));
  }
  if (skin) modes.push("skin");
  return modes;
}

/** Hold a re-review; return latest start, led by count and hours past two, or "later" by usage. */
async function holdPush(db, repo, pr, recent, now = Date.now()) {
  const step = SETTLE[Math.min(recent, SETTLE.length - 1)];
  const times = await settleTimes(db, step, now);
  const hold = db.prepare("INSERT INTO waiting (repo, pr, due, latest, head) "
    + "VALUES (?, ?, ?, ?, ?) ON CONFLICT (repo, pr) DO UPDATE SET head = excluded.head, starts = 0, "
    + "due = CASE WHEN starts > 0 THEN excluded.due WHEN latest IS NULL THEN due "
    + "ELSE min(excluded.due, latest) END, "
    + "latest = CASE WHEN starts > 0 THEN excluded.latest ELSE latest END RETURNING latest")
    .bind(repo, pr.number, noteTime(now + times.wait * HOUR), noteTime(now + times.most * HOUR),
      pr.head.sha);
  const [, { results: [{ latest }] }] = await db.batch([threadRow(db, repo, pr), hold]);
  // a note already names this wait's time
  if (!latest) return "true";
  if (times !== step) return `later ${latest}`;
  return step.wait > SETTLE[0].wait ? `${recent} ${step.wait} ${latest}` : latest;
}

/** Return hours a re-review waits by the day's count, longer by week's usage or to its reset. */
async function settleTimes(db, step, now) {
  const { results } = await db.prepare("SELECT key, value FROM plan").all();
  const { reading, stages = [] } = Object.fromEntries(
    results.map((row) => [row.key, JSON.parse(row.value)]));
  if (!reading || now >= reading.reset * 1000) return step;
  // early in the week a few runs would look like a high rate
  const gone = Math.max(0.1, 1 - (reading.reset - reading.at) * 1000 / WEEK);
  const stage = stages.findLast(({ rate, used = 0 }) => reading.used / gone >= rate
    && reading.used >= used);
  const rest = (reading.reset * 1000 - now) / HOUR;
  const { wait = rest, most = rest } = stage ?? step;
  return wait <= step.wait && most <= step.most ? step
    : { wait: Math.max(wait, step.wait), most: Math.max(most, step.most) };
}

/** Return the answer run for a non-stranger's or the author's reply to a bot finding, else null. */
async function replyRuns(event, payload, get) {
  const comment = payload.comment;
  if (event !== "pull_request_review_comment" || payload.action !== "created"
      || !comment?.in_reply_to_id || comment.user?.type === "Bot"
      || isStranger(comment) && !authorReply(comment, payload.pull_request)) return null;
  const repo = payload.repository.full_name;
  const parent = await get(`/repos/${repo}/pulls/comments/${comment.in_reply_to_id}`);
  const body = parent?.body || "";
  return parent?.user?.login === BOT && (FINDING.test(body) || SETTLED.test(body))
    ? [{ pr: String(payload.pull_request.number), repo, comment: `review/${comment.id}`,
      mode: "answer", source: "reply" }] : null;
}

/** Hold a reply's answer run for the minute cron, which joins it with the person's other replies. */
async function holdReply([run], comment, db, now = Date.now()) {
  await db.prepare("INSERT OR IGNORE INTO replies (comment, repo, pr, login, at) "
    + "VALUES (?, ?, ?, ?, ?)")
    .bind(comment.id, run.repo, Number(run.pr), comment.user.login, noteTime(now)).run();
  return [];
}

/** Start one answer run for each person's held replies on a PR, once they stop or wait too long. */
export async function heldReplies(db, send, now = Date.now()) {
  const { results } = await db.prepare("SELECT repo, pr, login, group_concat(comment) AS comments "
    + "FROM replies GROUP BY repo, pr, login HAVING max(at) <= ? OR min(at) <= ?")
    .bind(noteTime(now - REPLY_WAIT), noteTime(now - REPLY_MOST)).all();
  for (const row of results) {
    const ids = row.comments.split(",").map(Number).sort((a, b) => a - b).slice(0, RUN_REPLIES);
    const reply = await send({ pr: String(row.pr), repo: row.repo,
      comment: ids.map((id) => `review/${id}`).join(" "), mode: "answer", source: "reply" });
    if (reply.ok) {
      await db.prepare(`DELETE FROM replies WHERE comment IN (${ids.map(() => "?")})`)
        .bind(...ids).run();
    } else {
      console.log(`${row.repo}#${row.pr}: answer to ${ids.length} replies not started, `
        + `${reply.status}`);
    }
  }
}

/** Return the refresh an approval, change request or dismissal on a reviewed PR starts, or null. */
async function verdictRuns(payload, skinRepo, db) {
  const repo = payload.repository.full_name;
  const number = payload.pull_request.number;
  const verdict = payload.action === "dismissed"
    || payload.action === "submitted" && VERDICT_STATES.has(payload.review?.state);
  if (skinRepo || !verdict || !db || !await reviewed(db, repo, number)) return null;
  return [{ pr: String(number), repo, comment: "", mode: "refresh", source: "push" }];
}

/** Whether the pull request's author is on the list of people whose reviews need an ask. */
async function isListed(db, pr) {
  return Boolean(await db.prepare("SELECT 1 FROM only_asked WHERE id = ?")
    .bind(pr.user?.id ?? 0).first());
}

/** Return a listed author's runs, reviews told to wait for an ask; drop the wait of a push. */
async function askedRuns(runs, repo, pr, db) {
  await dropPushWait(db, repo, pr.number).run();
  return runs.map((run) => (run.mode === "review" || run.mode === "addon"
    ? { ...run, wait: "unasked" } : run));
}

/** Whether the event is a listed author's reply on their own PR, which gets no answer. */
async function listedReply({ comment, pull_request: pr }, db) {
  return Boolean(comment && pr) && authorReply(comment, pr) && isListed(db, pr);
}

/** Return runs a PR event, verdict or finding reply starts, or null; store what a run waits for. */
export async function followUp(event, payload, allowed, get, skinRepos = [], addonRepos = [],
  autoRepos = [], db = null, underWay = async () => new Set()) {
  const repo = payload.repository?.full_name;
  const pr = payload.pull_request;
  if (!allowed.includes(repo) || !pr || pr.state !== "open") return null;
  if (event === "pull_request") {
    const autoRepo = autoRepos.includes(repo);
    const runs = await (addonRepos.includes(repo) ? addonRuns(payload, get, autoRepo, db)
      : prRuns(payload, get, skinRepos.includes(repo), autoRepo, db));
    if (!runs || !autoRepo || !db) return runs;
    return await isListed(db, pr) ? askedRuns(runs, repo, pr, db)
      : oneReview(runs, payload, db, underWay);
  }
  if (event === "pull_request_review") return verdictRuns(payload, skinRepos.includes(repo), db);
  const answer = await replyRuns(event, payload, get);
  return answer && db ? holdReply(answer, payload.comment, db) : answer;
}

/** Return the statement that stores a pull request or issue as open or closed. */
function threadRow(db, repo, { number, state }) {
  return db.prepare("INSERT INTO threads (repo, pr, closed) VALUES (?, ?, ?) "
    + "ON CONFLICT DO UPDATE SET closed = excluded.closed")
    .bind(repo, number, state === "closed" ? 1 : 0);
}

/** Return the statement that sets columns of a stored pull request or issue. */
function setThread(db, repo, pr, values) {
  const columns = Object.keys(values).map((name) => `${name} = ?`).join(", ");
  return db.prepare(`UPDATE threads SET ${columns} WHERE repo = ? AND pr = ?`)
    .bind(...Object.values(values), repo, pr);
}

/** Return the statements that store a comment of the bot's and the thread it is on. */
function commentRows(db, repo, thread, comment, finding = null) {
  return [threadRow(db, repo, thread),
    db.prepare("INSERT OR IGNORE INTO comments (id, node, repo, pr, posted, finding) "
      + "VALUES (?, ?, ?, ?, ?, ?)").bind(comment.id, comment.node_id, repo, thread.number,
      comment.created_at, finding)];
}

/** Track the bot's findings and stands replies; any reply of its marks the PR's backports due. */
async function trackReviewComment(payload, repo, db) {
  const comment = payload.comment;
  if (payload.action !== "created" || comment?.user?.login !== BOT) return false;
  const pr = payload.pull_request;
  if (FINDING.test(comment.body || "")) {
    await db.batch(commentRows(db, repo, pr, comment));
    return true;
  }
  if (!comment.in_reply_to_id) return false;
  await db.prepare("UPDATE backports SET due = 1 WHERE repo = ? AND master = ?")
    .bind(repo, pr.number).run();
  if (!STANDS.test(comment.body || "")) return false;
  await db.batch(commentRows(db, repo, pr, comment, comment.in_reply_to_id));
  return true;
}

/** Return the statements that store a summary's layout when it is new or changed. */
function layoutRows(payload, repo, db) {
  const layout = LAYOUT.exec(payload.comment.body)?.[1];
  if (!layout || layout === LAYOUT.exec(payload.changes?.body?.from || "")?.[1]) return [];
  return [setThread(db, repo, payload.issue.number, { layout: Number(layout) })];
}

/** Return the earliest day a summary's tier needs name, in the nearest year, or null. */
export function tierDay(body, now = Date.now()) {
  const needs = TIER_NEEDS.exec(body || "")?.[1] || "";
  const year = new Date(now).getUTCFullYear();
  const days = [...needs.matchAll(NAMED_DAY)].map(([day]) => [year - 1, year, year + 1]
    .map((y) => Date.parse(`${day} ${y} UTC`))
    .sort((a, b) => Math.abs(a - now) - Math.abs(b - now))[0]);
  return days.length ? new Date(Math.min(...days)).toISOString().slice(0, 10) : null;
}

/** Return the statement that stores or drops a summary's tier day when it is new or changed. */
function tierRows(payload, repo, db) {
  const day = tierDay(payload.comment.body);
  if (payload.action !== "created" && day === tierDay(payload.changes?.body?.from)) return [];
  return [setThread(db, repo, payload.issue.number, { tier_day: day })];
}

/** Return the statement that drops a pull request's watched builds. */
function dropBuilds(db, repo, pr) {
  return setThread(db, repo, pr, { builds_sha: null, builds_url: null });
}

/** Return the statement that watches or drops a summary's builds when they are new or changed. */
function buildsRows(payload, repo, db, sha, fresh) {
  const shown = SHOWN_BUILDS.exec(payload.comment.body);
  const before = SHOWN_BUILDS.exec(payload.changes?.body?.from || "");
  if (!fresh && shown?.[0] === before?.[0]) return [];
  const { number } = payload.issue;
  if (!shown) return [dropBuilds(db, repo, number)];
  const { state, commit, url } = shown.groups;
  // a waiting summary shows the builds of a commit no review has read yet
  return [setThread(db, repo, number, { builds_sha: commit ?? sha,
    builds_url: state === "pending" ? null : url ?? null })];
}

/** Track summary, masters, layout, tier, limit, builds, merge; end wait, closes; backports due. */
async function trackSummary(payload, repo, db, sha) {
  const { comment, issue } = payload;
  const { number } = issue;
  const from = payload.changes?.body?.from || "";
  const created = payload.action === "created";
  const moved = payload.action === "edited" && FINISHED_SUMMARY.exec(from)?.[1] !== sha;
  const listed = MASTERS.exec(comment.body)?.[1] || "";
  const masters = created || moved || listed !== (MASTERS.exec(from)?.[1] || "") ? [
    db.prepare("DELETE FROM backports WHERE repo = ? AND pr = ?").bind(repo, number),
    ...listed.split(",").filter(Boolean).map((master) => db.prepare(
      "INSERT OR IGNORE INTO backports (repo, pr, master) VALUES (?, ?, ?)")
      .bind(repo, number, Number(master)))] : [];
  const due = LIMIT_BOX.exec(comment.body)?.[1];
  const held = due && due !== LIMIT_BOX.exec(from)?.[1] ? holdUntil(db, repo, issue, due) : [];
  const late = AFTER_MERGE.exec(comment.body);
  const found = late ? [db.prepare("UPDATE merges SET found = ? WHERE repo = ? AND pr = ?")
    .bind(late[1] ?? "nothing", repo, number)] : [];
  const facts = [...masters, ...found, ...layoutRows(payload, repo, db),
    ...tierRows(payload, repo, db), ...buildsRows(payload, repo, db, sha, created || moved),
    ...held, ...UNASKED.test(comment.body) && !UNASKED.test(from)
      ? [dropPushWait(db, repo, number)] : []];
  if (!created && !moved) {
    if (facts.length) await db.batch(facts);
    return facts.length > 0;
  }
  await db.batch([
    ...commentRows(db, repo, issue, comment),
    db.prepare("UPDATE threads SET layout = coalesce(layout, 0) WHERE repo = ? AND pr = ?")
      .bind(repo, number),
    endWait(db, repo, number, sha),
    // a new review checks closed findings itself
    ...created ? [db.prepare("DELETE FROM closes WHERE repo = ? AND pr = ?").bind(repo, number)]
      : [],
    db.prepare("UPDATE backports SET due = 1 WHERE repo = ? AND master = ?").bind(repo, number),
    ...facts]);
  return true;
}

/** Return the statement that ends a wait a review of that commit answers; a newer push waits on. */
function endWait(db, repo, number, sha) {
  return db.prepare("DELETE FROM waiting WHERE repo = ? AND pr = ? "
    + "AND (head IS NULL OR head = ?)").bind(repo, number, sha);
}

/** Return the statement that drops a push's wait, not one a limit or queued note set. */
function dropPushWait(db, repo, number) {
  return db.prepare("DELETE FROM waiting WHERE repo = ? AND pr = ? AND latest IS NOT NULL")
    .bind(repo, number);
}

/** Return the statements holding a review to a time, replacing its wait. */
function holdUntil(db, repo, issue, due) {
  return [threadRow(db, repo, issue),
    db.prepare("INSERT OR REPLACE INTO waiting (repo, pr, due) VALUES (?, ?, ?)")
      .bind(repo, issue.number, due)];
}

/** Return a time in the form the bot's limit and queued notes carry, which sorts as text. */
function noteTime(ms) {
  return `${new Date(ms).toISOString().slice(0, 19)}Z`;
}

/** Track bot comments, deletes too; new or moved summary ends a wait, queued note holds all. */
async function trackIssueComment(payload, repo, db) {
  const comment = payload.comment;
  if (comment?.user?.login !== BOT) return false;
  if (payload.action === "deleted") {
    const { meta } = await db.prepare("DELETE FROM comments WHERE id = ?")
      .bind(comment.id).run();
    return meta.changes > 0;
  }
  const number = payload.issue.number;
  const created = payload.action === "created";
  if (created && CHECK_COMMENT.test(comment.body || "")) {
    await db.batch(commentRows(db, repo, payload.issue, comment));
    return true;
  }
  if (!payload.issue.pull_request) return false;
  const reviewedSha = FINISHED_SUMMARY.exec(comment.body || "")?.[1];
  if (reviewedSha !== undefined) return trackSummary(payload, repo, db, reviewedSha);
  const [, unfinishedSha] = SUMMARY.exec(comment.body || "") || [];
  if (created && unfinishedSha !== undefined) {
    const { meta } = await endWait(db, repo, number, unfinishedSha).run();
    return meta.changes > 0;
  }
  const [, kind, due] = LIMIT_NOTE.exec(comment.body || "") || [];
  // a queued review that fails again moves its note's time on instead of posting a new note
  if (!due || !(created || (kind === "queued" && payload.action === "edited"))) return false;
  await db.batch([
    ...holdUntil(db, repo, payload.issue, due),
    // out of usage for one review is out for all
    ...kind === "queued"
      ? [db.prepare("UPDATE waiting SET due = ? WHERE due < ?").bind(due, due)] : []]);
  return true;
}

/** Track a person's approval: a push's waiting re-review is due now, a note's own wait stays. */
async function trackVerdict(payload, repo, db) {
  if (payload.action !== "submitted" || payload.review?.state !== "approved"
      || payload.review.user?.type === "Bot") return false;
  const { meta } = await db.prepare("UPDATE waiting SET due = min(due, ?) "
    + "WHERE repo = ? AND pr = ? AND latest IS NOT NULL")
    .bind(noteTime(Date.now()), repo, payload.pull_request.number).run();
  return meta.changes > 0;
}

/** Return the statements that end a merged PR's wait, storing the merge if a push's review waits. */
function mergeRows(db, repo, { number, merged_at: at, user, merged_by: merger }) {
  return [db.prepare("INSERT OR IGNORE INTO merges (repo, pr, at, head, author, merger) "
    + "SELECT repo, pr, ?, head, ?, ? FROM waiting "
    + "WHERE repo = ? AND pr = ? AND latest IS NOT NULL")
    .bind(at, user?.login ?? "ghost", merger?.login ?? null, repo, number),
  db.prepare("DELETE FROM waiting WHERE repo = ? AND pr = ?").bind(repo, number)];
}

/** Track push, draft, close, reopen: drop outdated data, store the state, set backports due. */
async function trackThread(event, payload, repo, db) {
  if (event === "pull_request" && payload.action === "converted_to_draft") {
    const { meta } = await dropPushWait(db, repo, payload.pull_request.number).run();
    return meta.changes > 0;
  }
  if (event === "pull_request" && payload.action === "synchronize") {
    await dropBuilds(db, repo, payload.pull_request.number).run();
    return true;
  }
  if (!["closed", "reopened"].includes(payload.action)) return false;
  const number = (event === "issues" ? payload.issue : payload.pull_request).number;
  const closed = payload.action === "closed" ? 1 : 0;
  await db.batch([
    setThread(db, repo, number,
      { closed, builds_sha: null, builds_url: null, commits_sha: null }),
    ...payload.pull_request?.merged ? mergeRows(db, repo, payload.pull_request) : [],
    db.prepare("DELETE FROM closes WHERE repo = ? AND pr = ?").bind(repo, number),
    db.prepare("DELETE FROM replies WHERE repo = ? AND pr = ?").bind(repo, number),
    db.prepare("DELETE FROM backports WHERE repo = ? AND pr = ?").bind(repo, number),
    db.prepare("UPDATE backports SET due = 1 WHERE repo = ? AND master = ?").bind(repo, number)]);
  return true;
}

/** Whether the event is a person closing a finding of the bot's that no person replied to. */
function closedSilently({ action, sender, thread, pull_request: pr }) {
  const [finding, ...replies] = thread?.comments || [];
  return action === "resolved" && sender?.type !== "Bot" && pr.state === "open"
    && finding?.user?.login === BOT && FINDING.test(finding.body || "")
    && !replies.some((reply) => reply.user?.type === "User");
}

/** Track a finding closed without a reply, moving its PR's check of them on; drop one reopened. */
async function trackClose(payload, repo, db, now = Date.now()) {
  const comment = payload.thread?.comments?.[0]?.id;
  if (payload.action === "unresolved" && comment) {
    const { meta } = await db.prepare("DELETE FROM closes WHERE comment = ?").bind(comment).run();
    return meta.changes > 0;
  }
  if (!closedSilently(payload) || await isListed(db, payload.pull_request)) return false;
  const { number } = payload.pull_request;
  const due = noteTime(now + CLOSES_WAIT);
  await db.batch([
    db.prepare("INSERT OR REPLACE INTO closes (comment, repo, pr, due) VALUES (?, ?, ?, ?)")
      .bind(comment, repo, number, due),
    db.prepare("UPDATE closes SET due = ? WHERE repo = ? AND pr = ?").bind(due, repo, number)]);
  return true;
}

/** Track bot comments, pushes, closes, reopens, drafts, approvals and threads in the store. */
export async function track(event, payload, allowed, db) {
  const repo = payload.repository?.full_name;
  if (!allowed.includes(repo)) return false;
  if (event === "pull_request_review_comment") return trackReviewComment(payload, repo, db);
  if (event === "issue_comment") return trackIssueComment(payload, repo, db);
  if (event === "pull_request" || event === "issues") return trackThread(event, payload, repo, db);
  if (event === "pull_request_review") return trackVerdict(payload, repo, db);
  if (event === "pull_request_review_thread") return trackClose(payload, repo, db);
  return false;
}

/** Return the feedback job's inputs when a thread that got a 👎 closes, else null. */
export async function closedFeedback(event, payload, allowed, db) {
  const repo = payload.repository?.full_name;
  if (!["pull_request", "issues"].includes(event) || payload.action !== "closed"
      || !allowed.includes(repo)) return null;
  const { number } = payload.pull_request ?? payload.issue;
  const down = await db.prepare("SELECT 1 FROM comments JOIN seen ON seen.comment = comments.id "
    + "WHERE repo = ? AND pr = ? AND reaction = 'down' LIMIT 1").bind(repo, number).first();
  return down ? { repo, pr: String(number), kind: "closed" } : null;
}

/** Resume longest due wait of a PR open, not in review; end a push's, move a note's, drop spent. */
export async function resumeWaiting(db, send, now = Date.now(), underWay = async () => new Set()) {
  const { results: spent } = await db.prepare(
    `DELETE FROM waiting WHERE starts >= ? AND due <= ? AND ${OPEN_WAIT} RETURNING repo, pr`)
    .bind(WAITING_STARTS, noteTime(now)).all();
  for (const row of spent) {
    console.log(`${row.repo}#${row.pr}: waiting review dropped, ${WAITING_STARTS} starts`);
  }
  const { results: due } = await db.prepare(
    `SELECT repo, pr, due, latest FROM waiting WHERE due <= ? AND ${OPEN_WAIT} ORDER BY due`)
    .bind(noteTime(now)).all();
  if (!due.length) return;
  const running = await underWay();
  const row = due.find(({ repo, pr }) => !running.has(`${repo}#${pr}`));
  if (!row) return;
  const reply = await send({ pr: String(row.pr), repo: row.repo, comment: "", mode: "review",
    source: "push" });
  // the review checks closed findings too, unless it finds no new code
  await db.prepare("UPDATE closes SET due = max(due, ?) WHERE repo = ? AND pr = ?")
    .bind(noteTime(now + REPORT_TIME), row.repo, row.pr).run();
  if (reply.ok && row.latest) {
    // a push since the read has moved due on and keeps its row
    await db.prepare("DELETE FROM waiting WHERE repo = ? AND pr = ? AND due = ?")
      .bind(row.repo, row.pr, row.due).run();
  } else if (reply.ok) {
    await db.prepare("UPDATE waiting SET due = ?, starts = starts + 1 WHERE repo = ? AND pr = ?")
      .bind(noteTime(now + REPORT_TIME), row.repo, row.pr).run();
  } else {
    console.log(`${row.repo}#${row.pr}: waiting review not started, ${reply.status}`);
  }
}

/** Start the review of the oldest merge whose last push none has read; add-on repos get none. */
export async function mergedReviews(db, send, addonRepos = []) {
  const row = await db.prepare("SELECT repo, pr FROM merges WHERE started = 0 ORDER BY at LIMIT 1")
    .first();
  if (!row) return;
  if (!addonRepos.includes(row.repo)) {
    const reply = await send({ pr: String(row.pr), repo: row.repo, comment: "", mode: "review",
      source: "push" });
    if (!reply.ok) {
      console.log(`${row.repo}#${row.pr}: review after the merge not started, ${reply.status}`);
      return;
    }
  }
  await db.prepare("UPDATE merges SET started = 1 WHERE repo = ? AND pr = ?")
    .bind(row.repo, row.pr).run();
}

/** Start the check of each PR's due silently closed findings, unless a review of it waits. */
export async function closedFindings(db, send, now = Date.now()) {
  const { results } = await db.prepare("SELECT repo, pr, group_concat(comment) AS comments "
    + "FROM closes WHERE due <= ? AND NOT EXISTS (SELECT 1 FROM waiting "
    + "WHERE waiting.repo = closes.repo AND waiting.pr = closes.pr) GROUP BY repo, pr")
    .bind(noteTime(now)).all();
  for (const row of results) {
    const comment = row.comments.split(",").map((id) => `review/${id}`).join(" ");
    const reply = await send({ pr: String(row.pr), repo: row.repo, comment, mode: "closed",
      source: "closed" });
    if (reply.ok) {
      await db.prepare("DELETE FROM closes WHERE repo = ? AND pr = ? AND due <= ?")
        .bind(row.repo, row.pr, noteTime(now)).run();
    } else {
      console.log(`${row.repo}#${row.pr}: closed findings check not started, ${reply.status}`);
    }
  }
}

/** Refresh each backport whose master PRs changed; clear the mark once the run starts. */
export async function changedMasters(db, send) {
  const { results } = await db.prepare(
    "SELECT DISTINCT repo, pr FROM backports WHERE due = 1").all();
  for (const row of results) {
    const reply = await send({ pr: String(row.pr), repo: row.repo, comment: "", mode: "refresh",
      source: "push" });
    if (reply.ok) {
      await db.prepare("UPDATE backports SET due = 0 WHERE repo = ? AND pr = ?")
        .bind(row.repo, row.pr).run();
    } else {
      console.log(`${row.repo}#${row.pr}: master refresh not started, ${reply.status}`);
    }
  }
}

/** Return a query for the checks and statuses of several commits, one alias per commit. */
function buildsQuery(count) {
  const ids = [...Array(count).keys()];
  const params = ids.map((i) => `$o${i}: String!, $n${i}: String!, $s${i}: GitObjectID!`);
  const fields = ids.map((i) => `b${i}: repository(owner: $o${i}, name: $n${i}) `
    + `{ object(oid: $s${i}) { ... on Commit { statusCheckRollup { contexts(first: 100) { nodes `
    + "{ ... on CheckRun { name status } "
    + "... on StatusContext { context state targetUrl } } } } } } }");
  return `query(${params.join(", ")}) { ${fields.join(" ")} }`;
}

/** Whether a commit's test builds have all finished; false until one has reported. */
function buildsFinished(rollup) {
  const builds = (rollup?.contexts.nodes || [])
    .filter((check) => !NOT_BUILDS.test(check.name ?? check.context));
  return builds.length > 0 && builds.every((check) =>
    check.context ? !BUILDS_UNFINISHED.has(check.state) : check.status === "COMPLETED");
}

/** Whether a commit's Jenkins build is still the one its summary shows the result of. */
function sameBuild(row, rollup) {
  return Boolean(row.url) && row.url === rollup.contexts.nodes
    .find((check) => check.context === "default")?.targetUrl;
}

/** Refresh summaries whose test builds finished, reruns included; drop each once its run starts. */
export async function finishedBuilds(db, query, send) {
  const { results } = await db.prepare("SELECT repo, pr, builds_sha AS sha, builds_url AS url "
    + "FROM threads WHERE builds_sha IS NOT NULL").all();
  for (let start = 0; start < results.length; start += 50) {
    const batch = results.slice(start, start + 50);
    const variables = Object.fromEntries(batch.flatMap((row, i) => {
      const [owner, name] = row.repo.split("/");
      return [[`o${i}`, owner], [`n${i}`, name], [`s${i}`, row.sha]];
    }));
    const data = await query(buildsQuery(batch.length), variables);
    for (const [i, row] of batch.entries()) {
      const rollup = data?.[`b${i}`]?.object?.statusCheckRollup;
      if (!buildsFinished(rollup) || sameBuild(row, rollup)) continue;
      const reply = await send({ pr: String(row.pr), repo: row.repo, comment: "",
        mode: "refresh", source: "push" });
      if (reply.ok) {
        await dropBuilds(db, row.repo, row.pr).run();
      } else {
        console.log(`${row.repo}#${row.pr}: builds refresh not started, ${reply.status}`);
      }
    }
  }
}

/** Return active PRs with a commits check due, and others with a passed tier day or old layout. */
export async function sweepDue(db, query, repo, now = Date.now()) {
  const since = new Date(now - SWEEP_DAYS * 86400000).toISOString().slice(0, 10);
  const q = `repo:${repo} is:pr is:open draft:false updated:>=${since} sort:updated-desc`;
  const open = [];
  let after = null;
  for (let page = 0; page < SWEEP_PAGES; page++) {
    const found = (await query(SWEEP_QUERY, { q, after }))?.search;
    if (!found) break;
    open.push(...found.nodes.filter((node) => node?.number));
    if (!found.pageInfo.hasNextPage) break;
    after = found.pageInfo.endCursor;
  }
  const { results } = await db.prepare("SELECT pr, layout, tier_day, commits_sha, commits_rules "
    + "FROM threads WHERE repo = ?").bind(repo).all();
  const rows = new Map(results.map((row) => [row.pr, row]));
  const rules = Math.max(...results.map((row) => row.commits_rules));
  const commits = open.filter(({ number, headRefOid }) => {
    const row = rows.get(number);
    return row?.commits_sha !== headRefOid || row.commits_rules < rules;
  }).map(({ number }) => number);
  // a commits check edits the summary too, two runs at once would undo each other's edit
  const rest = open.filter(({ number }) => !commits.includes(number))
    .map(({ number }) => rows.get(number));
  return { commits, summaries: dueSummaries(rest, results, now) };
}

/** Return the PRs whose summary names a passed tier day, then those with an older layout. */
function dueSummaries(rows, stored, now) {
  const today = new Date(now).toISOString().slice(0, 10);
  const newest = Math.max(...stored.map((row) => row.layout));
  const passed = rows.filter((row) => row.tier_day && row.tier_day < today);
  const old = rows.filter((row) => row.layout !== null && row.layout < newest
    && !passed.includes(row));
  return [...passed, ...old].map((row) => row.pr);
}

/** Dispatch due commits checks, forced past a checked head, then refreshes, up to the cap a run. */
async function sweep(env) {
  const query = (text, variables) => queryGitHub(text, variables, env.DISPATCH_TOKEN);
  let left = SWEEP_DISPATCHES;
  for (const repo of (env.SWEEP_REPOS || "").split(/\s+/).filter(Boolean)) {
    const { commits, summaries } = await sweepDue(env.DB, query, repo);
    const due = [...commits.map((pr) => ({ pr, mode: "format", force: "true" })),
      ...summaries.map((pr) => ({ pr, mode: "refresh" }))];
    const started = due.slice(0, left);
    left -= started.length;
    for (const { pr, ...run } of started) {
      const reply = await dispatch(env, "review.yml",
        { pr: String(pr), repo, comment: "", source: "push", ...run });
      if (!reply.ok) console.log(`${repo}#${pr}: sweep ${run.mode} not started, ${reply.status}`);
    }
    console.log(`sweep of ${repo}: ${started.length} of ${commits.length} due checks and `
      + `${summaries.length} due refreshes dispatched`);
  }
}

/** Return people's unseen reactions on open PRs' and issues' stored comments posted since then. */
export async function newReactions(db, query, since) {
  const { results: comments } = await db.prepare("SELECT id, node, repo, pr, finding "
    + "FROM comments JOIN threads USING (repo, pr) WHERE posted > ? AND closed = 0")
    .bind(since).all();
  const { results: seenRows } = await db.prepare("SELECT comment, reaction, login FROM seen").all();
  const seen = new Set(seenRows.map((r) => `${r.comment} ${r.reaction} ${r.login}`));
  const fresh = [];
  for (let start = 0; start < comments.length; start += 100) {
    const batch = comments.slice(start, start + 100);
    const data = await query(REACTIONS_QUERY, { ids: batch.map((f) => f.node) });
    for (const [index, node] of (data?.nodes || []).entries()) {
      fresh.push(...unseenReactions(batch[index], node, seen));
    }
  }
  return fresh;
}

/** Return the 👎 and 👍 people left on one tracked comment that the store has not seen. */
function unseenReactions({ id, repo, pr, finding, node: name }, node, seen) {
  return ["down", "up"].flatMap((reaction) => [...reactors(node, reaction)]
    .filter((login) => !seen.has(`${id} ${reaction} ${login}`))
    // a reply's reaction is the finding's feedback, kept seen under the reply
    .map((login) => ({ repo, pr: String(pr), comment: String(finding ?? id), login, reaction,
      ...(name.startsWith("IC_") ? { kind: "check" } : {}),
      ...(finding ? { seen: String(id) } : {}) })));
}

/** Return the people, bots left out, who reacted to the node that way, each once. */
function reactors(node, reaction) {
  return new Set((node?.[reaction]?.nodes || []).map((r) => r.user?.login)
    .filter((login) => login && !login.endsWith("[bot]")));
}

/** Mark the sent reactions seen in the store. */
function markSeen(db, reactions) {
  return reactions.length && db.batch(reactions.map((r) => db.prepare(
    "INSERT OR IGNORE INTO seen (comment, reaction, login) VALUES (?, ?, ?)")
    .bind(Number(r.seen ?? r.comment), r.reaction, r.login)));
}

/** Query GitHub GraphQL; return its data, partial or whole, or null. */
async function queryGitHub(query, variables, token) {
  const reply = await fetch("https://api.github.com/graphql", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "User-Agent": "kodi-review-relay",
      "Content-Type": "application/json" },
    body: JSON.stringify({ query, variables }),
  });
  if (!reply.ok) {
    console.log(`GitHub query failed: ${reply.status} ${(await reply.text()).slice(0, 300)}`);
    return null;
  }
  const { data, errors } = await reply.json();
  if (errors) console.log(`GitHub query errors: ${JSON.stringify(errors).slice(0, 300)}`);
  return data ?? null;
}

/** Send a 👎 to the feedback job, an ignored person's once, marking them told; true if handled. */
async function sendDown(env, down) {
  const { reaction: _reaction, seen: _seen, ...inputs } = down;
  const listed = await env.DB.prepare("SELECT told FROM ignored WHERE login = ?")
    .bind(down.login).first();
  if (listed?.told) return true;
  const reply = await dispatch(env, "feedback.yml",
    listed ? { ...inputs, ignored: "true" } : inputs);
  if (!reply.ok) {
    console.log(`feedback job not started: ${reply.status} ${(await reply.text()).slice(0, 300)}`);
    return false;
  }
  await env.DB.prepare("UPDATE ignored SET told = 1 WHERE login = ?").bind(down.login).run();
  return true;
}

/** Return how far back a poll goes: hours each minute, days each tenth, everything each hour. */
export function pollSince(now) {
  const minute = Math.floor(now / MINUTE);
  if (minute % 60 === 0) return "";
  return noteTime(now - (minute % 10 === 0 ? 2 * DAY : 3 * HOUR));
}

/** Poll the bot's comments, new ones most often; record each 👍, and each 👎 once it's handled. */
async function pollReactions(env, now) {
  const fresh = await newReactions(env.DB,
    (query, variables) => queryGitHub(query, variables, env.DISPATCH_TOKEN), pollSince(now));
  const seen = fresh.filter((r) => r.reaction === "up");
  for (const down of fresh.filter((r) => r.reaction === "down").slice(0, POLL_DISPATCHES)) {
    if (await sendDown(env, down)) seen.push(down);
  }
  await markSeen(env.DB, seen);
  if (fresh.length) console.log(`reactions: ${seen.length} of ${fresh.length} new recorded`);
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

/** Return the pull requests with a review or an add-on check running, each as repo#number. */
async function reviewsRunning(env) {
  const path = `/repos/${env.BOT_REPO}/actions/workflows/review.yml/runs`;
  // GitHub calls a run queued again between two of its jobs
  const lists = await Promise.all(["in_progress", "queued"].map((status) => readGitHub(
    `${path}?status=${status}&per_page=100&exclude_pull_requests=true`, env.DISPATCH_TOKEN)));
  return new Set(lists.flatMap((list) => list?.workflow_runs ?? [])
    .map((run) => REVIEW_RUN.exec(run.display_title)?.[1]).filter(Boolean));
}

/** Return the workflow and inputs a run dispatches; a feedback command goes to the feedback job. */
export function routed(run, payload) {
  if (run.mode !== "feedback") return ["review.yml", run];
  return ["feedback.yml", { repo: run.repo, pr: run.pr, comment: run.comment,
    login: payload.comment.user.login, kind: "feedback" }];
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

/** Track a delivery in the store, and start the feedback job for a closed thread with a 👎. */
async function trackDelivery(event, payload, allowed, env, label) {
  try {
    if (await track(event, payload, allowed, env.DB)) console.log(`${label}: tracked`);
    const closed = await closedFeedback(event, payload, allowed, env.DB);
    if (!closed) return;
    const reply = await dispatch(env, "feedback.yml", closed);
    console.log(`${label}: feedback job ${reply.ok ? "started" : "not started"}, ${reply.status}`);
  } catch (err) {
    console.log(`${label}: not tracked, ${err}`);
  }
}

/** Return the runs a delivery starts, or null; empty if its answer is held or its author listed. */
async function startedRuns(event, payload, allowed, env) {
  const [skinRepos, addonRepos, autoRepos] = [env.SKIN_REPOS, env.ADDON_REPOS,
    env.AUTO_REVIEW_REPOS].map((repos) => (repos || "").split(/\s+/));
  const asked = trigger(event, payload, allowed, skinRepos, addonRepos);
  const answers = !asked || asked.mode === "answer";
  if (answers && env.DB && await listedReply(payload, env.DB)) return [];
  return asked ? [asked] : followUp(event, payload, allowed,
    (path) => readGitHub(path, env.DISPATCH_TOKEN), skinRepos, addonRepos, autoRepos, env.DB,
    () => reviewsRunning(env));
}

export default {
  /** Each minute start due runs, poll reactions; daily sweep; else redeliver. */
  async scheduled(controller, env) {
    if (controller.cron === POLL_CRON) {
      if (env.DB) {
        const run = (inputs) => dispatch(env, "review.yml", inputs);
        await resumeWaiting(env.DB, run, Date.now(), () => reviewsRunning(env));
        await mergedReviews(env.DB, run, (env.ADDON_REPOS || "").split(/\s+/));
        await finishedBuilds(env.DB,
          (query, variables) => queryGitHub(query, variables, env.DISPATCH_TOKEN), run);
        await changedMasters(env.DB, run);
        await closedFindings(env.DB, run);
        await heldReplies(env.DB, run);
        await pollReactions(env, controller.scheduledTime);
      }
      return;
    }
    if (controller.cron === SWEEP_CRON) {
      if (env.DB) await sweep(env);
      return;
    }
    const reply = await dispatch(env, "redeliver.yml");
    console.log(reply.ok ? "redelivery job started"
      : `redelivery job not started: ${reply.status} ${(await reply.text()).slice(0, 300)}`);
  },

  /** Handle a fetch: record a run's report; track findings; dispatch runs for a signed webhook. */
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    const record = { "/checked": recordChecked, "/usage": recordReading,
      "/replied": recordReply }[path];
    if (request.method === "POST" && record) {
      if (!await fromWorkflow(request, env)) return new Response("Unauthorized", { status: 401 });
      return record(await request.json().catch(() => null), env);
    }
    if (request.method !== "POST" || path !== "/github") {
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
    if (env.DB) await trackDelivery(event, payload, allowed, env, label);
    const runs = await startedRuns(event, payload, allowed, env);
    if (!runs) {
      console.log(`${label}: ignored`);
      return new Response("Ignored", { status: 202 });
    }
    if (!runs.length) {
      console.log(`${label}: held`);
      return new Response("Held", { status: 202 });
    }
    const replies = await Promise.all(runs.map((run) => dispatch(env, ...routed(run, payload))));
    const failed = replies.find((reply) => !reply.ok);
    const modes = runs.map((inputs) => inputs.mode).join(", ");
    console.log(failed ? `${label}: ${modes} not dispatched, ${failed.status} `
      + (await failed.text()).slice(0, 300) : `${label}: dispatched ${modes}`);
    return new Response(failed ? `Dispatch failed: ${failed.status}` : "Dispatched",
      { status: failed ? 502 : 202 });
  },
};
