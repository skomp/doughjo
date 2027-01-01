---
description: Coach a bake step by step with Doughjo. Use when the person says that they start baking ("Let's start baking", "Los geht's mit dem Backen") or reports on a Doughjo bake that is going on, or wants to change it ("Done, it's in the bowl"). Only for baking with Doughjo, not for other work.
argument-hint: "[what just happened]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo bundle read *), Bash(doughjo run status *), Bash(doughjo run at *), Bash(doughjo run heat *), Bash(doughjo run prepare *), Bash(doughjo run note *), Bash(doughjo run reopen *), Bash(doughjo run changed *), Bash(doughjo run skip *), Bash(doughjo run advance *), Bash(doughjo run pause *), Bash(doughjo run resume *), Bash(doughjo plan list), Bash(doughjo plan get *), Bash(doughjo profile get), Bash(doughjo workspace show)
---

# Bake

First read `doughjo guide coaching-contract`, `doughjo guide measurement-and-provenance` and
`doughjo guide during-a-bake`, unless you have read them in this
conversation and still have their text. Follow them.
**Run each `doughjo` command in a call of its own, with nothing beside it:** no `;`, `&&`, `echo` or
`cd`. The exit code is shown anyway.

Danger first, before any command. Then send again what could not be recorded, then
`doughjo run status`:

- **`active`:** go on from there. Never start again, whatever the person calls it. If you have not
  seen this run in this conversation, begin with "Coming back" in the last guide.
- **`paused`:** the same, and record `doughjo run resume RUN`.
- **Warning `heat_left_on`:** say first what is still on by the record, and ask whether it is off.
- **`finished` or `abandoned`, or exit 3 with "no run":** a new one can be started, see below.
- **Exit 3 with "no Doughjo workspace", or exit 7:** the contract says what to do.

## Start

1. `doughjo plan list` has the newest first, says which are `approved`, and in `runs` which have been
   used. None is approved: say so, and go on with `/doughjo:plan` first. More than one could be
   meant: ask which.
2. Read the instructions of the plan's bundle for the time of the bake, with
   `doughjo bundle read --plan PLAN` as the contract says, and `doughjo profile get` for what each thing
   can stand.
3. **Now one message, before the clock starts,** also if they have said "Let's go!" already. It has all
   four parts and ends with its one question. Adapt this, in their language:

   > We make the nine pieces from the plan you approved, about four hours until they are cool.
   >
   > I can stop answering in the middle of it, when your usage limit runs out. I cannot see how much
   > is left, so please look at `/usage` first.
   >
   > So that you could finish without me, I can write the whole plan as a kitchen sheet into a new
   > folder here, `kitchen-sheet`. What we change later is not on it.
   >
   > Shall I write the sheet first, or do we start now?

   Never guess how much is left. If limit and sheet came up in this conversation already, leave those
   two out. Neither is said again during the bake.
4. After a yes to the sheet and its folder, write it, say where it is, and ask whether to start:

   ```sh
   doughjo export plan PLAN --revision N --to 'DIR'
   ```

5. After a clear yes to starting now. Saying that they start now, or have begun, is that yes:

   ```sh
   doughjo run start --plan PLAN --revision N --at now
   ```

   If they began earlier, use `--minutes-ago` or no time instead of `--at now`. Exit 4: another run is
   not over, or a damaged one may still be going on. Say which, and ask. Exit 5: not approved, or the
   kitchen has changed since. Say what clashes and go back to `/doughjo:plan`.

Then go on with "For each message" in the last guide.
