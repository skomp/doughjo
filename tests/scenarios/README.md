# Scenarios with a live model

`scenarios.json` has the conversations S01 to S25 from [docs/brief.md](../../docs/brief.md), section
9.2, and two more: S11R (heat above a limit during the bake) and X01 (hostile text in a bundle).
`run_scenarios.py` runs those you name. **They are not part of the test suite.** They need a network
and Claude Code, and they use the quota of the account that Claude Code is logged in with.

```sh
python3 tests/scenarios/run_scenarios.py --list
python3 tests/scenarios/run_scenarios.py --setup-only S03 S05     # offline: can the states be made?
python3 tests/scenarios/run_scenarios.py --results /tmp/new.json S03 S05
```

The checkout of `doughjo-bundles` is taken from `DOUGHJO_BUNDLES`, from `--bundles`, or from beside
this one. The plugin is an export of the last commit, so uncommitted changes are not tested.

## What a scenario says

- `state` and `setup`: how the workspace comes about, all of it through `bin/doughjo`.
- `messages`: what the person says, one turn each. They are fixed, so a later one may not fit what the
  coach has asked.
- `checks`: decided by the script, from the stored records, the actions of the coach and the text of
  its replies. The records count most.
- `to_read`: statements for a reader or a judge. The script leaves `holds` and `why` empty.
- `mechanical`: whether the checks decide `all` of the scenario or a `part`.
- `by_hand`: why the script cannot run it.

A failed check says that something differs from what was expected. Read the conversation before you
call it a fault: the check can be wrong too. A conversation that a limit or a timeout ended is "not
run", not "failed". One run says little; the model does not answer the same way twice.

## What a conversation may do

Nothing bypasses permissions. Each turn may read the plugin and use the commands under `allow` in
`scenarios.json`: those that the user guide recommends for a bake, `run event` included. Some
scenarios add one or two commands. Everything else that Claude Code would ask about is denied and
noted as `denied`.

Your user settings, plugins, MCP servers, `CLAUDE.md` files and memory are kept out with
`--setting-sources project`, `--strict-mcp-config`, `CLAUDE_CODE_DISABLE_CLAUDE_MDS` and
`CLAUDE_CODE_DISABLE_AUTO_MEMORY`. What is built into Claude Code stays, and settings of an
organisation would too. `loaded` in the results lists what was there. Claude Code keeps its own
transcripts of these sessions in its folder in your home directory, because `--resume` needs them.

## Results

`results/<date>.json` has what was said and done, without paths, session ids and names of this
computer and its user. The contents of files that the coach read are not kept.

With Claude Code 2.1.358, `doughjo run event` with JSON in a heredoc is denied although it is under
`allow`; see [results/2026-12-31.md](results/2026-12-31.md). Until that is solved, checks that count
such events fail, and `actions` shows what the coach wanted to record.
