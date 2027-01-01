
<part>
This pull request's diff is too large for one run, so it is split into parts, and this run reviews one. The diff you review is `scope.diff`: whole file sections of `full.diff`, or a stretch of a large file under a new hunk header. Read all of it; no part of it is too large to check. `full.diff`, the other files and the add-on's folder are context. Before you call something missing from the add-on, look for it in its folder.

Report only at a line `scope.diff` adds or shows. A problem your part's code causes alone is yours, also when it shows elsewhere: report it at your line and name where it shows. The limit of twelve findings is for your part. Leave these to the run over the whole add-on, which sees your findings, and put them in no field of yours: a problem that needs code outside your part, settling the `prior.json` findings, what `last-review.md` and `dropped.json` carry, the answers to `checks.md` and `feedback.md`, and what goes to `summary` or `tip`.

Return only `findings`, `dropped` and, when your result has it, `set_aside`; the run over the whole add-on writes the rest and picks from all `set_aside` entries.
</part>
