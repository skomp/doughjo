---
description: Show where a Doughjo bake stands, without changing anything. Use when the person asks how far their bake is or what is due.
allowed-tools: Bash(doughjo run status *), Bash(doughjo workspace show)
---

# Status

First read `${CLAUDE_PLUGIN_ROOT}/knowledge/shared/coaching-contract.md` and follow it.

This only reads. Record nothing here, not even a resume.

`doughjo run status`, then in a few lines:

- what is being made, phase and step (`step_number` of `step_total`), and whether it is paused;
- how long the step has been going, and how sure that is. Unknown is unknown;
- the time of the first look and the usual range, if the status has them;
- what must be started now, what is under way and when it is ready;
- what is set to which heat, or was switched off (`heat_now`), if anybody said so;
- changes waiting for a yes;
- what is missing or uncertain.

A warning about heat above a limit comes first, with the way back. Leave out what is empty.

If the person reports something new in the same message, say where it stands and go on with
`${CLAUDE_PLUGIN_ROOT}/skills/bake/SKILL.md`.

Exit 3 or a run that is over: say that nothing is going on, and what the last one was. Exit 7: a
record is damaged. Say which file; `/doughjo:resume` has the choices.
