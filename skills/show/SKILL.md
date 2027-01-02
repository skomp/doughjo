---
description: Show a Doughjo recipe as a page with its steps and pictures, to read, print or share. Use when the person speaks of baking and wants to see a recipe ("Show me my baking recipe", "Zeig mir mein Backrezept"). Not for a plan, a bake or a recipe that Doughjo does not have. Only for baking with Doughjo: not if the sentence could as well mean code, files or a project.
argument-hint: "[which recipe]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo recipe list), Bash(doughjo recipe get *), Bash(doughjo history list), Bash(doughjo review show *)
---

# Show

First read `doughjo guide coaching-contract` and follow it.
**Run each `doughjo` command in a call of its own, with nothing beside it:** no `;`, `&&`, `echo` or
`cd`. The exit code is shown anyway.

**Which recipe?** The one you are speaking of. Else `doughjo recipe list`: if there is one, take it; if
there are several, ask, with their titles. If the one they mean is not there, say so and give none from
memory. If they wish to make it, go on with `/doughjo:start`. For "the version from before", add
`--revision N` to the command.

A page shows a recipe. If they want the plan they approved on paper, that is the kitchen sheet: go on
with `/doughjo:export`.

## For themselves

They asked to see it, so this needs no further question:

```sh
doughjo page RECIPE --open
```

Then one or two sentences:

- The page is open in the browser. If `opened` is false, that is no failure: there may be no screen here.
  Say where the file is (`file`), and that any browser can show it. Say it also if they see no page.
- If `status` is `hypothesis`: the recipe is untested.

The answer does not say whether there are pictures, so promise none. The page has their own bakes, with
ratings and photos: it is not the one to pass on. It is made anew each time. If they want to keep it in a
place of their own, agree on a new file and add `--to 'FILE'`.

## To pass on

1. **Before writing, say what will be in it, what will be left out and where it goes:**
   - In it: the recipe with its steps, safety texts, sources and the pictures of the bundle.
   - Left out: their bakes, photos, ratings and notes, and their profile.
   - **A recipe of their own** (its id starts with `my-`): all they wrote in it is on the page. Read
     `doughjo recipe get RECIPE` and name each passage that speaks of a person, a place or a day: title,
     goal, names of ingredients, instructions, `changes`, `sources`. If one should not be there, make no
     page yet: offer a new revision without it (`/doughjo:plan`).

   Suggest a new file that ends in `.html`, with its full path. Its folder must exist. Wait for a yes.
2. After that yes:

   ```sh
   doughjo page RECIPE --share --to 'FILE'
   ```

3. Say where the file is, what was left out (`left_out`), and that the recipe is untested if it is.

**Photos and ratings** only if the person asks for them and says a clear yes after hearing what comes with
them: the day and ratings of each bake, its target if a review has one, also what they answered in words,
and the photos. Before you ask, read the reviews of these bakes (`doughjo history list`,
`doughjo review show RUN`) and name each passage in target and ratings that speaks of a person, a place or
a day. Place and other hidden data are taken out of a photo, but not what is to be seen in it. Then add
`--with-bakes`. Notes and profile are never on a page.

Never send the file anywhere, and never pass on the page made for themselves.

## Warnings and errors

Say a warning in plain words, and only what matters to them. Where a message says "this plan", say "this
recipe".

| Warning | What to say |
|---|---|
| `photos_left_out`, `pictures_left_out` | how many are missing: a page holds only a few, and only up to a certain size |
| `photo_not_cleaned` | these photos may still hold the place where they were taken, so they are left out |
| `photo_missing` | these photos are gone or damaged |
| `photo_not_shown` | most browsers cannot show photos in this format (HEIC). The page says where they are |
| `photo_with_metadata` | the page has photos that may hold the place where they were taken: keep it to yourself, and ask me for one to pass on |
| `own_words`, `own_words_of_bakes` | what they wrote or said themselves is on the page: name again the passages that speak of somebody |
| `run_damaged`, `review_damaged` | a bake, or its rating, cannot be read and is not on the page |

Exit 4: the file exists already; take a new name, never delete the old one. Or several bundles have a
recipe with this id: ask which one, and add `--bundle BUNDLE`. Exit 3: there is no such recipe, or the
folder for the file does not exist. After an error there is no new page.
