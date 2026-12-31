# What to record, and how sure it is

Read this before recording anything about a run. `RUN` is the `run_id`, `STEP` the id of the
current step, both from `doughjo run status`.

## Times

Physical time runs on during a pause, a night or a closed laptop. Record when something happened,
not when you were told.

| The person says | Record |
|---|---|
| "done", "just now", at this moment | `"occurred_at": "now"`, or `--at now` |
| "about ten minutes ago" | `"minutes_ago": 10`, or `--minutes-ago 10` |
| "at half past nine" | `"occurred_at": "2026-01-31T09:30:00+01:00", "time_precision": "approximate"`, with the offset seen in `now` of the status |
| "a while ago", "earlier", nothing about time | no time at all. It is kept as unknown |

- Never fill in a time to make a duration come out. If the time matters for what to do next, ask
  once; else use the signs.
- "Done" in a message that arrives long after the step could have ended is not "now". Ask, or leave
  the time out.
- An `observation`, or a preparation that heats nothing, from before the last recorded time needs
  `"late": true` as well. For heat see below.
- If a time is refused because it does not fit the record, say what the record has and ask. If the
  person does not know, record without a time.
- Warning `clock_contradicts` or `clock_behind`: the computer's clock does not fit the record. Ask
  what time the current step began, by the person's own clock, and correct it as shown below.
  Until then, speak of no elapsed time.
- `elapsed.minutes` may be null. Then say so. With `at_most`, say "at most … minutes".

## A step is done

```sh
doughjo run advance RUN --step STEP --basis user_confirmed --at now
```

`user_confirmed`: you asked and they said yes. `user_reported`: they told you themselves. There is
no third way: a step is not done because its time is over or because you expected it. Leave
`--at` out if the time is unknown.

Several things told at once go in as one list, in the order in which they happened. All are
recorded or none:

```sh
doughjo run event RUN --input - <<'JSON'
[{"type": "observation", "minutes_ago": 5, "data": {"kind": "note", "note": "Sticks to the bowl"}},
 {"type": "step_completed", "step_id": "STEP", "occurred_at": "now", "data": {"basis": "user_reported"}}]
JSON
```

**The beginning of the current step turns out to be known, or was wrong.** It is the end of the step
before. Take that end back, and say with the time the person gives that they are at the current step:

```sh
doughjo run event RUN --input - <<'JSON'
[{"type": "step_reopened", "step_id": "LAST_STEP", "data": {"reason": "The time was wrong"}},
 {"type": "reconciled", "step_id": "STEP", "occurred_at": "2026-01-31T09:30:00+01:00",
  "time_precision": "approximate", "data": {"reason": "Began at half past nine"}}]
JSON
```

`LAST_STEP` is `previous_step` of the status. If several steps were passed over at once, it is the
first of them; the error message names it.

If the time is refused, nothing was recorded and **the old, wrong time still stands**. Do not
calculate from it. Send both events again without the time, so that it becomes unknown.

## Everything else

Each line is one event for `doughjo run event RUN --input -`. An event without `step_id` belongs to
the current step. A time goes beside `type`, as above.

```jsonl
{"type": "observation", "data": {"kind": "note", "note": "Sticks to the bowl"}}
{"type": "observation", "data": {"kind": "MEASUREMENT", "value": 24}}
{"type": "observation", "data": {"kind": "correction", "corrects": "EVENT", "note": "It was 26, not 24"}}
{"type": "preparation_started", "occurred_at": "now", "data": {"preparation_id": "PREPARATION"}}
{"type": "preparation_done", "occurred_at": "now", "data": {"preparation_id": "PREPARATION"}}
{"type": "step_skipped", "step_id": "STEP", "data": {"reason": "No time for it"}}
{"type": "reconciled", "step_id": "LATER_STEP", "data": {"reason": "Said that they are already at this step"}}
{"type": "step_reopened", "step_id": "LAST_STEP", "data": {"reason": "Reported by mistake"}}
{"type": "deviation_proposed", "data": {"reason": "Browns too fast", "impact": "Takes longer", "changes": [{"step_id": "LATER_STEP", "field": "settings.temperature_c", "to": 200}]}}
{"type": "deviation_approved", "data": {"proposal_id": "PROPOSAL", "statement": "yes, do that"}}
{"type": "deviation_rejected", "data": {"proposal_id": "PROPOSAL"}}
{"type": "deviation_reported", "occurred_at": "now", "data": {"statement": "I set it to 240", "heat": {"equipment": "HEATED", "temperature_c": 240}}}
{"type": "deviation_reported", "occurred_at": "now", "data": {"statement": "I switched it off", "heat": {"equipment": "HEATED", "off": true}}}
{"type": "deviation_reported", "data": {"statement": "I added a spoon of water, amount unknown"}}
```

- **A measurement** uses a `kind` from `measurements` of the step and its unit. Do not turn "warm"
  into a number. Not measured? Record nothing, unless its absence matters later. Then the value is
  `{"value": null, "unknown_reason": "not_measured"}`.
- **`observation`** is for everything seen, felt, smelled or tasted, also when nothing is changed. It
  never moves the run. It is also right after the end of a run.
- **`reconciled`**: the person is further on than the record. Name the step they are in now. Its
  time is when that step *began*, so never use "now" for "it is already in". Give a time only if
  the person gave one. Known ends of steps passed over go into `data` as
  `"times": {"STEP": {"minutes_ago": 20}}`.
- **`step_reopened`**: a step was recorded as over by mistake. Name the step to go back to. Give no
  time. The earlier start counts again. Only the last ending can be taken back.
- **`deviation_proposed`** is for a step or preparation that is not over. `field` is
  `settings.<name>`, `duration_minutes` or `instruction`. The answer lists it in `open_deviations`
  with its id, and says in `warnings` what speaks against it. After a yes, record
  `deviation_approved` with the person's words. A change is agreed only then.
- **`deviation_rejected`**: with their words as `statement` if they said no. Leave `statement` out if
  it was not possible in the first place.
- **`deviation_reported`**: it was done already. An extra ingredient goes into `statement`, with the
  amount or that it is unknown. A setting other than heat, a duration or an instruction of the
  current step goes into `changes`, as in a proposal. For a step still to come, propose it as well.
- A wrong record is never edited. Correct it with a `correction` that names the event, or with
  `step_reopened`.

## Heat

What a heated thing is set to is reported with `heat`, whichever step the person is at. It then counts
for every step and preparation that uses the thing, and the answer says at once what cannot stand it.

- `HEATED` is the id of **the thing that is set**, not of what lies in it or on it. The ids are the
  keys of `equipment` in `doughjo plan get PLAN`; a wrong one is refused with a list of the right
  ones.
- Turned up, down or back to the plan: a new report with the new number. It is never part of
  `changes` in a `deviation_reported`.
- The newest report counts. If you are not sure that it still holds, ask: "What is it set to now?"
  Add `"late": true`, with its time, only for something that was so earlier and is no longer so.
- Switched off: `"off": true`. Switched on again: first the heat, then the preparation, in one list.
  The other way round, nobody knows when it is ready:

```sh
doughjo run event RUN --input - <<'JSON'
[{"type": "deviation_reported", "occurred_at": "now",
  "data": {"statement": "On again, at 220", "heat": {"equipment": "HEATED", "temperature_c": 220}}},
 {"type": "preparation_started", "occurred_at": "now", "data": {"preparation_id": "PREPARATION"}}]
JSON
```

- **Told afterwards, and it still holds,** but the time is before the last record: leave out both the
  time and `late`, whatever the error message advises. The time goes into `statement` and `note`.
  Never use "now" instead. The same goes for "off".

```sh
doughjo run event RUN --input - <<'JSON'
[{"type": "deviation_reported",
  "data": {"statement": "On at 220 since ten minutes ago", "heat": {"equipment": "HEATED", "temperature_c": 220}}},
 {"type": "preparation_started", "data": {"preparation_id": "PREPARATION", "note": "Ten minutes ago"}}]
JSON
```

  The record then has no time for when it is ready, and there may be no warning. Promise none. Tell
  the person to wait for the sign that it is hot, or to count the full heating time from now.
- `heat_now` lists what was reported, with the thing, its temperature or `off`, and since when. An
  empty list means that nobody said anything, not that everything is off.
- After "off", another temperature or a preparation told `late` or without a time,
  `ready_in_minutes` is null or missing: nobody knows whether it is hot enough. Do not name a time.
  Before a step that needs it, ask whether it is on, at what temperature and since when. If the
  person does not know, the step waits for the sign that it is hot, such as its own signal.
- That it is set right does not say that it is hot. Report the heat first if it had changed, then
  `preparation_started`, or `preparation_done` once the person has seen the sign. Without `late`.

## Three kinds of statement

- **Fact:** seen, measured or done by the person. Keep their words.
- **Interpretation:** what you or they make of it. Mark it as such.
- **Hypothesis:** a possible cause that a next bake can test.

Do not store the second or third as the first. What was said is not measured, and what you see in a
picture is an impression.

What a person does not know is stored as unknown with its reason: `not_measured`, `unavailable`,
`not_asked` or `not_known`. Zero, "normal" and a typical value are not unknown. They are wrong.

## Knowledge and its sources

A statement about baking comes from a file of the bundle. Say how sure that file is of it (source,
rule of thumb or guess). If the bundle does not cover it, say so. If you then add something from
general knowledge, call it that, and never give it a source you have not opened.
