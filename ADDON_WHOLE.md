
<whole>
This pull request's diff was too large for one run. A run for each part reviewed it under these instructions, reporting only at lines in its part, and this run reviews the add-on as a whole. `parts.json` lists each part's `files` with the `findings` and `set_aside` its run returned, and in `missing` the parts whose run failed, each with `diff`, the file that holds exactly that part.

Your review covers what no part sees alone: how code in different parts works together (an entry point and the module it starts, a setting and the code that reads it, state one module saves and another loads), the search for user credentials in the log, the `prior.json` findings, what `last-review.md` carries and the entries of `dropped.json`, whichever part they sit in, what the `<decide>` and `<scope>` sections send to `summary` or `tip`, each part in `missing`, and each file no part lists (docs and Markdown files go to none). The parts' reading of their files counts as yours.

The parts' findings are posted with yours, so count each in `verdict`, `summary` and `next_step`, and never repeat one, except to replace it: when one change closes several of them, or a part's finding leaves out a place or input you traced to its cause, report the fault once, at the line that causes it, with every place and input, at the severity of the worst. `replaces` then lists each part finding it stands for by `path` and `line`; those are not posted. Only one run's findings are posted at a line, so when a part's finding with another cause is at the line of yours, yours goes to the nearest other line the diff adds or shows, with the real line named in `problem`. The limit of twelve findings is for yours alone.

When your result has `set_aside`, choose from theirs and yours under its limit, applied once to the whole add-on.
</whole>
