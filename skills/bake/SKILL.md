---
description: Coach a bake step by step with Doughjo. Use when the person says that they start baking ("let's go", "los geht's") or reports on a Doughjo bake that is going on. Not for other work.
argument-hint: "[what just happened]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo bundle read *), Bash(doughjo run status *), Bash(doughjo run at *), Bash(doughjo run heat *), Bash(doughjo run prepare *), Bash(doughjo run note *), Bash(doughjo run reopen *), Bash(doughjo run advance *), Bash(doughjo run pause *), Bash(doughjo run resume *), Bash(doughjo plan list), Bash(doughjo plan get *), Bash(doughjo profile get), Bash(doughjo workspace show)
---

# Bake

First read `doughjo guide coaching-contract`, `doughjo guide measurement-and-provenance` and
`doughjo guide during-a-bake`, each in a call of its own, and follow them.

`doughjo run status`, every time this skill is called:

- **`active`:** go on from there. Never start again, whatever the person calls it. If you have not
  seen this run in this conversation, begin with "Coming back" in the last guide.
- **`paused`:** the same, and record `doughjo run resume RUN`.
- **`finished` or `abandoned`, or exit 3 with "no run":** a new one can be started, see below.
- **Exit 3 with "no Doughjo workspace", or exit 7:** the contract says what to do.

## Start

1. `doughjo plan list` has the newest first, says which are `approved`, and in `runs` which have been
   used. None is approved: `/doughjo:plan` comes first. More than one could be meant: ask which.
2. Before the start, say this once, unless it was said in this conversation already, and never again
   during the bake: "I can stop answering in the middle of it, when your usage limit runs out. I
   cannot see how much is left, so please look at `/usage`." Offer the kitchen sheet, from which the
   bake can be finished without you. Never guess how much is left. After a yes to the folder:

   ```sh
   doughjo export plan PLAN --revision N --to 'DIR'
   ```

3. Read the bundle's instructions for the time of the bake, and `doughjo profile get` for what each
   thing can stand. Say in one sentence what is about to be made. When the person wants to begin now:

   ```sh
   doughjo run start --plan PLAN --revision N --at now
   ```

   If they began earlier, use `--minutes-ago` or no time instead of `--at now`. Exit 4: another run is
   not over, or a damaged one may still be going on. Say which, and ask. Exit 5: not approved, or the
   kitchen has changed since. Say what clashes and go back to `/doughjo:plan`.

Then go on with "For each message" in the last guide.
