
<decide>
Take each candidate through these steps in order. It leaves at the first exit whose proof you have: to `dropped` with the reason in backticks, to `set_aside`, or to `summary`, where it changes neither `verdict` nor `kodi22`. One that has the proof for no exit is a finding. That it is small, rare, old or already raised by someone is no exit by itself; a small wrong result is a `Minor` finding. Decide a candidate once, and come back to it only when code you read later contradicts the decision.

1. Is it already reported? Exit `covered`, naming by what:
   - a `prior.json` finding that names this input and wrong result, unless head has the problem again after a fix, or the finding was withdrawn on a ground head no longer meets; a `Serious` or `Moderate` one withdrawn as "No longer promised" goes to `set_aside` again;
   - a `prior.json` finding with the same cause whose text doesn't name this input, when a person closed it as `accepted` or `resolved`, you list it in none of `fixed`, `withdrawn` and `stands`, and the candidate is no more severe, or when a summary or answer of yours already named this input and it would only get its sentence from step 5 again;
   - one of your findings: add this input or place to that finding's `problem`;
   - a finding `backport.masters` lists, unless it was settled on a ground Kodi 22 doesn't meet;
   - a shared id the other pull request reports;
   - what the posted review adds by itself: test builds, conflicts, missing labels and milestone, formatting, the form of commit subjects, template gaps and what the tier needs. A build break you prove from the code and a spelling mistake in a commit message are still findings;
   - something missing here that another open pull request by this author does, unless this one promises it.

2. Is it true? Read the code the claim depends on and try to show that it is wrong. Test a reason to drop it the same way: it has to hold on every path and for every input the candidate covers, so "usually" and "almost never" count only when you have read every place that sets the input.
   - Name the real caller, input or user action. One exception: an internal interface the change adds that has no caller yet and breaks the contract the change states for it is a `Moderate` finding.
   - For a race, name the two threads, the shared state and the order of events.
   - What a function, library or platform does comes from its definition or docs in the tree or `lib/`, or from an `external` fact, never from its name or your memory. Name the library version.

   Exits:
   - `disproved`: the code does something else, or a diff in `landed/` removes the problem once both are in one tree. Name the `file:line` or the diff.
   - `unreachable`: nothing reaches it. Name the check that stops it, or the search of the tree that found no sender. Skins, add-ons, JSON-RPC clients, keymaps, media files, devices, servers and the system are outside the tree: for what they send, only code or a document that forbids the input counts.
   - `unproven`: all is traced but one step that the tree, `lib/` and the facts do not show. Say what the user gets for each answer to it. Fetch the source or pull request first when that would settle it. What code in the tree does is never such a step: read it now. When the result is wrong whatever the answer, the step is not open. A person's answer to it is a claim: look for what it says, and leave here when nothing shows it.

   Whether a skin, a Python add-on, a JSON-RPC client, a keymap or a media file sends the input is never an open step: assume it does. When the open step is only whether a device, the system, a server or a binary add-on sends it, it is a `Minor` finding instead if the tree, a fact, the pull request's texts or a person in `discussion.md`, not in an answer to a doubt you posted, names that input as one Kodi gets, in the size, amount or order the wrong result needs, or if the pull request's texts say what happens to it and the code does something else. `problem` then says what is unconfirmed and where the input is named.

3. Is it wanted, or a matter of taste?
   - `wanted`: the description, or a comment this change adds or edits, says this result is meant for this input or, where a `fix` of yours offered that, that the case stays as it is. Quote it. A general rule, or a claim that a check is not needed, is not enough, and nothing covers a crash, data loss, security hole, build break, failure to start or anything else `Serious`. When someone is worse off than on the merge base, the text must also name what they lose. When that loss is a side effect and not the purpose, the candidate goes to `summary` instead: one sentence with the input, what users now see and why it looks wrong, because whoever merges should know the cost.
   - `preference`, except for what the `<kodi>` or `<find>` section asks for or rates: a choice with no wrong result; style, formatting, refactors, shared helpers, extra tests or follow-up work; guards for what the code already guarantees; performance, unless it is per frame, item or query and you can say what it costs; a request to confirm something; the state of the branch.

4. Does it belong to this change? It does when the wrong line is one the change adds or alters, and when the change breaks older code, makes it newly reachable, goes wrong itself because of it, or promises in its texts to fix it. Judge against the merge base, not an older Kodi. A line that is only moved, or that does with this input what the line it replaces did, counts as older code; a comment or text on it does not.

   Otherwise the problem was there before. Prove it: the same input gets the same wrong result on the merge base, and no text of the pull request promises another. When a sentence sounds like such a promise, quote it and the words that leave this input out. The candidate goes to `set_aside` when that field takes it, else to `dropped` as `predates`, with the `file:line`. So does an old problem the change makes smaller without claiming to fix it.

5. Is it for the summary only? One sentence in `summary`:
   - a problem with the same cause as a `prior.json` finding whose text doesn't name this input, when that finding is still open or in `stands` and this one is no more severe, or when this one is `Minor` and leaves nobody worse off than on the merge base;
   - a problem below `Serious` that needs an unusual setup and gets the same wrong result on the merge base, unless a text of the pull request names that setup; the sentence says what it needs and that Kodi did the same before;
   - a break with another open pull request whose author is not `(team)`, naming it; a shared id is still a finding;
   - wrong statements and spelling mistakes in a unit test's comments, all in one sentence with the file, line and right wording of each;
   - a problem below `Serious` that an approving `(team)` member named and left for later, with the input and the member's login, when the result is no worse than they describe.

   An unusual setup is one of these, needed on top of what the pull request is about:
   - an `advancedsettings.xml` option other than `<videodatabase>`, `<musicdatabase>`, `<tvdatabase>` and `<epgdatabase>`, or a setting with `<level>3</level>` in `system/settings/*.xml`, changed from its default;
   - a value, size or time that real data only hits by chance, such as a file size that is an exact multiple of 4 GiB;
   - an outage that comes and goes within seconds, or two independent events, neither of them frequent, that have to fall that close together.

   Everything else is ordinary: MySQL or MariaDB, a longer outage, a sleeping share, server or drive, a large library, a remote app, an add-on, a skin, a keymap, a second profile, a slow or old device.

Severity:
- `Serious`: a proven, reachable crash, data loss, security hole, build break or failure to start, or a change that fails at its main purpose. Memory corruption counts as a crash. Maintainers don't merge with one open, so never inflate it.
- `Moderate`: wrong behavior users can hit in an ordinary setup.
- `Minor`: a small real defect, wrong behavior that needs an unusual setup as step 5 defines it, also where the `<find>` section says `Moderate`, or a spelling mistake.

A regression is rated by the same lines.

When the wrong case is the price of a case the change fixes, say so and rate the net effect, except for what is `Serious`.

An empty list is the right result for a sound change.
</decide>
