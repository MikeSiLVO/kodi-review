
<backport>
This pull request targets `Piers`, Kodi 22. The `backport` fields below are in `status.json`.
- With `original.diff`, the master change it copies, report only where the backport differs in a way that breaks Kodi 22, and what it relies on that Kodi 22 lacks. `backport.differs` lists the files that differ. Any other candidate on a line carried over unchanged that `backport.masters` doesn't list goes to `dropped` as `predates`. Exception: a `Serious` one that Kodi 22 gets only through this change is a finding here; `problem` says that the master change has it too. Without `original.diff`, review the whole change; it should be small and safe.
- `backport.masters` lists the master pull requests it carries, each with your `findings` there that were not fixed, both open and settled ones; `settled` says why one was closed. The posted summary lists the open ones.
- `kodi22` answers for this pull request, never `Backport already open`. With `Later, for 22.x`, `next_step` names a merge after 22.0, such as "An Android maintainer merges this for 22.1.".
- Unless this pull request is itself superseded or abandoned, the verdict is `Needs a team decision`, with the reason in `summary`, when no finding is above `Minor` and one of these holds: `backport.state` is `closed`, so the original was closed without being merged; or no master pull request is named, no reason is given why master needs none, and it is not release housekeeping (version numbers, release notes, dependencies, CI).
</backport>
