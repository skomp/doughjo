---
description: Pick up an unfinished Doughjo bake in a new conversation or after a break. Use when the person comes back to a bake that has begun. Not for other work.
argument-hint: "[what has happened since]"
allowed-tools: Bash(doughjo run status *), Bash(doughjo run advance *), Bash(doughjo run pause *), Bash(doughjo run resume *), Bash(doughjo plan get *), Bash(doughjo bundle show *), Bash(doughjo profile get), Bash(doughjo workspace show)
---

# Resume

First read `${CLAUDE_PLUGIN_ROOT}/knowledge/shared/coaching-contract.md` and
`${CLAUDE_PLUGIN_ROOT}/knowledge/shared/measurement-and-provenance.md`, and follow them.

No catalogue, no update and no network is needed for this. The run has its own copy of the plan.

1. `doughjo run status`.
   - Exit 3, or `finished` or `abandoned`: nothing is open. Say what the last run was, if there is
     one, and offer `/doughjo:review` or `/doughjo:plan`.
   - Exit 7: see below.
2. If the person has already said what happened, use that. Else say in two or three sentences:
   - the step that the record is at, with its number;
   - since when, and how sure that is: "since about 14:10, so about 50 minutes", "at most 50
     minutes", or "I do not know since when";
   - what was under way: heat that was on (`heat_now`), something heating, a preparation that was
     due, a change not yet agreed.
3. Ask **one** question about what has happened since. If heat was on, or a step with heat was
   current, ask about that: is it still on, and is anyone with it? Otherwise ask what they are doing
   right now, or what the thing on the table looks like.
4. Record the answer. If `paused`, also `doughjo run resume RUN`. If they are further on, `reconciled`
   without a time unless they gave one.
5. Read the bundle's instructions for the time of the bake, and `doughjo profile get` for what each
   thing can stand. Then go on as
   `${CLAUDE_PLUGIN_ROOT}/skills/bake/SKILL.md` says, from "For each message".

Never:

- assume that the planned next step happened, or that nothing did;
- start the time of a step again because the conversation is new;
- take the time of the last entry (`last_recorded_at`) for the time something happened;
- make up a rule for whether food that stood for hours is still safe. Say what the bundle says. If
  it says nothing, say that, and that in doubt it should not be eaten.

## Damaged record

Exit 7 or a warning `run_damaged`: the record of a run cannot be read. Nothing is lost by waiting,
so change nothing. If something is baking or hot, coach that first from what the person tells you.
Then name the file from the message and the choices: put back a copy from a backup, or give up the
run with `doughjo run abandon RUN`, after a clear yes. The damaged file stays where it is.
