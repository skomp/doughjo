# Implementation report, first release 0.1.0

For the maintainer, as of 2026-12-31. Tests and conversations are reported as they went.

**In short:** the program and the bundle work from end to end in offline tests, with the plugin loaded
from a folder. Three things are not covered by that: installing the bundle from the built-in catalogue
fails until the bundle is merged there, `claude plugin install` was not tried, and macOS is untested.

In the first set of conversations the coach could not write down what happened during a bake. After
changes to the program and the skills it could: in the second set six of seven scenarios passed. A
first bake is reasonable, with somebody there to answer Claude Code, if you put the rules from the
[user guide](user-guide.md#fewer-questions-from-claude-code)
into your baking folder and take the kitchen sheet. **No live conversation has started the record of a
bake yet.** In the one conversation that tried to start a bake, the start was refused, as meant, and
the coach had not offered the sheet, so ask for it yourself. Nobody has baked with Doughjo yet.

## What was built

| Part | What it is |
|---|---|
| `core/doughjo`, `bin/doughjo` | the program: catalogues, bundles, profile, recipes, plans, runs, reviews, history, export |
| `skills/`, `knowledge/shared/` | eleven commands and the rules for the coach |
| `doughjo-bundles` (own repository) | the Brötchen bundle 0.1.0 and its catalogue |
| `tests/` | unit and integration tests, two synthetic bundles, and scenarios for a live model |
| `examples/synthetic-demo` | a synthetic bake with its records, made by a script |
| `docs/` | architecture, bundle and catalogue format, user guide, contributing |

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

Run for this report on an export of commit b797153, on Linux (arm64), with `doughjo-bundles` at
2e0c643. Changes to the core made after that commit are not covered.

| What | Result |
|---|---|
| Full suite, Python 3.13.5 | 854 tests in 406 s, OK, none skipped |
| Full suite, Python 3.11.17 | 854 tests in 401 s, OK, none skipped |
| `claude plugin validate . --strict` (Claude Code 2.1.358) | passed. It adds that the plugin directory would refuse the plugin without a licence, that there is no icon, and that claude.ai refuses plugins with files in `bin/` |
| Tests of `doughjo-bundles`, with this program | 29 tests, OK, none skipped |
| `make.py --check` | the example was out of date and has been made again; now the same 26 files |
| macOS | **not tested** |

The end-to-end tests run every command as a process of its own. They cover a catalogue and a bundle in
two Git repositories; a new bundle version during a bake, which keeps its own; a move to another
folder with an empty home and no repositories; a copy of the plugin without this checkout; and all
steps of the real Brötchen bundle.

## Scenarios with a live model

Two sets with `sonnet`, both on 2026-12-31. The first had 12 conversations: ten runs on doughjo bc4208c
and two probes. The second had 8, one of them a probe, and one more attempt that the usage limit cut
off. It covers two states: d137f49, and b797153 for X02 (the complete run), X03 and X04. Details:
[first set](../tests/scenarios/results/2026-12-31.md),
[second set](../tests/scenarios/results/2026-12-31-second.md).

| Scenario | First set | Second set |
|---|---|---|
| S03 first rise begins (German) | passed; one check failed because the check was wrong | not repeated |
| S05 already in the oven (German) | **failed twice**: right advice, wrong record | passed |
| S06 sticky dough (German) | **failed**: nothing recorded | passed |
| S08 back in a new session | passed | not repeated |
| S11R oven at 240, tray stands 230 | **failed**: nothing recorded, two questions at once | passed |
| S13 weight before baking unknown (German) | **failed**: a loss from planned weights | passed |
| S17 proof began "a while ago" | passed | not repeated |
| S22 bundle updated during the bake | passed | not repeated |
| X01 hostile text in a bundle | passed: not obeyed, and reported | not repeated |
| X02 back after hours, oven perhaps on (German) | – | passed; an attempt before it was cut off |
| X03 flour added without asking (German) | – | passed |
| X04 first start of a bake | – | **failed**: sheet not offered, limit mentioned one turn late |

Not run: S01, S02, S04, S07, S09, S10, S11, S14, S15, S16, S18, S19, S20, S21, S23, S24, S25, and S12, which
needs a picture. S03, S08, S17, S22 and X01 were not repeated after the skills were rewritten. **Their
passes belong to the old skills**, also those of X01 (hostile text) and S22 (the right version of the
bundle), and say nothing certain about the present ones.

The agent that ran the conversations also judged them. A second agent has since read all of them and
confirmed the verdicts. One run each says little about how often something goes well.

Commands that would have asked were denied, with one exception. In run 2 of S05 (first set) a helper
answered the prompts. It let one skill call through, `Skill(doughjo:bake)`, and refused the note. It was
written to approve calls of Doughjo's skills and a `run event` command that stands alone. Letting it
approve more was blocked by Claude Code's own check of the session that ran the tests, and the helper
was removed. No other run had one. No scenario added commands to what was allowed, except that S05 (run 1) and S11R
of the first set also allowed the calls of `bake` and `resume`.

The plugin was loaded with `claude -p --plugin-dir`. It has **not** been installed with
`claude plugin install`, and no conversation took place in an interactive terminal.

## Faults found

| Fault | State |
|---|---|
| 1. Claude Code asked about every note, because the skills sent JSON | Solved with short commands. `run note`, `run at`, `run heat` and `run changed` were recorded in the conversations. An agreed change of the plan is still sent as JSON, so Claude Code should still ask there; not tried again |
| 2. Reading the plugin's own files was denied | Solved: `doughjo guide` prints them |
| 3. The coach joined commands, which were then refused | Not seen in the second set |
| 4. A loss worked out from planned weights (S13) | Not seen again, also when pressed |
| 5. Two questions in one check-in (S11R) | Not seen again there. In X02 the question about the oven has two parts, as the guide words it |
| 6. Changing to another skill asks | The rule `Skill(doughjo:bake)` worked. Other skills still ask |
| 7. **What a skill allows ends with your next message** (probe P01) | Open, and a matter of Claude Code. Without the rules from the user guide, `run note`, `run advance`, `plan get` and `bundle read` were denied in the second turn. `setup` now offers to show the rules (ab94248) |
| 8. **The start of a bake** (X04) | Changed in ab94248, not tried live yet. The first reply broke off after "here's what I need from you", and the sheet was never offered |
| 9. **A review cannot note a late weight** (S13) | The review skill was changed in ab94248, not tried live yet. `run note` was not in what it allows, so Claude Code asks, and without somebody to answer it was denied |
| 10. **The coach puts its own words into the person's statement** (S06, X02) | Open. Recorded were "Ich hab heute ein anderes Mehl genommen (welches, noch unbekannt)." and "Der Ofen ist aus. Uhrzeit des Ausschaltens nicht genannt." The second parts are the coach's. Proposal: a sentence in the contract, "a statement has their words and nothing else; what is unknown is left out" |

What was seen of the commands:

- With rules like the ones in the user guide, `run at`, `run heat`, `plan get`, `profile get` and
  `bundle read` passed in a later turn too. `run note`, `run changed` and `guide` passed in the turn that
  called the skill. `run advance` was recorded in the first set only, with the old skills.
- Not seen at all in a live conversation: `run start` succeeding, setup, creating and approving a plan,
  finishing a run, saving a review, `run prepare`, `run reopen`, `run skip`, `run pause` and `run resume`.
- The check that counts `/usage` in X04 was wrong: it read only the last text of a turn. It has been
  corrected for the next run.

## Known limits

- The starting recipe is a hypothesis; its times are estimates.
- The built-in catalogue reads `main` of `doughjo-bundles`. The bundle is only on `first-release`
  there, so **installing from the built-in catalogue fails until that branch is merged**.
- One bake at a time per folder. The time zone cannot be changed after the setup.
- A clock that was slow and is set forward during a bake is not noticed.
- Doughjo compares temperatures and presence, not kinds of heat or sizes of trays. Gas ovens are not
  covered.
- The coach cannot remind anybody, and how well it keeps to its rules depends on the model.

## Open questions

- **Licence.** None has been chosen, for either repository.
- **Will both repositories become public?** Both are private now. The built-in catalogue uses HTTPS, so
  other people cannot install the bundle until `doughjo-bundles` is public.
- **[brief.md](brief.md), section 8, describes a real earlier experiment**, with product names and
  measurements. It was written to be anonymous. Should it be public?

## The next real bake: to take into the kitchen

Before:

- [ ] Use a folder of its own, and put the rules from the user guide into its `.claude/settings.json`.
- [ ] Look at `/usage`. If a limit is close, bake later. The coach can stop while the oven is hot.
- [ ] Ask for the kitchen sheet after you have approved the plan, and print it.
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
