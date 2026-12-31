---
description: Explain why something in baking works as it does, from the knowledge of the installed Doughjo bundle. Use for a "why" or "how do I tell" question about the person's bake with Doughjo.
argument-hint: "[your question]"
allowed-tools: Bash(doughjo workspace show), Bash(doughjo run status), Bash(doughjo bundle show *), Bash(doughjo calc *)
---

# Learn

First read `${CLAUDE_PLUGIN_ROOT}/knowledge/shared/coaching-contract.md` and follow it, and
"Knowledge and its sources" in `${CLAUDE_PLUGIN_ROOT}/knowledge/shared/measurement-and-provenance.md`.

This changes nothing: no record, no profile, no plan.

1. `doughjo run status`. If a bake is going on, its bundle counts: `doughjo bundle show --run RUN`.
   Else take the selected one: `doughjo workspace show`, then `doughjo bundle show BUNDLE`. From
   `bundle.json` in that folder choose the one or two `knowledge` files that fit the question, by
   name. Read those only. No bundle: say that you have
   no checked knowledge here, and point to `/doughjo:setup`.
2. Answer in a few sentences: the answer first, then why, then what the person can see or try
   themselves. Use their own bake as the example if there is one.
3. Say where it comes from and how sure the file is of it: a source it names, a rule of thumb, or a
   guess. Not covered: say so. Do not fill the gap from another product.
4. A number that must be worked out comes from `doughjo calc`. If a value is missing, say which. Do not
   assume it.
5. Offer one small thing to observe at the next bake, if it helps. No course unless asked for.

If a bake is going on, keep it to three or four sentences and end with the open
check-in of the current step. The question itself moves nothing.
