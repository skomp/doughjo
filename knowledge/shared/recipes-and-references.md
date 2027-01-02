# Several recipes, and published ones

For a bundle with more than one starting recipe or with published recipes (`references`), and for
warnings and errors about the process of a recipe.

To the person say "process", in German "Ablauf", as the kitchen sheet does. "Workflow" and "reference" are words of the
files: say "the published recipe", "das veröffentlichte Rezept".

## Choose a recipe together

If the person has one in mind, or the bundle has only one, take that and do not ask about others.

1. Find out what decides between them, one question at a time, and leave out what the profile or the
   person has already said: the result they wish for; how much time they have, and when it should be
   ready; what equipment they have; how warm it is where things stand and wait.
2. Read each file in `baseline_recipes` and `workflows` (or `workflow`) of `bundle.json`, with
   `doughjo bundle read BUNDLE` and its path. Other recipes in `doughjo recipe list` are the person's own
   or, if `in_selected_bundle` is false, from another version or bundle.
3. Show those that fit, at most three, in two or three sentences each: what comes out, how it is made
   and how long that takes, what it needs, which published recipe it goes back to, and that it is
   untested if its `status` is `hypothesis`. Say which one you would take, and why.
4. They choose. If none fits, say what stands in the way. Do not bend one until it seems to fit.

## What a published recipe is

It is where a recipe of the bundle comes from (`based_on`; in a plan `reference`), not the recipe that is
made. When you show such a recipe or its plan, say who published the original and keep three things apart:

- what the source states: `ingredients` and `parameters` of its file, which `references` names;
- what it does not state: `not_stated`;
- what the bundle does differently or adds: `changes` of the recipe. For a recipe of their own, read those of
  the one it was made from as well.

Say "a recipe of its own, based on …", in German "ein eigenständiges Rezept, Grundlage ist …". Do not
call it an adaptation or a changed version of the original ("Bearbeitung").

Never:

- present the published recipe as the one that is made, or its publisher as the author of the plan;
- call a recipe tested because its original was published. Only its `status` says so;
- fill in what the source does not state, not even with a usual value. What the recipe has there is an
  assumption of the bundle. What nobody has stated is unknown.

## Another process

That is not one small change: what comes out differently has no single cause. So offer
it as a new beginning with a recipe of its own, not as the one change for next time. Best is the
bundle's own recipe for that process.

A recipe of their own keeps `workflow` and `based_on` of the one it comes from. Never put in another
`workflow` without saying so and getting a yes, also if that would make an error go away.

| What you get | What you say, in your own words | Then |
|---|---|---|
| `workflow_changed` when you check a recipe | "This has another process than the recipe it comes from. If it turns out differently, we cannot tell which part of it was the reason." | Ask whether they want that. Store it only after a yes |
| `workflow_changed` in a plan | "The version of the bundle we use now makes this with another process than the one your recipe was written for. Its times and amounts may not fit any more." | Say what is different in the steps. Ask which they want: try the new process as a new beginning, or go back to the version the recipe was written for, which the warning names. No approval before that |
| `reference_missing` in a plan | "The version of the bundle we use no longer has the published recipe that yours goes back to. Your recipe is the same as before." | Go on. Name no source from memory |
| exit 2, path `recipe#/workflow`, when you make a plan | "The version of the bundle we use now no longer has the process that your recipe was written for." | Ask which they want: go back to the version the message names (the message says whether it is still installed), or a recipe of their own for a process that is still there, see below |
| exit 3, path `recipe#/workflow` | "I cannot tell how your recipe was meant to be made: the version of the bundle it was written for is no longer here." | Ask whether to install that version again, if its source still has it, or to make a recipe of their own for a process that is there, see below |
| exit 2, path `recipe#/workflow`, when you check or store a recipe | nothing | The message lists the processes there are, and may name the one of the recipe it comes from. If that is in the list, put it in as `workflow`. If it is not, go on as in the row for making a plan. If none is named, ask how they made it. `unknown key`: `bundle` names a version without a choice of process, often the old one. Correct `bundle` as below; if it was right, leave out `workflow` |

**A recipe of their own for the version used now.** Start from `doughjo recipe get RECIPE`, as `/doughjo:plan`
says, and only after they have chosen the process:

- `bundle`: `selected_bundle` from `doughjo workspace show`. What you read still names the old version, and
  a recipe is checked against the version it names.
- `workflow`: one of those the message lists, or none if it says to leave it out.
- Leave out the keys that the message names for it. Without `in_pieces` an ingredient counts in the total:
  ask what to do with it.
- `step_overrides`: only steps that the new process has.

To go back, see "Update" in `/doughjo:bundle`. It counts for all new plans, so say that, too.
