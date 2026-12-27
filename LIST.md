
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
  or the title), and the input and the wrong result in a few words. Add one the moment you suspect
  a wrong result, before you know whether it is real, also when your first thought is that it is
  existing behavior, small, rare or wanted. A suspicion you have already answered gets its `open`
  row and its settling row together. A check you plan, such as the other callers, platforms or
  inputs, is an `open` row too, with the question as its text.
- With your first rows, add one for each field, flag, pointer, index or stored copy that the diff
  you review sets or starts to rely on and that outlives the call: what does it still hold when
  the same action runs a second time, or after a run that failed, and who reads it then? One row
  may ask this for several that are set together.
- A settling row has the candidate's number, its state, the `file:line` of the code that settles
  it, and why in a few words, with what the exit's `proof` asks for. It answers all that the
  `open` row asks, every input, thread and reader named there; what it leaves unanswered gets a new
  `open` row. When no code settles it, the third field is `-`. The state is `reported` for a
  finding, `aside` for `set_aside`, `summary`, or the reason its exit names: `covered`,
  `disproved`, `unreachable`, `unproven`, `wanted`, `preference` or `predates`. When a row turns
  out wrong, add another settling row; the last one counts. Some states ask for more:
  - `covered`: the text names what covers it, and for a `prior.json` finding whose text names this
    input, its `id` and the words that do, in double quotes.
  - `unreachable` proven by a search: the third field is the folder searched, `.` for the whole
    tree, and the text names the pattern.
  - `predates` or `aside`, when the problem predates this change (not on a carried backport line,
    not one made smaller): when a sentence of this pull request promises another result in words
    that could cover this input, the text quotes that sentence in double quotes and names what
    leaves this input out, as "On this change's code" asks.
  - `unproven`: the text says what the user gets for each answer to the open step.
  - `wanted`: the text quotes, word for word in double quotes, the sentence of the description or
    of a comment this pull request adds or edits that states this result for this input. When the
    result leaves anyone worse off than the merge base does, quote the words that name what they
    lose too.
- A `dropped.json` entry has no `open` row: its settling row has its `id`, such as `d1`, as the
  number.

Send the Edit in the same step as the reads you make next, with every row you have by then, and
never hold a row back for a later step. A step with only an Edit costs as much as a step that
reads code.

Before you return the result, settle each `open` row from code you have read for it, not from
memory, and give each `dropped.json` entry its settling row. A wrong result the code confirms goes
through "Deciding each candidate" again, whatever its row said before. The result is refused once
while a row is missing or a reason lacks its proof; the refusal names the rows and says what to do
with them.

# The score of each fix

Each finding also has `confidence`, a whole number from 0 to 100: how likely it is that an author
who makes `fix` exactly as written closes the whole problem and breaks nothing else. Judge the fix
only, never whether the problem is real or how severe it is. 100 means that you followed every
input `problem` names, and every other caller and reader of what the fix changes, through the code
with the fix made. Go lower for each input, order of events, platform, caller or reader you did
not follow that way, and for each name or call in the fix you did not look up. For a fix without
code, judge the change it asks for; for one that starts with "Optional.", judge the code change it
names, not the choice to leave it. The score is not posted: report the finding, its severity and
its fix as you would without it.
