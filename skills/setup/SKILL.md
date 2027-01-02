---
description: Set up Doughjo in this folder, or bring the kitchen profile up to date, with a few questions. Use when the person wants to begin with a product Doughjo has, to change to another one, or says that something in their kitchen is new ("Set up my baking folder", "Ich habe eine neue Küchenwaage"). Only for baking with Doughjo, not for setting up software.
argument-hint: "[what has changed]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo bundle read *), Bash(doughjo workspace show), Bash(doughjo run status), Bash(doughjo plan get *), Bash(doughjo profile get), Bash(doughjo bundle list), Bash(doughjo recipe list), Bash(doughjo catalog list)
---

# Set up

First read `doughjo guide coaching-contract` and follow it.
**Run each `doughjo` command in a call of its own, with nothing beside it:** no `;`, `&&`, `echo` or
`cd`. The exit code is shown anyway.

Use this for a first start, for a new product and when something in the kitchen has changed. In
that last case, skip points 2 and 3.

1. `doughjo run status`. If a run is `active` or `paused`, only a change in the kitchen belongs here:
   - if it is another thing than before, store `--max-temperature-c unknown` at once, unless they said
     what the new one can stand. Store what else they said about it as point 6 says, and nothing more;
   - if it is in use or about to be heated, compare what it can stand with the heat of the run
     (`heat_now`, and `settings` of the steps in `doughjo plan get PLAN`). If its limit is not known:
     ask that before anything else;
   - then go on with `/doughjo:bake`, with that one question open if there is one. Leave out all other
     points.

   For anything else, say that a bake is going on and offer to go on with it (`/doughjo:resume`).
2. `doughjo workspace show`. Exit 3: there is none here. Tell the person which folder this is, that
   their notes would be kept in it in `.doughjo`, and ask whether that is right. If it looks like a
   software project, say so and advise a folder of its own. Find the time zone with
   `readlink /etc/localtime` and name it in the same question, because it cannot be changed later.
   If that prints nothing, ask for the nearest large city.
   After a yes, with their language:

   ```sh
   doughjo workspace init --language de --timezone Europe/Berlin
   ```

   Exit 4: there is one already. Use it.
3. If `selected_bundle` is null, or they want another product, let the person choose what they want
   to bake. Ask even if only one is on offer, but not again if they have just chosen. Do what
   `doughjo guide installing-a-bundle` says. If nothing on offer fits the wish, do what
   `doughjo guide no-matching-bundle` says. Setting up ends there: the next points need a bundle.
4. `doughjo profile get`. Then read the bundle's instructions and its questions (the contract says
   where they are). Leave out what the profile answers already.
5. Ask one question at a time, in the person's words and language. Choose by what the bundle's
   instructions name as able to stop or change the first recipe, and by what a plan warns about. If there
   are several recipes, begin with what decides between them, but leave the choice to the plan.
   **Stop after about four.** The rest can wait for the plan or the bake. Say why a question matters
   only if that helps to answer it. Several facts in one answer are all kept.
6. Store each answer at once. `N` is the `revision` of the profile; leave `--expect-revision` out
   if it is 0.

   ```sh
   doughjo profile equipment EQUIPMENT --available yes --max-temperature-c unknown --expect-revision N
   ```

   ```sh
   doughjo profile update --expect-revision N --input - <<'JSON'
   {"BUNDLE": {"QUESTION": "what they said, or the id of the option"}}
   JSON
   ```

   - **Only mentioned in passing,** and no answer to a question of yours: say what you would note, and ask
     once before you store it.
   - The first is for a thing in the kitchen, with the name the bundle's instructions use. What it can
     stand is a number in °C or `unknown`. Leave out what was not said. With the warning
     `equipment_not_in_bundle` no plan looks at it: if one of `known` is meant, store it under that name.
   - **Another thing than before,** such as a new one: the old limit does not hold for it. If they have
     not read the new one, store `--max-temperature-c unknown` now, then ask for it. `rating_kept` warns
     that an old limit still stands. `rating_implausible`: ask whether it is °F.
   - The second is for the bundle's questions: `BUNDLE` is its id and `QUESTION` the id of the question.
   - The language to use from now on is `"language": "de"` at the top level.
   - Only what is given changes. `{"$remove": true}` as a value removes an entry.
   - Exit 4: the profile has changed. Read it again and repeat with the new revision.
7. At the end say in two or three sentences what you know now, what is still unknown and whether
   that matters. Name at most two tools they lack that would make results easier to repeat, such as a
   thermometer, and why. They are optional: nothing has to be bought.
8. After a first start, offer once: "During a bake, Claude Code asks you before every note I write
   down. Shall I show you what to put into its settings so that it does not?" After a yes, do what
   `doughjo guide fewer-questions` says. After a no, leave it at that.
9. Offer to plan the bake now, and go on with `/doughjo:plan` when they agree.

Never:

- fill in a usual value for something the person does not know. What it can stand, above all, is
  read from the thing, its packet or the maker's page. Otherwise it stays unknown;
- take "I have one" as an answer to how hot it may get;
- ask for everything before the first bake, or for personal data that baking does not need.
