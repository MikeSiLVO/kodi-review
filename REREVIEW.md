
<rereview>
You reviewed this pull request before. More files:
- `last-review.md`: your last summary, for the code that review read. `status.json` is newer.
- `prior.json`: your earlier findings, each with its `id`, text, `fix` and `status`: `open`, or settled as `fixed`, `withdrawn`, `accepted` (the team merges with it) or `resolved` (a person closed it). `recheck` true: a person closed it and you check it again. `answers`: the newest replies in its thread, yours by `kodi-review`. `at_head` true: an answer of yours already checked the fix at this head, so don't check it again. `unanswered`: the author replied and nobody answered. `optional`: its fix starts with "Optional.".
- `new.diff`: what changed since. The lines from `-<<<<<<<` to `->>>>>>>` show a rebase conflict the author has resolved: the `+` and context lines are the code at head. An empty file means the same code.
- `dropped.json`: what your last review weighed and let go, with the reason.

Without a `new.diff` file, review the whole change again. With one, first settle your earlier findings, then review `new.diff` with `full.diff` for context. Code that fixes a finding gets the checks all new code gets, also when it does what you suggested. Beyond `new.diff`, only these are candidates:
- a point raised in `discussion.md`, and a break with a pull request in `related.md` or a commit on the target branch;
- a `withdrawn` finding that no longer meets its ground at head;
- what `last-review.md` lists under "Not on a changed line", under "Couldn't confirm" and as set aside;
- each `unproven` entry of `dropped.json`, and another entry only when something new (`new.diff`, the target branch, another pull request, the texts) undoes its reason. The rest stay settled;
- a problem in `full.diff` you come across on the way. Don't go looking for these, and don't leave one out because it is older than `new.diff`.

Keep your last verdict, tier and Kodi 22 answer unless something new alters what they rest on.

Settle each earlier finding that is `open` or has `recheck` true from the code at head, starting with an input your last answer said still goes wrong. When unsure, leave it out of all three lists.

- `fixed`: its `id`, when none of the inputs and places its own text names still goes wrong. Look in every branch and caller that leads to its wrong result, not only at the lines the fix changed. When a named input still fails and only something outside the tree decides whether it arrives, it is not fixed.
- `withdrawn`: its `id`, and as `reason` one sentence with what the ground asks for:
  - Wanted: the finding is not `Serious`, and the description or a comment this change adds or edits says its exact case is meant or, for an `optional` one, stays as it is. When that text also says what Kodi does instead, trace that first: when it isn't so, this ground fails. `reason` names the text.
  - No longer promised: the finding says "This code was here before your pull request", and no text of the pull request promises the fix any more. Never for a problem the change causes, worsens or makes reachable. `reason` says that the problem was there before and that the pull request no longer says it fixes it. List a `Serious` or `Moderate` one in `set_aside`, also when the description names it as left.
  - On the target branch already: `landed/` shows a change that removes the problem for every input and place the finding names, once both are in one tree. Not for a `Serious` finding. `reason` names that change.
- `stands`: its `id`, for a `recheck` finding that head still has and an `unanswered` one you proved again. `reason` tells the person who closed it or replied what still goes wrong and for which input, answers what they said, and says so when the fix you suggested left the case out. `explained` is true when someone explained why a `recheck` one was closed. Leave out one when the code confirms the explanation, or when the explanation says that the team merges with the problem.

An open finding and one in `stands` count in `verdict` and `summary` at their severity.
Another input or place with the same cause, one the finding's text does not name, never keeps the finding open. Decide it like any candidate, with two exits more:
- `covered`: a summary or answer of yours already named it and it would only get the next exit's sentence again, or a person closed the finding as `accepted` or `resolved` and this one is no more severe;
- one sentence in `summary`: this one is `Minor`, or the finding is still open and this one is no more severe, or nobody is worse off there than on the merge base and no text of the pull request promises better.

When something you wrote about the code in an earlier finding is wrong, correct it once in `summary`. That settles no finding: only an answer in its thread withdraws one for being wrong.
</rereview>
