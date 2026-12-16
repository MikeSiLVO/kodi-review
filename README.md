# kodi-review

A pull request reviewer for Kodi ([xbmc/xbmc](https://github.com/xbmc/xbmc)), run with Claude Code on GitHub Actions. It reports only problems that should block a merge, proves each one from the code, and adds a status block.

Reviews are posted by the [kodi-review](https://github.com/apps/kodi-review) GitHub App. To use it on a repo, install the App there with its permissions: Pull requests (read and write), Issues (read and write, for skin checks and help on issues) and, optionally, Contents (read and write), which GitHub requires for resolving review threads; the bot uses it only to resolve its own threads once their findings are settled, and to reopen one an author resolved while its finding still stands. Mentions only work in xbmc/xbmc, xbmc/repo-skins, xbmc/repo-scripts, xbmc/repo-plugins and my test forks of them; repo-skins takes only the skin check and help, and repo-scripts and repo-plugins take the add-on review, the add-on check and help.

## How a review runs

1. Someone with write access to the repo comments `@kodi-review` alone on an open pull request (`@kodi-review review` works too). The comment gets a 👀 reaction and the review starts. A mention inside code, a quote or an HTML comment does not count, and a command counts only when the mention opens the comment. A pull request that changes more than 20,000 lines, not counting docs, Markdown and translations, gets a reply saying so instead of a review, and a question on it gets the same reply.

   In the repos the relay's `AUTO_REVIEW_REPOS` lists, a pull request also gets a review without a mention when it opens, reopens, leaves draft or takes a push, unless a bot or Weblate opened it. One already reviewed goes by the push rule in step 3, and one over the size limit gets a single note saying so instead of a review. For repo-scripts and repo-plugins, see [Add-on review](#add-on-review).

   While a review runs, the pull request's description carries a 👀 reaction from the bot, removed when the run ends. Dry runs and blind replays leave it off.

   `review.yml` can also be dispatched by hand with a pull request number. Optional inputs: the repository (xbmc/xbmc by default), the effort level (xhigh by default), a dry run that writes the review to the run's summary page instead of posting it, and a commit for a blind replay, which reviews the pull request as it stood then, without its discussion or status, and also posts nothing. With the asking comment named, `force` runs its ask even when its author lacks write access, and the comment gets the 👀 as for any mention.
2. Each finding is posted as a line comment, and the summary is posted at the end of the conversation, hiding the earlier ones as outdated. A later run reviews only what changed since the last review, even after a force push, marks the findings the code has fixed, and does not repeat ones still open. It withdraws a Minor or Moderate finding once the description or a code comment says the exact case it describes is wanted, with a note saying where.

   The summary's last line names the commit reviewed and the model and effort the review ran with. Its status list opens, when there is something to say, with a Compatibility item, nesting its entries when there are several: the version markers the diff raises (the xbmc.gui version or compatibility version, the xbmc.python compatibility version, a binary add-on minimum, the JSON-RPC major version), then the ways the review finds the change stops existing skins, add-ons or JSON-RPC clients working without one. It is information and does not hold back the verdict. The list sizes the pull request as small (under 50 changed lines), medium (under 500) or large, counted as for the size limit. The Labels line can also suggest `Wiki: Needed`, `API change:` and `Type: Breaking change` labels the pull request lacks. When it has no Component or Platform label, the Labels line suggests area labels from the labeled pull requests merged in the last three years that touched its most-changed files: any label at least two-thirds of them carry, once there are at least three, with no model. In xbmc/xbmc, when a label, the milestone or the title changes after a review, the newest summary's Labels line and its wait on the pull request rules are updated to match, with no new review. An approval, a change request or a dismissal after a review updates the newest summary's Reviews line the same way, in repo-scripts and repo-plugins too. The Reviews line lists only approvals and change requests by people with write access to the repository. A Piers backport's summary has an Open on master line for the bot's findings still open, in the backport's files, on the master pull requests it carries: its original and any other one named in its title, description or people's comments. Ready to merge waits on them, and on the original being merged. Both update within about a minute of a new review of one of those master pull requests, the bot's reply on one of its findings, or its close. When Jenkins hasn't reported on the commit, the Test builds line says not started and Ready to merge waits on the builds. Test builds a summary lists as pending or not started update its Test builds line and its wait on them within about a minute of finishing, while that summary's commit is still the head. When Jenkins fails, a line under Test builds names each failed platform with its cause when Jenkins' reports or log show one, with no model: a warning limit broken and which warnings sit in the pull request's files, failed tests and whether the pull request touches them, a build error and where, a depends tarball that won't download, a lost or full build machine, or a timeout. A cause in code that a recent Jenkins build of another author's pull request to the same branch failed with too, such as a break on master, says it is also failing on other pull requests and gets no model pass. When such a refresh first shows the builds failing and a cause is in code, a model reads the log text, the change and the files the failure names, and posts a Serious finding at the line that causes it, or nothing when the failure isn't the pull request's. A posted finding is counted in that summary's verdict, and its Next line asks the author to fix the build. Summaries in repo-scripts and repo-plugins have no Test builds line: their only check is Kodi's add-on checker, which the pull request shows itself. There, when the bot's add-on check finds new errors on the reviewed commit, an Add-on check line points at its comment and Ready to merge waits on it.
3. After a review, each push that changes the code starts a re-review on its own: in the repos `AUTO_REVIEW_REPOS` lists unless the pull request is a draft, elsewhere only while findings are open. A push that leaves the changes as they were, such as a rebase, starts none; the newest summary moves to the new commit instead, with its Test builds, Conflicts and Labels lines and their waits brought up to date. The exception is a push that rewords the commits while a finding about a commit message is open: a short check at low effort reads only the old and new messages and the last summary, marks the finding fixed when the new wording settles it, and posts the summary again. Once five reviews ran in the last day, or three on a pull request that changes more than 5,000 lines, a push gets a note saying when the next one is free instead, and the latest changes are reviewed then without another push. When a finding is fixed, withdrawn or accepted, the bot resolves its own thread where the App has Contents write access; where it hasn't, the bot tells anyone who replied under the finding that closing the thread is theirs. Outside repo-scripts and repo-plugins, a finding a person resolves while the code still has it keeps counting, and the summary lists it as resolved, still standing; findings posted before 5 December 2026 stay settled by a resolve. When it is the only Moderate or Serious one standing, its thread gets one reply saying why it stands. If the pull request's author resolved it, the reply asks why and the bot reopens the thread once, where the App has Contents write access; a team member's resolve gets the reply without the reopen, and a maintainer can accept the finding by replying that the team is merging with it.
4. In xbmc/xbmc the pull request's commits get the [commits check](#commits-check). The summary's Commits check line counts its findings and folds them, with any formatting patch, under the status block, unless the commits check comment of that commit already holds them; then the counts link to that comment. With no findings there is no line.

## Asking questions

Any other comment that mentions `@kodi-review` is a question about the pull request. The answer goes in the same thread, or quotes the question in the main conversation. A comment that asks nothing, such as thanks, gets a 👍 instead. In a finding's thread, a reply showing the finding is wrong gets agreement and marks the finding withdrawn. Questions about anything else, or requests to approve, merge or label, get a one-line reply saying so.

Under a finding, a team member's reply needs no mention. A question or dispute gets an answer, also under a finding already marked fixed, withdrawn or accepted. A reply that only agrees or says how it was fixed gets a 👍 under such a finding. Under an open one it gets no reaction; when the bot closes the thread, the last reply a person wrote in it gets the 👍.

A 👎 from a team member or the pull request's author on an open finding gets a reply under it within about a minute asking what doesn't look right, unless they already replied there or the bot already asked there. A team member's answer is handled like any reply under a finding; the author's is read at the next review. In repo-scripts and repo-plugins, where replies get no answer, the reply asks for the [feedback command](#feedback) instead. A 👎 on the bot's reply saying a resolved finding still stands counts as one on the finding. Each of these 👎 is logged in an issue in this repository, one issue per finding, and other 👍 and 👎 reactions are only recorded. A 👎 from either on a commits check, skin check or add-on check comment is logged the same way, quoting the check, and gets one reply in the conversation asking for the feedback command. A skin check on a repo-skins issue counts the issue's author as the author. A 👎 from either on a summary is logged the same way, quoting the summary, and gets one reply in the conversation asking what doesn't look right: a team member answers by mentioning `@kodi-review`, and the author's answer is read at the next review. In repo-scripts and repo-plugins that reply asks for the feedback command. A summary or check with findings ends its footer with a line saying how to give feedback.

## Feedback

`@kodi-review feedback` followed by text, at the start of a comment, adds the text to the asker's newest open feedback issue for that pull request or issue in this repository, or opens one. It works in every repository the bot runs in, on repo-skins issues, and after the pull request closes. Only team members and the pull request's or issue's author can use it; anyone else, or the command with no text, gets a 😕 reaction and nothing is logged. The copied text pings no one, and the issue links back to the comment. The comment gets a 👍 once it is logged.

## Help

`@kodi-review help` alone posts the commands that work in that repository, from `HELP.md`, `HELP_SKINS.md` on repo-skins or `HELP_ADDONS.md` on repo-scripts and repo-plugins, in the same thread or the main conversation. The other commands each link to their section here. Anyone can ask.

## When nothing runs

An ask that won't run gets a reply saying why: the pull request or issue is closed, it was asked on an issue rather than a pull request, the command doesn't run in that repository, it needs write access, or that commit is already checked. Each reason is given once per thread; asking again gets a 😕 reaction instead. A reply under a finding from someone without write access gets no answer.

A comment, opening or push that GitHub fails to deliver to the bot is sent again within about 10 minutes, up to three tries in all, while it is under two hours old.

## Commits check

In xbmc/xbmc every pull request out of draft gets the commits check when it opens, reopens, leaves draft, changes its target branch or takes a push. No model runs. Formatting is checked against the base branch's `.clang-format`, as the Jenkins build does. Formatting is not checked on a pull request whose commits are all reverts, and a moved file is checked only on the lines changed along with the move.

| Rule | Severity | Finds |
|---|---|---|
| `format.head` | error | The pull request's changes as a whole need clang-format. The comment folds the patch, split by commit when several need it, and a block that applies it. The split leaves out a change a later commit already made, which gets `format.commit` instead; a patch that can't be split by commit is shown whole. When the patch is too large to paste, the `git clang-format` command that makes the same changes replaces the block. |
| `pr.merge-commit` | error | A merge commit |
| `pr.fixup-commit` | error | A `fixup!`, `squash!` or `amend!` commit still to be squashed into the commit it fixes |
| `format.commit` | warning | A commit not clang-formatted on its own that a later commit fixes. Not checked on a backport with the same changes as its master original. |
| `pr.commit-subject` | warning | A commit subject with no component prefix, `[Component]` or `Component:` as xbmc's CONTRIBUTING.md asks. A revert of one passes, and commits by Weblate or a bot account are not checked. |

An error holds a Ready to merge verdict until the check passes. A warning is only listed.

A check nobody asked for posts a comment only when it finds a problem. A later push with different findings posts a new comment and hides the old one; one with the same findings or none edits the last comment in place to name the new head and its commits. Each run also updates the newest summary's Commits check line, its wait and the author's part of its Next line, while that summary's commit is still the head or makes the same changes.

Once a day, each open pull request out of draft with activity in the last 30 days is checked when its head has no check yet or was checked before the rules last changed. Such a check posts as a push's check would, but a pull request without a commits check comment gets one only for an error.

`@kodi-review commits` or `commit`, alone after the mention, runs only the commits check and posts it as its own comment, hiding the last one. Anyone can ask. A head that already has its check is not checked again. Dispatched by hand with `mode` set to `format` and a dry run, it writes the check to the run's summary page instead.

## Skin check

`@kodi-review skin` alone on a pull request checks the skins it changes with [kdk](https://github.com/MikeSiLVO/kdk), or Estuary when it changes none, against the Kodi release of its base branch. On a repo-skins submission issue, `@kodi-review skin <link>` checks the skin at the link: a GitHub repo at a commit, branch or tag, or a zip. A revision may follow a bare repo link. The comment opens with a line of counts, then the new errors in an open fold and the new warnings in one that opens only while it holds up to three findings. One with up to three findings, a finding in several translations counting once, shows each kind's line with a line per finding under it. A larger one holds a fold per kind of problem with an example and a table naming every finding with its count and up to 10 of its places. The findings the skin muted get a closed fold laid out the same way, each kind with the skin's reasons. Fixed findings and those already there before get closed folds of their own; a new skin counts everything as new. Past GitHub's comment size, each table keeps its 25 largest findings, then tables go, muted ones first, then warnings, smallest first, and the run's summary page lists every finding. Anyone can ask, since no model runs. A commit or link already checked is checked again only after the bot's checks are updated or the pull request's target branch changes; `again` on the asking line, before or after the link, checks it anyway and needs write access. A repo-skins pull request is checked when it opens and after each push or target branch change, without anyone asking, and gets no comment when the check doesn't cover it. Elsewhere, once a pull request has a skin check, each push gets a new one. Each new check hides the last one. Skins for Kodi 21 (Omega), Kodi 22 (Piers) and Kodi 23 (Q) are checked, the last also on master while both have the same xbmc.gui version.

## Add-on check

On xbmc/repo-scripts and xbmc/repo-plugins every pull request gets an add-on check when it opens and after each push or target branch change, and `@kodi-review addon` alone asks for one. It runs the add-on checker in [kdk](https://github.com/MikeSiLVO/kdk) on the add-on folder for the target branch, Kodi 19 (Matrix) to Kodi 23 (Q), and compares it with the copy already on that branch. It covers what the Kodi repo's addon-checker reports and what reviewers there usually ask for: addon.xml, dependencies, files, languages and translations, string ids, license, artwork and the Python code's use of the Kodi API. The bot adds the pull request's own rules: one add-on folder in one commit, a commit subject and title reading `[<id>] <version>`, an add-on type that belongs in another repository, an identical add-on folder already open in a pull request for an older branch, or one there with a version not below this one, addon.xml links that don't open, and a changed provider or submitter. The finding for a dependency missing from the branch, or held there below the version imported, names an open pull request that submits the version needed.

The comment has the skin check's layout: a line of counts, then the new errors, warnings and hints, then what was fixed, then the findings already there before, in the same sections with their places and errors open. Anyone can ask, since no model runs. A commit already checked is checked again only after the bot's checks are updated or the target branch changes; `again` on the asking line checks it anyway and needs write access. A new check posts a new comment and hides the last one, except a push whose result matches the last: that edits the last comment in place to name the new head. A pull request to Leia or older is not checked.

## Add-on review

On xbmc/repo-scripts and xbmc/repo-plugins an add-on's code gets a review as a pull request on xbmc/xbmc does: findings as line comments, a summary at the end, and a re-review after each push that changes the code. The review reads the pull request's changes to the add-on folder, without translations, binaries and bundled third-party code. It doesn't repeat what the add-on check reports, but the check's errors count in its verdict. Questions and replies under findings get no answer there, and there is no commits check.

The review runs on its own while `AUTO_REVIEW_REPOS` lists the repo. The add-on check comes first and starts the review once its comment is posted, whatever the check found. Drafts and pull requests opened by a bot or Weblate get no automatic review. `@kodi-review` alone from someone with write access asks for one at any time.

When the pull request's author or a team member explains with `@kodi-review feedback` why an error or a finding is wrong, a review runs to answer it, also on a commit already reviewed. Every add-on review checks the open feedback on its pull request against the code and answers it on the summary's Feedback line: it holds, partly holds, doesn't hold, or can't be settled from the pull request's code, and why. The answer also goes on the feedback issue, which stays open. The review also checks the add-on check's errors against the code on its own, and names the wrong ones with the reason on the summary's "Wrong in the add-on check" line. Errors the code proves wrong no longer hold back the verdict, and a Minor or Moderate finding the code proves wrong is withdrawn.

## Before submitting an add-on

`python3 preflight.py <add-on repo> <branch>` runs the add-on check on an add-on's git repo as it would run on a pull request to that branch of xbmc/repo-scripts, or xbmc/repo-plugins for a plugin, and prints the comment. Nothing is pushed or posted. It checks what `git archive` ships at `HEAD`, or at the commit or tag `--ref` names, without development files such as `.github`, `tests` and `README.md`. `--review` adds the add-on review and prints its summary with every finding, using the Claude account signed in on that machine. It needs git, a signed-in `gh` and bubblewrap, and the Claude CLI for `--review`.

## Files

| File | What it is |
| --- | --- |
| `REVIEW.md` | The reviewer's instructions |
| `schema.json` | The result Claude returns |
| `thinking.pem` | The public key each run encrypts the model's thinking with |
| `ANSWER.md` | The instructions for answering a question, read before `REVIEW.md` |
| `BUILDS.md` | The instructions for explaining a failed Jenkins build whose cause is in code |
| `MESSAGES.md` | The instructions for rechecking a finding about a commit message after a push that only rewords commits |
| `answer.json` | The answer Claude returns |
| `feedback.json` | The answer to each open feedback issue, part of an add-on review's result |
| `checks.json` | The add-on check errors the review shows wrong, part of an add-on review's result |
| `ADDON.md` | The add-on reviewer's instructions |
| `ADDON_FACTS.md` | Facts about Kodi's Python API and add-on runtime that the add-on reviewer reads |
| `knowledge/` | Facts about Kodi's code by area, loaded into a review when the pull request changes that area |
| `HELP.md`, `HELP_SKINS.md`, `HELP_ADDONS.md` | The lists of commands posted for `@kodi-review help` |
| `review.py` | Prepares the inputs, runs the commits check, posts the review, prints each run's token use |
| `test_review.py` | Offline tests: `python3 -m unittest test_review` |
| `builds.py` | Finds why a pull request's Jenkins build failed, from each platform's test report, warning report and console log |
| `test_builds.py` | Offline tests: `python3 -m unittest test_builds` |
| `skin.py` | Fetches the skin, runs kdk in its sandbox, posts the skin check |
| `test_skin.py` | Offline tests: `python3 -m unittest test_skin` |
| `addon.py` | Fetches the add-on and the copy its branch's users get now (the branch's own, else the newest older branch's), runs kdk's add-on check in its sandbox, adds the pull request's own rules, posts the add-on check |
| `test_addon.py` | Offline tests: `python3 -m unittest test_addon` |
| `preflight.py` | Runs the add-on check, and the add-on review on request, on a local add-on repo before it is submitted: `python3 preflight.py <repo> <branch>` |
| `test_preflight.py` | Offline tests: `python3 -m unittest test_preflight` |
| `commits.py` | Posts the commits check, updates the summary's Commits check line and tells the relay which head it checked |
| `test_commits.py` | Offline tests: `python3 -m unittest test_commits` |
| `redeliver.py` | Replays the App's webhook deliveries from the last two hours that never got through, run by `redeliver.yml`, which the relay starts every 10 minutes |
| `test_redeliver.py` | Offline tests: `python3 -m unittest test_redeliver` |
| `kdkcheck.py` | Tries a kdk build on pinned real skins through the skin check and diffs it with the last run: `python3 kdkcheck.py` |
| `relay/worker.mjs` | The Cloudflare Worker that turns mentions, replies, openings, pushes, label changes, approvals and change requests into runs, refreshes a summary when its test builds finish or a backport's master pull requests change, starts waiting reviews when they are due, starts the redelivery job every 10 minutes, rechecks the commits of recent pull requests once a day and starts `feedback.yml` for each new 👎 on a finding, its still-standing reply, a check or a summary, and for each feedback command |
| `relay/wrangler.toml` | The Worker's address and settings |
| `relay/schema.sql` | The Worker's D1 tables |
| `relay/worker.test.mjs` | Worker tests: `node --test relay/worker.test.mjs` |
| `.github/workflows/` | `review.yml` runs every review, check and answer, `feedback.yml` handles a 👎 or a feedback command, `redeliver.yml` replays missed deliveries, `tests.yml` runs the tests and `packages.yml` compares the pinned packages with Ubuntu's and the clang-format and lxml pins with PyPI's each week |
| `vendor/` | bubblewrap and socat for Ubuntu 24.04 and the kdk and lxml wheels, all checked against `SHA256SUMS` before install, and the hash pins for the clang-format and git-clang-format wheels |

## Security

The reviewer reads code and text written by strangers, so it gets as little as possible to misuse.

- Read, Grep and Glob only, limited to the workspace. No shell, web or edit tools.
- `/proc`, `/sys`, `~/.claude` and `.git` are denied, which keeps the Claude token and the GitHub token out of reach.
- `CLAUDE.md`, `AGENTS.md`, `.claude` and `.mcp.json` are removed from the checkout, so a pull request cannot give the reviewer its own instructions, hooks or tools.
- Output that looks like a credential is withheld. Mentions are unlinked before posting, and pull request and issue references are linked through `redirect.github.com`, which opens them without adding a reference to their page.
- Only people with write access to the reviewed repo can start a review or an answer by mentioning the bot or replying under a finding, and only people with write access to this repo can dispatch one by hand. In the `AUTO_REVIEW_REPOS` repos a push starts a review unless the pull request is a draft, is Weblate's, is a bot's and has no review yet, or the push leaves the reviewed code as it was; elsewhere a push starts one only after a review, while findings are open. A commits check runs no model, so anyone may ask for one, once per head. None of it works outside the repos the relay lists.
- A summary of the model's thinking, with its replies and tool calls, is kept for 90 days with each review and answer, to find out why it missed something. It is an artifact of the run, encrypted so only the maintainer can read it.
- A skin check reads strangers' files, so the job that fetches and checks them holds no App token; a separate job posts the result. A download must be https to a public address, under 200 MB, and unpack to under 600 MB and 30,000 files with no links or paths outside its folder.
- kdk runs in bubblewrap with no network, no environment, a read-only skin and one writable folder for its report, and ignores config files in the skin. If the sandbox cannot start, nothing is checked. Text from the skin is posted inside code spans.
- The redelivery job holds the App's key, runs only this repo's own code on a schedule, and reads nothing but the App's list of deliveries: ids, events and status codes, no pull request content.
- The job that tells the relay a head's commits are checked holds only a GitHub OIDC token for the relay and no App token. The relay accepts the token only from `review.yml` on this repo's main branch, and the report can only mark a head of a listed repo as checked.
