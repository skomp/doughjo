---
description: Explain why something in baking works as it does, from the knowledge of the installed Doughjo bundle. Use when the person asks why, or how to tell, about their bake ("Why did it crack while baking?", "Woran sehe ich, dass es fertig gebacken ist?"). Only for baking with a bundle that is there. A wish to learn to make a product belongs to doughjo:start.
argument-hint: "[your question]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo bundle read *), Bash(doughjo workspace show), Bash(doughjo run status), Bash(doughjo calc *)
---

# Learn

First read `doughjo guide coaching-contract` and follow it, and
"Knowledge and its sources" in `doughjo guide measurement-and-provenance`.
**Run each `doughjo` command in a call of its own, with nothing beside it:** no `;`, `&&`, `echo` or
`cd`. The exit code is shown anyway.

This changes nothing: no record, no profile, no plan.

1. `doughjo run status`. If a bake is going on, its bundle counts:
   `doughjo bundle read --run RUN bundle.json`. Else take the selected one: `doughjo workspace show`,
   then `doughjo bundle read BUNDLE bundle.json`. Choose the one or two `knowledge` files that fit the
   question, by name, and read those only, in the same way. No bundle: say that you have
   no checked knowledge here, offer to set one up, and go on with `/doughjo:setup` when they agree.
2. Answer in a few sentences: the answer first, then why, then what the person can see or try
   themselves. Use their own bake as the example if there is one.
3. Say where it comes from and how sure the file is of it: a source it names, a rule of thumb, or a
   guess. Not covered: say so. Do not fill the gap from another product. Where a recipe comes from stands
   in its published recipe, if it has one; the contract names the guide for that.
4. A number that must be worked out comes from `doughjo calc`. If a value is missing, say which. Do not
   assume it.
5. Offer one small thing to observe at the next bake, if it helps. No course unless asked for.

If a bake is going on, keep it to three or four sentences and end with the open
check-in of the current step. The question itself moves nothing.
