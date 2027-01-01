import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import test from "node:test";
import worker, { actionsClaims, changedMasters, closedFeedback, closedFindings, finishedBuilds,
  followUp, heldReplies, mergedReviews, newReactions, pollSince, resumeWaiting, routed, sweepDue,
  tierDay, track, trigger, verify } from "./worker.mjs";

const REPOS = ["xbmc/xbmc", "MikeSiLVO/xbmc"];
const ENV = { WEBHOOK_SECRET: "s3cret", DISPATCH_TOKEN: "t", BOT_REPO: "MikeSiLVO/kodi-review",
  ALLOWED_REPOS: REPOS.join(" ") };
const FIRST_MINUTE = { cron: "* * * * *", scheduledTime: 60000 };

/** Return an issue_comment payload for a comment on pull request 7. */
function issueComment(changes = {}) {
  return { action: "created", repository: { full_name: "xbmc/xbmc" },
    issue: { number: 7, state: "open", pull_request: {} },
    comment: { id: 99, body: "@kodi-review review", author_association: "MEMBER",
      user: { type: "User" } }, ...changes };
}

/** Sign the body as GitHub does for the x-hub-signature-256 header. */
function sign(body, secret = ENV.WEBHOOK_SECRET) {
  return `sha256=${createHmac("sha256", secret).update(body).digest("hex")}`;
}

test("a mention on an open pull request asks for a review", () => {
  assert.deepEqual(trigger("issue_comment", issueComment(), REPOS),
    { pr: "7", repo: "xbmc/xbmc", comment: "issue/99", mode: "review", source: "mention" });
});

test("a comment opening with the mention and review or nothing asks for a review", () => {
  const base = issueComment();
  const modes = [["@kodi-review", "review"], ["@kodi-review, Review again", "review"],
    ["  @kodi-review!", "review"], ["> Quoted.\n\n@kodi-review", "review"],
    ["@kodi-review reviewing this, why?", "answer"], ["Hey @kodi-review is it safe?", "answer"],
    ["> @kodi-review review\n\n@kodi-review why?", "answer"], ["Thanks @kodi-review", "answer"],
    ["cc @kodi-review", "answer"], ["Thanks @kodi-review format", "answer"]];
  for (const [body, mode] of modes) {
    const payload = issueComment({ comment: { ...base.comment, body } });
    assert.equal(trigger("issue_comment", payload, REPOS).mode, mode, body);
  }
});

test("skin asks a check from anyone, skin again only members; skin repos take only that", () => {
  const skins = ["xbmc/repo-skins"];
  const repos = [...REPOS, ...skins];
  const ask = (body, changes = {}) => issueComment({ ...changes, comment: {
    ...issueComment().comment, body, author_association: "NONE" } });
  assert.equal(trigger("issue_comment", ask("@kodi-review skin"), repos, skins).mode, "skin");
  assert.equal(trigger("issue_comment", ask("@kodi-review skins?"), repos, skins).mode, "refuse");
  const repoSkins = { repository: { full_name: "xbmc/repo-skins" } };
  const issue = { ...repoSkins, issue: { number: 497, state: "open" } };
  assert.deepEqual(trigger("issue_comment", ask("@kodi-review skin https://x.org/s.zip", issue),
    repos, skins), { pr: "497", repo: "xbmc/repo-skins", comment: "issue/99", mode: "skin",
    source: "issue" });
  for (const body of ["@kodi-review skin again", "@kodi-review skin https://x.org/s.zip again"]) {
    assert.equal(trigger("issue_comment", ask(body, issue), repos, skins).mode, "refuse", body);
    const member = issueComment({ ...issue, comment: { ...issueComment().comment, body } });
    assert.equal(trigger("issue_comment", member, repos, skins).mode, "skin", body);
  }
  assert.equal(trigger("issue_comment", ask("@kodi-review skin\nagain later"), repos, skins).mode,
    "skin");
  for (const [body, changes] of [["@kodi-review", repoSkins], ["@kodi-review commits", issue],
    ["@kodi-review skin", { issue: { number: 3, state: "open" } }],
    ["@kodi-review skin https://x.org/s.zip", { ...issue, issue: { number: 497,
      state: "closed" } }]]) {
    assert.equal(trigger("issue_comment", ask(body, changes), repos, skins).mode, "refuse", body);
  }
});

test("a mention in a line comment names the review comment", () => {
  const payload = { action: "created", repository: { full_name: "xbmc/xbmc" },
    pull_request: { number: 8, state: "open" },
    comment: { id: 5, body: "@kodi-review why?", author_association: "MEMBER",
      user: { type: "User" } } };
  assert.deepEqual(trigger("pull_request_review_comment", payload, REPOS),
    { pr: "8", repo: "xbmc/xbmc", comment: "review/5", mode: "answer", source: "mention" });
});

test("commit or commits alone asks for the commits check, from anyone", () => {
  const base = issueComment();
  const modes = [["@kodi-review commits", "format"], ["@kodi-review: Commits!", "format"],
    ["@kodi-review commit\n", "format"], ["@kodi-review format", "answer"],
    ["@kodi-review clang-format", "answer"], ["@kodi-review commits look odd", "answer"]];
  for (const [body, mode] of modes) {
    const payload = issueComment({ comment: { ...base.comment, body } });
    assert.equal(trigger("issue_comment", payload, REPOS).mode, mode, body);
  }
  const stranger = (body) => issueComment({ comment: { ...base.comment, body,
    author_association: "NONE" } });
  assert.equal(trigger("issue_comment", stranger("@kodi-review commits"), REPOS).mode, "format");
  assert.equal(trigger("issue_comment", stranger("@kodi-review"), REPOS).mode, "refuse");
});

test("help alone lists the commands for anyone, skin repos and their issues included", () => {
  const base = issueComment();
  const asked = (body, changes = {}) => trigger("issue_comment", issueComment({ ...changes,
    comment: { ...base.comment, body, author_association: "NONE" } }),
    [...REPOS, "xbmc/repo-skins"], ["xbmc/repo-skins"]);
  assert.equal(asked("@kodi-review help").mode, "help");
  assert.equal(asked("@kodi-review: Help?").mode, "help");
  assert.equal(asked("@kodi-review help me with this").mode, "refuse");
  const repoSkins = { repository: { full_name: "xbmc/repo-skins" } };
  assert.equal(asked("@kodi-review help", repoSkins).mode, "help");
  assert.deepEqual(asked("@kodi-review help", { ...repoSkins, issue: { number: 497,
    state: "open" } }), { pr: "497", repo: "xbmc/repo-skins", comment: "issue/99", mode: "help",
    source: "issue" });
  assert.equal(asked("@kodi-review help", { issue: { number: 3, state: "open" } }).mode, "refuse");
});

test("status alone asks where the review stands, from anyone, but not on skin repos", () => {
  const base = issueComment();
  const asked = (body, name = "xbmc/xbmc") => trigger("issue_comment", issueComment({
    repository: { full_name: name }, comment: { ...base.comment, body,
      author_association: "NONE" } }), [...REPOS, "xbmc/repo-skins", "xbmc/repo-scripts"],
    ["xbmc/repo-skins"], ["xbmc/repo-scripts"]).mode;
  assert.equal(asked("@kodi-review status"), "status");
  assert.equal(asked("@kodi-review: Status?"), "status");
  assert.equal(asked("@kodi-review status", "xbmc/repo-scripts"), "status");
  assert.equal(asked("@kodi-review status of the lock"), "refuse");
  assert.equal(asked("@kodi-review status", "xbmc/repo-skins"), "refuse");
});

test("an edit asks only when its writer changes what the comment asks for", () => {
  const edit = (from, body, sender = "dev") => trigger("issue_comment", issueComment({
    action: "edited", changes: { body: { from } }, sender: { login: sender },
    comment: { ...issueComment().comment, body, user: { type: "User", login: "dev" } } }), REPOS);
  assert.equal(edit("This looks wrong.", "@kodi-review feedback it looks wrong").mode, "feedback");
  assert.equal(edit("@kodi-review comits", "@kodi-review commits").mode, "format");
  assert.equal(edit("Hm.", "@kodi-review feedback wrong", "maintainer"), null);
  assert.equal(edit("@kodi-review", "@kodi-review review"), null);
  assert.equal(edit("@kodi-review why?", "@kodi-review why not?"), null);
  assert.equal(edit("@kodi-review why?", "Never mind."), null);
});

test("an ask on a closed thread, an issue or from a stranger comes as a refusal", () => {
  const base = issueComment();
  const refused = [
    issueComment({ issue: { ...base.issue, pull_request: undefined } }),
    issueComment({ issue: { ...base.issue, state: "closed" } }),
    issueComment({ comment: { ...base.comment, author_association: "NONE" } }),
  ];
  for (const payload of refused) {
    assert.deepEqual(trigger("issue_comment", payload, REPOS), { pr: "7", repo: "xbmc/xbmc",
      comment: "issue/99", mode: "refuse",
      source: payload.issue.pull_request ? "mention" : "issue" });
  }
});

test("everything else is ignored", () => {
  const base = issueComment();
  const ignored = [
    issueComment({ action: "edited" }),
    issueComment({ repository: { full_name: "someone/xbmc" } }),
    issueComment({ comment: { ...base.comment, body: "thanks @kodi-reviewer" } }),
    issueComment({ comment: { ...base.comment, body: "ask @kodi-review-bot" } }),
    issueComment({ comment: { ...base.comment, body: "> @kodi-review review\n\nThanks" } }),
    issueComment({ comment: { ...base.comment, body: "Type `@kodi-review review` to ask" } }),
    issueComment({ comment: { ...base.comment, body: "```\n@kodi-review\n```" } }),
    issueComment({ comment: { ...base.comment, body: "<!-- @kodi-review -->" } }),
    issueComment({ comment: { ...base.comment, user: { type: "Bot" } } }),
  ];
  for (const payload of ignored) assert.equal(trigger("issue_comment", payload, REPOS), null);
});

test("only GitHub's signature with the shared secret passes", async () => {
  const body = JSON.stringify(issueComment());
  assert.equal(await verify("s3cret", body, sign(body)), true);
  assert.equal(await verify("s3cret", body, sign(body, "other")), false);
  assert.equal(await verify("s3cret", body + " ", sign(body)), false);
  assert.equal(await verify("s3cret", body, "sha256=xyz"), false);
  assert.equal(await verify("", body, sign(body, "")), false);
});

test("a signed mention dispatches the review workflow", async (t) => {
  const calls = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    calls.push({ url, init });
    return new Response(null, { status: 204 });
  });
  const body = JSON.stringify(issueComment());
  const request = new Request("https://relay.example/github", { method: "POST", body,
    headers: { "x-github-event": "issue_comment", "x-hub-signature-256": sign(body) } });
  const reply = await worker.fetch(request, ENV);
  assert.equal(reply.status, 202);
  assert.equal(calls.length, 1);
  assert.match(calls[0].url, /MikeSiLVO\/kodi-review\/actions\/workflows\/review\.yml/);
  assert.deepEqual(JSON.parse(calls[0].init.body),
    { ref: "main", inputs: { pr: "7", repo: "xbmc/xbmc", comment: "issue/99", mode: "review",
      source: "mention" } });
});

test("the relay's cron starts the redelivery job", async (t) => {
  const calls = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    calls.push({ url, init });
    return new Response(null, { status: 204 });
  });
  t.mock.method(console, "log", () => {});
  await worker.scheduled({}, ENV);
  assert.equal(calls.length, 1);
  assert.match(calls[0].url, /MikeSiLVO\/kodi-review\/actions\/workflows\/redeliver\.yml/);
  assert.deepEqual(JSON.parse(calls[0].init.body), { ref: "main" });
});

test("an unsigned request is refused without dispatching", async (t) => {
  const fetched = t.mock.method(globalThis, "fetch", async () => new Response(null));
  const request = new Request("https://relay.example/github", { method: "POST",
    body: "{}", headers: { "x-github-event": "issue_comment" } });
  assert.equal((await worker.fetch(request, ENV)).status, 401);
  assert.equal(fetched.mock.callCount(), 0);
});

/** Return a summary comment by the bot under the given heading. */
function summary(head) {
  return { user: { login: "kodi-review[bot]" },
    body: `<!-- kodi-review sha=${"a".repeat(40)} -->\n### ${head}\nWhy.` };
}

/** Return a lookup that answers each API path from a table, null for the rest. */
function lookup(table) {
  return async (path) => table[path] ?? null;
}

/** Return a reply to review comment 4 on pull request 8 by a member. */
function threadReply(changes = {}) {
  return { action: "created", repository: { full_name: "xbmc/xbmc" },
    pull_request: { number: 8, state: "open" },
    comment: { id: 6, in_reply_to_id: 4, body: "Agreed, thanks.", author_association: "MEMBER",
      user: { type: "User" } }, ...changes };
}

test("a push after a summary with open problems asks for a recheck", async () => {
  const push = { action: "synchronize", repository: { full_name: "xbmc/xbmc" },
    pull_request: { number: 8, state: "open" } };
  const path = "/repos/xbmc/xbmc/issues/8/comments?per_page=100&page=1";
  const open = lookup({ [path]: [summary("Ready to merge"),
    summary("Merge after small fixes · 1 problem (Moderate)")] });
  assert.deepEqual(await followUp("pull_request", push, REPOS, open),
    [pushRun("format"), pushRun("review")]);
  const clean = lookup({ [path]: [summary("Merge after small fixes · 1 problem (Moderate)"),
    summary("Ready to merge")] });
  assert.deepEqual(await followUp("pull_request", push, REPOS, clean), [pushRun("format")]);
  assert.deepEqual(await followUp("pull_request", push, REPOS, lookup({ [path]: [] })),
    [pushRun("format")]);
  assert.deepEqual(await followUp("pull_request", { ...push, action: "opened" }, REPOS, open),
    [pushRun("format")]);
  const retarget = { ...push, action: "edited", changes: { base: { ref: { from: "master" } } } };
  assert.deepEqual(await followUp("pull_request", retarget, REPOS, open), [pushRun("format")]);
});

/** Return the run a pull request event starts in the given mode. */
function pushRun(mode, pr = "8", repo = "xbmc/xbmc") {
  return { pr, repo, comment: "", mode, source: "push" };
}

test("a code pull request out of draft gets a formatting check when opened, pushed or ready",
  async () => {
    const event = (action, pr = {}) => ({ action, repository: { full_name: "xbmc/xbmc" },
      pull_request: { number: 8, state: "open", ...pr } });
    const none = lookup({});
    for (const changed of [event("opened"), event("reopened"), event("ready_for_review"),
      event("synchronize", { user: { type: "Bot" } })]) {
      assert.deepEqual(await followUp("pull_request", changed, REPOS, none), [pushRun("format")],
        changed.action);
    }
    for (const changed of [event("opened", { draft: true }),
      event("synchronize", { draft: true }), event("labeled"), event("closed")]) {
      assert.equal(await followUp("pull_request", changed, REPOS, none), null, changed.action);
    }
    const scripts = ["xbmc/repo-scripts"];
    const addon = { ...event("opened"), repository: { full_name: scripts[0] } };
    assert.deepEqual(await followUp("pull_request", addon, scripts, none, [], scripts),
      [pushRun("addon", "8", scripts[0])]);
  });

test("an auto review repo reviews a pull request when it opens or leaves draft", async () => {
  const auto = ["xbmc/xbmc"];
  const event = (action, pr = {}) => ({ action, repository: { full_name: "xbmc/xbmc" },
    pull_request: { number: 8, state: "open", user: { type: "User" }, ...pr } });
  const none = lookup({});
  for (const action of ["opened", "reopened", "ready_for_review"]) {
    assert.deepEqual(await followUp("pull_request", event(action), REPOS, none, [], [], auto),
      [pushRun("format"), pushRun("review")], action);
  }
  assert.equal(await followUp("pull_request", event("opened", { draft: true }), REPOS, none, [],
    [], auto), null);
  assert.deepEqual(await followUp("pull_request", event("opened", { user: { type: "Bot" } }),
    REPOS, none, [], [], auto), [pushRun("format")]);
  assert.equal(await followUp("pull_request", event("labeled"), REPOS, none, [], [], auto), null);
  assert.deepEqual(await followUp("pull_request", event("opened"), REPOS, none),
    [pushRun("format")]);
});

test("a large draft from outside starts a held run when it opens or takes a push", async () => {
  const none = lookup({ "/repos/xbmc/xbmc/issues/8/comments?per_page=100&page=1": [] });
  const draft = (action, pr = {}, repos = REPOS) => followUp("pull_request", { action,
    repository: { full_name: "xbmc/xbmc" }, pull_request: { number: 8, state: "open", draft: true,
      user: { type: "User" }, author_association: "CONTRIBUTOR", additions: 1400, deletions: 101,
      ...pr } }, REPOS, none, [], [], repos);
  const held = [{ ...pushRun("review"), wait: "draft" }];
  for (const action of ["opened", "reopened", "synchronize"]) {
    assert.deepEqual(await draft(action), held, action);
    for (const pr of [{ deletions: 100 }, { author_association: "MEMBER" },
      { user: { type: "Bot" } }]) {
      assert.equal(await draft(action, pr), null, `${action} ${JSON.stringify(pr)}`);
    }
    assert.equal(await draft(action, {}, []), null, action);
  }
  assert.equal(await draft("labeled"), null);
});

test("an auto review repo reviews a retargeted pull request it has not reviewed yet", async () => {
  const auto = ["xbmc/xbmc"];
  const db = store();
  const retarget = { action: "edited", changes: { base: { ref: { from: "master" } } },
    repository: { full_name: "xbmc/xbmc" },
    pull_request: { number: 8, state: "open", user: { type: "User" } } };
  const none = lookup({});
  assert.deepEqual(await followUp("pull_request", retarget, REPOS, none, [], [], auto, db),
    [pushRun("format"), pushRun("review")]);
  storePull(db, 8);
  assert.deepEqual(await followUp("pull_request", retarget, REPOS, none, [], [], auto, db),
    [pushRun("format")]);
  assert.deepEqual(await followUp("pull_request", retarget, REPOS, none, [], [], [], store()),
    [pushRun("format")]);
});

test("an auto review repo reviews a push out of draft, holds a reviewed draft's, reviews a bot's "
  + "pull request only after a review, Weblate's never", async () => {
    const auto = ["xbmc/xbmc"];
    const push = (pr = {}) => ({ action: "synchronize", repository: { full_name: "xbmc/xbmc" },
      pull_request: { number: 8, state: "open", ...pr } });
    const path = "/repos/xbmc/xbmc/issues/8/comments?per_page=100&page=1";
    const clean = lookup({ [path]: [summary("Ready to merge")] });
    assert.deepEqual(await followUp("pull_request", push(), REPOS, clean, [], [], auto),
      [pushRun("format"), pushRun("review")]);
    const none = lookup({ [path]: [] });
    const open = lookup({ [path]: [summary("Needs more work · 1 problem (Serious)")] });
    for (const get of [clean, open]) {
      assert.deepEqual(await followUp("pull_request", push({ draft: true }), REPOS, get, [], [],
        auto), [{ ...pushRun("review"), wait: "draft" }]);
    }
    assert.equal(await followUp("pull_request", push({ draft: true }), REPOS, none, [], [],
      auto), null);
    assert.deepEqual(await followUp("pull_request", push({ draft: true }), REPOS, open),
      [pushRun("review")]);
    assert.deepEqual(await followUp("pull_request", push(), REPOS, none, [], [], auto),
      [pushRun("format"), pushRun("review")]);
    assert.deepEqual(await followUp("pull_request", push({ user: { type: "Bot" } }), REPOS, none,
      [], [], auto), [pushRun("format")]);
    assert.deepEqual(await followUp("pull_request", push({ user: { type: "Bot" } }), REPOS, clean,
      [], [], auto), [pushRun("format"), pushRun("review")]);
    const weblate = { user: { login: "weblate", type: "User" } };
    for (const get of [clean, open]) {
      assert.deepEqual(await followUp("pull_request", push(weblate), REPOS, get, [], [], auto),
        [pushRun("format")]);
    }
    const opened = { ...push(weblate), action: "opened" };
    assert.deepEqual(await followUp("pull_request", opened, REPOS, none, [], [], auto),
      [pushRun("format")]);
  });

/** Return a skin check comment by the bot with the given verdict line. */
function skinCheck(verdict) {
  return { user: { login: "kodi-review[bot]" },
    body: `<!-- kodi-review skin sha=${"a".repeat(40)} kdk=1 style=a -->\n**Skin check** · x\n\n`
      + `${verdict}\n` };
}

test("a push to a pull request with a skin check asks for a skin recheck", async () => {
  const push = { action: "synchronize", repository: { full_name: "xbmc/xbmc" },
    pull_request: { number: 9, state: "open" } };
  const path = "/repos/xbmc/xbmc/issues/9/comments?per_page=100&page=1";
  const run = (mode) => ({ pr: "9", repo: "xbmc/xbmc", comment: "", mode, source: "push" });
  for (const verdict of ["2 new errors and 3 new warnings.", "No new problems.",
    "4 new warnings."]) {
    assert.deepEqual(await followUp("pull_request", push, REPOS,
      lookup({ [path]: [skinCheck(verdict)] })), [run("format"), run("skin")], verdict);
  }
  assert.deepEqual(await followUp("pull_request", push, REPOS, lookup({ [path]: [] })),
    [run("format")]);
  const both = lookup({ [path]: [summary("Merge after small fixes · 1 problem (Moderate)"),
    skinCheck("2 new errors.")] });
  assert.deepEqual(await followUp("pull_request", push, REPOS, both),
    [run("format"), run("review"), run("skin")]);
});

test("a skin repo pull request gets a skin check when opened, pushed or retargeted", async () => {
  const repos = ["xbmc/repo-skins"];
  const payload = (action, state = "open") => ({ action,
    repository: { full_name: "xbmc/repo-skins" }, pull_request: { number: 9, state } });
  const none = lookup({});
  const retarget = { ...payload("edited"), changes: { base: { ref: { from: "master" } } } };
  for (const event of [...["opened", "reopened", "synchronize"].map((a) => payload(a)), retarget]) {
    assert.deepEqual(await followUp("pull_request", event, repos, none, repos),
      [{ pr: "9", repo: "xbmc/repo-skins", comment: "", mode: "skin", source: "push" }],
      event.action);
  }
  const retitled = { ...payload("edited"), changes: { title: { from: "x" } } };
  assert.equal(await followUp("pull_request", retitled, repos, none, repos), null);
  for (const action of ["edited", "labeled", "closed"]) {
    assert.equal(await followUp("pull_request", payload(action), repos, none, repos), null, action);
  }
  assert.equal(await followUp("pull_request", payload("synchronize", "closed"), repos, none,
    repos), null);
});

test("a script repo pull request asks for an add-on check, and takes questions and replies",
  async () => {
    const repos = ["xbmc/repo-scripts"];
    const payload = (action) => ({ action, repository: { full_name: "xbmc/repo-scripts" },
      pull_request: { number: 4, state: "open" } });
    const run = (mode) => ({ pr: "4", repo: "xbmc/repo-scripts", comment: "", mode,
      source: "push" });
    const retarget = { ...payload("edited"), changes: { base: { ref: { from: "master" } } } };
    const retitle = { ...payload("edited"), changes: { title: { from: "x" } } };
    for (const event of [...["opened", "reopened", "synchronize"].map(payload), retarget,
      retitle]) {
      assert.deepEqual(await followUp("pull_request", event, repos, lookup({}), [],
        repos), [run("addon")], event.action);
    }
    const described = { ...payload("edited"), changes: { body: { from: "x" } } };
    for (const ignored of [payload("labeled"), described]) {
      assert.equal(await followUp("pull_request", ignored, repos, lookup({}), [], repos), null,
        ignored.action);
    }
    const path = "/repos/xbmc/repo-scripts/issues/4/comments?per_page=100&page=1";
    const open = lookup({ [path]: [summary("Needs more work · 1 problem (Moderate)")] });
    assert.deepEqual(await followUp("pull_request", payload("synchronize"), repos, open, [],
      repos), [run("addon"), run("review")]);
    assert.deepEqual(await followUp("pull_request", payload("opened"), repos, open, [], repos),
      [run("addon")]);
    const clean = lookup({ [path]: [summary("Ready to merge")] });
    assert.deepEqual(await followUp("pull_request", payload("synchronize"), repos, clean, [],
      repos), [run("addon")]);
    assert.equal(await followUp("pull_request", payload("ready_for_review"), repos, open, [],
      repos), null);
    for (const event of ["opened", "reopened", "ready_for_review", "synchronize"].map(payload)) {
      assert.deepEqual(await followUp("pull_request", event, repos, open, [], repos, repos),
        [run("addon")], `the check starts the review: ${event.action}`);
    }
    const reply = threadReply({ repository: { full_name: "xbmc/repo-scripts" } });
    const finding = lookup({ "/repos/xbmc/repo-scripts/pulls/comments/4":
      { user: { login: "kodi-review[bot]" }, body: "**Moderate** Leaks." } });
    assert.deepEqual((await followUp("pull_request_review_comment", reply, repos, finding, [],
      repos)).map((r) => [r.repo, r.mode, r.source]), [[repos[0], "answer", "reply"]]);
    const ask = (body, association = "MEMBER", repo = "xbmc/repo-scripts") => trigger(
      "issue_comment", issueComment({ repository: { full_name: repo },
        comment: { id: 5, body, author_association: association, user: { type: "User" } } }),
      [...repos, "xbmc/xbmc"], [], repos).mode;
    assert.equal(ask("@kodi-review addon"), "addon");
    assert.equal(ask("@kodi-review addon again"), "addon");
    assert.equal(ask("@kodi-review addon", "NONE"), "addon");
    assert.equal(ask("@kodi-review addon again", "NONE"), "refuse");
    assert.equal(ask("@kodi-review help", "NONE"), "help");
    assert.equal(ask("@kodi-review"), "review");
    assert.equal(ask("@kodi-review review"), "review");
    assert.equal(ask("@kodi-review", "NONE"), "refuse");
    for (const body of ["@kodi-review skin", "@kodi-review commits"]) {
      assert.equal(ask(body), "refuse", body);
    }
    for (const body of ["what does this do @kodi-review", "@kodi-review what does this do?"]) {
      assert.equal(ask(body), "answer", body);
      assert.equal(ask(body, "NONE"), "refuse", body);
    }
    assert.equal(ask("@kodi-review addon", "MEMBER", "xbmc/xbmc"), "refuse");
    assert.equal(ask("@kodi-review full", "NONE"), "refuse");
    assert.equal(ask("@kodi-review full", "MEMBER", "xbmc/xbmc"), "refuse");
  });

test("a full ask on an add-on repo starts a review run with the full input set", () => {
  const repos = ["xbmc/repo-scripts"];
  const run = (body, association = "MEMBER") => trigger("issue_comment", issueComment({
    repository: { full_name: repos[0] },
    comment: { id: 5, body, author_association: association, user: { type: "User" } } }),
  repos, [], repos);
  assert.deepEqual(run("@kodi-review full"), { pr: "7", repo: repos[0], comment: "issue/5",
    mode: "review", source: "mention", full_addon: "true" });
  assert.equal(run("@kodi-review").full_addon, undefined);
  assert.equal(run("@kodi-review full", "NONE").full_addon, undefined);
});

test("a skin repo pull request opening dispatches a skin check", async (t) => {
  const calls = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    calls.push({ url, init });
    return new Response(null, { status: 204 });
  });
  const env = { ...ENV, ALLOWED_REPOS: "xbmc/repo-skins", SKIN_REPOS: "xbmc/repo-skins" };
  const body = JSON.stringify({ action: "opened", repository: { full_name: "xbmc/repo-skins" },
    pull_request: { number: 9, state: "open" } });
  const request = new Request("https://relay.example/github", { method: "POST", body,
    headers: { "x-github-event": "pull_request", "x-hub-signature-256": sign(body) } });
  assert.equal((await worker.fetch(request, env)).status, 202);
  assert.equal(calls.length, 1);
  assert.equal(JSON.parse(calls[0].init.body).inputs.mode, "skin");
});

test("a push sends one dispatch per run", async (t) => {
  const calls = [];
  const comments = [summary("Merge after small fixes · 1 problem (Moderate)"),
    skinCheck("2 new errors.")];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    calls.push({ url, init });
    return String(url).includes("/issues/8/comments")
      ? new Response(JSON.stringify(comments), { status: 200 })
      : new Response(null, { status: 204 });
  });
  const body = JSON.stringify({ action: "synchronize", repository: { full_name: "xbmc/xbmc" },
    pull_request: { number: 8, state: "open" } });
  const request = new Request("https://relay.example/github", { method: "POST", body,
    headers: { "x-github-event": "pull_request", "x-hub-signature-256": sign(body) } });
  assert.equal((await worker.fetch(request, ENV)).status, 202);
  const dispatched = calls.filter((c) => /review\.yml\/dispatches/.test(c.url));
  assert.deepEqual(dispatched.map((c) => JSON.parse(c.init.body).inputs.mode),
    ["format", "review", "skin"]);
});

test("a member's reply to an open or settled finding asks for an answer", async () => {
  for (const status of ["", "**Fixed in `abc`.**\n\n", "**Withdrawn:** Freed later.\n\n",
    "**Accepted by dev:** Merging with it.\n\n"]) {
    const finding = { user: { login: "kodi-review[bot]" },
      body: `${status}**Moderate: Leak**\n\nDetail.` };
    const get = lookup({ "/repos/xbmc/xbmc/pulls/comments/4": finding });
    assert.deepEqual(await followUp("pull_request_review_comment", threadReply(), REPOS, get), [
      { pr: "8", repo: "xbmc/xbmc", comment: "review/6", mode: "answer", source: "reply" }]);
  }
});

test("a newcomer gets an answer run only in a thread on their own pull request", async () => {
  const get = lookup({ "/repos/xbmc/xbmc/pulls/comments/4": {
    user: { login: "kodi-review[bot]" }, body: "**Minor: Typo**" } });
  const reply = (author, changes = {}) => threadReply({
    pull_request: { number: 8, state: "open", user: { login: author } },
    comment: { ...threadReply().comment, author_association: "FIRST_TIME_CONTRIBUTOR",
      user: { type: "User", login: "dev" }, ...changes } });
  const event = "pull_request_review_comment";
  assert.equal((await followUp(event, reply("dev"), REPOS, get))[0].mode, "answer");
  assert.equal(await followUp(event, reply("other"), REPOS, get), null);
  const why = { body: "@kodi-review why?" };
  assert.equal(trigger(event, reply("dev", why), REPOS).mode, "answer");
  assert.equal(trigger(event, reply("other", why), REPOS).mode, "refuse");
  assert.equal(trigger(event, reply("dev", { ...why, in_reply_to_id: undefined }), REPOS).mode,
    "refuse");
  assert.equal(trigger(event, reply("dev", { body: "@kodi-review" }), REPOS).mode, "refuse");
});

test("the bot's owner gets a run where GitHub calls the account a newcomer", async () => {
  const get = lookup({ "/repos/xbmc/xbmc/pulls/comments/4": {
    user: { login: "kodi-review[bot]" }, body: "**Minor: Typo**" } });
  for (const [id, mode] of [[3333139, "review"], [3333140, "refuse"]]) {
    const user = { type: "User", login: "someone", id };
    const base = issueComment();
    assert.equal(trigger("issue_comment", issueComment({ comment: { ...base.comment, user,
      body: "@kodi-review", author_association: "NONE" } }), REPOS).mode, mode);
    const runs = await followUp("pull_request_review_comment", threadReply({
      comment: { ...threadReply().comment, author_association: "NONE", user } }), REPOS, get);
    assert.equal(runs?.[0].mode, mode === "review" ? "answer" : undefined);
  }
});

test("replies by strangers or bots, or to anything but the bot's findings are ignored", async () => {
  const base = threadReply();
  const finding = { user: { login: "kodi-review[bot]" }, body: "**Minor: Typo**" };
  const get = lookup({ "/repos/xbmc/xbmc/pulls/comments/4": finding });
  const ignored = [threadReply({ comment: { ...base.comment, in_reply_to_id: undefined } }),
    threadReply({ comment: { ...base.comment, author_association: "NONE" } }),
    threadReply({ comment: { ...base.comment, user: { type: "Bot" } } }),
    threadReply({ action: "edited" }),
    threadReply({ pull_request: { number: 8, state: "closed" } })];
  for (const payload of ignored) {
    assert.equal(await followUp("pull_request_review_comment", payload, REPOS, get), null);
  }
  for (const parent of [{ user: { login: "coderabbitai[bot]" }, body: "**Minor: x**" },
    { user: { login: "coderabbitai[bot]" }, body: "**Fixed in `abc`.**\n\n**Minor: x**" },
    { user: { login: "kodi-review[bot]" }, body: "That's outside this pull request." }]) {
    const other = lookup({ "/repos/xbmc/xbmc/pulls/comments/4": parent });
    assert.equal(await followUp("pull_request_review_comment", base, REPOS, other), null);
  }
});

/** Return a D1-shaped store over an in-memory SQLite database with the relay's schema. */
function store() {
  const sqlite = new DatabaseSync(":memory:");
  sqlite.exec(readFileSync(new URL("./schema.sql", import.meta.url), "utf8"));
  const statement = (sql, values = []) => ({
    bind: (...bound) => statement(sql, bound),
    run: async () => ({ meta: { changes: Number(sqlite.prepare(sql).run(...values).changes) } }),
    all: async () => ({ results: sqlite.prepare(sql).all(...values) }),
    first: async () => sqlite.prepare(sql).get(...values) ?? null,
  });
  return { prepare: (sql) => statement(sql),
    batch: async (list) => Promise.all(list.map((s) => s.all())), sqlite };
}

/** Store a pull request with the given columns over any it has; without any, as reviewed. */
function storePull(db, pr, columns = { layout: 0 }, repo = "xbmc/xbmc") {
  const names = Object.keys(columns);
  db.sqlite.prepare(`INSERT INTO threads (repo, pr, ${names}) VALUES (?, ?, `
    + `${names.map(() => "?")}) ON CONFLICT DO UPDATE SET `
    + `${names.map((name) => `${name} = excluded.${name}`)}`)
    .run(repo, pr, ...Object.values(columns));
}

/** Return the bot's finding comment event for pull request 8. */
function postedFinding(id, body = "**Moderate: Leak**\n\nDetail.") {
  return { action: "created", repository: { full_name: "xbmc/xbmc" },
    pull_request: { number: 8, state: "open" },
    comment: { id, node_id: `N${id}`, body, created_at: "2026-12-01T08:00:00Z",
      user: { login: "kodi-review[bot]", type: "Bot" } } };
}

/** Return a reactions query that answers each node id from the table, null for others. */
function reactionsOf(table) {
  return async (_query, { ids }) => ({ nodes: ids.map((id) => table[id] ?? null) });
}

/** Return reaction nodes by the given users, a null user for each empty name. */
function by(...logins) {
  return { nodes: logins.map((login) => ({ user: login ? { login } : null })) };
}

test("the bot's posted findings are stored and kept with their reactions past a close",
  async () => {
  const db = store();
  assert.equal(await track("pull_request_review_comment", postedFinding(11), REPOS, db), true);
  await track("pull_request_review_comment", postedFinding(11), REPOS, db);
  for (const ignored of [postedFinding(12, "**Fixed in `abc`.**"),
    { ...postedFinding(13), action: "edited" },
    { ...postedFinding(14), repository: { full_name: "other/repo" } },
    { ...postedFinding(15), comment: { ...postedFinding(15).comment, user: { login: "x" } } }]) {
    assert.equal(await track("pull_request_review_comment", ignored, REPOS, db), false);
  }
  assert.deepEqual(db.sqlite.prepare("SELECT * FROM comments").all().map((r) => ({ ...r })),
    [{ id: 11, node: "N11", repo: "xbmc/xbmc", pr: 8, posted: "2026-12-01T08:00:00Z",
      finding: null }]);
  db.sqlite.exec("INSERT INTO seen VALUES (11, 'down', 'someone')");
  const pr = (action) => ({ action, repository: { full_name: "xbmc/xbmc" },
    pull_request: { number: 8, state: action === "closed" ? "closed" : "open" } });
  const query = reactionsOf({ N11: { down: by("someone", "later"), up: by() } });
  assert.equal(await track("pull_request", pr("closed"), REPOS, db), true);
  assert.deepEqual(await newReactions(db, query, ""), []);
  const late = { ...postedFinding(16), pull_request: { number: 8, state: "closed" } };
  assert.equal(await track("pull_request_review_comment", late, REPOS, db), true);
  assert.equal(db.sqlite.prepare("SELECT closed FROM threads").get().closed, 1);
  assert.equal(db.sqlite.prepare("SELECT count(*) AS n FROM seen").get().n, 1);
  assert.equal(await track("pull_request", pr("reopened"), REPOS, db), true);
  assert.deepEqual((await newReactions(db, query, "")).map((r) => r.login), ["later"]);
});

test("the minute cron's queries go through an index on every table that grows", async (t) => {
  t.mock.method(globalThis, "fetch", async () => Response.json({ data: null }));
  const db = store();
  const scans = [];
  const spy = { ...db, prepare: (sql) => {
    const plan = db.sqlite.prepare(`EXPLAIN QUERY PLAN ${sql}`).all().map((row) => row.detail);
    scans.push(...plan.filter((step) => /^SCAN (?:comments|threads|backports)$/.test(step)));
    return db.prepare(sql);
  } };
  await worker.scheduled(FIRST_MINUTE, { ...ENV, DB: spy });
  assert.deepEqual(scans, []);
});

test("a poll reads new comments each minute, two days' each tenth, and all each hour", async () => {
  const db = store();
  const at = (time) => Date.parse(`2026-12-01T${time}:00Z`);
  await track("pull_request_review_comment", postedFinding(11), REPOS, db);
  const asked = async (now) => {
    let ids = [];
    await newReactions(db, async (_query, variables) => { ids = variables.ids; }, pollSince(now));
    return ids.length;
  };
  const days = (n) => n * 86400000;
  for (const [now, polled] of [[at("10:59"), 1], [at("11:01"), 0], [at("11:10"), 1],
    [at("07:50") + days(2), 1], [at("08:10") + days(2), 0], [at("09:00") + days(30), 1]]) {
    assert.equal(await asked(now), polled, new Date(now).toISOString());
  }
});

test("a label, milestone or title change on a reviewed pull request refreshes its summary",
  async () => {
    const db = store();
    const none = lookup({});
    const review = `<!-- kodi-review sha=${"a".repeat(40)} -->\n### Ready to merge\nFine.`;
    assert.equal(await track("issue_comment", botNote(review), REPOS, db), true);
    assert.equal(await track("issue_comment", botNote("<!-- kodi-review sha= -->\nReviewing."),
      REPOS, db), false);
    storePull(db, 8, { layout: 0 }, "xbmc/repo-scripts");
    const event = (action, changes = {}, number = 8, repo = "xbmc/xbmc") => ({ action, changes,
      repository: { full_name: repo }, pull_request: { number, state: "open" } });
    const refresh = [{ pr: "8", repo: "xbmc/xbmc", comment: "", mode: "refresh", source: "push" }];
    for (const changed of [event("labeled"), event("unlabeled"), event("milestoned"),
      event("demilestoned"), event("edited", { title: { from: "x" } })]) {
      assert.deepEqual(await followUp("pull_request", changed, REPOS, none, [], [], [], db),
        refresh, changed.action);
    }
    for (const ignored of [event("labeled", {}, 9), event("edited", { body: { from: "" } })]) {
      assert.equal(await followUp("pull_request", ignored, REPOS, none, [], [], [], db), null);
    }
    const drafted = event("converted_to_draft");
    assert.deepEqual(await followUp("pull_request", drafted, REPOS, none, [], [], REPOS, db),
      refresh);
    assert.equal(await followUp("pull_request", drafted, REPOS, none, [], [], [], db), null);
    const scripts = ["xbmc/repo-scripts"];
    assert.equal(await followUp("pull_request", event("labeled", {}, 8, scripts[0]),
      [...REPOS, ...scripts], none, [], scripts, [], db), null);
    assert.equal(await followUp("pull_request", event("labeled"), REPOS, none), null);
  });

test("a description edit refreshes a reviewed summary when a tier, template part or break changes",
  async () => {
    const db = store();
    storePull(db, 8);
    const edit = (from, body, type = "User") => followUp("pull_request", { action: "edited",
      sender: { type }, changes: { body: { from } }, repository: { full_name: "xbmc/xbmc" },
      pull_request: { number: 8, state: "open", body } }, REPOS, lookup({}), [], [], [], db);
    const tier = (letter) => `Text\r\n\r\n**Proposed tier:** ${letter}\r\n`;
    const heading = (answer) => `## Proposed tier\r\n${answer}\r\n\r\n## Checklist:\r\n`;
    for (const [from, body] of [[tier("B"), tier("C")], [null, tier("C")], [tier("C"), ""],
      [heading("<!--- A: typos -->"), heading("B. Small")], [heading("B"), heading("C")]]) {
      assert.deepEqual(await edit(from, body), [pushRun("refresh")]);
    }
    const part = (text) => `## Description\r\nText\r\n\r\n## Testing\r\n${text}\r\n`;
    for (const [from, body] of [[part("<!--- How? -->"), part("Ran it.")], ["Text", part("")],
      [part("- [ ] Tests"), part("- [X] Tests")], [part("- [ ] Tests"), part("")],
      ["Text", "Text\r\nThis is a breaking change for skins."], ["Text", "Breaking: skins\r\nText"],
      [heading("<!--- A: typos -->"), `${heading("")}More text`]]) {
      assert.deepEqual(await edit(from, body), [pushRun("refresh")]);
      assert.equal(await edit(from, body, "Bot"), null);
    }
    for (const [from, body] of [[tier("C"), `${tier("C")}More text`], ["Text", "Other text"],
      ["**Proposed tier:** C", "**Proposed tier:** C\r\n"], [part("Ran it."), part("Built.\nRan.")],
      [part("Ran it."), part("<!--- How? -->\r\nRan it.")]]) {
      assert.equal(await edit(from, body), null);
    }
  });

test("an approval, change request or dismissal on a reviewed pull request refreshes its summary",
  async () => {
    const db = store();
    const none = lookup({});
    for (const repo of ["xbmc/xbmc", "xbmc/repo-skins"]) storePull(db, 8, { layout: 0 }, repo);
    const event = (action, state, number = 8, repo = "xbmc/xbmc") => ({ action, review: { state },
      repository: { full_name: repo }, pull_request: { number, state: "open" } });
    const refresh = [{ pr: "8", repo: "xbmc/xbmc", comment: "", mode: "refresh", source: "push" }];
    for (const verdict of [event("submitted", "approved"), event("submitted", "changes_requested"),
      event("dismissed", "dismissed")]) {
      assert.deepEqual(await followUp("pull_request_review", verdict, REPOS, none, [], [], [], db),
        refresh, verdict.review.state);
    }
    for (const ignored of [event("submitted", "commented"), event("edited", "approved"),
      event("submitted", "approved", 9)]) {
      assert.equal(await followUp("pull_request_review", ignored, REPOS, none, [], [], [], db),
        null, `${ignored.action} ${ignored.review.state} on ${ignored.pull_request.number}`);
    }
    const skins = ["xbmc/repo-skins"];
    assert.equal(await followUp("pull_request_review", event("submitted", "approved", 8, skins[0]),
      [...REPOS, ...skins], none, skins, [], [], db), null);
  });

/** Return the bot's issue comment event on pull request 8 with the given body. */
function botNote(body, issue = { number: 8, pull_request: {} }) {
  return { action: "created", repository: { full_name: "xbmc/xbmc" }, issue,
    comment: { id: 21, node_id: "IC_21", body, created_at: "2026-12-01T08:00:00Z",
      user: { login: "kodi-review[bot]", type: "Bot" } } };
}

test("a summary's pending builds refresh it once they finish, until a push or newer summary",
  async (t) => {
    t.mock.method(console, "log", () => {});
    const db = store();
    const sha = "a".repeat(40);
    const pending = `<!-- kodi-review sha=${sha} -->\n### Ready to merge once the test builds `
      + "pass\nFine.\n\n**Where it stands**\n- **Test builds:** pending (Jenkins)\n";
    const rows = () => db.sqlite.prepare("SELECT * FROM threads WHERE builds_sha IS NOT NULL")
      .all().map((r) => `${r.repo}#${r.pr} ${r.builds_sha}`);
    await track("issue_comment", botNote(pending), REPOS, db);
    assert.deepEqual(rows(), [`xbmc/xbmc#8 ${sha}`]);
    let checks = null;
    const asked = [];
    const query = async (_query, variables) => {
      asked.push(variables);
      return { b0: checks ? { object: { statusCheckRollup: { contexts: { nodes: checks } } } }
        : null };
    };
    const sent = [];
    let accept = false;
    const send = async (inputs) => {
      sent.push(inputs);
      return { ok: accept, status: 500 };
    };
    const jenkins = (state) => ({ context: "default", state });
    const run = (name, status) => ({ name, status });
    for (const next of [[jenkins("PENDING"), run("rules", "COMPLETED")], [jenkins("EXPECTED")],
      null, [run("CodeQL", "COMPLETED")], [jenkins("FAILURE"), run("Build", "IN_PROGRESS")],
      [jenkins("FAILURE"), run("Analyze (c-cpp)", "IN_PROGRESS")], [jenkins("SUCCESS")]]) {
      checks = next;
      accept = next?.[0].state === "SUCCESS";
      await finishedBuilds(db, query, send);
    }
    assert.deepEqual(asked[0], { o0: "xbmc", n0: "xbmc", s0: sha });
    const refresh = { pr: "8", repo: "xbmc/xbmc", comment: "", mode: "refresh", source: "push" };
    assert.deepEqual(sent, [refresh, refresh]);
    assert.deepEqual(rows(), []);
    const push = { action: "synchronize", repository: { full_name: "xbmc/xbmc" },
      pull_request: { number: 8, state: "open" } };
    for (const [event, payload] of [["pull_request", push],
      ["issue_comment", botNote(pending.replace("pending (Jenkins)", "passing"))]]) {
      await track("issue_comment", botNote(pending), REPOS, db);
      await track(event, payload, REPOS, db);
      assert.deepEqual(rows(), [], payload.action);
    }
  });

test("a summary that shows a failed or cancelled build waits for a rerun of the same commit",
  async (t) => {
    t.mock.method(console, "log", () => {});
    const db = store();
    const sha = "a".repeat(40);
    const link = (build) => `https://jenkins.kodi.tv/job/PR-8/${build}/`;
    const summary = (builds) => `<!-- kodi-review sha=${sha} -->\n### Ready to merge\n\n`
      + `**Where it stands**\n- **Test builds:** ${builds}\n  - [TVOS](https://x/1/): broke\n`;
    const rows = () => db.sqlite.prepare("SELECT builds_url FROM threads "
      + "WHERE builds_sha IS NOT NULL").all().map((r) => r.builds_url);
    storePull(db, 8);
    const sent = [];
    const finish = (state, build) => finishedBuilds(db, async () => ({ b0: { object: {
      statusCheckRollup: { contexts: { nodes: [{ name: "rules", status: "COMPLETED" },
        { context: "default", state, targetUrl: link(build) }] } } } } }),
    async (inputs) => { sent.push(inputs.pr); return { ok: true }; });
    let shown = summary("passing");
    for (const line of [`failing ([Jenkins](${link(1)}))`,
      `not started, cancelled in the queue ([Jenkins](${link(1)}))`]) {
      await track("issue_comment", { ...botNote(summary(line)), action: "edited",
        changes: { body: { from: shown } } }, REPOS, db);
      shown = summary(line);
      assert.deepEqual(rows(), [link(1)], line);
      for (const [state, build] of [["FAILURE", 1], ["PENDING", 2]]) await finish(state, build);
      assert.deepEqual(sent, [], line);
      await finish("FAILURE", 2);
      assert.deepEqual([sent.splice(0), rows()], [["8"], []], line);
    }
  });

test("a summary's edit changes the builds it waits on only when the head or the line changed",
  async () => {
    const db = store();
    const [old, head] = ["a".repeat(40), "b".repeat(40)];
    const summary = (sha, builds) => `<!-- kodi-review sha=${sha} -->\n### Ready to merge\n\n`
      + `**Where it stands**\n- **Test builds:** ${builds}\n`;
    const edit = (from, body) => ({ ...botNote(body), action: "edited",
      changes: { body: { from } } });
    const rows = () => db.sqlite.prepare("SELECT builds_sha FROM threads "
      + "WHERE builds_sha IS NOT NULL").all().map((r) => r.builds_sha);
    await track("issue_comment", botNote(summary(old, "pending (Jenkins)")), REPOS, db);
    storePull(db, 8, { builds_sha: "kept" });
    await track("issue_comment", edit(summary(old, "pending (Jenkins)"),
      `${summary(old, "pending (Jenkins)")}- **Size:** large\n`), REPOS, db);
    assert.deepEqual(rows(), ["kept"]);
    await track("issue_comment", edit(summary(old, "pending (Jenkins)"), summary(old, "passing")),
      REPOS, db);
    assert.deepEqual(rows(), []);
    await track("issue_comment", edit(summary(old, "passing"), summary(head, "pending (Jenkins)")),
      REPOS, db);
    assert.deepEqual(rows(), [head]);
    await track("issue_comment", edit(summary(head, "pending (Jenkins)"),
      summary("c".repeat(40), "passing")), REPOS, db);
    assert.deepEqual(rows(), []);
    await track("issue_comment", edit(summary("c".repeat(40), "passing"),
      summary(old, "not started (Jenkins)")), REPOS, db);
    assert.deepEqual(rows(), [old]);
  });

test("a waiting summary's builds are watched for the commit its line or yellow box names",
  async () => {
    const db = store();
    const [old, head] = ["a".repeat(40), "b".repeat(40)];
    const at = `at [\`${head.slice(0, 7)}\`](https://github.com/xbmc/xbmc/commit/${head})`;
    const job = "([Jenkins](https://jenkins.kodi.tv/job/PR-8/2/))";
    const summary = (builds) => `<!-- kodi-review sha=${old} -->\n### Review pending\n\n${builds}\n`;
    const rows = () => db.sqlite.prepare("SELECT builds_sha AS sha, builds_url AS url "
      + "FROM threads WHERE builds_sha IS NOT NULL").all().map((r) => [r.sha, r.url]);
    let from = summary("");
    storePull(db, 8);
    for (const [builds, expected] of [
      [`- **Test builds:** pending ${at} (Jenkins)`, [[head, null]]],
      [`> [!WARNING]\n> **Test builds failing** ${at} ${job}. [TVOS](https://x/1/): broke`,
        [[head, "https://jenkins.kodi.tv/job/PR-8/2/"]]],
      [`> [!WARNING]\n> **Test builds failing** ${job}\n> - [TVOS](https://x/1/)`,
        [[old, "https://jenkins.kodi.tv/job/PR-8/2/"]]],
      [`- **Test builds:** passing ${at}`, []]]) {
      await track("issue_comment", { ...botNote(summary(builds)), action: "edited",
        changes: { body: { from } } }, REPOS, db);
      from = summary(builds);
      assert.deepEqual(rows(), expected, builds);
    }
  });

test("a backport keeps its summary's master PRs; their reviews, replies or close refresh it",
  async (t) => {
    t.mock.method(console, "log", () => {});
    const db = store();
    const sha = "a".repeat(40);
    const mark = (masters) => (masters ? `\n\n<!-- kodi-review masters=${masters} -->` : "");
    const summary = (masters) => `<!-- kodi-review sha=${sha} -->\n### Ready to merge\nFine.\n\n`
      + `<sub>Reviewed up to abc.</sub>${mark(masters)}`;
    const backport = (body, from) => ({ ...botNote(body, { number: 9, pull_request: {} }),
      ...from === undefined ? {} : { action: "edited", changes: { body: { from } } } });
    const rows = () => db.sqlite.prepare("SELECT pr, master, due FROM backports ORDER BY master")
      .all().map((r) => `${r.pr}>${r.master}:${r.due}`);
    const sent = [];
    let accept = true;
    const send = async (inputs) => {
      sent.push(inputs.pr);
      return { ok: accept, status: 500 };
    };
    await track("issue_comment", backport(summary("8,7")), REPOS, db);
    assert.deepEqual(rows(), ["9>7:0", "9>8:0"]);
    await track("issue_comment", botNote(summary("")), REPOS, db);
    assert.deepEqual(rows(), ["9>7:0", "9>8:1"]);
    await changedMasters(db, send);
    assert.deepEqual([sent, rows()], [["9"], ["9>7:0", "9>8:0"]]);
    const refresh = { ...botNote(summary("").replace("Fine.", "Still fine.")), action: "edited",
      changes: { body: { from: summary("") } } };
    await track("issue_comment", refresh, REPOS, db);
    assert.deepEqual(rows(), ["9>7:0", "9>8:0"]);
    const reply = { ...postedFinding(5, "Fixed in abc."), pull_request: { number: 7 } };
    reply.comment.in_reply_to_id = 4;
    await track("pull_request_review_comment", reply, REPOS, db);
    accept = false;
    await changedMasters(db, send);
    assert.deepEqual([sent, rows()], [["9", "9"], ["9>7:1", "9>8:0"]]);
    accept = true;
    await changedMasters(db, send);
    assert.deepEqual(rows(), ["9>7:0", "9>8:0"]);
    await track("issue_comment", backport(summary("8,7").replace("Fine.", "Ok."), summary("8,7")),
      REPOS, db);
    assert.deepEqual(rows(), ["9>7:0", "9>8:0"]);
    await track("issue_comment", backport(summary("7"), summary("8,7")), REPOS, db);
    assert.deepEqual(rows(), ["9>7:0"]);
    const close = (number) => ({ action: "closed", repository: { full_name: "xbmc/xbmc" },
      pull_request: { number, state: "closed" } });
    await track("pull_request", close(7), REPOS, db);
    assert.deepEqual(rows(), ["9>7:1"]);
    await track("pull_request", close(9), REPOS, db);
    assert.deepEqual(rows(), []);
  });

test("a queued note stores its time, and an edit of it moves the time on", async () => {
  const db = store();
  const note = (due) => `<!-- kodi-review refused queued until=${due} -->\nQueued.`;
  const due = () => db.sqlite.prepare("SELECT due FROM waiting").all().map((r) => r.due);
  assert.equal(await track("issue_comment", botNote(note("2026-12-18T19:00:00Z")), REPOS, db),
    true);
  assert.deepEqual(due(), ["2026-12-18T19:00:00Z"]);
  const edited = { ...botNote(note("2026-12-18T19:30:00Z")), action: "edited" };
  assert.equal(await track("issue_comment", edited, REPOS, db), true);
  assert.deepEqual(due(), ["2026-12-18T19:30:00Z"]);
  const deleted = { ...botNote(note("2026-12-18T20:00:00Z")), action: "deleted" };
  assert.equal(await track("issue_comment", deleted, REPOS, db), false);
  assert.deepEqual(due(), ["2026-12-18T19:30:00Z"]);
});

test("a deleted check or summary is no longer read for reactions, and sets no wait", async () => {
  const db = store();
  const nodes = () => db.sqlite.prepare("SELECT node FROM comments").all().map((r) => r.node);
  const box = "> [!NOTE]\n> Later. <!-- kodi-review limit until=2026-12-05T00:00:00Z -->";
  for (const body of ["<!-- kodi-review addon sha=a@omega -->\nChecked.",
    `<!-- kodi-review sha=${"a".repeat(40)} -->\n### Review pending\n\n${box}`]) {
    await track("issue_comment", botNote(body), REPOS, db);
    assert.deepEqual(nodes(), ["IC_21"]);
    db.sqlite.exec("DELETE FROM waiting");
    const deleted = { ...botNote(body), action: "deleted" };
    assert.equal(await track("issue_comment", deleted, REPOS, db), true);
    assert.deepEqual(nodes(), []);
    assert.equal(db.sqlite.prepare("SELECT count(*) AS n FROM waiting").get().n, 0);
  }
});

test("a limit note stores its pull request until the review is due, and starts it then",
  async (t) => {
    t.mock.method(console, "log", () => {});
    const db = store();
    const note = "<!-- kodi-review refused limit until=2026-12-04T18:41:00Z -->\nWaits.";
    assert.equal(await track("issue_comment", botNote(note), REPOS, db), true);
    for (const ignored of [botNote("<!-- kodi-review refused size -->\nToo big."),
      botNote(note, { number: 9 }), { ...botNote(note), action: "edited" },
      { ...botNote(note), comment: { ...botNote(note).comment, user: { login: "x" } } }]) {
      assert.equal(await track("issue_comment", ignored, REPOS, db), false);
    }
    const sent = [];
    const send = async (inputs) => {
      sent.push(inputs);
      return { ok: sent.length > 1, status: 500 };
    };
    await resumeWaiting(db, send, Date.parse("2026-12-04T18:40:59Z"));
    assert.equal(sent.length, 0);
    await resumeWaiting(db, send, Date.parse("2026-12-04T18:41:00Z"));
    await resumeWaiting(db, send, Date.parse("2026-12-04T18:42:00Z"));
    await resumeWaiting(db, send, Date.parse("2026-12-04T18:43:00Z"));
    const run = { pr: "8", repo: "xbmc/xbmc", comment: "", mode: "review", source: "push" };
    assert.deepEqual(sent, [run, run]);
    const merged = { action: "closed", repository: { full_name: "xbmc/xbmc" },
      pull_request: { number: 8, state: "closed", merged: true,
        merged_at: "2026-12-04T19:00:00Z" } };
    await track("pull_request", merged, REPOS, db);
    assert.equal(db.sqlite.prepare("SELECT count(*) AS n FROM waiting").get().n, 0);
  });

test("a limit's time in a summary's box holds the review once, other edits leave its row alone",
  async (t) => {
    t.mock.method(console, "log", () => {});
    const db = store();
    const rows = () => db.sqlite.prepare("SELECT due, starts, latest FROM waiting").all()
      .map((r) => `${r.due.slice(8, 16)} ${r.starts} ${r.latest}`);
    const summary = (due, text = "Fine.") => `<!-- kodi-review sha=${"a".repeat(40)} -->\n`
      + `### Review pending\n\n> [!NOTE]\n> **Daily limit reached.** Later. <!-- kodi-review limit `
      + `until=${due} -->\n\n${text}`;
    const plain = `<!-- kodi-review sha=${"a".repeat(40)} -->\n### Ready to merge\nFine.`;
    const edit = (body, from) => track("issue_comment", { ...botNote(body), action: "edited",
      changes: { body: { from } } }, REPOS, db);
    db.sqlite.prepare("INSERT INTO waiting (repo, pr, due, latest, head) VALUES (?, ?, ?, ?, ?)")
      .run("xbmc/xbmc", 8, "2026-12-04T10:00:00Z", "2026-12-04T14:00:00Z", "b");
    const [first, next] = ["2026-12-05T00:00:00Z", "2026-12-06T00:00:00Z"];
    assert.equal(await edit(summary(first), plain), true);
    assert.deepEqual(rows(), ["05T00:00 0 null"]);
    await resumeWaiting(db, async () => ({ ok: true }), Date.parse(first));
    assert.deepEqual(rows(), ["05T01:30 1 null"]);
    assert.equal(await edit(summary(first, "Still fine."), summary(first)), false);
    assert.deepEqual(rows(), ["05T01:30 1 null"]);
    assert.equal(await edit(summary(next), summary(first)), true);
    assert.deepEqual(rows(), ["06T00:00 0 null"]);
    await track("issue_comment", botNote(plain), REPOS, db);
    assert.deepEqual(rows(), []);
  });

test("a started review waits on until a summary reports it, three starts at most", async (t) => {
  t.mock.method(console, "log", () => {});
  const db = store();
  const note = "<!-- kodi-review refused queued until=2026-12-04T18:00:00Z -->\nQueued.";
  const summary = (text, sha = "a") => `<!-- kodi-review sha=${sha.repeat(40)} -->\n${text}`;
  const waits = () => db.sqlite.prepare("SELECT count(*) AS n FROM waiting").get().n;
  let sent = 0;
  const send = async () => ({ ok: Boolean(++sent) });
  const at = (time) => resumeWaiting(db, send, Date.parse(`2026-12-04T${time}:00Z`));
  await track("issue_comment", botNote(note), REPOS, db);
  for (const [time, starts, left] of [["18:00", 1, 1], ["19:29", 1, 1], ["19:30", 2, 1],
    ["21:00", 3, 1], ["22:29", 3, 1], ["22:30", 3, 0]]) {
    await at(time);
    assert.deepEqual([sent, waits()], [starts, left], time);
  }
  const edited = (body, from) => ({ ...botNote(body), action: "edited",
    changes: { body: { from } } });
  const old = summary("### Ready to merge\nFine.");
  for (const [event, left] of [[botNote(old), 0], [botNote(summary("It did not finish.")), 0],
    [edited(summary("### Ready to merge\nFine.", "b"), old), 0],
    [edited(summary("### Ready to merge\nStill fine."), old), 1]]) {
    await track("issue_comment", botNote(note), REPOS, db);
    await track("issue_comment", event, REPOS, db);
    assert.equal(waits(), left, event.comment.body);
  }
});

test("due reviews start one a minute, and one out of usage holds the rest to its time",
  async (t) => {
    t.mock.method(console, "log", () => {});
    const db = store();
    db.sqlite.exec(`INSERT INTO waiting (repo, pr, due) VALUES
      ('xbmc/xbmc', 1, '2026-12-04T18:02:00Z'), ('xbmc/xbmc', 2, '2026-12-04T18:01:00Z'),
      ('xbmc/xbmc', 3, '2026-12-04T18:03:00Z'), ('xbmc/xbmc', 4, '2026-12-05T09:00:00Z')`);
    const sent = [];
    const send = async (inputs) => ({ ok: Boolean(sent.push(inputs.pr)) });
    await resumeWaiting(db, send, Date.parse("2026-12-04T18:05:00Z"));
    await resumeWaiting(db, send, Date.parse("2026-12-04T18:06:00Z"));
    assert.deepEqual(sent, ["2", "1"]);
    const queued = "<!-- kodi-review refused queued until=2026-12-04T18:37:00Z -->\nQueued.";
    await track("issue_comment", botNote(queued, { number: 2, pull_request: {} }), REPOS, db);
    assert.deepEqual(db.sqlite.prepare("SELECT pr, due, starts FROM waiting ORDER BY pr").all()
      .map((r) => `${r.pr} ${r.due} ${r.starts}`), ["1 2026-12-04T19:36:00Z 1",
      "2 2026-12-04T18:37:00Z 0", "3 2026-12-04T18:37:00Z 0", "4 2026-12-05T09:00:00Z 0"]);
  });

/** Return a clock mocked at the time, the store, its waits as text and a push by a person. */
function settling(t, time) {
  t.mock.method(console, "log", () => {});
  t.mock.timers.enable({ apis: ["Date"], now: Date.parse(`2026-12-24T${time}:00Z`) });
  const db = store();
  const path = "/repos/xbmc/xbmc/issues/8/comments?per_page=100&page=1";
  const push = (head, { said = [summary("Ready to merge")], ...pr } = {}) => followUp("pull_request",
    { action: "synchronize", repository: { full_name: "xbmc/xbmc" }, pull_request: { number: 8,
      state: "open", user: { type: "User" }, created_at: "2026-12-20T00:00:00Z",
      head: { sha: head.repeat(40) }, ...pr } }, REPOS, lookup({ [path]: said }), [], [], REPOS, db);
  return { db, push, clock: (next) => t.mock.timers.setTime(Date.parse(`2026-12-24T${next}:00Z`)),
    waits: () => db.sqlite.prepare("SELECT due, latest, starts, head FROM waiting").all()
      .map((r) => `${r.due.slice(11, 16)} ${r.latest?.slice(11, 16)} ${r.starts} ${r.head?.[0]}`) };
}

test("a re-review waits two hours after the last push, six after the first at most", async (t) => {
  const { db, push, clock, waits } = settling(t, "08:00");
  const held = [pushRun("format"), { ...pushRun("review"), wait: "2026-12-24T14:00:00Z" }];
  assert.deepEqual(await push("a"), held);
  assert.deepEqual(waits(), ["10:00 14:00 0 a"]);
  for (const [time, head, wait] of [["09:30", "b", "11:30"], ["11:20", "c", "13:20"],
    ["13:10", "d", "14:00"]]) {
    clock(time);
    assert.deepEqual(await push(head), held, time);
    assert.deepEqual(waits(), [`${wait} 14:00 0 ${head}`], time);
  }
  const sent = [];
  const send = async (inputs) => ({ ok: Boolean(sent.push(inputs)) });
  await resumeWaiting(db, send, Date.parse("2026-12-24T13:59:00Z"));
  await resumeWaiting(db, send, Date.parse("2026-12-24T14:00:00Z"));
  await resumeWaiting(db, send, Date.parse("2026-12-24T15:40:00Z"));
  assert.deepEqual([sent, waits()], [[pushRun("review")], []]);
});

const UNASKED = "<!-- kodi-review unasked -->";

test("a push only an ask gets reviewed is never held, unless a review asked for waits",
  async (t) => {
    const { db, push, waits } = settling(t, "08:00");
    const boxed = summary(`Review pending\n${UNASKED}`);
    const note = { user: { login: "kodi-review[bot]" },
      body: "<!-- kodi-review refused unasked -->\nNo automatic review." };
    const checked = [pushRun("format"), pushRun("review")];
    for (const said of [[boxed], [note], [note, summary("Ready to merge"), boxed]]) {
      assert.deepEqual(await push("a", { said, created_at: "2026-12-24T07:30:00Z" }), checked);
    }
    assert.deepEqual(waits(), []);
    await push("a", { said: [note, summary("Ready to merge")] });
    assert.deepEqual(waits(), ["10:00 14:00 0 a"], "reviewed since the note");
    db.sqlite.exec("UPDATE waiting SET latest = NULL");
    assert.deepEqual(await push("b", { said: [boxed] }),
      [pushRun("format"), { ...pushRun("review"), wait: "true" }]);
    assert.deepEqual(waits(), ["10:00 undefined 0 b"]);
  });

test("a summary that says a review needs an ask drops a push's wait, not a note's", async (t) => {
  const { db, push, waits } = settling(t, "08:00");
  const [plain, boxed] = ["", `\n> ${UNASKED}`].map((box) => (
    `<!-- kodi-review sha=${"a".repeat(40)} -->\n### Ready to merge\n${box}\nWhy.`));
  const edit = (body, from) => track("issue_comment", { ...botNote(body), action: "edited",
    changes: { body: { from } } }, REPOS, db);
  await push("b");
  await edit(plain, plain);
  assert.deepEqual(waits(), ["10:00 14:00 0 b"]);
  await edit(boxed, plain);
  assert.deepEqual(waits(), []);
  await track("issue_comment", botNote(
    "<!-- kodi-review refused limit until=2026-12-24T12:00:00Z -->\nWaits."), REPOS, db);
  await edit(boxed, plain);
  assert.deepEqual(waits(), ["12:00 undefined 0 undefined"]);
});

test("taking off the label that stopped reviews starts one, any other label none", async () => {
  const path = "/repos/xbmc/xbmc/issues/8/comments?per_page=100&page=1";
  const unlabel = (name, said, pr = {}) => followUp("pull_request", { action: "unlabeled",
    label: { name }, repository: { full_name: "xbmc/xbmc" }, pull_request: { number: 8,
      state: "open", user: { type: "User" }, ...pr } }, REPOS, lookup({ [path]: said }), [], [],
  REPOS, store());
  const boxed = [summary(`Review pending\n${UNASKED}`)];
  assert.deepEqual(await unlabel("Don't merge", boxed), [pushRun("review")]);
  assert.equal(await unlabel("WIP", boxed), null);
  assert.equal(await unlabel("Don't merge", [summary("Ready to merge")]), null);
  assert.equal(await unlabel("Don't merge", boxed, { draft: true }), null);
});

test("a listed person's pull request waits for an ask, and gets them no answer", async (t) => {
  const { db, push, waits } = settling(t, "08:00");
  db.sqlite.exec("INSERT INTO only_asked (id, login) VALUES (5, 'dev')");
  const user = { id: 5, login: "dev", type: "User" };
  const asks = { ...pushRun("review"), wait: "unasked" };
  await push("a");
  for (const said of [[], [summary("Ready to merge")]]) {
    assert.deepEqual(await push("b", { said, user }), [pushRun("format"), asks]);
    assert.deepEqual(waits(), []);
  }
  assert.deepEqual(await push("b", { user, draft: true }), [asks]);
  const repo = "xbmc/repo-scripts";
  assert.deepEqual(await followUp("pull_request", { action: "opened",
    repository: { full_name: repo }, pull_request: { number: 8, state: "open", user } }, [repo],
  lookup({}), [], [repo], [repo], db), [{ ...pushRun("addon", "8", repo), wait: "unasked" }]);
  const closed = threadEvent(1);
  assert.equal(await track("pull_request_review_thread",
    { ...closed, pull_request: { ...closed.pull_request, user } }, REPOS, db), false);
  const dispatched = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    if (init?.method === "POST") dispatched.push(JSON.parse(init.body).inputs.mode);
    return init?.method === "POST" ? new Response(null, { status: 204 })
      : Response.json({ user: { login: "kodi-review[bot]" }, body: "**Minor: Typo**" });
  });
  const reply = async (from, body) => {
    const text = JSON.stringify(threadReply({ pull_request: { number: 8, state: "open", user },
      comment: { ...threadReply().comment, body, user: from } }));
    const sent = await worker.fetch(new Request("https://relay.example/github", { method: "POST",
      body: text, headers: { "x-github-event": "pull_request_review_comment",
        "x-hub-signature-256": sign(text) } }), { ...ENV, DB: db });
    return sent.text();
  };
  const held = () => db.sqlite.prepare("SELECT count(*) AS n FROM replies").get().n;
  for (const body of ["Fixed.", "@kodi-review why?"]) {
    assert.equal(await reply(user, body), "Held");
  }
  assert.deepEqual([held(), dispatched], [0, []]);
  await reply({ id: 6, login: "member", type: "User" }, "It can't be null.");
  assert.equal(held(), 1);
  assert.equal(await reply(user, "@kodi-review feedback it is wrong"), "Dispatched");
});

test("an add-on check gets the wait of the review it starts, always the two-hour step",
  async (t) => {
    const { db, clock, waits } = settling(t, "08:00");
    const repo = "xbmc/repo-scripts";
    const event = (action, head, pr = {}, changes = {}) => followUp("pull_request",
      { action, changes, repository: { full_name: repo }, pull_request: { number: 8,
        state: "open", user: { type: "User" }, created_at: "2026-12-20T00:00:00Z",
        head: { sha: head.repeat(40) }, ...pr } }, [repo], lookup({
        [`/repos/${repo}/issues/8/comments?per_page=100&page=1`]: [summary("Ready to merge")] }),
      [], [repo], [repo], db);
    const check = (wait) => [{ ...pushRun("addon", "8", repo), ...wait && { wait } }];
    const retitled = { title: { from: "x" } };
    for (const [action, changes] of [["synchronize"], ["edited", retitled]]) {
      assert.deepEqual(await event(action, "a", {}, changes), check(), "not reviewed yet");
    }
    assert.deepEqual(await event("synchronize", "a", { created_at: "2026-12-24T07:30:00Z" }),
      check("2026-12-24T14:00:00Z"), "the first review may be running");
    db.sqlite.exec("DELETE FROM waiting");
    storePull(db, 8, { layout: 0 }, repo);
    for (const pr of [{ draft: true }, { user: { type: "Bot" } }, { user: { login: "weblate" } }]) {
      assert.deepEqual(await event("synchronize", "a", pr), check(), JSON.stringify(pr));
    }
    assert.deepEqual([await event("edited", "a", {}, retitled), waits()], [check("true"), []]);
    assert.deepEqual(await event("edited", "a", {}, { ...retitled, base: { ref: { from: "x" } } }),
      check(), "retargeted too");
    assert.deepEqual(await event("synchronize", "a"), check("2026-12-24T14:00:00Z"));
    clock("09:30");
    assert.deepEqual(await event("synchronize", "b"), check("2026-12-24T14:00:00Z"));
    assert.deepEqual(waits(), ["11:30 14:00 0 b"]);
    assert.deepEqual(await event("edited", "b", {}, retitled), check("true"));
    assert.deepEqual(await event("reopened", "b"), check("true"));
    assert.deepEqual(waits(), ["11:30 14:00 0 b"]);
    clock("10:00");
    assert.deepEqual(await event("reopened", "c"), check("2026-12-24T14:00:00Z"));
    assert.deepEqual(waits(), ["12:00 14:00 0 c"]);
    db.sqlite.exec("UPDATE waiting SET due = '2026-12-25T06:00:00Z', latest = NULL, head = NULL");
    assert.deepEqual(await event("synchronize", "d"), check("true"), "held by the daily limit");
    assert.deepEqual(waits(), ["06:00 undefined 0 d"]);
  });

test("the wait grows from two re-reviews in the last day on, to 12 hours", async (t) => {
  const { db, push, waits } = settling(t, "08:00");
  const done = (hours) => ({ ...summary("Ready to merge"),
    created_at: new Date(Date.parse("2026-12-24T08:00:00Z") - hours * 3600000).toISOString() });
  // the first review is never counted, however new
  for (const [ages, wait, told] of [[[1], "10:00 14:00", ""], [[5, 1], "10:00 14:00", ""],
    [[50, 25, 24, 23], "10:00 14:00", ""], [[9, 5, 1], "12:00 20:00", "2 4 "],
    [[50, 5, 1], "12:00 20:00", "2 4 "], [[50, 9, 5, 1], "16:00 20:00", "3 8 "],
    [[50, 20, 9, 5, 1], "20:00 20:00", "4 12 "],
    [[50, 20, 9, 5, 4, 1], "20:00 20:00", "5 12 "]]) {
    db.sqlite.exec("DELETE FROM waiting");
    const [, held] = await push("a", { said: ages.map(done) });
    assert.deepEqual(waits(), [`${wait} 0 a`], String(ages));
    assert.equal(held.wait, `${told}2026-12-24T${wait.slice(6)}:00Z`);
  }
});

test("the week's usage and the day's reviews both count, and the longer wait holds", async (t) => {
  const { db, push, waits } = settling(t, "08:00");
  const at = Date.parse("2026-12-24T08:00:00Z") / 1000;
  const once = { ...summary("Ready to merge"), created_at: "2026-12-24T07:00:00Z" };
  const plan = (key, value) => db.sqlite.prepare("INSERT OR REPLACE INTO plan VALUES (?, ?)")
    .run(key, JSON.stringify(value));
  plan("reading", { used: 0.5, reset: at + 84 * 3600, at });
  for (const [stage, count, wait, told] of [
    [{ rate: 0.8, wait: 4, most: 8 }, 3, "12:00 20:00", "2 4 "],
    [{ rate: 0.8, wait: 6, most: 8 }, 3, "14:00 20:00", "later "],
    [{ rate: 0.8, wait: 6, most: 12 }, 5, "20:00 20:00", "4 12 "]]) {
    db.sqlite.exec("DELETE FROM waiting");
    plan("stages", [stage]);
    const [, held] = await push("a", { said: Array(count).fill(once) });
    assert.deepEqual(waits(), [`${wait} 0 a`], JSON.stringify(stage));
    assert.equal(held.wait, `${told}2026-12-24T20:00:00Z`);
  }
});

test("a week using up its share too fast makes re-reviews wait longer, at most to its reset",
  async (t) => {
    const { db, push, waits } = settling(t, "08:00");
    const at = Date.parse("2026-12-24T08:00:00Z") / 1000;
    const hours = (n) => at + n * 3600;
    const store = (key, value) => db.sqlite.prepare("INSERT OR REPLACE INTO plan VALUES (?, ?)")
      .run(key, JSON.stringify(value));
    const stages = [{ rate: 0.8, wait: 4, most: 8 }, { rate: 1, wait: 6, most: 12 },
      { rate: 1, used: 0.8 }];
    // half the week is gone with 84 hours left
    const cases = [[stages, { used: 0.39, reset: hours(84), at }, "10:00 14:00"],
      [stages, { used: 0.4, reset: hours(84), at }, "12:00 16:00"],
      [stages, { used: 0.5, reset: hours(84), at }, "14:00 20:00"],
      [stages, { used: 0.96, reset: hours(9), at }, "17:00 17:00"],
      [stages, { used: 0.07, reset: hours(166), at }, "10:00 14:00"],
      [stages, { used: 0.96, reset: hours(-1), at: hours(-9) }, "10:00 14:00"],
      [[], { used: 0.96, reset: hours(9), at }, "10:00 14:00"]];
    for (const [list, reading, wait] of cases) {
      db.sqlite.exec("DELETE FROM waiting");
      store("stages", list);
      store("reading", reading);
      const [, held] = await push("a");
      assert.deepEqual(waits(), [`${wait} 0 a`], JSON.stringify(reading));
      const by = `2026-12-24T${wait.slice(6)}:00Z`;
      assert.equal(held.wait, wait === "10:00 14:00" ? by : `later ${by}`);
    }
  });

test("a first review starts at once, and a push while it runs waits", async (t) => {
  const { push, waits } = settling(t, "08:00");
  assert.deepEqual(await push("a", { said: [] }), [pushRun("format"), pushRun("review")]);
  assert.deepEqual(waits(), []);
  await push("a", { said: [], created_at: "2026-12-24T07:30:00Z" });
  assert.deepEqual(waits(), ["10:00 14:00 0 a"]);
});

test("no review of a pull request starts while another one of it runs", async (t) => {
  const { db, waits } = settling(t, "08:00");
  let looked = 0;
  const running = new Set(["xbmc/xbmc#8", "xbmc/repo-scripts#8"]);
  const underWay = async () => { looked++; return running; };
  const event = (action, { repo = "xbmc/xbmc", changes = {}, ...pr } = {}) => followUp(
    "pull_request", { action, changes, repository: { full_name: repo }, pull_request: { number: 8,
      state: "open", user: { type: "User" }, created_at: "2026-12-20T00:00:00Z",
      head: { sha: "b".repeat(40) }, ...pr } }, [...REPOS, "xbmc/repo-scripts"], lookup({}), [],
    ["xbmc/repo-scripts"], [...REPOS, "xbmc/repo-scripts"], db, underWay);
  const held = (run) => ({ ...run, wait: "2026-12-24T14:00:00Z" });
  for (const action of ["synchronize", "ready_for_review", "reopened"]) {
    assert.deepEqual(await event(action), [pushRun("format"), held(pushRun("review"))], action);
    assert.deepEqual(waits(), ["10:00 14:00 0 b"], action);
    db.sqlite.exec("DELETE FROM waiting");
  }
  const repo = "xbmc/repo-scripts";
  const check = pushRun("addon", "8", repo);
  assert.deepEqual(await event("synchronize", { repo }), [held(check)]);
  assert.deepEqual(await event("synchronize", { repo, draft: true }), [check]);
  looked = 0;
  assert.deepEqual(await event("opened"), [pushRun("format"), pushRun("review")]);
  const retarget = { changes: { base: { ref: { from: "Piers" } } } };
  assert.deepEqual(await event("edited", retarget), [pushRun("format"), pushRun("review")]);
  assert.equal(looked, 0);
  running.clear();
  db.sqlite.exec("DELETE FROM waiting");
  assert.deepEqual(await event("synchronize"), [pushRun("format"), pushRun("review")]);
  assert.deepEqual([looked, waits()], [1, []]);
});

test("a due review waits for a running one of its pull request, others start", async () => {
  const db = store();
  const add = db.sqlite.prepare("INSERT INTO waiting (repo, pr, due, latest) "
    + "VALUES ('xbmc/xbmc', ?, ?, '2026-12-24T14:00:00Z')");
  add.run(8, "2026-12-24T10:00:00Z");
  add.run(9, "2026-12-24T10:01:00Z");
  const running = new Set(["xbmc/xbmc#8"]);
  const sent = [];
  const resume = () => resumeWaiting(db, async ({ pr }) => ({ ok: sent.push(pr) > 0 }),
    Date.parse("2026-12-24T10:05:00Z"), async () => running);
  await resume();
  await resume();
  assert.deepEqual(sent, ["9"]);
  running.clear();
  await resume();
  assert.deepEqual(sent, ["9", "8"]);
});

test("a review ends the wait of the commit it read, not a newer push's", async (t) => {
  const { db, push, waits } = settling(t, "08:00");
  const posted = (sha, text = "### Ready to merge\nFine.") => track("issue_comment",
    botNote(`<!-- kodi-review sha=${sha.repeat(40)} -->\n${text}`), REPOS, db);
  for (const text of [undefined, "It did not finish."]) {
    await push("b");
    await posted("a", text);
    assert.deepEqual(waits(), ["10:00 14:00 0 b"]);
    await posted("b", text);
    assert.deepEqual(waits(), []);
  }
});

test("a push during a limit's wait keeps its time, and one after its start waits anew",
  async (t) => {
    const { db, push, clock, waits } = settling(t, "08:00");
    const note = "<!-- kodi-review refused limit until=2026-12-24T12:00:00Z -->\nWaits.";
    await track("issue_comment", botNote(note), REPOS, db);
    assert.equal((await push("b"))[1].wait, "true");
    assert.deepEqual(waits(), ["12:00 undefined 0 b"]);
    await resumeWaiting(db, async () => ({ ok: true }), Date.parse("2026-12-24T12:00:00Z"));
    assert.deepEqual(waits(), ["13:30 undefined 1 b"]);
    clock("12:10");
    await push("c");
    assert.deepEqual(waits(), ["14:10 18:10 0 c"]);
  });

/** Return the close, merge or reopen of the pull request the settling store waits on. */
function thread(db, clock) {
  const path = "/repos/xbmc/xbmc/issues/8/comments?per_page=100&page=1";
  return async (time, action, head = "a", said = [summary("Ready to merge")]) => {
    clock(time);
    const event = { action: action === "merged" ? "closed" : action,
      repository: { full_name: "xbmc/xbmc" }, pull_request: { number: 8,
        state: action === "reopened" ? "open" : "closed", merged: action === "merged",
        merged_at: action === "merged" ? `2026-12-24T${time}:00Z` : null,
        merged_by: { login: "lead" }, user: { type: "User", login: "dev" },
        head: { sha: head.repeat(40) } } };
    await track("pull_request", event, REPOS, db);
    const runs = await followUp("pull_request", event, REPOS, lookup({ [path]: said }), [], [],
      REPOS, db);
    return runs?.filter((run) => run.mode === "review");
  };
}

test("a waiting review pauses while its pull request is closed and keeps its time on a reopen",
  async (t) => {
    const { db, push, clock, waits } = settling(t, "08:00");
    const act = thread(db, clock);
    const sent = [];
    const resume = (time) => resumeWaiting(db, async (inputs) => ({ ok: sent.push(inputs) > 0 }),
      Date.parse(`2026-12-24T${time}:00Z`));
    await push("b");
    await act("08:10", "closed", "b");
    assert.deepEqual(await act("08:11", "reopened", "b"), []);
    assert.deepEqual(waits(), ["10:00 14:00 0 b"]);
    await act("08:20", "closed", "b");
    await resume("11:00");
    assert.equal(sent.length, 0);
    assert.deepEqual(await act("11:05", "reopened", "b"), []);
    await resume("11:06");
    assert.deepEqual([sent, waits()], [[pushRun("review")], []]);
    const note = "<!-- kodi-review refused limit until=2026-12-24T18:00:00Z -->\nWaits.";
    await track("issue_comment", botNote(note), REPOS, db);
    await act("11:10", "closed", "b");
    assert.deepEqual(await act("11:11", "reopened", "c"), []);
    assert.deepEqual(waits(), ["18:00 undefined 0 undefined"]);
    await act("11:20", "merged", "c");
    assert.deepEqual(waits(), []);
  });

test("code pushed while closed waits from the reopening, and unread or read code starts at once",
  async (t) => {
    const { db, push, clock, waits } = settling(t, "08:00");
    const act = thread(db, clock);
    assert.deepEqual(await act("08:00", "reopened", "a"), [pushRun("review")]);
    assert.deepEqual(await act("08:00", "reopened", "b", []), [pushRun("review")]);
    assert.deepEqual(waits(), []);
    const held = (until) => [{ ...pushRun("review"), wait: `2026-12-24T${until}:00Z` }];
    assert.deepEqual(await act("08:00", "reopened", "b"), held("14:00"));
    await act("08:30", "closed", "b");
    assert.deepEqual(await act("09:00", "reopened", "c"), held("14:00"));
    assert.deepEqual(waits(), ["11:00 14:00 0 c"]);
    await act("09:30", "closed", "c");
    assert.deepEqual(await act("15:00", "reopened", "d"), held("21:00"));
    assert.deepEqual(waits(), ["17:00 21:00 0 d"]);
    await push("e");
    assert.deepEqual(waits(), ["17:00 21:00 0 e"]);
  });

test("a note posted on a closed pull request waits for the reopen", async (t) => {
  t.mock.method(console, "log", () => {});
  const db = store();
  const note = "<!-- kodi-review refused queued until=2026-12-24T09:00:00Z -->\nQueued.";
  const sent = [];
  const resume = () => resumeWaiting(db, async (inputs) => ({ ok: sent.push(inputs) > 0 }),
    Date.parse("2026-12-24T09:30:00Z"));
  await track("issue_comment", botNote(note, { number: 8, state: "closed", pull_request: {} }),
    REPOS, db);
  await resume();
  assert.equal(sent.length, 0);
  await track("pull_request", { action: "reopened", repository: { full_name: "xbmc/xbmc" },
    pull_request: { number: 8, state: "open" } }, REPOS, db);
  await resume();
  assert.equal(sent.length, 1);
});

test("an approval starts a waiting re-review, a draft drops it, and a limit's wait stays",
  async (t) => {
    const { db, push, clock, waits } = settling(t, "08:00");
    const event = (changes) => ({ repository: { full_name: "xbmc/xbmc" },
      pull_request: { number: 8, state: "open" }, ...changes });
    const verdict = (state, type = "User") => track("pull_request_review", event({
      action: "submitted", review: { state, user: { type } } }), REPOS, db);
    const draft = () => track("pull_request", event({ action: "converted_to_draft" }), REPOS, db);
    await push("a");
    clock("08:20");
    await verdict("changes_requested");
    await verdict("approved", "Bot");
    assert.deepEqual(waits(), ["10:00 14:00 0 a"]);
    await verdict("approved");
    assert.deepEqual(waits(), ["08:20 14:00 0 a"]);
    await draft();
    assert.deepEqual(waits(), []);
    const note = "<!-- kodi-review refused limit until=2026-12-24T12:00:00Z -->\nWaits.";
    await track("issue_comment", botNote(note), REPOS, db);
    await verdict("approved");
    await draft();
    assert.deepEqual(waits(), ["12:00 undefined 0 undefined"]);
  });

test("the bot's commits checks are stored, and their reactions name the check", async () => {
  const db = store();
  const check = (body, issue) => ({ ...botNote(body, issue),
    comment: { ...botNote(body).comment, id: 31, node_id: "IC_31" } });
  const marker = `<!-- kodi-review format sha=${"a".repeat(40)} -->\n**Commits check** · 1 commit`;
  assert.equal(await track("issue_comment", check(marker), REPOS, db), true);
  assert.equal(await track("issue_comment", { ...check(marker), action: "edited" }, REPOS, db),
    false);
  await track("pull_request_review_comment", postedFinding(11), REPOS, db);
  const query = reactionsOf({ IC_31: { down: by("dev"), up: by() },
    N11: { down: by("dev"), up: by() } });
  assert.deepEqual(await newReactions(db, query, ""), [
    { repo: "xbmc/xbmc", pr: "8", comment: "11", login: "dev", reaction: "down" },
    { repo: "xbmc/xbmc", pr: "8", comment: "31", login: "dev", reaction: "down", kind: "check" }]);
});

test("add-on and skin checks are stored, a skin check on an issue too, until it closes",
  async () => {
    const db = store();
    const addon = "<!-- kodi-review addon sha=abc kdk=3.4.0 style=x -->\n**Add-on check**";
    const skin = "<!-- kodi-review skin sha=abc kdk=3.4.0 style=x -->\n**Skin check**";
    assert.equal(await track("issue_comment", botNote(addon), REPOS, db), true);
    const onIssue = { ...botNote(skin, { number: 497 }),
      comment: { ...botNote(skin).comment, id: 41, node_id: "IC_41" } };
    assert.equal(await track("issue_comment", onIssue, REPOS, db), true);
    assert.equal(await track("issue_comment", botNote("<!-- kodi-review skin x -->", {
      number: 9 }), [], db), false);
    const open = () => db.sqlite.prepare("SELECT pr FROM comments JOIN threads USING (repo, pr) "
      + "WHERE closed = 0 ORDER BY pr").all().map((r) => r.pr);
    assert.deepEqual(open(), [8, 497]);
    const closing = (action) => ({ action, repository: { full_name: "xbmc/xbmc" },
      issue: { number: 497 } });
    assert.equal(await track("issues", closing("closed"), REPOS, db), true);
    assert.deepEqual(open(), [8]);
    await track("issues", closing("reopened"), REPOS, db);
    assert.deepEqual(open(), [8, 497]);
    assert.equal(await track("issues", closing("edited"), REPOS, db), false);
  });

test("a closing thread asks for the feedback job only with a 👎 on it", async () => {
  const db = store();
  const event = (action, number = 8) => ({ action, repository: { full_name: "xbmc/xbmc" },
    pull_request: { number } });
  const ask = (name, payload, repos = REPOS) => closedFeedback(name, payload, repos, db);
  await track("pull_request_review_comment", postedFinding(11), REPOS, db);
  const react = (reaction) => db.sqlite.prepare("INSERT INTO seen VALUES (11, ?, 'dev')")
    .run(reaction);
  react("up");
  assert.equal(await ask("pull_request", event("closed")), null);
  react("down");
  assert.deepEqual(await ask("pull_request", event("closed")),
    { repo: "xbmc/xbmc", pr: "8", kind: "closed" });
  assert.deepEqual(await ask("issues", { action: "closed", repository: { full_name: "xbmc/xbmc" },
    issue: { number: 8 } }), { repo: "xbmc/xbmc", pr: "8", kind: "closed" });
  assert.equal(await ask("pull_request", event("closed", 9)), null);
  assert.equal(await ask("pull_request", event("reopened")), null);
  assert.equal(await ask("issue_comment", event("closed")), null);
  assert.equal(await ask("pull_request", event("closed"), []), null);
});

test("feedback opening a comment is a command for anyone, closed threads and skin issues too",
  () => {
    const base = issueComment();
    const skins = ["xbmc/repo-skins"];
    const repos = [...REPOS, "xbmc/repo-skins", "xbmc/repo-plugins"];
    const asked = (body, changes = {}) => trigger("issue_comment", issueComment({ ...changes,
      comment: { ...base.comment, body, author_association: "NONE" } }), repos, skins,
    ["xbmc/repo-plugins"]);
    assert.equal(asked("@kodi-review feedback the keys are public").mode, "feedback");
    assert.equal(asked("@kodi-review: Feedback, wrong rule").mode, "feedback");
    assert.equal(asked("thanks @kodi-review feedback").mode, "refuse");
    assert.equal(asked("@kodi-review feedbacks").mode, "refuse");
    assert.equal(asked("@kodi-review feedback x", { issue: { number: 8, state: "closed",
      pull_request: {} } }).mode, "feedback");
    for (const repo of skins.concat("xbmc/repo-plugins")) {
      assert.equal(asked("@kodi-review feedback x",
        { repository: { full_name: repo } }).mode, "feedback", repo);
    }
    assert.equal(asked("@kodi-review feedback x", { repository: { full_name: "xbmc/repo-skins" },
      issue: { number: 497, state: "open" } }).mode, "feedback");
    for (const repo of ["xbmc/xbmc", "xbmc/repo-plugins"]) {
      assert.equal(asked("@kodi-review feedback x", { repository: { full_name: repo },
        issue: { number: 3, state: "open" } }).mode, "refuse", repo);
    }
  });

test("feedback reads as review.py reads it, opening a line below no other command", () => {
  const base = issueComment();
  for (const [body, mode] of [["@kodi-review feedback the keys are public", "feedback"],
    ["@kodi-review feedback\nthe keys are public", "feedback"],
    ["Fixed.\r\n\r\n@kodi-review feedback question 1: no", "feedback"],
    ["Thanks @kodi-review.\n@kodi-review: feedback wrong", "feedback"],
    ["Fixed.\n\n@kodi-review commits", "answer"],
    ["Fixed.\n\n@kodi-review", "answer"],
    ["@kodi-review thanks!\n@kodi-review feedback wrong", "feedback"],
    ["@kodi-review review\n@kodi-review feedback wrong", "review"],
    ["Why?\n> @kodi-review feedback x\n`@kodi-review feedback` @kodi-review", "answer"],
    ["About this, @kodi-review feedback wrong", "answer"]]) {
    const payload = issueComment({ comment: { ...base.comment, body } });
    assert.equal(trigger("issue_comment", payload, REPOS).mode, mode, body);
  }
});

test("a feedback command goes to the feedback job with ids and the asker, never the text", () => {
  const payload = issueComment({ comment: { ...issueComment().comment, id: 77,
    body: "@kodi-review feedback the keys are public", user: { login: "dev", type: "User" } } });
  const run = trigger("issue_comment", payload, REPOS);
  assert.deepEqual(routed(run, payload), ["feedback.yml",
    { repo: "xbmc/xbmc", pr: "7", comment: "issue/77", login: "dev", kind: "feedback" }]);
  const review = { ...run, mode: "review" };
  assert.deepEqual(routed(review, payload), ["review.yml", review]);
});

test("a finished summary is stored once, and its reactions go to the comment path", async () => {
  const db = store();
  const finished = `<!-- kodi-review sha=${"a".repeat(40)} -->\n### Ready to merge\nFine.`;
  const moved = { ...botNote(finished.replace("a".repeat(40), "b".repeat(40))),
    action: "edited", changes: { body: { from: finished } } };
  assert.equal(await track("issue_comment", botNote("<!-- kodi-review sha= -->\nReviewing."),
    REPOS, db), false);
  assert.equal(await track("issue_comment", botNote(finished), REPOS, db), true);
  assert.equal(await track("issue_comment", moved, REPOS, db), true);
  assert.equal(db.sqlite.prepare("SELECT count(*) AS n FROM comments").get().n, 1);
  const query = reactionsOf({ IC_21: { down: by("dev"), up: by("fan") } });
  assert.deepEqual(await newReactions(db, query, ""), [
    { repo: "xbmc/xbmc", pr: "8", comment: "21", login: "dev", reaction: "down", kind: "check" },
    { repo: "xbmc/xbmc", pr: "8", comment: "21", login: "fan", reaction: "up", kind: "check" }]);
});

test("only people's reactions not yet seen are new", async () => {
  const db = store();
  await track("pull_request_review_comment", postedFinding(11), REPOS, db);
  await track("pull_request_review_comment", postedFinding(12), REPOS, db);
  db.sqlite.exec("INSERT INTO seen VALUES (11, 'down', 'old')");
  const query = reactionsOf({ N11: { down: by("old", "new", "new", null),
    up: by("kodi-review[bot]") }, N12: { down: by(), up: by("fan") } });
  assert.deepEqual(await newReactions(db, query, ""), [
    { repo: "xbmc/xbmc", pr: "8", comment: "11", login: "new", reaction: "down" },
    { repo: "xbmc/xbmc", pr: "8", comment: "12", login: "fan", reaction: "up" }]);
});

test("the minute cron dispatches the feedback job once per new 👎 and only records a 👍",
  async (t) => {
    const db = store();
    await track("pull_request_review_comment", postedFinding(11), REPOS, db);
    const calls = [];
    t.mock.method(globalThis, "fetch", async (url, init) => {
      calls.push({ url, init });
      return String(url).endsWith("/graphql")
        ? Response.json({ data: { nodes: [{ down: by("dev"), up: by("fan") }] } })
        : new Response(null, { status: 204 });
    });
    t.mock.method(console, "log", () => {});
    await worker.scheduled(FIRST_MINUTE, { ...ENV, DB: db });
    await worker.scheduled(FIRST_MINUTE, { ...ENV, DB: db });
    const dispatched = calls.filter((c) => /feedback\.yml\/dispatches/.test(c.url));
    assert.equal(dispatched.length, 1);
    assert.deepEqual(JSON.parse(dispatched[0].init.body), { ref: "main",
      inputs: { repo: "xbmc/xbmc", pr: "8", comment: "11", login: "dev" } });
    assert.deepEqual(db.sqlite.prepare("SELECT reaction, login FROM seen ORDER BY login").all()
      .map((r) => ({ ...r })), [{ reaction: "down", login: "dev" },
      { reaction: "up", login: "fan" }]);
    assert.equal(calls.filter((c) => /redeliver/.test(c.url)).length, 0);
  });

test("a person on the ignore list is told at their first 👎, later ones are only recorded",
  async (t) => {
    const db = store();
    db.sqlite.exec("INSERT INTO ignored (login) VALUES ('dev')");
    await track("pull_request_review_comment", postedFinding(11), REPOS, db);
    await track("pull_request_review_comment", postedFinding(16), REPOS, db);
    const sent = [];
    let status = 422;
    t.mock.method(globalThis, "fetch", async (url, init) => {
      if (String(url).endsWith("/graphql")) {
        return Response.json({ data: { nodes: [{ down: by("dev"), up: by() },
          { down: by("dev", "other"), up: by() }] } });
      }
      sent.push(JSON.parse(init.body).inputs);
      return new Response(status === 204 ? null : "no", { status });
    });
    t.mock.method(console, "log", () => {});
    const poll = () => worker.scheduled(FIRST_MINUTE, { ...ENV, DB: db });
    await poll();
    assert.equal(db.sqlite.prepare("SELECT told FROM ignored").get().told, 0);
    sent.length = 0;
    status = 204;
    await poll();
    await poll();
    assert.deepEqual(sent, [
      { repo: "xbmc/xbmc", pr: "8", comment: "11", login: "dev", ignored: "true" },
      { repo: "xbmc/xbmc", pr: "8", comment: "16", login: "other" }]);
    assert.equal(db.sqlite.prepare("SELECT count(*) AS n FROM seen").get().n, 3);
  });

test("the minute cron starts a review whose wait is over, and the other cron does not",
  async (t) => {
    const db = store();
    db.sqlite.exec("INSERT INTO waiting (repo, pr, due) "
      + "VALUES ('xbmc/xbmc', 8, '2026-12-01T18:41:00Z')");
    const dispatched = [];
    let runs = { in_progress: ["xbmc/xbmc#8 answer", "xbmc/xbmc#80 review"],
      queued: ["xbmc/xbmc#8 review"] };
    t.mock.method(globalThis, "fetch", async (url) => {
      const status = new URL(url).searchParams.get("status");
      if (status) {
        return runs ? Response.json({ workflow_runs: runs[status].map((title) => (
          { display_title: title })) }) : new Response("no", { status: 500 });
      }
      dispatched.push(String(url));
      return new Response(null, { status: 204 });
    });
    t.mock.method(console, "log", () => {});
    const started = () => dispatched.filter((url) => url.includes("review.yml")).length;
    await worker.scheduled({ cron: "*/10 * * * *" }, { ...ENV, DB: db });
    assert.equal(started(), 0);
    await worker.scheduled(FIRST_MINUTE, { ...ENV, DB: db });
    assert.equal(started(), 0, "one runs on the pull request, between two of its jobs");
    runs = null;
    await worker.scheduled(FIRST_MINUTE, { ...ENV, DB: db });
    assert.equal(started(), 1, "GitHub gives no list");
  });

test("a 👎 on the bot's still-stands reply is feedback on its finding, sent once", async (t) => {
  const db = store();
  await track("pull_request_review_comment", postedFinding(11), REPOS, db);
  const reply = (body) => ({ ...postedFinding(21, body),
    comment: { ...postedFinding(21, body).comment, in_reply_to_id: 11 } });
  assert.equal(await track("pull_request_review_comment",
    reply("Fixed in `abc`."), REPOS, db), false);
  assert.equal(await track("pull_request_review_comment",
    reply("<!-- kodi-review stands -->\nI've reopened this once."), REPOS, db), true);
  const calls = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    calls.push({ url, init });
    return String(url).endsWith("/graphql")
      ? Response.json({ data: { nodes: [{ down: by(), up: by() },
        { down: by("author"), up: by() }] } })
      : new Response(null, { status: 204 });
  });
  t.mock.method(console, "log", () => {});
  await worker.scheduled(FIRST_MINUTE, { ...ENV, DB: db });
  await worker.scheduled(FIRST_MINUTE, { ...ENV, DB: db });
  const dispatched = calls.filter((c) => /feedback\.yml\/dispatches/.test(c.url));
  assert.equal(dispatched.length, 1);
  assert.deepEqual(JSON.parse(dispatched[0].init.body), { ref: "main",
    inputs: { repo: "xbmc/xbmc", pr: "8", comment: "11", login: "author" } });
  assert.deepEqual(db.sqlite.prepare("SELECT comment, login FROM seen").all()
    .map((r) => ({ ...r })), [{ comment: 21, login: "author" }]);
});

test("a failed feedback dispatch is retried on the next minute", async (t) => {
  const db = store();
  await track("pull_request_review_comment", postedFinding(11), REPOS, db);
  let refuse = true;
  const dispatched = [];
  t.mock.method(globalThis, "fetch", async (url) => {
    if (String(url).endsWith("/graphql")) {
      return Response.json({ data: { nodes: [{ down: by("dev"), up: by() }] } });
    }
    dispatched.push(url);
    return refuse ? new Response("no", { status: 422 }) : new Response(null, { status: 204 });
  });
  t.mock.method(console, "log", () => {});
  await worker.scheduled(FIRST_MINUTE, { ...ENV, DB: db });
  refuse = false;
  await worker.scheduled(FIRST_MINUTE, { ...ENV, DB: db });
  await worker.scheduled(FIRST_MINUTE, { ...ENV, DB: db });
  assert.equal(dispatched.length, 2);
});

const RELAY = "https://relay.example";

/** Return an RS256 signer and its public keys, as GitHub Actions publishes them. */
async function signer() {
  const pair = await crypto.subtle.generateKey({ name: "RSASSA-PKCS1-v1_5", modulusLength: 2048,
    publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign", "verify"]);
  const jwk = { ...await crypto.subtle.exportKey("jwk", pair.publicKey), kid: "k1", use: "sig" };
  const encode = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
  const sign = async (claims, header = { alg: "RS256", kid: "k1" }) => {
    const body = `${encode(header)}.${encode(claims)}`;
    const signature = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", pair.privateKey,
      new TextEncoder().encode(body));
    return `${body}.${Buffer.from(signature).toString("base64url")}`;
  };
  return { keys: async () => ({ keys: [jwk] }), sign };
}

/** Return the claims of a review workflow run on main, valid for five minutes from now. */
function runClaims(now, changes = {}) {
  return { iss: "https://token.actions.githubusercontent.com", aud: RELAY,
    repository: "MikeSiLVO/kodi-review",
    workflow_ref: "MikeSiLVO/kodi-review/.github/workflows/review.yml@refs/heads/main",
    nbf: now - 10, exp: now + 300, ...changes };
}

test("only a token the review workflow on main got for the relay is trusted", async () => {
  const now = 1_800_000_000;
  const { keys, sign } = await signer();
  const claims = (token) => actionsClaims(token, RELAY, ENV.BOT_REPO, keys, now);
  assert.equal((await claims(await sign(runClaims(now)))).repository, ENV.BOT_REPO);
  const branch = "MikeSiLVO/kodi-review/.github/workflows/review.yml@refs/heads/test";
  const other = "MikeSiLVO/kodi-review/.github/workflows/feedback.yml@refs/heads/main";
  for (const changes of [{ aud: "https://other.example" }, { repository: "someone/kodi-review" },
    { workflow_ref: branch }, { workflow_ref: other }, { exp: now - 1 }, { nbf: now + 120 },
    { iss: "https://example.com" }]) {
    assert.equal(await claims(await sign(runClaims(now, changes))), null, JSON.stringify(changes));
  }
  assert.equal(await claims(await (await signer()).sign(runClaims(now))), null);
  assert.equal(await claims(await sign(runClaims(now), { alg: "none", kid: "k1" })), null);
  for (const token of [undefined, "", "a.b", "a.b.c", "bnVsbA.bnVsbA.x"]) {
    assert.equal(await claims(token), null, token);
  }
});

test("a commits check the review workflow reports is stored; an unproven report is refused",
  async (t) => {
    const { keys, sign } = await signer();
    t.mock.method(globalThis, "fetch", async () => Response.json(await keys()));
    t.mock.method(console, "log", () => {});
    const db = store();
    const token = await sign(runClaims(Math.floor(Date.now() / 1000)));
    const head = "c".repeat(40);
    const report = (body, auth = `Bearer ${token}`) => worker.fetch(new Request(
      `${RELAY}/checked`, { method: "POST", body: JSON.stringify(body),
        headers: { authorization: auth } }), { ...ENV, DB: db });
    assert.equal((await report({ repo: "xbmc/xbmc", pr: 8, head, rules: 1 })).status, 201);
    assert.equal((await report({ repo: "xbmc/xbmc", pr: 8, head, rules: 2 })).status, 201);
    for (const auth of ["", "Bearer x.y.z", `Basic ${token}`]) {
      assert.equal((await report({ repo: "xbmc/xbmc", pr: 9, head, rules: 1 }, auth)).status, 401);
    }
    for (const body of [{ repo: "someone/xbmc", pr: 9, head, rules: 1 },
      { repo: "xbmc/xbmc", pr: "9", head, rules: 1 }, { repo: "xbmc/xbmc", pr: 9, head: "c",
        rules: 1 }, { repo: "xbmc/xbmc", pr: 9, head }, null]) {
      assert.equal((await report(body)).status, 400, JSON.stringify(body));
    }
    assert.deepEqual(db.sqlite.prepare("SELECT repo, pr, commits_sha, commits_rules FROM threads")
      .all().map((r) => ({ ...r })),
    [{ repo: "xbmc/xbmc", pr: 8, commits_sha: head, commits_rules: 2 }]);
  });

test("a usage reading the review workflow reports is stored; an unproven or bad one is refused",
  async (t) => {
    const { keys, sign } = await signer();
    t.mock.method(globalThis, "fetch", async () => Response.json(await keys()));
    const db = store();
    const token = await sign(runClaims(Math.floor(Date.now() / 1000)));
    const report = (body, auth = `Bearer ${token}`) => worker.fetch(new Request(
      `${RELAY}/usage`, { method: "POST", body: JSON.stringify(body),
        headers: { authorization: auth } }), { ...ENV, DB: db });
    const row = () => JSON.parse(db.sqlite.prepare("SELECT value FROM plan").get()?.value ?? "{}");
    assert.equal((await report({ used: 0.4, reset: 1_800_000_000 }, "")).status, 401);
    for (const body of [{ used: 0.4 }, { used: "x", reset: 1 }, { used: -1, reset: 1 }, null]) {
      assert.equal((await report(body)).status, 400, JSON.stringify(body));
    }
    assert.deepEqual(row(), {});
    for (const used of [0.4, 0.5]) {
      assert.equal((await report({ used, reset: 1_800_000_000 })).status, 201);
    }
    const { at, ...kept } = row();
    assert.deepEqual(kept, { used: 0.5, reset: 1_800_000_000 });
    assert.ok(Math.abs(at - Date.now() / 1000) < 60);
  });

test("a reply is left to a review on the short wait, which starts early on all fixes claimed",
  async (t) => {
    const { keys, sign } = await signer();
    t.mock.method(console, "log", () => {});
    const jwks = await keys();
    let reviews = 1;
    t.mock.method(globalThis, "fetch", async (url) => Response.json(
      String(url).includes("/jwks") ? jwks : Array.from({ length: reviews }, (_, id) => ({ id,
        body: `<!-- kodi-review sha=${"a".repeat(40)} -->`, user: { login: "kodi-review[bot]" },
        created_at: new Date().toISOString() }))));
    const db = store();
    const token = await sign(runClaims(Math.floor(Date.now() / 1000)));
    const report = (claimed, changes = {}) => worker.fetch(new Request(`${RELAY}/replied`, {
      method: "POST", headers: { authorization: `Bearer ${token}` },
      body: JSON.stringify({ repo: "xbmc/xbmc", pr: 8, claimed, ...changes }) }),
    { ...ENV, DB: db });
    const said = async (...args) => (await report(...args)).text();
    const due = () => Date.parse(db.sqlite.prepare("SELECT due FROM waiting").get().due);
    const hold = (hours, latest = "'2099-01-01T00:00:00Z'") => db.sqlite.exec(
      "INSERT OR REPLACE INTO waiting (repo, pr, due, latest) VALUES ('xbmc/xbmc', 8, "
      + `'${new Date(Date.now() + hours * 3600000).toISOString().slice(0, 19)}Z', ${latest})`);
    const minutes = () => Math.round((due() - Date.now()) / 60000);
    assert.equal(await said(true), "Later");
    hold(2);
    assert.equal(await said(false), "Soon");
    assert.equal(minutes(), 120);
    assert.equal(await said(true), "Soon");
    assert.equal(minutes(), 10);
    hold(0.05);
    assert.equal(await said(true), "Soon");
    assert.equal(minutes(), 3);
    hold(2, "NULL");
    assert.equal(await said(true), "Later");
    hold(4);
    reviews = 3;
    assert.equal(await said(true), "Later");
    assert.equal(minutes(), 240);
    for (const changes of [{ repo: "someone/xbmc" }, { pr: "8" }, { claimed: "yes" }]) {
      assert.equal((await report(true, changes)).status, 400, JSON.stringify(changes));
    }
  });

/** Return a search answer of pull requests numbered as given, each at a head of its digit. */
function searched(numbers, next = null) {
  return { search: { pageInfo: { hasNextPage: Boolean(next), endCursor: next },
    nodes: numbers.map((number) => ({ number, headRefOid: String(number % 10).repeat(40) })) } };
}

test("the sweep wants each window pull request not checked at its head under the newest rules",
  async () => {
    const db = store();
    for (const [pr, digit, rules] of [[1, "1", 2], [2, "0", 2], [3, "3", 1], [5, "5", 2]]) {
      storePull(db, pr, { commits_sha: digit.repeat(40), commits_rules: rules });
    }
    const asked = [];
    const query = async (_text, variables) => {
      asked.push(variables);
      return variables.after ? searched([4, 5]) : searched([3, 2, 1], "c1");
    };
    assert.deepEqual(await sweepDue(db, query, "xbmc/xbmc", Date.parse("2026-12-07T04:17:00Z")),
      { commits: [3, 2, 4], summaries: [] });
    assert.deepEqual(asked, [
      { q: "repo:xbmc/xbmc is:pr is:open draft:false updated:>=2026-11-07 sort:updated-desc",
        after: null },
      { q: "repo:xbmc/xbmc is:pr is:open draft:false updated:>=2026-11-07 sort:updated-desc",
        after: "c1" }]);
    assert.deepEqual(await sweepDue(store(), async () => null, "xbmc/xbmc"),
      { commits: [], summaries: [] });
  });

test("the sweep wants each reviewed summary below the newest layout, commits checks first",
  async () => {
    const db = store();
    const note = (number, layout, changes = {}) => track("issue_comment", { ...botNote(
      `<!-- kodi-review sha=${String(number).repeat(40)} -->\n### Ready to merge\nFine.\n\n`
      + `<sub>Reviewed up to abc</sub>${layout ? `\n\n<!-- kodi-review layout=${layout} -->` : ""}`,
      { number, pull_request: {} }), ...changes }, REPOS, db);
    const query = async () => searched([5, 4, 3, 2, 1]);
    const due = async () => (await sweepDue(db, query, "xbmc/xbmc")).summaries;
    const check = (number) => storePull(db, number,
      { commits_sha: String(number).repeat(40), commits_rules: 1 });
    for (const number of [1, 2, 3, 4]) {
      await note(number, "");
      if (number < 4) check(number);
    }
    assert.deepEqual(await due(), []);
    const from = `<!-- kodi-review sha=${"1".repeat(40)} -->\n### Ready to merge\nFine.`;
    assert.equal(await note(1, 1, { action: "edited", changes: { body: { from } } }), true);
    assert.deepEqual(await due(), [3, 2]);
    await track("pull_request", { action: "closed", repository: { full_name: "xbmc/xbmc" },
      pull_request: { number: 1, state: "closed" } }, REPOS, db);
    check(1);
    assert.deepEqual(await due(), [3, 2]);
    await note(2, 2);
    assert.deepEqual(await due(), [3, 1]);
  });

test("a tier names its first day, read in the nearest year, from its needs only", () => {
  const line = (needs, said = "C. It changes playback.") =>
    `### Ready to merge\n\n- **Tier:** ${said}\n${needs}- **Labels:** missing tier by May 1\n`;
  const now = Date.parse("2026-12-24T04:17:00Z");
  for (const [body, day] of [
    [line("  - Approved. Stays open until December 29.\n"), "2026-12-29"],
    [line("  - Needs 1 approval from an area reviewer, and stays open until December 30, or until "
      + "January 6 without an approval.\n"), "2026-12-30"],
    [line("  - B: needs 1 approval, or no objection by January 2.\n  - C: approved, stays open "
      + "until December 31.\n"), "2026-12-31"],
    [line("  - Approved, needs no wait.\n", "B set, C recommended. Unused since March 3."), null],
    [line(""), null], ["### Ready to merge\n", null], [undefined, null]]) {
    assert.equal(tierDay(body, now), day, body);
  }
  assert.equal(tierDay(line("  - Stays open until December 29.\n"),
    Date.parse("2027-01-03T04:17:00Z")), "2026-12-29");
});

test("the sweep refreshes a summary the day after the day its tier names", async () => {
  const db = store();
  const now = Date.now();
  const named = (days) => new Date(now + days * 86400000).toLocaleDateString("en-US",
    { month: "long", day: "numeric", timeZone: "UTC" });
  const summary = (day) => `<!-- kodi-review sha=${"1".repeat(40)} -->\n### Ready to merge\n\n`
    + (day ? `- **Tier:** C. It changes playback.\n  - Stays open until ${day}.\n` : "");
  const edit = (from, body) => track("issue_comment", { ...botNote(body), action: "edited",
    changes: { body: { from } } }, REPOS, db);
  const number = botNote("").issue.number;
  storePull(db, number, { commits_sha: String(number % 10).repeat(40), commits_rules: 1 });
  const due = async (days) => (await sweepDue(db, async () => searched([number]), "xbmc/xbmc",
    now + days * 86400000)).summaries;
  await track("issue_comment", botNote(summary(named(2))), REPOS, db);
  assert.deepEqual([await due(2), await due(3)], [[], [number]]);
  assert.equal(await edit(summary(named(2)), summary(named(5))), true);
  assert.deepEqual([await due(5), await due(6)], [[], [number]]);
  assert.equal(await edit(summary(named(5)), `${summary(named(5))}Again.`), false);
  assert.equal(await edit(summary(named(5)), summary("")), true);
  assert.deepEqual(await due(6), []);
  await track("issue_comment", botNote(summary(named(2))), REPOS, db);
  await track("issue_comment", botNote(summary("")), REPOS, db);
  assert.deepEqual(await due(6), []);
});

test("the daily cron refreshes old summaries once no commits check is due", async (t) => {
  const db = store();
  for (const [number, layout] of [[1, 0], [2, 1]]) {
    storePull(db, number,
      { layout, commits_sha: String(number).repeat(40), commits_rules: 1 });
  }
  const sent = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    if (String(url).endsWith("/graphql")) return Response.json({ data: searched([1, 2]) });
    sent.push(JSON.parse(init.body).inputs);
    return new Response(null, { status: 204 });
  });
  t.mock.method(console, "log", () => {});
  await worker.scheduled({ cron: "17 4 * * *" }, { ...ENV, DB: db, SWEEP_REPOS: "xbmc/xbmc" });
  assert.deepEqual(sent, [{ pr: "1", repo: "xbmc/xbmc", comment: "", source: "push",
    mode: "refresh" }]);
});

test("the daily cron forces the due commits checks, up to its cap", async (t) => {
  const calls = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    calls.push({ url: String(url), init });
    return String(url).endsWith("/graphql")
      ? Response.json({ data: searched([...Array(40).keys()].map((n) => n + 100)) })
      : new Response(null, { status: 204 });
  });
  t.mock.method(console, "log", () => {});
  await worker.scheduled({ cron: "17 4 * * *" },
    { ...ENV, DB: store(), SWEEP_REPOS: "xbmc/xbmc" });
  const dispatched = calls.filter((c) => c.url.includes("review.yml/dispatches"))
    .map((c) => JSON.parse(c.init.body).inputs);
  assert.equal(dispatched.length, 30);
  assert.deepEqual(dispatched[0], { pr: "100", repo: "xbmc/xbmc", comment: "", mode: "format",
    source: "push", force: "true" });
  assert.equal(calls.filter((c) => /redeliver/.test(c.url)).length, 0);
});

test("a closed or reopened pull request drops its recorded check", async () => {
  const db = store();
  storePull(db, 8, { commits_sha: "c".repeat(40), commits_rules: 1 });
  await track("pull_request", { action: "closed", repository: { full_name: "xbmc/xbmc" },
    pull_request: { number: 8, state: "closed" } }, REPOS, db);
  assert.equal(db.sqlite.prepare("SELECT commits_sha FROM threads").get().commits_sha, null);
});

/** Return a review thread event on pull request 8, opened by the comment, with later replies. */
function threadEvent(id, { action = "resolved", by: user = "User", replies = [], body, bot } = {}) {
  const [first] = [postedFinding(id, body).comment];
  return { action, repository: { full_name: "xbmc/xbmc" }, sender: { login: "dev", type: user },
    pull_request: { number: 8, state: "open" }, thread: { node_id: "T", comments: [
      bot === false ? { ...first, user: { login: "dev", type: "User" } } : first,
      ...replies.map((type) => ({ body: "Hm.", user: { login: "x", type } }))] } };
}

/** Send a reply by someone under a finding of the bot's to the relay, with a store. */
async function sendReply(db, id, login, pr = 8) {
  const get = lookup({ "/repos/xbmc/xbmc/pulls/comments/4": {
    user: { login: "kodi-review[bot]" }, body: "**Minor: Typo**" } });
  const payload = threadReply({ pull_request: { number: pr, state: "open" },
    comment: { ...threadReply().comment, id, user: { type: "User", login } } });
  return followUp("pull_request_review_comment", payload, REPOS, get, [], [], [], db);
}

test("one person's replies on a pull request go to one run once no more seem to come",
  async (t) => {
    const at = (time) => Date.parse(`2026-12-29T10:${time}Z`);
    t.mock.timers.enable({ apis: ["Date"], now: at("00:00") });
    const db = store();
    const sent = [];
    const send = async ({ pr, comment }) => { sent.push([pr, comment]); return { ok: true }; };
    for (const [time, ...reply] of [["00:00", 12, "dev"], ["00:20", 9, "dev"],
      ["00:20", 13, "other"], ["00:20", 14, "dev", 9]]) {
      t.mock.timers.setTime(at(time));
      assert.deepEqual(await sendReply(db, ...reply), []);
    }
    await sendReply(db, 12, "dev");
    await heldReplies(db, send, at("00:49"));
    assert.deepEqual(sent, []);
    await heldReplies(db, send, at("00:50"));
    assert.deepEqual(sent.sort(), [["8", "review/13"], ["8", "review/9 review/12"],
      ["9", "review/14"]]);
    await heldReplies(db, send, at("05:00"));
    assert.equal(sent.length, 3);
  });

test("steady replies wait three minutes at most and go ten to a run", async (t) => {
  const at = (seconds) => Date.parse("2026-12-29T10:00:00Z") + seconds * 1000;
  t.mock.timers.enable({ apis: ["Date"], now: at(0) });
  const db = store();
  const sent = [];
  const send = async ({ comment }) => { sent.push(comment.split(" ").length); return { ok: true }; };
  for (let id = 0; id < 12; id++) {
    t.mock.timers.setTime(at(id * 16));
    await sendReply(db, 100 + id, "dev");
  }
  await heldReplies(db, send, at(179));
  assert.deepEqual(sent, []);
  await heldReplies(db, send, at(180));
  assert.deepEqual(sent, [10]);
  await heldReplies(db, send, at(206));
  assert.deepEqual(sent, [10, 2]);
});

test("replies whose run was not started stay for the next minute", async (t) => {
  t.mock.method(console, "log", () => {});
  const db = store();
  const sent = [];
  await sendReply(db, 12, "dev");
  const later = Date.now() + 60000;
  for (const ok of [false, true, true]) {
    await heldReplies(db, async (inputs) => { sent.push(inputs); return { ok, status: 500 }; },
      later);
  }
  const run = { pr: "8", repo: "xbmc/xbmc", comment: "review/12", mode: "answer", source: "reply" };
  assert.deepEqual(sent, [run, run]);
});

test("a merge with a push's review waiting is stored, reviewed once and gets what was found",
  async (t) => {
    const { db, push, clock, waits } = settling(t, "08:00");
    const act = thread(db, clock);
    const row = () => ({ ...db.sqlite.prepare("SELECT * FROM merges").get() });
    const sent = [];
    let ok = false;
    const start = (addonRepos) => mergedReviews(db,
      async (inputs) => { sent.push(inputs); return { ok, status: 500 }; }, addonRepos);
    await act("08:05", "merged");
    await start();
    assert.deepEqual([row(), sent], [{}, []], "every push was read");
    await push("b");
    await act("08:10", "closed", "b");
    assert.deepEqual(row(), {}, "closed unmerged");
    await act("08:20", "merged", "b");
    const stored = { repo: "xbmc/xbmc", pr: 8, at: "2026-12-24T08:20:00Z", head: "b".repeat(40),
      author: "dev", merger: "lead", started: 0, found: null };
    assert.deepEqual([row(), waits()], [stored, []]);
    await start();
    assert.equal(row().started, 0, "a start that failed is tried again");
    ok = true;
    await start();
    await start();
    assert.deepEqual(sent, [pushRun("review"), pushRun("review")]);
    const said = (heading) => track("issue_comment", botNote(
      `<!-- kodi-review sha=${"b".repeat(40)} -->\n### ${heading}\nThis was merged.`), REPOS, db);
    for (const [heading, found] of [["Found after the merge · 1 problem (Moderate)",
      "1 problem (Moderate)"], ["Review done", "nothing"]]) {
      await said(heading);
      assert.equal(row().found, found);
    }
    db.sqlite.exec("UPDATE merges SET repo = 'xbmc/repo-scripts', started = 0");
    await start(["xbmc/repo-scripts"]);
    assert.deepEqual([sent.length, row().started], [2, 1], "add-on repos are only recorded");
  });

test("closing a pull request drops the replies held for it", async () => {
  const db = store();
  const sent = [];
  await sendReply(db, 12, "dev");
  await sendReply(db, 13, "dev", 9);
  await track("pull_request", { action: "closed", repository: { full_name: "xbmc/xbmc" },
    pull_request: { number: 8, state: "closed", merged: true,
      merged_at: "2026-12-24T08:00:00Z" } }, REPOS, db);
  await heldReplies(db, async ({ pr }) => { sent.push(pr); return { ok: true }; },
    Date.now() + 60000);
  assert.deepEqual(sent, ["9"]);
});

test("only a bot finding a person closes without a person's reply is stored, until reopened",
  async () => {
    const db = store();
    const send = (event) => track("pull_request_review_thread", event, REPOS, db);
    const ids = () => db.sqlite.prepare("SELECT comment FROM closes ORDER BY comment").all()
      .map((row) => row.comment);
    for (const [stored, event] of [[true, threadEvent(1)],
      [true, threadEvent(2, { replies: ["Bot"] })], [false, threadEvent(3, { replies: ["User"] })],
      [false, threadEvent(4, { by: "Bot" })], [false, threadEvent(5, { bot: false })],
      [false, threadEvent(6, { body: "**Fixed in `a`.**\n\n**Minor: Name**" })],
      [false, threadEvent(7, { action: "unresolved" })]]) {
      assert.equal(await send(event), stored, JSON.stringify(event.thread));
    }
    assert.deepEqual(ids(), [1, 2]);
    assert.equal(await send(threadEvent(1, { action: "unresolved" })), true);
    assert.deepEqual(ids(), [2]);
    await track("pull_request", { action: "closed", repository: { full_name: "xbmc/xbmc" },
      pull_request: { number: 8, state: "closed" } }, REPOS, db);
    assert.deepEqual(ids(), []);
  });

test("findings closed on a pull request are checked in one run two hours after the last",
  async (t) => {
    t.mock.method(console, "log", () => {});
    const at = (time) => Date.parse(`2026-12-26T${time}:00Z`);
    t.mock.timers.enable({ apis: ["Date"], now: at("10:00") });
    const db = store();
    const sent = [];
    let ok = false;
    const send = async (inputs) => { sent.push(inputs); return { ok, status: 500 }; };
    await track("pull_request_review_thread", threadEvent(1), REPOS, db);
    t.mock.timers.setTime(at("11:00"));
    await track("pull_request_review_thread", threadEvent(2), REPOS, db);
    await closedFindings(db, send, at("12:59"));
    assert.equal(sent.length, 0);
    await closedFindings(db, send, at("13:00"));
    ok = true;
    await closedFindings(db, send, at("13:01"));
    await closedFindings(db, send, at("13:02"));
    const run = { pr: "8", repo: "xbmc/xbmc", comment: "review/1 review/2", mode: "closed",
      source: "closed" };
    assert.deepEqual(sent, [run, run]);
  });

test("closed findings wait for a waiting or started review, and a new summary drops them",
  async (t) => {
    t.mock.method(console, "log", () => {});
    const db = store();
    const sent = [];
    const send = async (inputs) => { sent.push(inputs.mode); return { ok: true }; };
    const at = (time) => Date.parse(`2026-12-26T${time}:00Z`);
    const summary = (sha) => `<!-- kodi-review sha=${sha.repeat(40)} -->\n### Ready to merge\nOk.`;
    const close = () => db.sqlite.exec("INSERT INTO closes VALUES "
      + "(1, 'xbmc/xbmc', 8, '2026-12-26T12:00:00Z')");
    close();
    db.sqlite.exec("INSERT INTO waiting (repo, pr, due, latest, head) VALUES ('xbmc/xbmc', 8, "
      + "'2026-12-26T12:30:00Z', '2026-12-26T16:00:00Z', 'b')");
    await closedFindings(db, send, at("12:10"));
    assert.deepEqual(sent, []);
    await resumeWaiting(db, send, at("12:30"));
    await closedFindings(db, send, at("13:59"));
    assert.deepEqual(sent, ["review"]);
    await track("issue_comment", { ...botNote(summary("b")), action: "edited",
      changes: { body: { from: summary("a") } } }, REPOS, db);
    await closedFindings(db, send, at("14:00"));
    assert.deepEqual(sent, ["review", "closed"]);
    close();
    await track("issue_comment", botNote(summary("c")), REPOS, db);
    await closedFindings(db, send, at("14:00"));
    assert.deepEqual(sent, ["review", "closed"]);
  });
