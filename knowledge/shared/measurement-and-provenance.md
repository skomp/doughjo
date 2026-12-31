# What to record, and how sure it is

Read this before recording anything about a run. `RUN` is the `run_id`, `STEP` the id of the
current step, both from `doughjo run status`.

## Times

Physical time runs on during a pause, a night or a closed laptop. Record when something happened,
not when you were told. All commands below take the same times:

| The person says | Add |
|---|---|
| "done", "just now", at this moment | `--at now` |
| "about ten minutes ago" | `--minutes-ago 10` |
| "at half past nine" | `--at 2026-01-31T09:30:00+01:00 --precision approximate`, with the offset seen in `now` of the status |
| "a while ago", "earlier", nothing about time | no time at all. It is kept as unknown |

- Never fill in a time to make a duration come out. If the time matters for what to do next, ask
  once; else use the signs.
- "Done" in a message that arrives long after the step could have ended is not "now". Ask, or leave
  the time out.
- A note, or a preparation that heats nothing, from before the last recorded time needs `--late` as
  well. For heat see below.
- If a time is refused because it does not fit the record, say what the record has and ask. If the
  person does not know, record without a time.
- Warning `clock_contradicts` or `clock_behind`: the computer's clock does not fit the record. Ask
  what time the current step began, by the person's own clock, and correct it as shown below.
  Until then, speak of no elapsed time.
- `elapsed.minutes` may be null. Then say so. With `at_most`, say "at most … minutes".

## The commands

One call each, in the order in which things happened. The text in quotes is what the person said, with
nothing added; what was not said is left out.

**A step is done.**

```sh
doughjo run advance RUN --step STEP --basis user_reported --at now
```

`user_reported`: they told you themselves. `user_confirmed`: you asked and they said yes. There is no
third way: a step is not done because its time is over or because you expected it.

**Something was seen, felt, smelled, tasted or measured.** A note never moves the run. It is also right
after the end of a run.

```sh
doughjo run note RUN --at now --text 'Sticks to the bowl'
doughjo run note RUN --at now --kind MEASUREMENT --value 24.5 --text 'In the middle'
```

`MEASUREMENT` is a `kind` from `measurements` of the step, in its unit. Do not turn "warm" into a
number. Not measured? Then there is no number to record.

**Something was started or laid out.**

```sh
doughjo run prepare RUN --preparation PREPARATION --started --at now
doughjo run prepare RUN --preparation PREPARATION --done --at now
```

**They are further on than the record.** Name the step they are in now, not the ones passed over. The
time is when that step *began*, so never use "now" for "it is already in". Give one only if the person
did. If they also say when an earlier step ended, put that into a note.

```sh
doughjo run at RUN --step LATER_STEP --reason 'It is in already'
```

**A step was recorded as over by mistake.** Name the step to go back to, without a time. The earlier
start counts again. Only the last ending can be taken back.

```sh
doughjo run reopen RUN --step LAST_STEP --reason 'Reported by mistake'
```

**The beginning of the current step turns out to be known, or was wrong.**

```sh
doughjo run at RUN --step STEP --correct --minutes-ago 5
```

If the time is refused, nothing was changed and **the old time still stands**. Do not calculate from
it. Send it again without a time: the beginning is then unknown. The first step began with the run,
so its beginning cannot be corrected.

**Something else was done in another way than planned,** such as an extra or another ingredient. Give
the amount, or say that it is unknown. For heat there is `run heat`.

```sh
doughjo run changed RUN --at now --statement 'I added a spoon of water, amount unknown'
```

**The current step is left out.**

```sh
doughjo run skip RUN --step STEP --reason 'No time for it' --at now
```

## Heat

What a heated thing is set to is reported whichever step the person is at. It then counts for every
step and preparation that uses the thing, and the answer says at once what cannot stand it.

```sh
doughjo run heat RUN --equipment HEATED --temperature 240 --at now --statement 'I set it to 240'
doughjo run heat RUN --equipment HEATED --off --at now
```

- `HEATED` is the id of **the thing that is set**, not of what lies in it or on it. The ids are the
  keys of `equipment` in `doughjo plan get PLAN`; a wrong one is refused with a list of the right
  ones.
- Turned up, down or back to the plan: a new report with the new number.
- The newest report counts. If you are not sure that it still holds, ask: "What is it set to now?"
- **Told afterwards, and it still holds,** but the time is before the last record: leave out both the
  time and `--late`. The time goes into `--statement` or `--note`. Never use "now" instead. `--late`,
  with its time, is only for something that was so earlier and is no longer so.
- Switched on again: first the heat, then the preparation. The other way round, nobody knows when it
  is ready:

```sh
doughjo run heat RUN --equipment HEATED --temperature 220 --at now --statement 'On again'
doughjo run prepare RUN --preparation PREPARATION --started --at now
```

- `heat_now` lists what was reported, with the thing, its temperature or `off`, and since when. An
  empty list means that nobody said anything, not that everything is off.
- That it is set right does not say that it is hot. If `ready_in_minutes` is null, nobody knows, and
  `ready_reason` says why. Do not name a time. Ask first whether it is on. If it is, ask in the next
  message what it is set to, then since when. If you may ask only one thing: "Has the signal that it is
  hot come yet?" If the person does not know, the step waits for the sign that it is hot, such as its own
  signal, or for the full heating time from now.
- Once the person has seen the sign: `run prepare` with `--done --at now`. Without "now" it does not
  count as ready.

## What needs JSON

There is no short form for these. Each line is one event for this command, and Claude Code asks the
person before it runs:

```sh
doughjo run event RUN --input - <<'JSON'
{"type": "deviation_approved", "data": {"proposal_id": "PROPOSAL", "statement": "yes, do that"}}
JSON
```

```jsonl
{"type": "deviation_proposed", "data": {"reason": "Browns too fast", "impact": "Takes longer", "changes": [{"step_id": "LATER_STEP", "field": "settings.temperature_c", "to": 200}]}}
{"type": "deviation_rejected", "data": {"proposal_id": "PROPOSAL"}}
{"type": "observation", "data": {"kind": "correction", "corrects": "EVENT", "note": "It was 26, not 24"}}
```

- **`deviation_proposed`** is for a step or preparation that is not over. `field` is
  `settings.<name>`, `duration_minutes` or `instruction`. The answer lists it in `open_deviations`
  with its id, and says in `warnings` what speaks against it. A change is agreed only when the
  person's yes is recorded with `deviation_approved`.
- **`deviation_rejected`**: with their words as `statement` if they said no. Leave `statement` out if
  it was not possible in the first place.
- A setting other than heat, a duration or an instruction was changed already: `run changed`. If it
  is to count for a step still to come, propose it as well.
- A wrong record is never edited. Correct it with a `correction` that names the event, or with
  `run reopen`.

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
