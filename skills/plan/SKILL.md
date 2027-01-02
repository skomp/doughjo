---
description: Plan the next bake with Doughjo and have it approved. Use when the person speaks of baking and wants to plan the next bake, or to change a recipe or plan for next time ("Let's plan the bake for tomorrow", "Beim nächsten Mal knuspriger"). Not for a change to a bake that is going on. Only for baking with Doughjo: not if the sentence could as well mean code, files or a project.
argument-hint: "[what you want to bake or change]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo bundle read *), Bash(doughjo workspace show), Bash(doughjo run status), Bash(doughjo profile get), Bash(doughjo recipe list), Bash(doughjo recipe get *), Bash(doughjo recipe validate *), Bash(doughjo plan list), Bash(doughjo plan get *), Bash(doughjo plan validate *), Bash(doughjo history list), Bash(doughjo review show *), Bash(doughjo findings list), Bash(doughjo calc *)
---

# Plan

First read `doughjo guide coaching-contract` and `doughjo guide experimental-method`, and follow them.
**Run each `doughjo` command in a call of its own, with nothing beside it:** no `;`, `&&`, `echo` or
`cd`. The exit code is shown anyway.

## Prepare

1. `doughjo workspace show`. Exit 3 or `selected_bundle` null: go on with `/doughjo:setup` first.
   If they wish for a product that the selected bundle is not for, go on with `/doughjo:start` instead.
   `doughjo run status`: if a run is `active` or `paused` and the wish could be meant for this bake, go on
   with `/doughjo:bake`. There it is a change to agree on, not a new plan. Only if they clearly mean a
   later bake, go on here: say that it cannot start before this one is over, and end with the open
   check-in.
2. Read the bundle's instructions, all that concerns the time before the plan.
   `doughjo profile get` and `doughjo recipe list`.
3. If there were bakes before: `doughjo history list`, and `doughjo review show RUN` for the last one.
   Its `next_experiment` is the first candidate. Ask whether it still holds.
4. **Compare the person's equipment with the recipe yourself**, as the bundle's instructions say:
   kind of heat, sizes, ingredients they really have. Doughjo compares temperatures and presence
   only. A plan without findings can still be wrong for this kitchen.
5. Ask for what is missing and can stop or change this plan, one question at a time. That includes
   how hot things may get that the plan heats. Store each answer; `N` is the `revision` of the profile:

   ```sh
   doughjo profile equipment EQUIPMENT --available yes --max-temperature-c 230 --expect-revision N
   ```

   Not known: `--max-temperature-c unknown`. Never the number from the example. Leave out what was not
   said. With the warning `equipment_not_in_bundle` no plan looks at it: if one of `known` is meant,
   store it under that name.

   **Another thing than before,** such as a new one: the old limit does not hold for it. If they have not
   read the new one, store `unknown` now, then ask for it. `rating_kept` warns that an old limit still
   stands. `rating_implausible`: ask whether it is °F.
6. What they tell you about today, such as how warm the kitchen is, goes into the profile if one of the
   bundle's questions fits:

   ```sh
   doughjo profile update --expect-revision N --input - <<'JSON'
   {"BUNDLE": {"QUESTION": "what they said, or the id of the option"}}
   JSON
   ```

   If none fits, say that you use it for this plan only and do not keep it.

## Choose the way

- **First bake:** the bundle's starting recipe unchanged, if it fits. With several, the person chooses
  first, see "Choose a recipe together" in the guide that the contract names for it.
- **Other times or settings for this bake only:** pass them when making the plan. Take the ids from
  the recipe or an earlier plan, and what may be changed together from the bundle's instructions.
- **Other ingredients or amounts, or a change to keep:** a recipe of their own. Start from
  `doughjo recipe get RECIPE` and change only what is meant. Set `bundle` to `selected_bundle` from
  `doughjo workspace show`; what you read may name an older version. Give it an `id` that starts with `my-`,
  `status` `hypothesis`, `changes`, a true `goal`, `hypothesis` and `sources`, and `derived_from`
  with the `id` and `revision` of the origin. Leave `revision` out. `parent_revision` is null for a
  new id, else the revision it follows. Amounts come from the calculation below, not from your head.
  Keep `workflow` and `based_on` if the origin has them.
  Send it to `doughjo recipe validate --input -`, then to `doughjo recipe create --input -`.

For another number or size of pieces, with `id`, `role`, `mass_g` and, if it is there, `in_pieces` of
every ingredient as in the recipe:

```sh
doughjo calc scale --input - <<'JSON'
{"ingredients": [{"id": "INGREDIENT", "role": "ROLE", "mass_g": 500}],
 "pieces": 6, "piece_g": 90, "rounding_g": 1}
JSON
```

Instead of the pieces a total can be given, see `doughjo calc scale --help`. What is in `not_scaled`
keeps its amount: agree with the person how much of it is needed.

One main change per bake.

## Make the plan

```sh
doughjo plan create --recipe RECIPE
```

With changes for this bake, or a note such as the hypothesis:

```sh
doughjo plan create --recipe RECIPE --input - <<'JSON'
{"step_overrides": {"STEP": {"duration_minutes": {"earliest": 10, "min": 12, "max": 20}}},
 "note": "Longer than last time, to see whether it stays crisp"}
JSON
```

To change a plan that exists (`doughjo plan list`), add `--plan PLAN`. That makes its next revision,
from the recipe and what you give now. Earlier `step_overrides` and the note are not carried over,
so give all of them again (`doughjo plan get PLAN --full` shows them as `overrides` and `note`).

Read `findings`:

- `error`: the plan cannot be approved. Say what clashes, with the numbers, and offer a way that
  the bundle or the finding names. A limit is never raised to make a plan fit.
- `warning`: say every one. If the person can clear it now, such as an unknown limit or a thing
  they may have, ask, and store the answer. With `workflow_changed` they have to choose first: the
  contract names the guide.

## Show it

So that someone can judge it without knowing the recipe. Keep this order:

1. What is made, how many and how heavy; what is different from last time and why. If the recipe
   is untested (`status` `hypothesis`), say so. If the plan has a `reference`, say that this is
   a recipe of its own, based on that one and not the original, and what it does differently or adds.
2. Ingredients in grams, with percentages if the plan has them. Mark optional ones, and those with
   `in_pieces` false as extra: they are needed, but not part of the pieces.
3. The way from start to end in a few lines, by phase, with times as ranges.
4. Temperature **and** kind of heat, how long the heating takes and when it goes on.
5. What they need. Name what is unknown or missing.
6. The whole time as a range (`schedule.total`: `usual_min` to `usual_max`, and `earliest` if all goes
   fast). If `lower_bound` is true, say "at least". Say how much of it is waiting.
7. What is assumed, such as the warmth of the kitchen.
8. All warnings.
9. What you will look at afterwards to judge it.

## Have it approved

1. Just before asking: `doughjo plan validate PLAN`. It checks against the profile as it is now;
   `doughjo plan get PLAN` may show older findings. If something is new, say it.
2. Ask: "Shall we do it exactly like this?"
3. A clear yes to this plan: pass on their words exactly, with typing errors and all, and
   add nothing.

   ```sh
   doughjo plan approve PLAN --revision N --statement 'yes, let’s do it like this'
   ```

   `N` is the revision you have shown. "Looks good, but …", a condition or a question is not an
   approval: change the plan, show what changed, validate and ask again. If a warning came up that
   they have not seen, ask again too.
4. Exit 5: an error stands in the way. Say which. Exit 4: read the plan again.
5. After the approval, say in one or two sentences: "I can stop answering in the middle of the bake,
   when your usage limit runs out. I cannot see how much is left, so please look at `/usage` before
   you start." Offer the kitchen sheet, from which the bake can be finished without you. After a yes
   to the folder:

   ```sh
   doughjo export plan PLAN --revision N --to 'DIR'
   ```

   Never guess how much is left. Changes agreed later are not on the sheet.
6. Say what to buy or lay out before, and that the bake can start now or another day: they only have to
   say so. When they want to start, go on with `/doughjo:bake`.

Never approve on the person's behalf, start a run here, or present a plan as proven.
