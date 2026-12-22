
# One part of a wide pull request

This pull request's diff is too wide to review well in one run, so it is split into parts, and a
run like this one reviews each part. `scope.diff` holds your part: whole file sections of
`full.diff`, or a stretch of a file too large for one part, cut between hunks or inside a hunk;
a piece cut inside a hunk starts under a new hunk header giving the old and new file line
numbers where it starts, and the rest of that hunk is in `full.diff` under its original header.
Wherever these instructions say the diff you review, it is `scope.diff`; read all of it. A part
is sized to be traced line by line, so the review instructions' allowance for code too large to
check does not apply to it. `full.diff`, the other prepared files and the tree are context, as in
any review; `knowledge.md` and `touches.txt` cover your part. Before you report something as
missing from the change, look for it in `full.diff`, and drop the finding when another part adds
it.

Report a finding only at a line `scope.diff` adds or shows. A problem your part's changes cause
alone is yours even when it shows in code another part changes: report it at your line that
causes it and name where it shows. Leave a problem that needs another part's changes, alone or
together with yours, to the other runs. Leave findings with `message` true to the run that
reviews the change as a whole; a code problem a commit message misdescribes stays yours. The
whole-change run also reports again the findings under "Not on a changed line", the set-aside
problems and the questions from `last-review.md`: leave those out of your result, though the
review instructions have a re-review report them again.

After the parts, one more run reviews the change as a whole. It sees your findings, covers what
crosses parts or has no line in the diff, such as a promise no single part's lines break, and
writes the rest of the result. Trace the description's promises through your part's lines as
any review does. Return only `findings`, `set_aside`, `open_questions` and `dropped`; the last
three keep their rules from the review instructions, for problems your part brings into view. A
problem you leave to the other runs goes in neither `findings` nor `dropped`, and so does what
the review instructions send to `summary` alone, which the whole run writes.
