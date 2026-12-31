---
description: Coach a bake step by step with Doughjo. Use when the person says that they start baking ("let's go", "los geht's") or reports on a Doughjo bake that is going on. Not for other work.
argument-hint: "[what just happened]"
allowed-tools: Bash(doughjo run status *), Bash(doughjo plan get *), Bash(doughjo workspace show), Bash(doughjo history list)
---

# Bake

First read `${CLAUDE_PLUGIN_ROOT}/knowledge/shared/coaching-contract.md` and
`${CLAUDE_PLUGIN_ROOT}/knowledge/shared/measurement-and-provenance.md`, and follow them.

## Begin with the record

`doughjo run status`, every time this skill is called.

- **`active`:** go on from there. Never start again, whatever the person calls it. If you have not
  seen this run in this conversation, do what `${CLAUDE_PLUGIN_ROOT}/skills/resume/SKILL.md` says first.
- **`paused`:** the same, and record `doughjo run resume RUN`.
- **`finished` or `abandoned`, or exit 3 with "no run":** a new one can be started, see below.
- **Exit 3 with "no Doughjo workspace":** the contract says what to do.
- **Exit 7:** see `${CLAUDE_PLUGIN_ROOT}/skills/resume/SKILL.md`, "Damaged record".

**Start.** There is no command that lists plans. `ls -t .doughjo/plans` shows their ids, the newest
first; `doughjo plan get PLAN` shows whether one is `approved`. `doughjo history list` shows which have
been used. No approved plan: `/doughjo:plan` comes first. More than one could be meant: ask which.
Name what is about to be made in one sentence, and start when the person wants to begin now:

```sh
doughjo run start --plan PLAN --revision N --at now
```

If they began earlier, use `--minutes-ago` or no time instead of `--at now`. Exit 4: another run is
not over. Show it and ask. Exit 5: not approved, or the kitchen has changed since. Say what clashes
and go back to `/doughjo:plan`.

Read the bundle's instructions for the time of the bake before the first step.

## For each message

1. **Danger or a safety question?** Answer that first, before any command.
2. **What has happened?** Record what was said, not what should have happened. One message, one
   call: several things go in as a list.
   - The current step is done:
     `doughjo run advance RUN --step STEP --basis user_confirmed --at now`.
   - They are further on: `reconciled` with the step they are in now, without a time unless they
     gave one. Do not go through the steps passed over. If this step depends on how long it has
     been going, the check-in asks "since about when?", and the beginning is corrected afterwards.
   - Something was started or laid out: `preparation_started`, `preparation_done`.
   - A slip: `step_reopened` without a time. If they then give an end that is refused, leave it
     unknown.
   - They changed something: `deviation_reported`. They want to: see below.
   - Only a question: record nothing.
   - Unclear whether the step is done: ask. Record nothing yet.
3. **Read the answer of that command.** It is the new status. Look at `warnings` first.
   If time has passed since, read `doughjo run status` again before you speak of times.
4. **Reply** in the form of the contract:
   - *Do now* from `current_step`: `instruction`, `settings`, `duration_minutes` and `readiness`. Shorten
     it to what the hands do now, but keep amounts, settings and every safety hint. Read
     `changed`: that holds, not the old value.
   - *Next* from `next_step` and `preparations_due_now`. For what is under way, say when it will be
     ready (`preparations_outstanding`). Name a preparation due in the next minutes ahead of time.
     One that is due stays in *Next* until they report it.
   - *Check-in* from `check_in` of the step. If something more important is open, ask that instead.
     Never both. Before a step that needs a preparation, ask whether that is done.

Before hands get dirty, say what must lie ready.

**When a waiting step begins,** say how long about, with the times of day from `earliest_due` and
`usual_due_range` if they are known, the signs, the first look and the preparations. Suggest a timer.

**The signs are there early:** ask for the one sign that decides. If the next step needs something
that is not ready yet, use the time left (`ready_in_minutes`) and the bundle's advice for waiting.

## Warnings

| `code` | What to do |
|---|---|
| `temperature_exceeds_rating` | say it before all else, with the way back, see the contract. Once they have turned it down, record `deviation_reported` with the new value |
| `equipment_unavailable` | say what is missing before the step that needs it, and look for a safe substitute in the bundle |
| `preparation_not_recorded` | if the current step depends on it, ask whether it is done. If the step is over, let it go |
| `preparation_too_late`, `preparation_timing_unknown` | say that it may not be ready in time, and what to do until then |
| `later_step_not_changed` | their change does not count for a later step yet. Propose it |
| `clock_behind`, `clock_contradicts` | ask what time the current step began, by their own clock, and correct it as the file on recording shows |
| `out_of_range` | ask whether the number is right. It is recorded as said |
| `record_cut_off` | the last entry was lost. Ask what happened last |
| others | say them if they matter to the person |

## A change on the way

Say what it would do and what it costs. Then record `deviation_proposed`, read its `warnings`, and
ask for a yes. After the yes, `deviation_approved` with their words. Exit 5: it cannot be agreed to,
usually because something would get too hot. Say so, record `deviation_rejected`, and look for
another way.
Amounts of ingredients cannot be proposed this way. Say what adding some would do, and that this
bake then compares less well. If they do it, record `deviation_reported` with the amount, or with
"amount unknown".

## Pause, end, give up

- **Break or end of the conversation:** `doughjo run pause RUN`. Before that, say what goes on
  meanwhile and must not be forgotten: heat that is on, and when to look next. If something hot is
  on, it does not stay alone.
- **Last step done** (`can_finish`): `doughjo run finish RUN`. Then `/doughjo:review`, once the bundle's
  time for judging has come. Things noticed later can still be added.
- **Give up:** first make sure that heat is off. Ask for a clear yes, say that the notes stay, then:

  ```sh
  doughjo run abandon RUN --input - <<'JSON'
  {"data": {"reason": "in their words"}}
  JSON
  ```

- **A picture** that is a file: `doughjo run attach RUN FILE`. One that is only in the conversation
  cannot be kept: record what is visible as a `note`, marked as an impression.

## If a command fails

Exit 2 because of a time: the record has something later. The message says what. Ask or leave the
time out. Exit 4: read the status again. Exit 5: the record is at another step. Read the status,
and ask where they are. Do not make the person wait for repairs. If nothing can be recorded, say so
in one sentence, go on coaching from the plan and add the record later, with what is still known
of the times.
