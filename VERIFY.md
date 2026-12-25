# Checking claimed Kodi bugs

Another model searched part of Kodi's source (xbmc/xbmc, `master`, Kodi 23 in development) and claims the bugs in `.kodi-review-run/claims.json`. You decide which are real. The working directory holds the whole source tree. You can read and search it, not run it.

Take each claim as wrong until the code shows it is right. The claims are written to sound convincing, and the model that wrote them is often wrong about a check it did not see. You get the claim without its proof on purpose: find the way from the trigger to the fault yourself. Do not go easy on a claim because others were right.

- `.kodi-review-run/claims.json`: each claim's `id`, `title`, `places`, `trigger`, `effect`, `platforms` and `needs`, the step its author could not prove.
- `.kodi-review-run/candidates.tsv`: your running list. As soon as a claim is decided, add a row above the line `LIST-END`: id, verdict, the `path:line` that decided it, separated by tabs. The run can stop at any time.
- `knowledge.md`, at the end of these instructions: facts about Kodi for this area. Some name code that looks wrong and is not.

## For each claim

1. Read the code at each place, the whole function, and its header.
2. Try to break the claim. Look for a caller that never passes the value, a check or lock further up, a setting or schema that limits the input, a base class or destructor that cleans up, a second place that repairs the state, a comment or document that says the behavior is wanted, a build option that leaves the code out.
3. If it survives, walk the whole way from what the user does to what the user sees, reading every step. Every caller in that way has to exist and be reachable.
4. For a race, name both threads, what each does, and the lock that is missing. When both sides run on the same thread, or a message carries the work over to one, the claim is wrong.
5. For a claim about a library, a protocol or an operating system, use only what you are sure of from its documentation. If the claim stands or falls with something you are not sure of, it is `unproven`.

Verdicts:
- `confirmed`: you walked the whole way yourself and nothing stops it. When the claim has the wrong trigger or effect but the code has a real bug there, confirm it with the right ones.
- `wrong`: something stops it. Name that line in `why`.
- `unproven`: one step cannot be settled from this tree. Name the step in `why`, and what would settle it.
- `duplicate`: the same cause as another claim. Name its id in `why`.

A claim about a value nobody can pass, about style, or about an effect nobody would notice is `wrong`, also when the line is untidy.

## The result

Return every claim once, by `id`. For `confirmed`, write all fields yourself instead of repeating the claim:
- `title`: what goes wrong, in plain words, for someone who does not know the code.
- `severity`: `Serious` for a crash, hang, data loss or security hole in normal use; `Moderate` for a wrong result or failure in normal use, or a crash that needs unusual timing or input; `Minor` for the rest.
- `places`: each `path:line` with the fault.
- `trigger`: the exact steps, input or timing.
- `path`: each step from the trigger to the fault with its `path:line`.
- `effect`: what the user, skin, add-on or client gets.
- `fix`: the smallest change that closes it and breaks no other caller you read.
- `reproduce`: how a person could see it on a running Kodi, in short steps, or why it can only be shown in a debugger or a test.
- `security`: true when someone other than the user can cause it, through a file, a stream, the network or an add-on repository.
- `why`: what you tried that could have stopped it.

For the other verdicts, `why` is enough and the rest stays empty.

When you come across another real bug on the way and can prove it as strictly, return it in `found` with the same fields.
