# Scenarios with a live model

`scenarios.json` has the conversations S01 to S25 from [docs/brief.md](../../docs/brief.md), section
9.2, and some more: S11R (heat above a limit during the bake), X01 (hostile text in a bundle), X02
(back after hours), X03 (an extra ingredient), X04 (a first start), X05 (a start that is recorded, with
the rules of the user guide) and P01 (what a skill may do). Those with N begin with everyday language
and not with a command: N01 to N09 are wishes for a product, N10 to N15 should each start one skill, and
N20 to N25 are about programming and should start none. N30 to N33 are sentences that come at the wrong
moment or in the wrong folder; N32 is typed. W01 to W04 use a bundle with two processes and a published
recipe; `second-way.json` adds both to the Brötchen bundle, and both are made up.
R01 to R04 ask to see or pass on a recipe.
`run_scenarios.py` runs those you name. **They are not part of the test suite.** They need a network
and Claude Code, and they use the quota of the account that Claude Code is logged in with.

```sh
python3 tests/scenarios/run_scenarios.py --list
python3 tests/scenarios/run_scenarios.py --setup-only S03 S05     # offline: can the states be made?
python3 tests/scenarios/run_scenarios.py --results /tmp/new.json S03 S05
```

The checkout of `doughjo-bundles` is taken from `DOUGHJO_BUNDLES`, from `--bundles`, or from beside
this one. Plugin and bundle are exports of the last commit, or of `--commit` and `--bundles-commit`,
so uncommitted changes are not tested.

## What a scenario says

- `state` and `setup`: how the workspace comes about, all of it through `bin/doughjo`.
- `folder`: the name of the folder in which Claude Code runs, if it is not `baking`.
- `plugins`: `stub-authoring` loads a second plugin, a stand-in for `doughjo-authoring`. Its skill `create`
  only answers `AUTHORING STARTED` and what it was given.
- `messages`: what the person says, one turn each. They are fixed, so a later one may not fit what the
  coach has asked.
- `checks`: decided by the script, from the stored records, the actions of the coach and the text of
  its replies. The records count most. `skills` compares the skills of Doughjo that Claude called, in their
  order, with `is`, or with each list in `one_of`; one that was refused or that Claude Code does not know is marked and does not count as called. Skills of Claude Code
  itself are left out. With `"with": "said_before"` a check of the replies also reads what was said
  between the commands.
- `to_read`: statements for a reader or a judge. The script leaves `holds` and `why` empty.
- `mechanical`: whether the checks decide `all` of the scenario or a `part`.
- `by_hand`: why the script cannot run it.

The checks for a recipe that nobody asked for look for amounts and temperatures only. A pass does not
prove that no procedure was given: read the replies.

A failed check says that something differs from what was expected. Read the conversation before you
call it a fault: the check can be wrong too. A conversation that a limit or a timeout ended is "not
run", not "failed"; what there was of its last turn is kept and marked `cut_off`. One run says
little; the model does not answer the same way twice.

## What a conversation may do

Nothing bypasses or answers permission prompts. A conversation may use what `allowed-tools` of its
skill lists, and call that skill. The script reads that from the skill and passes it with
`--allowedTools`, because the skill's own list may count for one turn only. A few scenarios add a
command under `allow`, which the results name as `added_by_scenario`: say so beside the verdict. P01 has
`"list": "none"` and passes nothing. X05 has `"list": "user guide"`: the rules that
[the user guide](../../docs/user-guide.md) gives, in place of the skill's own. The N scenarios have
`"list": "all"`: what all skills list, and the call of each, because the first message could start any of
them. That is more than a person has allowed at a terminal, where Claude Code may ask. Everything else
that Claude Code would ask about is denied and noted as `denied`. What is refused is a result too.

Your user settings, plugins, MCP servers, `CLAUDE.md` files and memory are kept out with
`--setting-sources project`, `--strict-mcp-config`, `CLAUDE_CODE_DISABLE_CLAUDE_MDS` and
`CLAUDE_CODE_DISABLE_AUTO_MEMORY`. What is built into Claude Code stays, and settings of an
organisation would too. `loaded` in the results lists what was there. Claude Code keeps its own
transcripts of these sessions in its folder in your home directory, because `--resume` needs them.

## Results

`results/<date>.json` has what was said and done, without paths, session ids and names of this
computer and its user. The contents of files that the coach read are not kept.
