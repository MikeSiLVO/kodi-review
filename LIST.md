
<candidate_list>
Record your candidates in `.kodi-review-run/candidates.tsv` as you find them: it is the one file you may change, and your next review reads it. Your result has no `dropped` field; a candidate that goes to `dropped` is its row here.

The file starts as the one line `LIST-END`. Add rows with Edit: `old_string` is `LIST-END`, `new_string` is the new rows, one per line, then `LIST-END`. Never change a row. A row has four fields with one tab between them.

<example>
1	open	xbmc/pictures/GUIWindowSlideShow.cpp:912	photo sent while the screensaver shows is lost
2	open	xbmc/utils/ProgressJob.cpp:57	do the other callers of GetHandle always finish it?
1	reported	xbmc/pictures/GUIWindowSlideShow.cpp:940	Reset() runs after the photo is added
2	disproved	xbmc/pvr/PVRGUIProgressHandler.cpp:74	the destructor finishes it, no other caller
</example>

- An `open` row: the next free number, `open`, the `file:line` (`-` for a commit message or the title), and in a few words the input and wrong result, or the check you plan. Add it when the suspicion comes up, before you know whether it is real. One you have already answered gets both rows at once.
- Among the first, ask for each field, flag or stored copy the diff sets: what does it hold when the same action runs a second time, or after a failed run, and who reads it then?
- Each fix that changes code gets an `open` row before you give it: the input or caller it is most likely to break, and one more for each other doubt its review brings up. The row settles as `disproved` once the fix, changed if need be, holds there or, when it leaves the way to the author, says what must hold there.
- A settling row: the same number, the state, the `file:line` that settles it (`-` when no code does), and why. It answers all the `open` row asks; the last settling row counts. The state is `reported`, `aside` for `set_aside`, `summary`, or the exit's reason: `covered`, `disproved`, `unreachable`, `unproven`, `wanted`, `preference` or `predates`. The text has the proof the `<decide>` section asks for, in this form:
  - `covered`: what covers it; for a `prior.json` finding its `id`, and when its text names this input, those words in double quotes;
  - `unreachable` by a search: the third field is the folder, `.` for the tree, and the text the pattern;
  - `unproven`: what the user gets for each answer to the open step;
  - `wanted`: the sentence, word for word in double quotes, and, when someone is worse off than on the merge base, the words that name the loss.
- An entry of `dropped.json` you decide again gets a settling row with its `id`, such as `d1`, as the number: each `unproven` one, and any other you reopen. The rest need no row.

Send the Edit in the same step as your next reads, never alone. Before you return the result, settle each `open` row from code you have read. The result is refused once while a row is missing or lacks its proof.
</candidate_list>
