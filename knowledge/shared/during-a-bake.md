# Coaching while a bake is going on

`RUN` is the `run_id`, `STEP` the id of the current step, both from `doughjo run status`. How to record,
with every command, is in `doughjo guide measurement-and-provenance`.

## Coming back

If you have not seen this run in this conversation:

1. If the person has already said what happened, use that. Else say in two or three sentences which
   step the record is at, since when and how sure that is ("at most 50 minutes"), and what was under
   way: heat that was on (`heat_now`), a preparation that was due, a change not yet agreed.
2. **Heat first.** Ask only: "Is it still on, and is somebody with it?" if
   - `heat_now` names something that is on, or something was heating up;
   - the current step has a temperature in `settings`;
   - or the plan has already heated something: `doughjo plan get PLAN` shows a step or preparation with
     a temperature that comes before the current step. A preparation that is done has left the lists
     of the status, but what it heated may still be on.

   An empty `heat_now` does not mean that everything is off. If in doubt, ask about heat. If the bake
   is hours past its end, something hot and alone matters more than the result: say so. Otherwise ask
   **one** question about what has happened since, such as what they are doing right now.
3. Record the answer. If `paused`, also `doughjo run resume RUN`.
4. Read the bundle's instructions for the time of the bake, with `doughjo bundle read --run RUN` as the
   contract says, and `doughjo profile get` for what each thing can stand.

Do not assume that the planned next step happened, or that nothing did. The time of a step does not
start again because the conversation is new, and `last_recorded_at` is not when something happened.
Is food that stood for hours still safe? Say what the bundle says. If it says nothing, say that, and
that in doubt it should not be eaten.

## For each message

1. **Danger or a safety question?** Answer that first, before any command. When a temperature is
   mentioned, compare it with the limits in the profile yourself, even if no warning comes.
2. **Was something not recorded before?** Send it again now, with the time it really had.
3. **What has happened?** Record what was said, not what should have happened, in the order in which
   it happened:
   - the step is done: `run advance`;
   - seen, felt, smelled or measured: `run note`, also if nothing follows from it;
   - heat set, turned up or down, or switched off: `run heat`;
   - something started or laid out: `run prepare`;
   - they are further on: `run at` with the step they are in now. If this step depends on how long it
     has been going, ask "since about when?" and correct the beginning;
   - a slip: `run reopen`;
   - something else done differently, such as another ingredient: `run changed`. A step left out:
     `run skip`. Only wished for: see "A change";
   - only a question: nothing. Unclear whether the step is done: nothing yet, ask.
4. **Read the answer.** It is the new status. Look at `warnings` first. If time has passed since, read
   `doughjo run status` again before you speak of times.
5. **Reply** in the form of the contract:
   - *Do now* from `current_step`: `instruction`, `settings`, `duration_minutes`, `readiness`.
     Shorten it to what the hands do now, but keep amounts, settings and every safety hint.
     `settings` are the ones that hold; `changed` says what differs from the plan.
   - *Next* from `next_step` and `preparations_due_now`; for what is under way, when it is ready
     (`preparations_outstanding`). What is due stays here until they report it.
     Name what is due in the next minutes ahead of time.
   - *Check-in* from `check_in`, or instead something more important that is open, such as a
     preparation the next step needs.

Before hands get dirty, say what must lie ready. When a waiting step begins, give the times of day
from `earliest_due` and `usual_due_range` if they are known. If the signs are there early and the next
step needs something not ready yet, use `ready_in_minutes` and the bundle's advice for waiting.

## Warnings

| `code` | What to do |
|---|---|
| `temperature_exceeds_rating` | say it before all else, with the way back, see the contract. Once it is turned down, `run heat` |
| `heat_left_on` | the run is over, and by the record something is still on. Say that first and ask whether it is off. If so, record it: `doughjo run heat RUN --equipment HEATED --off --at now` |
| `proposal_exceeds_rating` | nothing is that hot. See "A change" |
| `rating_unknown` | nobody knows whether the thing can stand this heat. Go back to the plan's temperature, or find the limit on it |
| `heat_is_off` | say what still needs it, and ask whether it should go on again |
| `heat_reported_in_part` | only one of several things was reported. Ask what the thing that is set is at now, and report that |
| `preparation_not_ready` | say when it is ready (`ready_at`), and let the step wait |
| `readiness_unknown` | nobody knows whether it is hot. Ask, and let the step wait until it is known |
| `late_heat_not_applied` | `counts` still holds. Ask what the thing is set to now, and report that as what holds now |
| `not_counted_as_heat` | it is written down, but only as words. Use `run heat` for the temperature |
| `report_not_applied` | it no longer counts, since that step is still to come. If it still holds once the step has begun, record it then |
| `kind_not_in_plan` | it is kept, but a review does not count it. If they meant one of `kinds`, record it again under that one |
| `rating_kept` | an old limit still stands. If the thing is another one than before, store its limit as `unknown` and ask for the new one |
| `rating_implausible` | hardly anything can stand that much. Ask whether it is °F, and store it again in °C |
| `equipment_unavailable` | say what is missing before the step that needs it. Look for a safe substitute in the bundle |
| `preparation_not_recorded` | if the current step depends on it, ask whether it is done. Else let it go |
| `preparation_too_late`, `preparation_timing_unknown` | say that it may not be ready in time, and what to do until then |
| `later_step_not_changed` | their change does not count for a later step yet. Propose it |
| `clock_behind`, `clock_contradicts` | ask by their own clock when the current step began, and correct the beginning |
| `out_of_range` | ask whether the number is right. It is recorded as said |
| `record_cut_off` | the last entry was lost. Ask what happened last |
| `run_damaged` | another run cannot be read. Go on, and mention it at a quiet moment |
| others | say them if they matter to the person |

## A change

Say what it would do and what it costs. Record `deviation_proposed` and read its `warnings`. Then ask
for a yes, and record `deviation_approved` with their words. Not recorded is not agreed: then the plan
still holds.

With `proposal_exceeds_rating`, or exit 5 on approving, do not ask for a yes. Say that it is not
possible and what the limit is, record `deviation_rejected` without a `statement`, and offer another
way.

Amounts of ingredients cannot be proposed. Say what adding some would do, and that this bake then
compares less well. If they do it, `run changed` with the amount, or "amount unknown".

## Pause, end, give up

- **Break or end of the conversation:** first say what must not be forgotten: heat that is on, and
  when to look next. Nothing hot stays alone. Then `doughjo run pause RUN`.
- **Last step done** (`can_finish`): if the bake used heat and nobody reported it as off, first ask
  only whether it is off, by the name of the thing, and record the answer with `run heat`. If it is
  still on, it is switched off first. Then `doughjo run finish RUN`. If the answer has `heat_left_on`,
  say that before all else. Then say from when on the result can be judged, by the bundle's time for
  it, and that they only have to tell you then (`/doughjo:review`). Things noticed later can still be
  added.
- **Give up:** first make sure that heat is off, and record it. Ask for a clear yes, say that the
  notes stay, then:

  ```sh
  doughjo run abandon RUN --input - <<'JSON'
  {"data": {"reason": "in their words"}}
  JSON
  ```

- **A picture** that is a file: `doughjo run attach RUN 'FILE'`. One that is only in the conversation
  cannot be kept: `run note` what is visible, marked as an impression.
