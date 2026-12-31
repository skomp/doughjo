---
description: Pick up an unfinished Doughjo bake in a new conversation or after a break. Use when the person comes back to a bake that has begun. Not for other work.
argument-hint: "[what has happened since]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo bundle read *), Bash(doughjo run status *), Bash(doughjo run at *), Bash(doughjo run heat *), Bash(doughjo run prepare *), Bash(doughjo run note *), Bash(doughjo run reopen *), Bash(doughjo run changed *), Bash(doughjo run skip *), Bash(doughjo run advance *), Bash(doughjo run pause *), Bash(doughjo run resume *), Bash(doughjo plan get *), Bash(doughjo profile get), Bash(doughjo workspace show)
---

# Resume

First read `doughjo guide coaching-contract`, `doughjo guide measurement-and-provenance` and
`doughjo guide during-a-bake`, each in a call of its own, unless you have read them in this
conversation and still have their text. Follow them.

No catalogue, no update and no network is needed for this. The run has its own copy of the plan.

Danger first, before any command. Then send again what could not be recorded, then
`doughjo run status`:

- **`active` or `paused`:** do what "Coming back" in the last guide says, then go on with "For each
  message".
- **Exit 3, or `finished` or `abandoned`:** nothing is open. Say what the last run was, if there is
  one, and offer `/doughjo:review` or `/doughjo:plan`.
- **Exit 7:** the contract says what to do.
