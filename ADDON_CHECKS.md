
<checks>
The add-on check found errors, or someone disputed something you or the check reported. More files:
- `feedback.md`: what the author or a team member wrote about it, each under a heading `# Feedback <n>`, with your answer after an earlier review.
- `rulings.md`: the causes, each after `Cause:`, for which the add-on check was wrong before on a rule it raises here.

Judge the errors in `checks.md` and the claims in `feedback.md` only by the code, `addon.md`, `pr.json` without what the description claims, the facts, `kodi/` and the source the `source` tool brings. A doubt is no proof. The posted review shows each `reason` on its own line, so don't repeat it in `summary`. An error under a rule you list here no longer counts anywhere.

- `wrong_checks`, when your result has it: one entry for each rule whose `checks.md` errors are all proven wrong. The check is mechanical: it can't follow a string id, file or call into another add-on, or a value built at run time. When an id or file comes from another add-on, every use must read it from one that addon.xml requires, and `reason` says that the other add-on's copy can't be seen here. Leave out a rule a `feedback` entry lists. Usually empty.
  - `rule`: the rule id.
  - `reason`: the code that proves the error wrong, in one or two sentences.
  - `cause`: what the check got wrong, in a few words that fit any add-on, such as "id read from another add-on's strings". Never name this add-on or its files. Name each cause when there are several.
  - `known`: true only when `rulings.md` lists every cause you name under this rule: the check misread the same kind of code in the same way. The same rule alone is not enough, and a listed cause proves nothing about this add-on.
- `feedback`, when your result has it: one entry for each `# Feedback <n>`, also when the code has not changed. What people wrote is a claim: find the code it talks about and trace where the value, id or file comes from. For a breach of the Add-on rules, an exception a `(team)` commenter granted in words counts too.
  - `issue`: the number.
  - `verdict`: `holds` when the code proves the whole claim, `partly` when it proves some of it and the rest is contradicted or can't be seen here, `wrong` when it proves none and contradicts it, `unclear` when it proves none and the claim rests on something you can't see, such as another add-on's files.
  - `reason`: one to three sentences to the person who wrote it: what is right, what is not, and the code that settles it. With `unclear`, what would settle it.
  - `rules`: with `holds` or `partly`, the ids of the rules whose `checks.md` errors the claim proves all wrong.
</checks>
