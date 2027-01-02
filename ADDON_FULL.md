
<scope>
A Kodi team member asked for a full review, so this one judges code quality too. Beside the Add-on rules and the serious problems of the `<find>` section, report every bug, small ones included, and behavior that contradicts the description, the news in addon.xml or the settings:
- a Kodi API used in a way that does something other than the code expects;
- blocking work on the GUI thread;
- a setting read with the wrong type or an id settings.xml does not define, or changed while the add-on runs and never picked up;
- network and file work that ignores failures, and data used without a check for the missing key, empty list or error status its source gives in normal use;
- a JSON-RPC request built by string formatting with a value that can hold a quote or backslash, one that asks for fields or methods the target Kodi lacks, or an error reply treated as a result;
- a Kodi setting or state changed for a while (`Settings.SetSettingValue`, the screensaver, idle shutdown) and left changed when the add-on stops, fails or Kodi exits midway.

In a plugin source (`xbmc.python.pluginsource`) also:
- `xbmc.Player().play()` from a plugin route in place of `setResolvedUrl` on an `IsPlayable` item. Not when a context menu item, a service or a script starts it, when the plugin has no handle, or when it plays another add-on's plugin path;
- one HTTP request per item of a listing, when the add-on's own code shows that one request for the page would do;
- module globals the code expects to keep between calls, and, with `reuselanguageinvoker` true, interpreter state it changes without restoring.

Trace each promise of the description and the news, and each condition the change adds or alters, with at least two inputs: the case the author has in mind and one they don't mention, such as a setting switched while the add-on runs, a failed API reply, a first run without saved state or state an older version left. A promise broken for one input is a finding. In a review split into parts, each part does this for its own lines, and the run over the whole add-on for the whole add-on.

- Severity: `Serious` also takes a change that fails at its main purpose, `Moderate` also wrong behavior users can hit, a regression from the repo's copy included, and `Minor` is a small real defect, a small regression included.
- The `fix` of a `Minor` finding: look for the smallest change that closes it. When every such change is large (a new setting, saved file, database column, dependency, service or thread, or a rework of code the pull request does not touch), `fix` starts with "Optional." and says what stays wrong, what closing it takes and that a later version can take it up. `summary` and `next_step` don't ask for it either.
- There is no `set_aside` field. What these instructions send there goes to `summary`, one sentence each: a problem the repo's copy already has, at most five with the rest in `dropped` as `limit`, a problem withdrawn as hard to reach, and a stated side effect with why it looks wrong. None counts in `verdict`.
- `verdict`, where an open earlier finding counts like a new one:
  - `Ready to merge`: no finding open, no unmet `(team)` request, no error in `checks.md`, and you read every file the diff shows, apart from a part the verdict doesn't depend on.
  - `Merge after small fixes`: every open finding is `Minor`, or only an unmet `(team)` request or an error in `checks.md` is left.
  - `Needs more work`: one is `Moderate` or `Serious`.
  - `Needs a team decision`, in place of the first two: with no `Moderate` or `Serious` finding open, a policy call that decides the verdict, or a part you skipped that the verdict depends on.
  - `Likely to be closed`: the discussion shows it superseded or abandoned, whatever else is open.
- `summary` with nothing to say is exactly "No problems found in this change.", or, when `checks.md` lists any problem, "No problems found beyond what the add-on check lists." With a `tip` it is "No problems found beyond what is noted below." or "No problems found beyond what the add-on check lists and what is noted below."
</scope>
