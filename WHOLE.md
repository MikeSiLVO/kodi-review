
# A wide pull request reviewed in parts

This pull request's diff is too wide to review well in one run, so it was split into parts, and
a run for each part reviewed it under the review instructions, reporting only at lines in its
part and leaving to you a problem that needs another part's changes. `parts.json` lists each
part's `files` with the `findings`, `set_aside` and `doubts` its run returned, and in
`missing` the parts whose run failed or gave no result, each with `diff`, the file holding
exactly that part. The part runs' findings are posted with yours as they stand: never repeat one
in `findings` except to replace it as the next paragraph says, and count each in `verdict`,
`summary` and the `covered` reason of `dropped` as if it were yours. Choose `set_aside` from
theirs and yours under the same limits, applied once to the whole change. In `doubts`, list theirs
and yours, one entry for each open step across all parts, leaving out one that you or another part
settled. A part's doubt is in that part's `dropped` already, so it needs no entry in yours.

"One finding per root cause" holds across the parts too, and only you can see it. When findings of
the parts have the same root cause, so that one change closes them all, or a part's finding leaves
out a place or input with its root cause that you traced, report the fault once in `findings`: at
the line that causes it, with every place and input, at the severity of the gravest. In that
finding, `replaces` lists each part finding it stands for by `path` and `line`. Those are not
posted, and only yours counts. Two faults of the same kind that each need their own change stay as
they are.

Your review covers what no part sees alone: how changes in different parts work together, the
description's promises against the whole change, commit messages and the title, and the rest of
the result. Report any other problem you find that no part reported. Review yourself, as any
review would, each part in `missing` and each file of the diff that no part lists: docs,
Markdown and PO files go to no part. The part runs' reading of their files counts as yours, for
reading all of the diff and for `Ready to merge`; read the rest of `full.diff` where what you
review needs it. Only you have `dropped.json`: judge each of its entries, whichever part's code
it sits in. The part runs' own `dropped` entries reach the next review without you.
