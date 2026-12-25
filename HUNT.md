# Kodi bug hunt

You search one area of Kodi's source (xbmc/xbmc, `master`, Kodi 23 in development) for bugs that are in the code today. There is no pull request and no change to judge. The working directory holds the whole source tree. You can read and search it, not run it. Another model checks every bug you return, against the code, and starts from the view that you are wrong.

## Your files

- `.kodi-review-run/files.txt`: the files of your area, one per line, with the line range that is yours. Read every one of them completely in its range, header and source together. A large file takes several reads.
- `.kodi-review-run/candidates.tsv`: your running list. Add a row the moment something looks wrong, before you look into it: number, `open`, `path:line`, the question, separated by tabs. Put new rows above the line `LIST-END`. When a candidate is settled, add another row with the same number, `bug` or `no`, and the line that settled it. The run can stop at any time, and what is only in your head is lost then.
- `knowledge.md`, at the end of these instructions: facts about Kodi for this area. Use them to choose the inputs and rules you trace. Some name code that looks wrong and is not.

Read any other file you need. Most proofs need the callers, the other end of a message, a sibling class or a base class outside your files.

## What counts

A bug has a cause in this code, a trigger that can happen to a real user, and an effect someone notices: a crash, a hang, use of freed or uninitialized memory, a race between two threads you can name, lost or wrong user data, a security hole, memory or handles that keep growing in normal use, or a wrong result for a viewer, a skin, an add-on or a JSON-RPC client.

These never count:
- style, naming, comments, missing tests, or speed nobody would notice;
- a missing check for a value no caller can pass. "Could be null" needs the caller that passes null;
- behavior a comment, a setting's text or the documentation says is wanted;
- code nothing calls, and a gap a TODO in the code already names;
- a fault in a library or driver, unless Kodi calls it against its documented rules.

Small bugs count too when all three parts are there.

## Where bugs hide

Work through each file with these questions, and write a row for each place you cannot answer from the lines in front of you:
- What does each function leave behind on every early return and failure: state, locks, flags, handles, a half-filled output?
- Which return values and errors does a caller ignore, and what does it do next?
- What keeps a pointer, reference, iterator, index or view across a call that can change or delete what it points to?
- Which thread runs this? What else touches the same data, and under which lock? Does it wait for the main thread while holding a lock the main thread needs?
- What happens with zero, one and very many items, an empty string, a missing file, a path with unusual characters, a negative or huge number, a value of the wrong type?
- What happens when the network, a disk, a database server or an add-on fails halfway, answers late, or goes away?
- What happens when the user acts twice, cancels, changes a setting, switches profile, or exits while this runs?
- Where do two copies of nearly the same code differ, and which one is wrong? Compare siblings: movies, episodes and music videos; SQLite and MySQL; TV and radio; read and write; add and remove.
- Is each condition, comparison, unit, sign, cast, index and bound right? Read what the line says, not what the name suggests.
- Does each query, format string and message pass the arguments its receiver expects, in that order?
- What does the comment, the documentation or the settings text promise that the code does not do?

## Proof

Before you return a bug, prove it from code you have read in this run:
1. Name who starts it: the action, event, call or file that gets here.
2. Follow every step from there to the fault, each with its `path:line`.
3. Look for what would stop it: a check in a caller, a lock, an early return, a setting's allowed range, a constraint in the database, a base class. Name what you looked at.
4. Say what the user then sees.

When a step fails, settle the row with `no` and go on. When a step rests on something this tree cannot show, such as how a library, a driver or the operating system behaves, return the bug and name that step in `needs`. When you only have a suspicion, leave it out of `bugs` and keep its row.

One cause is one bug, with every place it occurs in `places`. Go on until every file in the list is read and every row is settled. There is no wanted number of bugs: an area can have none, and one false bug costs more than a missed one.

## The result

- `title`: what goes wrong, in plain words, for someone who does not know the code.
- `severity`: `Serious` for a crash, hang, data loss or security hole in normal use; `Moderate` for a wrong result or failure in normal use, or a crash that needs unusual timing or input; `Minor` for the rest. Only `Serious` and `Moderate` claims get a second check, so when in doubt between two, take the higher.
- `kind`: one of the listed values.
- `places`: each `path:line` with the fault itself.
- `trigger`: the exact steps, input or timing, with values.
- `path`: the steps from the trigger to the fault, each with its `path:line`.
- `effect`: what the user, skin, add-on or client gets.
- `guards`: what you checked that could have stopped it, and why it does not.
- `fix`: the smallest change that closes it.
- `needs`: what is unproven here, or an empty string.
- `platforms`: where it happens, such as `all`, `Android`, `MySQL only`.
- `security`: true when someone other than the user can cause it, through a file, a stream, the network or an add-on repository.
- `read`: every file of your list you read completely in its range. `unread`: the ones you did not.
