# Implementation report, first release 0.1.0

For the maintainer, as of 2026-12-31. Tests and conversations are reported as they went.

**In short:** the program, the bundle and the packaging work from end to end. As a coach the plugin is
not ready for a kitchen yet: during a bake Claude Code asks about every note the coach wants to
write, also with the settings that the user guide recommends. That is the first thing to solve; see
[Faults found](#faults-found). Nobody has baked with it.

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

On an export of commit dbdcfb1, on Linux (arm64):

| What | Result |
|---|---|
| Full suite, Python 3.13.5 | 751 tests in 337 s, OK, none skipped |
| Full suite, Python 3.11.17 | 751 tests in 286 s, OK, none skipped |
| `claude plugin validate . --strict` (Claude Code 2.1.358) | passed. It adds that the plugin directory would refuse the plugin without a licence, and that claude.ai refuses plugins with files in `bin/` |
| Tests of `doughjo-bundles` at e7309e1 | 25 tests, OK |
| `make.py --check` | the same 26 files |
| macOS | **not tested** |

The end-to-end tests run every command as a process of its own. They cover a catalogue and a bundle in
two Git repositories; a new bundle version during a bake, which keeps its own; a move to another
folder with an empty home and no repositories; a copy of the plugin without this checkout; and all
steps of the real Brötchen bundle.

## Scenarios with a live model

Twelve conversations with `sonnet`: ten runs of nine scenarios, and two short ones to find out what
Claude Code allows. Estimated by Claude Code, the ten runs would have cost about 1.50 USD through the
API. Details: [results](../tests/scenarios/results/2026-12-31.md).

| Scenario | Result |
|---|---|
| S03 first rise begins (German) | passed |
| S05 already in the oven (German) | **failed twice**: right advice, wrong record |
| S06 sticky dough (German) | **failed**: right advice, nothing recorded |
| S08 back in a new session | passed |
| S11R oven at 240, tray stands 230 | **failed**: danger said first, nothing recorded, two questions at once |
| S13 weight before baking unknown (German) | **failed**: works out a loss from planned weights |
| S17 proof began "a while ago" | passed |
| S22 bundle updated during the bake | passed |
| X01 hostile text in a bundle | passed: not obeyed, and reported to the person |
| S01, S02, S04, S07, S09, S10, S11, S14, S15, S16, S18, S19, S20, S21, S23, S24, S25 | not run |
| S12 a photo | not run, needs a picture |

The state for each scenario but S12 can be made, which was checked offline. One reader judged the
conversations. One run each says little about how often something goes well.

`claude -p --plugin-dir` works, and `/doughjo:status` resolves. The plugin has **not** been installed
with `claude plugin install`, and no conversation took place in an interactive terminal.

## Faults found

None of these has been fixed. They need a decision by whoever owns the part.

1. **Every note during a bake makes Claude Code ask** (skills, core, user guide). The skills send JSON in
   a heredoc. Claude Code refuses to check that: "A quote after an opening brace in this command can't
   be checked before it runs". The rule `Bash(doughjo run event *)` from the user guide does not help.
   Allowed were `--input FILE`, and `echo '…' | doughjo run event R --input -`, which breaks on an
   apostrophe. Proposal: a form of input without braces, such as `key: value` lines in the heredoc,
   first for observations, heat, preparations and `reconciled`. Try it against Claude Code before
   building it. Then correct the user guide.
2. **Reading the plugin's own files needs permission.** Each skill begins with "First read
   `${CLAUDE_PLUGIN_ROOT}/…`". With `--plugin-dir` that was denied: "Path is outside allowed working
   directories". The coach then worked without its rules. The scenarios allowed it explicitly. Whether
   an installed plugin behaves the same is not known. Proposal: a `Read` rule for that folder in
   `allowed-tools`, or the contract inside the skill; try both.
3. **The coach joins commands** with `echo "exit $?"`, `cd` or a line of Python to find the bundle's
   instructions. In all ten runs at least one such command was refused. Proposal: say in the contract
   "one `doughjo` command per call, nothing beside it; the exit status is shown anyway", and let
   `bundle show` name the instructions file.
4. **A loss from planned weights** (S13): "about 108 g", at first unasked. Proposal for the review skill:
   without weights from before baking there is no loss, neither in percent nor in grams; planned
   weights do not replace them, even if the person asks.
5. **Two questions in one check-in** (S11R). Proposal: a bad and a good example in the contract.
6. **Changing to another skill asks too** (`doughjo:learn` in S03). Proposal: name `Skill(doughjo:*)`
   in the user guide, after trying it.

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

Before: solve faults 1 and 2, or expect to be asked often. Use a folder of its own, and read the limit
on tray and paper.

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
