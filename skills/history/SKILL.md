---
description: List or compare past Doughjo bakes. Use when the person speaks of baking and asks what they have baked, what was different between their bakes or what they have learned so far ("What did I change since my last bake?", "Was habe ich schon gebacken?"). Only for baking with Doughjo: not if the sentence could as well mean code, files or a project.
argument-hint: "[which bakes]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo history list), Bash(doughjo history compare *), Bash(doughjo review show *), Bash(doughjo findings list)
---

# History

First read `doughjo guide coaching-contract` and `doughjo guide experimental-method`, and follow them. This only reads.
**Run each `doughjo` command in a call of its own, with nothing beside it:** no `;`, `&&`, `echo` or
`cd`. The exit code is shown anyway.

**What have I baked?** `doughjo history list`: date, what it was, finished or given up, reviewed or not.
Name a bake by its date, not by its id. A run under `damaged` cannot be read: say so.

**What was different?** `doughjo history compare RUN RUN_B`, the earlier one first. Then:

1. The result: what they judged differently (`results`), and whether both were judged after a
   similar time (`cooling_minutes`). If not, say that this alone can explain a difference.
2. What was different (`variables`), the most important first. With `workflow` among them, say first
   that they were made in different ways; most other differences follow from that.
3. What nobody knows (`unknown`), in one sentence, not as a list. It may matter.
4. What may be concluded: exactly what `causal_note` allows, see the experimental method. Claim no
   cause beyond it, even if the person asks for one. Say how it could be found out.

`not_counted` is what follows from something else or lies within the plan. Leave it out unless asked.

**What have we learned?** `doughjo findings list`: each finding with its conditions, how sure it is and
on how many bakes it rests.

Exit 2: the two are different products and cannot be compared. Exit 3: there is no such run, or no
workspace. Only one bake so far: say that a second is needed, and show the first.
