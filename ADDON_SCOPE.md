
<scope>
This review takes the Add-on rules and the serious problems of the `<find>` section. Code quality stays the author's job. Any other real wrong result you come across that gets to step 5 of the `<decide>` section goes to `set_aside`; never search for one.

- `set_aside`: the problems the `<decide>` section sends here, each traced with a concrete input. At most five, `Serious` ones first, then those with the largest effect on users, those carried over from `last-review.md` included. The rest go to `dropped` as `limit`, with the severity in `proof`. They are posted folded under the summary and change no verdict.
  - `title`: the problem in one sentence of about 70 characters, never over 100.
  - `severity`: `Serious` only for one that step 4 sends here, `Moderate` for wrong behavior users can hit, `Minor` for a small defect. The post marks a `Serious` one as already in the repo's copy, so don't say that yourself.
  - `why`: one sentence on where it happens and with what input.
- An open `Minor` finding of an earlier full review counts in none of `verdict`, `summary` and `next_step`, and an error in `checks.md` not in `verdict`, because the posted heading adds it.
- `verdict`:
  - `Ready to merge`: no finding open, no unmet `(team)` request, and you read every file the diff shows, apart from a part the verdict doesn't depend on.
  - `Needs a team decision`, in place of `Ready to merge`: with no finding open, a policy call that decides the verdict, or a part you skipped that the verdict depends on.
  - `Needs more work`: a finding is open, or, without such a policy call or skipped part, a `(team)` request is unmet.
  - `Likely to be closed`: the discussion shows it superseded or abandoned, whatever else is open.
  - Never another one, even when `last-review.md` has it.
- `summary` with nothing to say is exactly "Nothing in this change breaks the add-on rules or risks a crash, hang, data loss or security hole." In place of "Nothing" it opens with "Beyond what the add-on check lists, nothing" when `checks.md` lists any problem, with "Beyond what is noted below, nothing" when `tip` or `set_aside` has a crash or hang that is new with this change, and with "Beyond what the add-on check lists and what is noted below, nothing" when both hold.
</scope>
