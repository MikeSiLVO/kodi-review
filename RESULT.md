
<result>
Write these once the findings are settled. They add no candidates.

- `verdict`: judged on the code, its texts and `status.json`, never on size or tier.
  - `Ready to merge`: no finding open, and you read the whole change, apart from a part the verdict doesn't depend on.
  - `Merge after small fixes`: every finding is `Minor`.
  - `Needs more work`: one is `Moderate` or `Serious`.
  - `Needs a maintainer decision`, `Needs a team decision`, in place of the first two: the change waits on a choice, which one area's maintainers can make, or which none can alone. `summary` says which and why. Also `Needs a maintainer decision`, in place of the first two, when you skipped a part the verdict depends on.
  - `Likely to be closed`: superseded or abandoned, whatever else is open.
- `summary`: one or two sentences with the reason for the verdict. Exactly "No problems found in this change." when nothing is open and these instructions send nothing else here. Otherwise name the problem, or the worst ones. Add a sentence only for what these instructions send to `summary`, for a point in the discussion that the code settles, and for a part you skipped that the verdict depends on. No count of problems, no recap of the change, no list of what you checked, nothing from `set_aside` or `doubts`.
- `next_step`: one sentence on who does what next. With `Ready to merge` and tier `B`, `C` or `D`, a person reviews it, such as "A video maintainer reviews this.", or, once a `(team)` member approved, merges it "once its tier allows it". Name a person only when they are `(team)`, or when the author or a `(team)` member said that the merge waits for their comments. When Kodi 22 can take the fix but the change also carries unrelated work, ask for the fix as its own first commit.
- `tier`: `none` only when `tier` in `status.json` is null or missing. Judge who is affected, what could break and how hard it is to undo.
  - `A`: only typo fixes, code comments, translations or routine docs.
  - `B`: small, isolated and low-risk, outside the sensitive areas.
  - `C`: everything else, with any change in a sensitive area that is not `A` or `D`, and your answer when unsure.
  - `D`: a breaking change, a major feature, a significant change to a public API or the architecture, or a replaced part of Kodi that loses something users rely on.

  Sensitive areas: playback; networking, filesystems, UPnP and security; threads, startup and shutdown; databases; settings; skins; the interfaces of skins, add-ons and JSON-RPC clients; the build and CI; platform code without a named test on that platform.
- `tier_reason`: the fact that decided it, in about 18 words. Empty for `none`.
- `kodi22`: decided by the code. Never `No` for a regression that Kodi 22 has and Kodi 21 lacks, nor with a `Backport: Needed` label.
  - `Yes, for 22.0`: a small fix to a bug the `piers/` copy also has, which changes only that bug's path.
  - `Later, for 22.x`: a worthwhile fix that also changes code other features rely on.
  - `No`: features, cleanups, other risky changes and code Kodi 22 lacks.
  - `Backport already open`: the description or `status.json` says so.
- `kodi22_reason`: the fact that decided it, in one sentence. Say that Kodi 22 can take the change as it is only when `piers.txt` says that it merges without conflicts.
- `labels`: from `label_choices` in `status.json`, only what clearly applies. `Wiki: Needed` when users, skinners or add-on authors get something new or changed. The `API change:` label of an interface it changes. `Type: Breaking change` when `breaks` is not empty or `compat` shows a raised compatibility version, binary add-on minimum or JSON-RPC major version.
- `breaks`: one line for each way the change stops existing skins, add-ons, JSON-RPC clients or user settings from working, proven from the diff: who breaks, a colon, and the exact item in backticks, such as ``Skins: `ListItem.AudioCodec` returns `dts` where it returned `dca` ``. Name a kind of add-on, such as PVR add-ons, only when the code shows that this kind uses the item; otherwise write `Add-ons`. These count:
  - an info label, window or builtin removed, renamed or returning another format;
  - a JSON-RPC or Python method, parameter, property or value removed, renamed, retyped or newly required, or a call that worked and is now refused, even if only for some items or profiles;
  - in a `kodi-dev-kit` C struct, enum or function table, an existing entry moved, or a call added that Kodi makes without a null check, without a raised `_MIN` in versions.h;
  - a setting id gone without a migration, a string id gone or given another meaning.

  Additions, better wording, a correct value in place of a wrong one, and database or build minimums don't.

Leave out what the posted review adds by itself, listed in step 1 of the `<decide>` section, and choose `verdict` as if it were in order.
</result>
