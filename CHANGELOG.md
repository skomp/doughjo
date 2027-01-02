# Changelog

## 0.2.0 (2027-01-02)

- New command `show`: "Show me my recipe" opens one page with the whole recipe, its steps and its pictures,
  to read or to print. It works without a network and says whether the recipe is untested. A page to pass on
  leaves out your bakes, photos, ratings, notes and profile; bakes with photos and ratings are added only if
  you ask for them.
- New program command `doughjo page`, which writes that page.
- A bundle can have pictures for a recipe and for its steps, each with a credit and a licence
  (`schema_version` 2 as well).
- A bundle can hold several ways to make one product (`schema_version` 2 of `bundle.json`). Each recipe
  names its own. The coach asks what you want and shows the recipes that fit. Existing bundles, recipes,
  plans and bakes stay as they are.
- A bundle can record published recipes, and its own recipes can name the one they go back to. Plans and
  exports say that such a recipe is one of its own, not the original.
- A recipe can list what is not part of the pieces, such as fat for frying or a filling put in later.
  It does not count in the total (`schema_version` 2 as well).
- If a new version of a bundle makes something with another process than the one a recipe was written for,
  the plan warns. A recipe that names its process is never planned with another one.
- If an installed bundle needs a newer Doughjo, the message says so and no longer calls it changed.
- Doughjo 0.1.0 refuses a bundle of version 2. Update Doughjo first.
- Every command is now meant to start from everyday language too, in English and German. So far `setup`,
  `catalog`, `bundle`, `plan`, `review` and `export` had to be typed. Claude decides by the sense and can
  miss a sentence; the command always works. What needed a clear yes still does.
- New command `start`: say what you want to bake, and Doughjo looks for a bundle that fits.
- If none fits, Doughjo says how far it could search and offers to develop a bundle together. That
  needs the separate plugin `doughjo-authoring`, which is now in this marketplace, too. No recipe is made
  up instead.

## 0.1.0 (2026-12-31)

First release.

- Eleven commands: `setup`, `catalog`, `bundle`, `plan`, `bake`, `resume`, `status`, `review`,
  `history`, `learn` and `export`.
- Bundles from catalogues, as files or from Git, installed only from a source the user trusts.
- Plans checked against the equipment in the profile and approved by revision.
- A record of each bake that survives a closed session, with exact, approximate and unknown times.
- Short commands without JSON for what happens during a bake, and a kitchen sheet of the plan for when
  the assistant stops answering.
- Reviews, findings, comparison of bakes, and export as Markdown and JSON.
- Linux and macOS only.

The starting recipe of the Brötchen bundle has not been baked yet.
