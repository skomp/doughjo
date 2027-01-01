---
description: Judge a finished Doughjo bake against what the person wanted, and choose one change for next time. Use when the person speaks of baking and tells how it turned out or wants to judge it ("The bake came out too soft", "Lass uns das Backergebnis bewerten"). Only for baking with Doughjo: not if the sentence could as well mean code, files or a project.
argument-hint: "[first impression]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo bundle read *), Bash(doughjo run status *), Bash(doughjo history list), Bash(doughjo run note *), Bash(doughjo run heat *), Bash(doughjo review form *), Bash(doughjo review show *), Bash(doughjo plan get *), Bash(doughjo findings list)
---

# Review

First read `doughjo guide coaching-contract`, `doughjo guide measurement-and-provenance` and
`doughjo guide experimental-method`, and follow them. The form with phase
and step is not used here.
**Run each `doughjo` command in a call of its own, with nothing beside it:** no `;`, `&&`, `echo` or
`cd`. The exit code is shown anyway.

1. `doughjo run status`.
   - **`active` or `paused`:** with `can_finish` true only the end is missing. If heat was used and
     nobody reported it as off, first ask only whether it is off, and record the answer:

     ```sh
     doughjo run heat RUN --equipment HEATED --off --at now
     ```

     If it is on, it is switched off before you go on. Then ask whether the bake is over,
     `doughjo run finish RUN`, and go on with point 2. With `can_finish` false steps are still open:
     go back to `/doughjo:bake`.
   - **Warning `heat_left_on`,** here or after `run finish`: before anything else, say what is still on
     by the record and ask whether it is off. Record that in the same way.
   - **Anything else:** `doughjo history list`. Take the newest run that is over, and say which one it
     is, by product and date. If what they tell does not fit it, or it is long ago, ask first which bake
     they mean, and store nothing until that is clear. If it has `reviews` already,
     `doughjo review show RUN`: ask whether they want to add to it or change it. A changed review is kept
     beside the earlier one. It is not a new bake.
2. `doughjo review form RUN`. Exit 5: the run is not over, see point 1.
3. **A weight or another measurement they tell you** is stored at once, before you answer, if it
   is clear which bake it belongs to. That also works after the end of the run:

   ```sh
   doughjo run note RUN --kind MEASUREMENT --value 702 --text 'All nine together' --at now
   ```

   `MEASUREMENT` is a `kind` from `kinds` in the form. If none fits, leave `--kind` and `--value` out
   and put the number into the text. The warning `kind_not_in_plan` means that it is kept, but not
   counted: if one of `kinds` fits, record it again under that one. Leave `--at now` out if it was not
   now.
4. Read what the bundle's instructions say about judging. If it wants something cooled first, ask
   how long ago it was finished. Too early: say from when on it counts, note warm impressions as
   warm, and offer to go on later.
5. Ask about the target first (`target` of the form, or what the person said before baking). Then
   one field at a time, in your own words, in their language:
   - required fields first, then those that matter for their target. **Not all.** After about six
     questions ask whether they want to go on;
   - offer `choices` in words, and a scale with what its ends mean (`description`);
   - do not ask what `measurements` or their own words answer already;
   - "don't know" goes in as null where `null_if_unknown` is true. Else leave the field out. If it is
     required, ask once more in another way. Never choose for them.
6. Look at plan and reality (`doughjo run status RUN --full` has the whole record). A long answer is read
   as it is, without other programs. Say which steps took longer or shorter, what was changed, what is
   unknown. Say it without blame.
7. Offer at most three hypotheses for what bothers them most, the best supported first. For each:
   what speaks for it, what else it could be, and how sure you are. Use the bundle's knowledge.
   With several changes at once, say that the cause cannot be told. If they are happy, none is
   needed.
8. Suggest **one** change for next time: what, why, what it should do, and how you will judge it.
   The same recipe again is a good suggestion too. Ask whether they like it.
9. Say in short what you will keep, and save it:

   ```sh
   doughjo review save RUN --input - <<'JSON'
   {"target": "what they wanted, in their words",
    "cooling_minutes": {"value": null, "unknown_reason": "not_measured"},
    "evaluation": {"FIELD": 3},
    "observations": ["Looked great, soft after an hour"],
    "hypotheses": [{"statement": "It dried too little", "confidence": "low",
                    "support": ["soft after an hour"], "alternatives": ["it cooled in a closed bag"]}],
    "next_experiment": {"change": "Three minutes longer", "hypothesis": "It dries more",
                        "predicted_effect": "Still crisp after an hour",
                        "judged_by": "Pressing it an hour after baking"}}
   JSON
   ```

   - `evaluation` follows `path` of each field: a path of two names is an object within an object.
   - Facts go into `observations`, guesses only into `hypotheses`. Leave `next_experiment` out if none
     was chosen.
   - Everything was weighed before **and** after: `"masses": {"input_g": 810, "cooled_g": 690,
     "input_cohort": "all nine", "cooled_cohort": "all nine"}`. The loss is worked out only if both name
     the same pieces. Give no percentage of your own.
   - **Not weighed before: there is no loss,** neither in per cent nor in grams, not even roughly, and
     also if the person asks for it. Planned weights do not replace weighed ones: do not set them
     against each other. Say so, and suggest weighing before and
     after next time.
   - Exit 2: the message names the field. Correct it, or ask.
10. If two bakes agree on something, offer to keep it as a finding (`doughjo findings list` shows those
   there are):

   ```sh
   doughjo findings add --input - <<'JSON'
   {"statement": "Three minutes longer keeps it crisp", "status": "hypothesis", "confidence": "low",
    "bundle_id": "BUNDLE", "conditions": ["same heat, same size"], "runs": ["RUN"]}
   JSON
   ```

11. Offer to plan the next bake, and go on with `/doughjo:plan` when they agree. The recipe itself is
    not changed by a review.

Later impressions and pictures can be added at any time, with `run note` or
`doughjo run attach RUN 'FILE'`.

Never call a result a failure, praise it against the person's own words, or read crispness, smell or
taste from a picture.
