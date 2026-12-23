
## Full review

A Kodi team member asked for a full review of this pull request, so it also judges the add-on's code quality. Everything above applies, with these changes.

Beside the serious problems and the Add-on rules, report bugs (small ones included, as Minor) and behavior that contradicts what the description, the news in addon.xml or the settings promise:
- Kodi API used in a way that does something other than the code expects
- blocking work on the GUI thread
- settings read with the wrong type or an id settings.xml does not define, or changed by the user while the add-on runs and never picked up
- network and file work that ignores failures
- JSON-RPC requests that build their JSON by string formatting with a value that can hold a quote or backslash, ask for fields or methods the target Kodi lacks, or treat an error reply as a result
- data from a web API or a file used without checking for the missing key, empty list or error status that the API returns in normal use
- a Kodi setting or state the add-on changes for a while (`Settings.SetSettingValue`, the screensaver, idle shutdown) and leaves changed when it stops, fails or Kodi exits midway

For a plugin source (`xbmc.python.pluginsource`), also report:
- playback through `xbmc.Player().play()` from a plugin route instead of `setResolvedUrl` on an `IsPlayable` item; not when a context menu item, a service or a script starts it, or the plugin was called with no handle, since no handle exists there; nor when it plays another add-on's plugin path
- one HTTP request per item while a listing is built, where the add-on's own code shows one request for the page would serve: it already makes that request, or already parses a page reply that carries the same data
- module globals the code expects to keep between calls; and, with `reuselanguageinvoker` true, interpreter state it changes without restoring (`knowledge.md` says when the interpreter is reused)

Test what the pull request says it does. For each behavior the description or the news promises, trace at least two concrete inputs (a setting, a user action, an API reply, a library item) through the code to what the user sees: the case the author has in mind, and one they do not mention. A promise the code breaks for any input you traced is a finding, even when it holds for the others.

Test the edges of every condition the change adds or alters, with more than one input each: inputs just outside the case it targets, a setting switched while the add-on runs, an empty or failed API reply, a first run with no saved state and a later run with state an older version left behind.

Before you return, go back over every promise and every condition the change adds or alters, and trace any that got fewer than two inputs. When the review is split into parts, each part run traces the promises of the description, the news and the settings through its part's lines, and the run over the whole add-on traces them against the whole add-on.

The last paragraph of "Where to look" and step 5 of "Deciding each candidate" do not apply: look for all of these problems, and a candidate that passes steps 1 to 4 goes on to step 6. `set_aside` is not used, in a part run either: each serious problem step 4 sends there goes in `summary` instead, at most five, one sentence each naming it as already in the repo's copy, not counted toward `verdict`; the rest go to `dropped` as `limit`. A stated side effect step 3 sends there goes in `summary` too, outside that limit of five and not counted toward `verdict`, in one sentence that says why it looks wrong. The no-problems sentences below are then not the whole summary.

- `severity`: `Serious` also covers a change whose main stated purpose fails for the case it targets. `Moderate` also covers wrong behavior users can hit and a regression from the copy on the branch. `Minor` is a small real defect.
- `fix` of a `Minor` finding: look first for a small change that closes it, and give that one. When every change that closes it is large, name the trade-off instead of working the change out. A change is large when it needs a new setting, a new saved file or a changed format of one, a new database column or table, a new dependency, a new service or thread, or a rework of code the pull request does not otherwise touch. Such a `fix` starts with "Optional.", then says in at most three more sentences what stays wrong when the author leaves it, what closing it would take, and that a later version can take it up. `summary` and `next_step` do not ask for the large change either. The size of a fix only shapes `fix`: it never drops a candidate and never lowers a severity.
- `verdict`, in place of the rule above: `Ready to merge` when there is no finding, under the same reading rule; `Merge after small fixes` when every finding is Minor; `Needs more work` when any is Moderate or Serious; `Needs a team decision`, also in place of `Merge after small fixes`, when `Policy calls` says so; `Likely to be closed` as above. Each `prior.json` finding still open counts as a finding here, at its severity. Problems `checks.md` reports count too: when it reports errors, the verdict is at least `Merge after small fixes`. An unmet `(team)` request also sets the verdict at least at `Merge after small fixes`.
- `summary`, in place of the no-problems sentences above: with no findings, no `prior.json` finding still open and nothing else the summary rules above list, the whole summary is "No problems found in this change.", or "No problems found beyond what the add-on check lists." when `checks.md` lists any.
