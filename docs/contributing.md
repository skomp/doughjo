# Contributing

Doughjo is under the [MIT licence](../LICENSE), and so is what you contribute. For a larger change,
please open an issue first.

## Layout

| Path | What it is |
|---|---|
| `.claude-plugin/` | manifest, and a marketplace file for installing from a checkout |
| `skills/<name>/SKILL.md` | the skills: when each starts, and what the coach does in which order |
| `knowledge/shared/` | how the coach speaks and acts, and how to record and to experiment |
| `bin/doughjo` | starts the command line program |
| `core/doughjo/` | calculations, rules, records, catalogues |
| `catalogs/builtin.json` | the built-in catalogue |
| `tests/` | unit and integration tests, and two synthetic bundles |
| `docs/` | documentation; [architecture.md](architecture.md) is binding |

Bundles are not here. The Brötchen bundle is in
[doughjo-bundles](https://github.com/skomp/doughjo-bundles).

## Run it and test it

You need Python 3.11 or newer, `git` and a POSIX system. There is nothing to install.

```sh
python3 -m unittest discover -s tests -t .
claude plugin validate . --strict
claude --plugin-dir .
```

Tests run offline. They use temporary folders and never your home directory. When you try things out
by hand, set `HOME`, `XDG_CONFIG_HOME` and `XDG_CACHE_HOME` to temporary folders too.

## Write a bundle

You do not need to change this repository. [bundle-format.md](bundle-format.md) describes the files and
has a small example, [catalog-format.md](catalog-format.md) how to publish it. Check it with:

```sh
doughjo bundle validate PATH
```

## Rules for the core

- Python standard library only. The core never runs code from a bundle.
- No product in the core. An operation, a measurement or a piece of equipment is a name from a bundle.
  If the core needs to know what a word means, the design is wrong.
- The core decides what is allowed, calculates and stores. The skills talk.
- Records are written once. A correction is a new record.
- What is unknown is said to be unknown, with a reason. No default takes its place.
- A failed command changes nothing. Errors use the codes in `errors.py`.
- Every rule has a test that fails without it.

## Rules for skills and shared knowledge

- How the coach speaks and acts is in `knowledge/shared/coaching-contract.md` and only there. A skill
  points to it.
- A description says what the skill does, "Use when …" with a few things a person would say, in English
  and German, and that it is only for baking with Doughjo. Each of these sentences has a word about baking
  in it, so that it does not fit a program too. Claude decides by it alone, so no skill has
  `disable-model-invocation`.
- A changed description is tried in both directions in the
  [scenarios](../tests/scenarios/README.md): sentences that must start the skill, and programming
  sentences that must not, such as "review my code".
- The person never has to type a command of Doughjo. A skill says "go on with" the next one, for the
  coach to do after a yes.
- No product knowledge. It belongs in a bundle.
- The tests parse every command and look up every option. In skills and shared knowledge they also run
  every input, JSON in the running text included, and compare names in backticks with real answers
  (a few rare values, listed in the test, with the program).
  Words in capitals such as `RUN` stand for values. A new one, or a new kind of JSON fragment, has to
  be added to `tests/unit/test_skills.py`.
- `allowed-tools` holds reading commands, and in `bake` and `resume` also the short commands that write
  down what the person reports, in `review` only `run note` and `run heat`. Everything else keeps its prompt.
  That includes `run event`, and `profile equipment`: a wrong limit would silence warnings about heat.
- Where there is a short command, no JSON is shown. Claude Code cannot check JSON in a here-document
  and asks each time.
- A skill names a shared file by `doughjo guide NAME` and a text of a bundle by `doughjo bundle read`,
  never by a path: files outside the baking folder need permission.
- Documents use plain words and make no claim that has not been checked.

## Open work

Open work is in the GitHub issues of this repository, also for the core parts that a bundle needs.
What was tried and what was not is in [implementation-report.md](implementation-report.md).

In conversations with a live model, nothing answers Claude Code's permission questions automatically.
The commands that are allowed are on a fixed list, and a refusal is a result.
