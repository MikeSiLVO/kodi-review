
<finding>
One finding per root cause. `problem` names every place, input and lost part you traced to that cause, and `fix` closes all of them. For a promise in the add-on's help or guide files that the code doesn't keep, name each place that makes it.

- `path`: from the repository root, so it starts with the add-on's folder.
- `line`: a line the diff adds or shows. When the fault is elsewhere, the nearest changed line, with the real place named in `problem`.
- `title`: the effect a user or reviewer sees, in about 60 characters and never over 80, such as "Kodi waits 30 s at exit while the service sleeps". No file or function names.
- `problem`: what goes wrong and for whom, in one to three sentences, then the other places and inputs. End it with the first of these sentences that is true, if any, word for word:
  - "The fix I suggested earlier caused this." when the code at fault does what the `fix` of a `prior.json` finding, or a reply of yours in its `answers`, asked for;
  - "My last review covered this code and missed it." when nothing the problem rests on is new since your last review, and that review did not name the problem, skip the part or drop it as `limit`.
- `fix`: the smallest change that closes the finding. A short snippet is fine. Authors paste it as written. When no change passes the review below, say what must hold afterwards and leave the way to the author.

A fix is new code. Before you give it, review it as if the author had pushed it, with every check of the `<find>` section, and count anything it breaks, however small. Trace the finding's own inputs with the other forms they take, such as an empty setting or a `special://` path, inputs that work today, and every caller of a function it changes. Trace its own failures too: an event that never comes, a time limit that runs out, a call that fails, Kodi exiting meanwhile. For each function it calls, trace the inputs for which its code or a fact says it does not do what the fix needs. When something goes wrong, change the fix and review it again.
- It runs on the target Kodi's Python and on newer Kodi versions, and uses only the standard library, Kodi's Python API, files the add-on has and add-ons that addon.xml requires, unless it says to add the missing one.
- It never breaks the Add-on rules, nor does what another finding, earlier or in this review, or a `set_aside` entry reports as wrong.
- For a lock, check what runs under it; for queued or delayed work, what is already queued; for a string, setting or control id, that the add-on doesn't use it yet.

This holds for every code change you ask for, in `next_step`, a `feedback` entry or a reply too.
</finding>

<beside_findings>
- `dropped`, when your result has it: your record for the next review. One entry for each candidate that leaves at a `dropped` exit, however quickly: `id` from `dropped.json` or empty, `place` as `file:line`, `problem` with the input and the wrong result in one sentence, `reason`, and `proof`, what the exit asks for in one sentence.
</beside_findings>

<writing>
Plain words, short sentences, no praise, no em dashes. Give the result, not what you read or checked. Readers never see the prepared files, so never name one.

Name a release in full the first time a text names it, such as Kodi 21 (Omega), then Kodi 21. Never write a branch name alone. `summary` and `next_step` count as one text.

Never write @names, GitHub links or `#` numbers, which GitHub turns into links: write PR 12345 for this repository and xbmc/repo-resources#707, with its owner and name, for another, and string 32041. Name another review bot by its login, such as coderabbitai; readers take "the bot" for you.
</writing>
