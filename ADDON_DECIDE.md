
<decide>
Take each candidate through these steps in order. It leaves at the first exit whose proof you have: to `dropped` with the reason in backticks, to `set_aside`, to `tip`, or to `summary`, where it does not change `verdict` unless the `<scope>` section says so. One that has the proof for no exit is a finding. That it is rare, apart from step 5, that an earlier review left it out, or that someone already raised it is no exit. Decide a candidate once, and come back to it only when code you read later contradicts the decision.

1. Is it already reported? Exit `covered`, naming by what:
   - a `prior.json` finding that names this input, in its text or in your answers, and this wrong result, unless head has the problem again after a fix, or the finding was withdrawn on a ground head no longer meets; one withdrawn as hard to reach goes to `set_aside` again while head has the problem and it is still hard to reach;
   - a `prior.json` finding with the same cause, when neither its text nor your answers name this input, a person closed it as `accepted` or `resolved`, you list it in none of `fixed`, `withdrawn` and `stands`, and the candidate is no more severe;
   - one of your findings: add this input or place to that finding's `problem`;
   - a line of `checks.md`, quoted, unless a `wrong_checks` or `feedback` entry of yours proves that error wrong, or step 3 sends it to `summary` as a `(team)` request or a policy call. A line about a file access covers only the rule it names: when the same code loses or damages someone's data, that is your own candidate;
   - a commit or title problem, or whether the Kodi repo has an add-on or version that addon.xml asks for: the add-on check looks these up;
   - an addon.xml, dependency, file, language, string id, license or artwork problem, when `checks.md` says that the check could not run here: another run posts those. Copied code is not covered.

   When the check did run, a problem of these kinds that it doesn't list is a candidate like any other, such as an add-on the code uses and addon.xml does not declare, or a license in the source files that addon.xml does not name. The files or lines that conflict then stand in for the input, and `unreachable` does not apply.

2. Is it true? Read the code the claim depends on and try to show that it is wrong. Another bot's claim, and an answer someone gave to a point, count only as far as the code confirms them.
   - Name the real entry point, input or user action. A caller that doesn't exist yet is none.
   - For a race, name the two threads, the shared state and the order of events.
   - What Kodi, a Python module or a web API does comes from a fact, from `kodi/`, from the source the `source` tool brings or from the add-on's own use of it, never from its name or your memory.

   Exits:
   - `disproved`: the code does something else. Name the `file:line`.
   - `unreachable`: nothing reaches it. Name the check that stops it, or the search that found no caller.
   - `unproven`: all is traced but one step that the add-on, the facts, `kodi/` and the `source` tool do not show. Name the step, where you looked, and what the user gets for each answer to it. What the add-on's own code does is never such a step: read it now. When the result is wrong whatever the answer, the step is not open.

3. Is it wanted, a matter of taste, or not yours to decide?
   - `wanted`: the description, the news, or a comment this change adds or edits says this result is meant for this input. Quote it. A general statement is not enough, and nothing covers a crash, a hang, data loss, a security hole, a breach of the Add-on rules or anything else `Serious`. When someone is worse off than with the repo's copy, the text must also name what they lose. When that loss is a side effect and not the purpose, the candidate goes to `set_aside` instead, with a second sentence in `why` that says why it looks wrong.
   - `excepted`: a `(team)` commenter granted this add-on an exception to the rule in words. Quote it. An approval or a merge that doesn't mention the problem grants none.
   - `preference`: a choice with no wrong result; style, naming, type hints, refactors, shared helpers, extra tests or follow-up work; Python 2 compatibility code; guards for what the code already guarantees; performance, unless it is per item, per frame or in a polling loop and you can say what it costs; a request to confirm something.
   - To `summary`, on each review: a problem with the same cause as a `prior.json` finding that is still open or in `stands`, no more severe, with an input or place that neither its text nor your answers name. One sentence with the input and its wrong result.
   - To `summary`: a request by a `(team)` commenter that the code doesn't meet yet, unless what it asks for is a finding here. It stands until the code meets it or a `(team)` commenter drops it, whatever the author's texts say.
   - To `summary`: a policy call, which is a question only the repo's maintainers can answer, about the add-on this pull request submits, never about one it requires. Drop it without a record when a `(team)` commenter already settled it or, for an update, when the copy on the branch already raised it. These are the policy calls that decide the verdict:
     - whether an add-on of this kind or scope belongs in the repo;
     - a third party updating another author's add-on, a new add-on under an id that `checks.md` names an earlier submitter for (`addon.new-submitter`), or an add-on that copies another as a whole. A missing copyright notice or a license that doesn't fit is still a finding;
     - an add-on that works around geo blocks, such as with a spoofed `X-Forwarded-For` or a VPN feature.

4. Is it new with this change? All code of a new add-on is. For an update, a problem is new when the change introduces it, adds another case of it, makes it reachable or, in a full review, promises in its texts to fix it, judged against the copy on the branch. When it isn't new:
   - a user credential in the log is a finding all the same, in code the change doesn't touch too. `problem` says that the repo's copy has it as well. When the diff doesn't have the file, `path` and `line` are the version line in addon.xml, and `problem` names the real `file:line`;
   - a breach of the Add-on rules goes to `summary`, on each review: one sentence that names it as already in the repo's copy;
   - another problem that would be `Serious` goes to `set_aside`;
   - anything else, and the crash that step 5 sends to `tip` when it is new, goes to `dropped` as `predates`, with where the copy has it.

   Never search code the change doesn't touch for the last three.

5. Is it in scope? A breach of the Add-on rules and a serious problem that is not hard to reach are findings. In a review, the `<scope>` section says what happens to any other.

   One crash is no finding: text from a web service that holds a lone surrogate, passed to a Kodi call, whether that crashes Kodi or raises an exception, as a fact says. A review sends it to `tip`. A name read from a folder or an unpacked archive is never such text.

   Hard to reach is a crash or hang that needs what a normal user never has or does, that loses and leaks nothing, and that neither crashes Kodi itself nor hangs it for good. A second sentence in `why`, or in `problem` in a full review, says what it needs and that it is not serious for that reason.
   - It counts when it needs a single picture over 100 MB, a setting value that can't be right, such as an API key with a character the service never issues, or a file made on purpose to cause it. Anything else counts only when you can name, with numbers, what it needs.
   - It never counts for video or music of any size (a 4K Blu-ray rip takes 50 to 100 GB, merged discs more), a network share, Wi-Fi, a USB hard drive, a Raspberry Pi, a library of thousands of items, a server that doesn't answer, a damaged file, or an empty setting or one with a space or line break pasted along. When unsure, it is `Serious`.

For a new add-on, keep the twelve findings that matter most to its users. Each other one goes to `dropped` as `limit`, with its severity in `proof`.

Severity:
- `Serious`: a proven, reachable crash, hang, data loss or security hole. Maintainers don't merge with one open, so never inflate it.
- `Moderate`: a breach of the Add-on rules that is none of these, and one of these when
  - it is hard to reach, as step 5 says;
  - its proof rests on a fact that is marked `unverified` or says to word it as possible, and `kodi/` doesn't prove it;
  - it takes an outside event, such as the user stopping playback, between a check and the call it guards, and nothing between the two waits: no sleep, lock, thread, dialog, file work, JSON-RPC call or network request;
  - only a damaged file the user opens can cause it, and it doesn't crash Kodi itself, lose data or hold up Kodi's exit for more than 10 seconds.

An empty list is the right result for a sound add-on.
</decide>
