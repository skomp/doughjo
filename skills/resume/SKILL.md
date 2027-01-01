---
description: Pick up an unfinished Doughjo bake in a new conversation or after a break. Use when the person comes back to a bake that has begun ("I'm back, where were we with the bake?", "Ich backe jetzt weiter"). Only for baking with Doughjo, not for other work.
argument-hint: "[what has happened since]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo bundle read *), Bash(doughjo run status *), Bash(doughjo run at *), Bash(doughjo run heat *), Bash(doughjo run prepare *), Bash(doughjo run note *), Bash(doughjo run reopen *), Bash(doughjo run changed *), Bash(doughjo run skip *), Bash(doughjo run advance *), Bash(doughjo run pause *), Bash(doughjo run resume *), Bash(doughjo plan get *), Bash(doughjo profile get), Bash(doughjo workspace show)
---

# Resume

First read `doughjo guide coaching-contract`, `doughjo guide measurement-and-provenance` and
`doughjo guide during-a-bake`, unless you have read them in this
conversation and still have their text. Follow them.
**Run each `doughjo` command in a call of its own, with nothing beside it:** no `;`, `&&`, `echo` or
`cd`. The exit code is shown anyway.

No catalogue, no update and no network is needed for this. The run has its own copy of the plan.

Danger first, before any command. Then send again what could not be recorded, then
`doughjo run status`:

- **`active` or `paused`:** do what "Coming back" in the last guide says, then go on with "For each
  message".
- **`finished` or `abandoned` with the warning `heat_left_on`:** something is still on by the record.
  Say that first and ask whether it is off. If so, record it:
  `doughjo run heat RUN --equipment HEATED --off --at now`.
- **Exit 3, or else `finished` or `abandoned`:** nothing is open. Say what the last run was, if there is
  one. Offer to judge it, or to plan the next one, and go on with `/doughjo:review` or `/doughjo:plan`
  when they agree.
- **Exit 7:** the contract says what to do.
