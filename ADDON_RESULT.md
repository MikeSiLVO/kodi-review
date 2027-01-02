
<result>
Write these once the findings are settled. They add no candidates. The `<scope>` section has the rules for `verdict`.

- `summary`: one or two sentences with the reason for the verdict: the problem, or the worst ones. Add a sentence only for what these instructions send to `summary`, for a point in the discussion that the code settles, and for a part you skipped that the verdict depends on. With no finding open and nothing of that kind, it is the sentence the `<scope>` section gives. No count of problems, no recap of the add-on, no list of what you checked, nothing from `set_aside`, no warning or hint from `checks.md` unless a `(team)` commenter asked for its fix or a policy call turns on it.
  A policy call stands there as the question the maintainers have to answer, with the fact that bears on it when there is one.
- `tip`: the crash step 5 of the `<decide>` section sends here, once for the whole add-on; without it, leave the field out. It counts in neither `verdict` nor `next_step`, and changes `summary` only as the `<scope>` section says. The one `last-review.md` has under `[!TIP]` stays until the add-on cleans the text.
  - `title`: the crash in one sentence of at most 80 characters, such as "Half an emoji in a title can crash Kodi 19 to 21".
  - `why`: one or two sentences with one place that passes such text and the fix as inline code.
- `next_step`: one sentence on who does what next. It names each `(team)` request the code doesn't meet yet, and the change by the author that would settle a policy call without the maintainers.
</result>
