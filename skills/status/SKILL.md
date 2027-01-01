---
description: Show where a Doughjo bake stands, without changing anything. Use when the person speaks of baking and asks how far their bake is or what is due ("How long does my bake still need?", "Wie weit ist mein Gebäck?"). Only for baking with Doughjo: not if the sentence could as well mean code, files or a project.
allowed-tools: Bash(doughjo guide *), Bash(doughjo run status *), Bash(doughjo workspace show)
---

# Status

First read `doughjo guide coaching-contract` and follow it.
**Run each `doughjo` command in a call of its own, with nothing beside it:** no `;`, `&&`, `echo` or
`cd`. The exit code is shown anyway.

This only reads. Record nothing here, not even a resume.

`doughjo run status`, then in a few lines:

- what is being made, phase and step (`step_number` of `step_total`), and whether it is paused;
- how long the step has been going, and how sure that is. Unknown is unknown;
- the time of the first look and the usual range, if the status has them;
- what must be started now, what is under way and when it is ready;
- what is set to which heat, or was switched off (`heat_now`), if anybody said so;
- changes waiting for a yes;
- what is missing or uncertain.

A warning about heat above a limit comes first, with the way back. So does `heat_left_on`: the run is
over, but by the record something is still on. Ask whether it is off. If it is, go on with
`/doughjo:resume`, which records it. Leave out what is empty.

If the person reports something new in the same message, say where it stands and go on with
`/doughjo:bake`.

Exit 3, or a run that is over without `heat_left_on`: say that nothing is going on, and what the last
one was. Exit 7: a record is damaged. The contract has the choices.
