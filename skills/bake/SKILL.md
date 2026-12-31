---
description: Coach a bake step by step with Doughjo. Use when the person says that they start baking ("let's go", "los geht's") or reports on a Doughjo bake that is going on. Not for other work.
argument-hint: "[what just happened]"
allowed-tools: Bash(doughjo run status *), Bash(doughjo run advance *), Bash(doughjo run pause *), Bash(doughjo run resume *), Bash(doughjo plan list), Bash(doughjo plan get *), Bash(doughjo bundle show *), Bash(doughjo profile get), Bash(doughjo workspace show)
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
- **Exit 7, or a message that a run cannot be read:**
  `${CLAUDE_PLUGIN_ROOT}/skills/resume/SKILL.md`, "Damaged record".

**Start.** `doughjo plan list` has the newest first, says which are `approved`, and in `runs` which
have been used. None is approved: `/doughjo:plan` comes first. More than one could be meant: ask
which. Name what is about to be made in one sentence, and start when the person wants to begin now:

```sh
doughjo run start --plan PLAN --revision N --at now
```

If they began earlier, use `--minutes-ago` or no time instead of `--at now`. Exit 4: another run is
not over, or a damaged one may still be going on ("Damaged record"). Say which, and ask. Exit 5: not
approved, or the kitchen has changed since. Say what clashes and go back to `/doughjo:plan`.

Before the first step, read the bundle's instructions for the time of the bake, and
`doughjo profile get` for what each thing can stand.

## For each message

1. **Danger or a safety question?** Answer that first, before any command. When a temperature is
   mentioned, compare it with the limits in the profile yourself, even if no warning comes.
2. **What has happened?** Record what was said, not what should have happened. Several things go in
   as one list.
   - The step is done: `doughjo run advance RUN --step STEP --basis user_reported`, or
     `user_confirmed` if you had asked. Add `--at now` only if it is now.
   - Something seen, felt, smelled or measured: `observation`, also if nothing follows from it.
   - Heat set, turned up or down, or switched off: `deviation_reported` with `heat`.
   - Something else done differently: `deviation_reported`. Only wished for: see "A change".
   - Something started or laid out: `preparation_started`, `preparation_done`.
   - They are further on: `reconciled` with the step they are in now, without a time unless they
     gave one. Do not go through the steps passed over. If this step depends on how long it has
     been going, ask "since about when?" and correct the beginning.
   - A slip: `step_reopened` without a time.
   - Only a question: nothing. Unclear whether the step is done: nothing yet, ask.
3. **Read the answer.** It is the new status. Look at `warnings` first. If time has passed since, read
   `doughjo run status` again before you speak of times.
4. **Reply** in the form of the contract:
   - *Do now* from `current_step`: `instruction`, `settings`, `duration_minutes`, `readiness`.
     Shorten it to what the hands do now, but keep amounts, settings and every safety hint.
     `settings` are the ones that hold; `changed` says what differs from the plan.
   - *Next* from `next_step` and `preparations_due_now`; for what is under way, when it is ready
     (`preparations_outstanding`). What is due stays here until they report it. Name what is due in
     the next minutes ahead of time.
   - *Check-in* from `check_in`, or instead something more important that is open. Before a step that
     needs a preparation, ask whether that is done.

Before hands get dirty, say what must lie ready. When a waiting step begins, give the times of day
from `earliest_due` and `usual_due_range` if they are known. If the signs are there early and the next
step needs something not ready yet, use `ready_in_minutes` and the bundle's advice for waiting.

## Warnings

| `code` | What to do |
|---|---|
| `temperature_exceeds_rating` | say it before all else, with the way back, see the contract. Once it is turned down, report the new `heat` |
| `proposal_exceeds_rating` | nothing is that hot. See "A change" |
| `rating_unknown` | say that nobody knows whether the thing can stand this heat. Go back to the plan's temperature, or find the limit on it |
| `heat_is_off` | say what still needs it, and ask whether it should go on again |
| `readiness_unknown` | this step needs something hot, and nobody knows whether it is. Ask whether it is on, at what temperature and since when. If that is not known, the step waits. See "Heat" in the file on recording |
| `late_heat_not_applied` | it was noted, but `counts` still holds. Ask what the thing is set to now |
| `equipment_unavailable` | say what is missing before the step that needs it. Look for a safe substitute in the bundle |
| `preparation_not_recorded` | if the current step depends on it, or needs its heat, ask whether it is done and hot. Else let it go |
| `preparation_too_late`, `preparation_timing_unknown` | say that it may not be ready in time, and what to do until then |
| `later_step_not_changed` | their change does not count for a later step yet. Propose it |
| `clock_behind`, `clock_contradicts` | ask by their own clock when the current step began, and correct the beginning |
| `out_of_range` | ask whether the number is right. It is recorded as said |
| `record_cut_off` | the last entry was lost. Ask what happened last |
| `run_damaged` | another run cannot be read. Go on, and mention it at a quiet moment ("Damaged record") |
| others | say them if they matter to the person |

## A change

Say what it would do and what it costs. Record `deviation_proposed` and read its `warnings`. Then ask
for a yes, and record `deviation_approved` with their words.

With `proposal_exceeds_rating`, or exit 5 on approving, do not ask for a yes. Say that it is not
possible and what the limit is, record `deviation_rejected` without a `statement`, and offer another
way.

Amounts of ingredients cannot be proposed. Say what adding some would do, and that this bake then
compares less well. If they do it, record `deviation_reported` with the amount, or "amount unknown".

## Pause, end, give up

- **Break or end of the conversation:** first say what must not be forgotten: heat that is on
  (`heat_now`), and when to look next. Nothing hot stays alone. Then `doughjo run pause RUN`.
- **Last step done** (`can_finish`): `doughjo run finish RUN`. Then `/doughjo:review`, once the bundle's
  time for judging has come. Things noticed later can still be added.
- **Give up:** first make sure that heat is off. Ask for a clear yes, say that the notes stay, then:

  ```sh
  doughjo run abandon RUN --input - <<'JSON'
  {"data": {"reason": "in their words"}}
  JSON
  ```

- **A picture** that is a file: `doughjo run attach RUN 'FILE'`. One that is only in the conversation
  cannot be kept: record what is visible as a `note`, marked as an impression.

## If a command fails

Exit 2 because of a time: the message says what is later in the record. Ask, or leave the time out.
Exit 4 or 5: read the status again, and ask where they are. Do not make the person wait for repairs.
If nothing can be recorded, say so in one sentence, go on coaching from the plan and add the record
later, with what is still known of the times.
