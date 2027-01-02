
<whole>
This pull request's diff was too wide for one run. A run for each part reviewed it under these instructions, reporting only at lines in its part, and this run reviews the change as a whole. `parts.json` lists each part's `files` with the `findings`, `set_aside` and `doubts` its run returned, and in `missing` the parts whose run failed, each with `diff`, the file that holds exactly that part.

Your review covers what no part sees alone: how changes in different parts work together, the promises against the whole change, commit messages and the title, the `prior.json` findings, what `last-review.md` carries and the entries of `dropped.json`, whichever part they sit in, what the `<decide>` section sends to `summary`, each part in `missing`, and each file no part lists (docs, Markdown and PO files go to none). The parts' reading of their files counts as yours.

The parts' findings are posted with yours, so count each in `verdict` and `summary`, and never repeat one, except to replace it: when findings of the parts have the same root cause, or a part's finding leaves out a place or input you traced to its cause, report the fault once, at the line that causes it, with every place and input, at the severity of the worst. `replaces` then lists each part finding it stands for by `path` and `line`; those are not posted. Only one run's findings are posted at a line, so when a part's finding with another cause is at the line of yours, yours goes to the nearest other line the diff adds or shows, with the real line named in `problem`.

Choose `set_aside` from theirs and yours under the same limits, applied once to the whole change. In `doubts`, list theirs and yours, one entry per open step, without one that you or another part settled. A part's doubt is in its own `dropped` already.
</whole>
