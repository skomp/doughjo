---
description: Write a Doughjo plan (kitchen sheet), bakes, reviews, recipe data or the profile to a folder. Use when the person speaks of baking and wants to print a plan or save records ("Can I print the plan of the bake?", "Speichere mir die Daten vom letzten Backen"). Not to see or share a recipe (doughjo:show). Only for baking with Doughjo: not if the sentence could as well mean code, files or a project.
argument-hint: "[what to export]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo workspace show), Bash(doughjo history list), Bash(doughjo recipe list), Bash(doughjo plan list)
---

# Export

First read `doughjo guide coaching-contract` and follow it.
**Run each `doughjo` command in a call of its own, with nothing beside it:** no `;`, `&&`, `echo` or
`cd`. The exit code is shown anyway.

**A recipe to read, print or pass on,** with its steps and pictures: go on with `/doughjo:show`. Here it is
written as data, without the steps. The kitchen sheet of a plan is made here.

1. Find out what they want and what for: to share it, or to keep it themselves.
   `doughjo recipe list`, `doughjo plan list` and `doughjo history list` show what there is.
2. **Before writing, say what will be in it, what will be left out and where it goes:**

   | Kind | In it | Left out |
   |---|---|---|
   | recipe | the latest revision, in its own words | the steps and the pictures |
   | plan | the kitchen sheet: amounts, steps, temperatures, signs | profile and notes; also what was agreed during a bake |
   | run | recipe, steps, settings, measurements, dates and times | profile, pictures and free notes |
   | run with `--include-personal` | all of that, **with** the kitchen profile, pictures and every note | nothing |
   | review | the whole review, with everything the person said | nothing |
   | profile | everything about the person and the kitchen | nothing |

   Suggest a new folder and name its full path. If it lies in a folder that is shared or synced, or
   in a repository, say so. Wait for a yes.
3. Then one of these:

   ```sh
   doughjo export recipe RECIPE --to 'DIR'
   doughjo export plan PLAN --to 'DIR'
   doughjo export run RUN --to 'DIR'
   doughjo export review RUN --to 'DIR'
   doughjo export profile --to 'DIR'
   ```

   Use `--include-personal` only if the person asked for their personal data to be in it, after
   hearing what that is.
4. Say where the files are and what was left out (`left_out`). The words of a personal recipe stay in
   a run. If it is to be shared, suggest reading the Markdown file first.

Exit 4: the folder exists already. Take a new name, never delete the old one. Exit 3: there is no
such record, or the folder in which the new one should be does not exist; the message says which.
Exit 2: nothing can be written there.

Never send the files anywhere. Exporting is a copy; the records stay as they are.
