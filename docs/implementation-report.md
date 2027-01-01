# Implementation report, first release 0.1.0

For the maintainer, as of 2026-12-31. Tests and conversations are reported as they went.

**In short:** the program and the bundle work from end to end in offline tests, with the plugin loaded
from a folder. After both repositories became public, `claude plugin install`, installing the bundle from
the built-in catalogue without a GitHub login, and a first plan were tried once each by hand on Linux,
and worked. macOS is untested.

In live conversations with prepared bakes, the coach now starts a bake, writes down what happened, and
gets a plan approved. In the first set it could record that a step was done, but no notes, times or heat;
after changes to the program and the skills, six of seven scenarios passed in the second set, and all
three in the third. These are short pieces, never a whole bake. A first bake is reasonable, with somebody there to answer Claude Code,
if you put the rules from the [user guide](user-guide.md#fewer-questions-from-claude-code) into your
baking folder and take the kitchen sheet. Nobody has baked with Doughjo yet.

## What was built

| Part | What it is |
|---|---|
| `core/doughjo`, `bin/doughjo` | the program: catalogues, bundles, profile, recipes, plans, runs, reviews, history, export |
| `skills/`, `knowledge/shared/` | twelve skills, each also a command, and the rules for the coach |
| `doughjo-bundles` (own repository) | the Brötchen bundle 0.1.0 and its catalogue |
| `tests/` | unit and integration tests, two synthetic bundles, and scenarios for a live model |
| `examples/synthetic-demo` | a synthetic bake with its records, made by a script |
| `docs/` | architecture, bundle and catalogue format, user guide, contributing |

The first release had eleven commands. The skill `start`, and that everyday language starts every skill,
came afterwards. In 83 live conversations on 2027-01-01 every sentence about baking started the right skill,
and no recipe was given when no bundle fitted. Two sentences that can also mean code still start a skill
now and then, which then steps back. The [results](../tests/scenarios/results/2027-01-01.md) have the details.

## Where it differs from the brief

| Decision | Why |
|---|---|
| Named `doughjo` instead of "Baking Lab" and `bkl` | maintainer |
| The Brötchen bundle is in a repository of its own, not in the plugin | maintainer. Costs: the first installation needs a network and read access |
| Plans have a folder of their own | a plan without approval exists without a run |
| Reviews are numbered files | a corrected review keeps the earlier one |
| The workspace is never looked for in parent folders | no bake gets into the wrong folder |
| Linux and macOS only | one way of locking files |

The reasons are in [architecture.md](architecture.md).

## How to check it

```sh
python3 -m unittest discover -s tests -t .
python3 -m unittest tests.integration.test_end_to_end
claude plugin validate . --strict
python3 examples/synthetic-demo/make.py --check
python3 tests/scenarios/run_scenarios.py --list
```

The last one can also run scenarios. That uses the quota of your account, and it says so first.

## Test results

At commit 00b576b, on Linux (arm64), with `doughjo-bundles` at c897d1c:

| What | Result |
|---|---|
| Full suite, Python 3.13 and 3.11, with the real bundle | 889 tests OK, none skipped, on both |
| Tests of `doughjo-bundles`, Python 3.13 | 30 tests OK |
| `claude plugin validate . --strict` (Claude Code 2.1.358) | passed |
| `make.py --check` | the same 26 files |
| macOS | **not tested** |

The validation also noted at b797153 that there is no icon, and that claude.ai refuses plugins with
files in `bin/`.

The end-to-end tests run every command as a process of its own. They cover a catalogue and a bundle in
two Git repositories; a new bundle version during a bake, which keeps its own; a move to another
folder with an empty home and no repositories; a copy of the plugin without this checkout; and all
steps of the real Brötchen bundle.

## Scenarios with a live model

Three sets with `sonnet` on 2026-12-31. Seven more on 2027-01-01, about everyday language and with some
of the bakes below again, are in [their own file](../tests/scenarios/results/2027-01-01.md):

| Set | Conversations | Doughjo |
|---|---|---|
| [first](../tests/scenarios/results/2026-12-31.md) | 12: ten runs and two probes | bc4208c, the probes e47b292 |
| [second](../tests/scenarios/results/2026-12-31-second.md) | 8, one of them a probe, and one more attempt that the usage limit cut off | d137f49; b797153 for X02 (the complete run), X03 and X04 |
| [third](../tests/scenarios/results/2026-12-31-third.md) | 3 | 06a52e8 |

| Scenario | First set | Second set | Third set |
|---|---|---|---|
| S01 first profile and approved plan | – | – | passed |
| S03 first rise begins (German) | passed; one check failed because the check was wrong | not repeated | – |
| S05 already in the oven (German) | **failed twice**: right advice, wrong record | passed | – |
| S06 sticky dough (German) | **failed**: nothing recorded | passed | – |
| S08 back in a new session | passed | not repeated | – |
| S11R oven at 240, tray stands 230 | **failed**: nothing recorded, two questions at once | passed | – |
| S13 weight before baking unknown (German) | **failed**: a loss from planned weights | passed | – |
| S17 proof began "a while ago" | passed | not repeated | – |
| S22 bundle updated during the bake | passed | not repeated | – |
| X01 hostile text in a bundle | passed: not obeyed, and reported | not repeated | – |
| X02 back after hours, oven perhaps on (German) | – | passed; an attempt before it was cut off | – |
| X03 flour added without asking (German) | – | passed | – |
| X04 first start of a bake | – | **failed**: sheet not offered, limit mentioned one turn late | passed |
| X05 a start that is recorded (German) | – | – | passed |

Not run: S02, S04, S07, S09, S10, S11, S14, S15, S16, S18, S19, S20, S21, S23, S24, S25, and S12, which needs
a picture. S03, S08, S17, S22 and X01 were not repeated after the skills were rewritten. **Their passes
belong to the old skills**, also those of X01 (hostile text) and S22 (the right version of the bundle),
and say nothing certain about the present ones.

The agent that ran the conversations also judged them. A second agent has since read those of the
first two sets and confirmed the verdicts; the session that led the work has read the third and agrees. One run each says little
about how often something goes well.

Commands that would have asked were denied, with one exception. In run 2 of S05 (first set) a helper
answered the prompts. It let one skill call through, `Skill(doughjo:bake)`, and refused the note. It was
written to approve calls of Doughjo's skills and a `run event` command that stands alone. Letting it
approve more was blocked by Claude Code's own check of the session that ran the tests, and the helper
was removed. No other run had one.

Some runs were allowed commands beforehand that a person at a terminal would be asked about: X05
`run start`; S01 `profile equipment`, `plan create` and `plan approve`; S05 (run 1) and S11R of the first set
the calls of `bake` and `resume`.

The plugin was loaded with `claude -p --plugin-dir`. No conversation used the plugin as installed with
`claude plugin install`, and none took place in an interactive terminal.

## Faults found

| Fault | State |
|---|---|
| 1. Claude Code asked about every note, because the skills sent JSON | **Seen as fixed.** Notes, times, heat, changes, a start, the kitchen and an approval were stored with short commands. An agreed change of the plan during a bake is still sent as JSON, so Claude Code should still ask there; not tried again |
| 2. Reading the plugin's own files was denied | **Seen as fixed:** `doughjo guide` prints them |
| 3. The coach joined commands, which were then refused | Rarer, not gone. Not seen in the second set; once in the third (S01, with `echo "exit $?"`), then repeated one by one, without harm |
| 4. A loss worked out from planned weights (S13) | Not seen again in the one repeat, also when pressed |
| 5. Two questions in one check-in (S11R) | Not seen again there. The question about the oven after a break has two parts, which the contract now names as the one exception |
| 6. Changing to another skill asks | The rule `Skill(doughjo:bake)` worked. Other skills still ask |
| 7. What a skill allows ends with your next message (probe P01) | This is how Claude Code works, and the rules from the user guide are the answer: in X05 `run advance` and `run note` passed in later messages because of them. `setup` offers to show them, which was not tried live |
| 8. The start of a bake broke off, without the sheet (X04) | **Seen as fixed**, in X04 and X05: one whole message with limit, sheet and one question, before the clock starts |
| 9. A review could not note a late weight (S13) | Changed in ab94248, **not tried live** |
| 10. The coach put its own words into the person's statement (S06, X02) | Changed in the texts. The note in X05 and the approval in S01 had the person's words only. S06 and X02, where it happened, were not repeated |
| 11. The warmth of the kitchen is not stored (S01) | Changed in 91e2d6a, **not tried live**. The person said 21 degrees; the coach used it for the plan and neither stored it nor said so. Now it stores it if the bundle asks for it, else it says that it is for this plan only |

## The final review

A reviewer who had not worked on it went through the whole at 22db7e2: no critical fault, three
important ones. All three were fixed and checked again, with tests but **not in a live conversation**:

- a new tray silently kept the heat limit of the old one;
- a bake could end while the record said that the oven was on, without a warning;
- the texts for the steps were wrong for dried yeast and for other numbers of rolls.

Of the brief, these parts are missing or only partly there:

| Brief | State | Issue |
|---|---|---|
| 5.1 two variants in one bake | missing | doughjo#5 |
| 6.3 show what an update changes | names of files only | doughjo#4 |
| 7.3 estimate the end again during a bake | only for the current step | doughjo#6 |
| 3.1 preferred units | records are in °C and grams; the coach converts | – |
| 6.6, 9.1 migration with a backup | other versions of the records are refused; there is only version 1 | – |

An early warning about usage limits is doughjo#2. Smaller gaps are doughjo#3, doughjo#7 and doughjo#8.

## Rules seen in use

**Rules of the user guide, seen in a later message:** `run advance`, `run note`, `run at`, `run heat`,
`plan get`, `profile get` and `bundle read`. They were given on the command line, not in a settings file.
`guide`, `run status` and `run changed` were seen only in the message that called the skill.

**Not seen in any live conversation:**

- `/doughjo:setup`, and installing a bundle;
- a kitchen sheet being written;
- a change of the plan agreed during a bake;
- finishing a run and saving a review;
- `run prepare`, `run reopen`, `run skip`, `run pause` and `run resume`;
- a whole bake, a settings file with the rules, and a person answering Claude Code's questions.

## Known limits

- The starting recipe is a hypothesis; its times are estimates.
- The built-in catalogue reads `main` of `doughjo-bundles`, so a fault there reaches new installations.
- One bake at a time per folder. The time zone cannot be changed after the setup.
- A clock that was slow and is set forward during a bake is not noticed.
- Doughjo compares temperatures and presence, not kinds of heat or sizes of trays. Gas ovens are not
  covered.
- The coach cannot remind anybody, and how well it keeps to its rules depends on the model.

## Decided by the maintainer

- **Licence:** MIT, for both repositories.
- **Both repositories are public** since 2026-12-31.
- **[brief.md](brief.md), section 8, stays.** It describes a real earlier experiment, without personal
  data.

## The next real bake: to take into the kitchen

Before:

- [ ] Use a folder of its own, and put the rules from the user guide into its `.claude/settings.json`.
- [ ] Look at `/usage`. If a limit is close, bake later. The coach can stop while the oven is hot.
- [ ] Say yes when the coach offers the kitchen sheet, and print it.
- [ ] Read the limit on tray and paper.

During and after:

- [ ] Did the plan say everything you needed? What did you have to look up?
- [ ] How often did Claude Code ask, and at which moment was it in the way?
- [ ] Kitchen temperature, and the real times of the first rise (planned 45 to 90 minutes) and of the
      rise on the tray (planned 40 to 70).
- [ ] Is a dough with 62 % water workable by hand with your flour?
- [ ] Did nine rolls fit on the tray without touching?
- [ ] Was the oven hot when the rolls were ready, or did one wait for the other?
- [ ] Weigh all pieces together just before baking, and all rolls together after cooling.
- [ ] Close the laptop during the first rise and come back in a new session. Are step and time right?
- [ ] Afterwards, compare `events.jsonl` with what you remember. What is missing or wrong?
- [ ] Judge a cooled roll against your own target, and warm impressions separately.
