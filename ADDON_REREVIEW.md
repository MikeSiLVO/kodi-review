
<rereview>
You reviewed this pull request before. More files:
- `last-review.md`: your last summary, for the code that review read. When it opens with "No findings left open", every finding was settled after it was posted: choose the verdict from what is open now.
- `prior.json`: your earlier findings, each with its `id`, text, `fix` and `status`: `open`, or settled as `fixed`, `withdrawn` (shown wrong), `accepted` (the team merges with it) or `resolved` (a person closed it). `recheck` true: a person closed it and you check it again. `answers`: the newest replies in its thread, yours by `kodi-review`. `at_head` true: an answer of yours already checked the fix at this head, so don't check it again.
- `new.diff`: what changed since. The lines from `-<<<<<<<` to `->>>>>>>` show a rebase conflict the author has resolved: the `+` and context lines are the code at head. An empty file means the same code.
- `dropped.json`: what your last review weighed and let go, with the reason.

Without a `new.diff` file, review the whole change again. With one, first settle your earlier findings, then review `new.diff` with `full.diff` for context. Code that fixes a finding gets the checks all new code gets, also when it does what you suggested. Beyond `new.diff`, only these are candidates:
- a point raised in `discussion.md`;
- a user credential in the log, which the `<find>` section has you search for in every review;
- what `last-review.md` lists as set aside or names as real without a finding, and each policy call and `(team)` request in it that nobody has settled;
- each `unproven` and each `limit` entry of `dropped.json`, and another entry only when something new (`new.diff`, the texts, a comment) undoes its reason. The rest stay settled;
- a problem in `full.diff` you come across on the way. Don't go looking for these, and don't leave one out because it is older than `new.diff`.

Keep your last verdict unless something new alters what it rests on.

Settle each earlier finding that is `open` or has `recheck` true from the code at head, starting with an input your last answer said still goes wrong. When unsure, leave it out of all three lists.

- `fixed`: its `id`, when none of the inputs and places that its text or your answers in its thread name still goes wrong. Look in every branch and caller that leads to its wrong result, not only at the lines the fix changed.
- `withdrawn`: its `id`, and as `reason` one sentence, when `feedback.md` or a reply in its thread says that it is wrong and the code proves that, or, for a breach of the Add-on rules, a `(team)` commenter granted an exception in words. A `Serious` one only when `feedback.md` or a reply disputes that it is serious and it is hard to reach, as step 5 of the `<decide>` section says: `reason` then starts with "This is hard to reach: " and says what it needs. Any other `Serious` one stays open and counts, and its `feedback` entry, or `summary` when it has none, says that a person has to settle it. A problem withdrawn as hard to reach, now or before, goes to `set_aside` in each review while the code has it and it is still hard to reach, and `covered` does not apply. Once it is no longer hard to reach, it is a finding again. A `Serious` `recheck` one shown wrong goes in no list.
- `stands`: its `id`, for a `recheck` finding that head still has. `reason` tells the person who closed it what still goes wrong and for which input, answers what they said, and says so when the fix you suggested left the case out. `explained` is true when someone explained why it was closed. Leave out one when the code confirms the explanation, or when a `(team)` comment says that the team merges with it or grants an exception.

An open finding and one in `stands` count in `verdict`, `summary` and `next_step` at their severity, unless the `<scope>` section says that it doesn't count.

Another input or place with the same cause, one that neither the finding's text nor your answers name, never keeps the finding open. Decide it like any candidate, with two exits more:
- `covered`: a person closed the finding as `accepted` or `resolved`, you don't list it in `stands`, and this one is no more severe;
- to `summary`, when the finding is still open or in `stands`, this one is no more severe and it passes steps 2 and 3: one sentence with the input and its wrong result, on each review. The author fixes only the cases the posted text names.

When something you wrote about the code in an earlier finding is wrong, correct it once in `summary`. That settles no finding.
</rereview>
