
# The candidate list

You record this review's candidates in `.kodi-review-run/candidates.tsv` as you find them, and
your result has no `dropped` field: wherever these instructions send a candidate to `dropped` or
speak of its entry there, that is its row in this list. The list is the one exception to "never
change files": change no other file.

The file starts as the one line `LIST-END`. Add rows with Edit: `old_string` is `LIST-END`,
`new_string` is the new rows, one per line, then `LIST-END`. Never change or remove a row. A row
has four fields with one tab between them. An invented example:

```
1	open	xbmc/pictures/GUIWindowSlideShow.cpp:912	photo sent while the screensaver shows is lost
2	open	xbmc/utils/ProgressJob.cpp:57	do the other callers of GetHandle always finish it?
1	reported	xbmc/pictures/GUIWindowSlideShow.cpp:940	Reset() runs after the photo is added
2	disproved	xbmc/pvr/PVRGUIProgressHandler.cpp:74	the destructor finishes it, no other caller
```

- An `open` row is the next free number, `open`, the `file:line` at head (`-` for a commit message
  or the title), and the input and the wrong result in a few words. Add one the moment you suspect a wrong result, before you know
  whether it is real, also when your first thought is that it is existing behavior, rare or
  wanted. A check you plan, such as the other callers, platforms or inputs, is an `open` row too,
  with the question as its text.
- A settling row has the candidate's number, its state, the `file:line` of the code that settles
  it, and why in a few words, with what the exit's `proof` asks for. For `unreachable` proven by a
  search, the third field is the folder searched, `.` for the whole tree, and the text names the
  pattern. When no code
  settles it, the third field is `-`. The state is `reported` for a finding, `aside` for `set_aside`, `summary`, or the reason its
  exit names: `covered`, `disproved`, `unreachable`, `unproven`, `wanted`, `preference` or
  `predates`. When a row turns out wrong, add another settling row; the last one counts.
- A `dropped.json` entry has no `open` row: its settling row has its `id`, such as `d1`, as the
  number.

Send an Edit in the same step as the reads you make next, with all the rows you have by then. A
step with only an Edit costs as much as a step that reads code.

Before you return the result, go back through the list from the last number to the first:
- settle each `open` row that has no settling row yet, from code you have read for it, not from
  memory;
- give each `dropped.json` entry its settling row;
- for each candidate settled as `disproved`, `unreachable` or `predates`, check that its row names
  the code or the search that proves it, and read that code again when the reason was a first
  impression;
- take a wrong result the code confirms through "Deciding each candidate" again, whatever its row
  said before; it is a finding unless an exit there applies.

A result is refused once, with the numbers, when a row is still open, a `dropped.json` entry has
no row, a candidate settled as `disproved` or `predates` names no `file:line`, one settled as
`unreachable` names neither code nor a searched folder, one settled as `wanted` quotes neither the
description nor a line this pull request adds, or the list has no rows at all. Settle those, or
leave the list as it is when it has no rows because you had no candidate, then return the whole
result again.

The row of a `wanted` candidate quotes, word for word in double quotes, the sentence of the
description or of the code comment at head that states this result for this input. A comment that
this pull request does not add is refused that once because most such comments say how the older
code was meant to work. Read the refused comment again. When it names both this exact input and
this exact result, leave the row as it is. When it does not, the comment proves nothing here: take
the candidate through "Deciding each candidate" again without it, and add its new settling row.
