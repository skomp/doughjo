# Implementation report, first release 0.1.0

For the maintainer, as of 2026-12-31. Tests and conversations are reported as they went.

**In short:** the program, the bundle and the packaging work from end to end. In the first set of
conversations the coach could not write down what happened during a bake. After changes to the
program and the skills it could: in the second set six of seven scenarios passed. A first bake is
reasonable if you put the rules from the [user guide](user-guide.md#fewer-questions-from-claude-code)
into your baking folder and take the kitchen sheet. Ask for the sheet yourself: in the one
conversation that began a bake, the coach did not offer it. Nobody has baked with Doughjo yet.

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
| S03 first rise begins (German) | passed | not repeated |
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
needs a picture. The scenarios that passed in the first set were not repeated after the skills were
rewritten. One reader judged all conversations, and one run each says little about how often something
goes well.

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
| 7. **What a skill allows ends with your next message** (probe P01) | Open, and a matter of Claude Code. Without the rules from the user guide, `run note` and `run advance` were denied in the second turn |
| 8. **The start of a bake** (X04) | Open. The first reply broke off after "here's what I need from you", and the sheet was never offered |
| 9. **A review cannot note a late weight** (S13) | Open. `run note` is not in what the review skill allows, so Claude Code asks, and without somebody to answer it was denied |

Faults 7 to 9 have not been changed. Proposals:

- **8:** make the limit and the sheet a fixed question of its own before the start, and say that a reply
  must not end before its question. Then run X04 again, more than once.
- **9:** add `Bash(doughjo run note *)` to `allowed-tools` of the review skill and to the user guide.
- **User guide:** with rules like the ones it gives, `run at`, `run heat`, `plan get`, `profile get` and
  `bundle read` passed in a later turn too. `run note`, `run changed` and `guide` passed in the turn that
  called the skill. Not seen at all: `run prepare`, `run reopen`, `run skip`, `run pause`, `run resume`.
- **A check of ours:** the one that counts `/usage` in X04 reads only the last text of a turn. It should
  read all texts of the turn.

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
