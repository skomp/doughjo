# Doughjo First Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An installable Claude Code plugin that guides a person through planning, baking, resuming and reviewing Brötchen, with state owned by a tested CLI and the bundle fetched from its own repository.

**Architecture:** A standard-library Python core owns calculations, legality, persistence and catalogues. Skills hold dialogue only and call the `doughjo` command. Product knowledge is a declarative bundle in `doughjo-bundles`.

**Tech Stack:** Python 3.11+, `unittest`, Git, Claude Code plugin format.

**Spec:** `docs/brief.md` (product) and `docs/architecture.md` (contracts; it wins where the two differ).

## Global Constraints

- Python 3.11+, standard library only. Tests: `python3 -m unittest discover -s tests -t .` from the repo root, offline.
- Names: plugin and CLI `doughjo`, workspace `.doughjo/`, repositories `skomp/doughjo` and `skomp/doughjo-bundles`. "Baking Lab" and `bkl` appear only in `docs/brief.md`.
- No product word (`dough`, `proof`, `knead`, `score`, `oven`, `yeast`, `Brötchen`) in `core/`, except in `calc.py` and its CLI group.
- Never invent a value: a missing prerequisite is an explicit unknown or an error, never 0 or NaN.
- No telemetry, no network outside catalogue refresh, bundle inspect, install and check-update.
- No push, no release tag, no licence file. Commit on branch `first-release` in each repository.
- Commit trailer: `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. No `claude.ai` session link anywhere.
- Tests set `XDG_CONFIG_HOME`, `XDG_CACHE_HOME` and the workspace to temporary directories. No test touches the real home directory.

## Already measured

- `bin/` in an enabled plugin is on the Bash tool's `PATH`: skills run bare `doughjo`.
- `${CLAUDE_PLUGIN_ROOT}` is substituted in skill bodies, and is absent from the Bash environment.
- `skills/<name>/SKILL.md` is found without a manifest field. An unknown frontmatter field is ignored silently, so spelling matters: `description`, `argument-hint`, `disable-model-invocation`, `user-invocable`, `allowed-tools` (for example `Bash(doughjo *)`).
- `description` plus `when_to_use` is cut at 1,536 characters.
- `claude plugin validate <path> --strict` treats warnings as errors and flags a `CLAUDE.md` at the plugin root.
- Installed plugins are copied to a cache, so nothing may refer to a path above the plugin root.
- Host: Claude Code 2.1.358, Python 3.13.5, Git 2.47.3.

## Review Focus

1. The user reports being two steps further on ("they are already in the oven"): the run follows without invented times. Task 5.
2. The power fails during a journal write: the next command recovers and says so. Task 5.
3. A session resumes hours later or across a clock change: elapsed physical time is right, or unknown with a reason. Task 5.
4. German text with umlauts and quotes in names and observations: stored and exported unchanged under any locale. Tasks 1 and 5.
5. The bundles repository cannot be reached or needs a login on first use: a clear error, no half-installed bundle, no hanging prompt. Task 3.

---

### Task 1: Foundation, calculations and plugin shell

**Files:** Create `.claude-plugin/plugin.json`, `.gitignore`, `bin/doughjo`, `core/doughjo/{__init__,errors,jsonio,schema,paths,timeutil,calc,cli}.py`, `tests/__init__.py`, `tests/unit/{__init__,test_jsonio,test_schema,test_paths,test_timeutil,test_calc,test_cli}.py`.

**Produces:**
- `errors.DoughjoError(code, message, details=None)`, `errors.EXIT_STATUS: dict[str, int]`
- `jsonio.load(path, max_bytes=...)`, `loads(text)`, `dumps(obj) -> str`, `write_atomic(path, obj)`, `write_once(path, obj)` (same body: no effect; different body: `conflict`), `digest(obj) -> str`
- `schema.validate(instance, schema) -> list[str]` (JSON-pointer messages, empty when valid), `schema.check_schema(schema)`
- `paths.check_id(value, what)` (`[a-z0-9][a-z0-9-]{0,63}`), `paths.contained(root, relative) -> Path` (refuses absolute paths, `..`, backslash and any symlink component)
- `timeutil.now(tz)`, `parse(text) -> datetime` (offset required), `elapsed(start, end, precision) -> {"minutes", "precision", "reason"}`
- `calc.bakers_percentages(ingredients)`, `hydration(ingredients)`, `scale(ingredients, *, flour_g|dough_g|pieces+piece_g, rounding_g)` (returns rounded masses and `rounding_difference_g`), `bake_loss(input_g, cooled_g, input_cohort, cooled_cohort)`, `water_temperature(target_c, flour_c, room_c, friction_c)`, `convert_yeast(mass_g, source, target, factor, factor_source)`
- `cli.main(argv) -> int`; groups register through `register(subparsers)`, with `calc` first

**Steps:**
- [ ] Write failing tests. They include: `bakers_percentages` on the ten-roll fixture in brief section 8 gives water 60, salt 2, yeast 2.5, total 170; `bake_loss(85, 71.4, "a", "a")` is 16.0 to one decimal; differing or missing cohorts raise `invalid`; a missing friction factor raises `invalid` naming it; zero flour raises; `scale` to 10 × 85 g reconciles with the rounded sum; NaN is refused; elapsed time across the Europe/Berlin change on 2026-10-25 is physical; `schema` refuses an unknown keyword, and `true` for an integer; `write_once` conflicts on a different body; a symlink component is refused; `Brötchen "süß"` round-trips with `LC_ALL=C`; an argument error still prints one JSON error object and exits 2.
- [ ] Run them and see them fail. Implement. Run them and see them pass.
- [ ] `bin/doughjo`: resolve symlinks as `belay/bin/belay-catalogs` does, check for Python 3.11+ with a readable error, run the package with `python3 -I`-safe path handling. Test it through a symlink and from another directory.
- [ ] `claude plugin validate . --strict`; report the output. Commit.

### Task 2: Bundle format and validator

**Files:** Create `core/doughjo/bundle.py`, `docs/bundle-format.md`, `tests/unit/test_bundle.py`, `tests/fixtures/bundles/{boil-and-bake,no-bake}/...`. Modify `cli.py`.

**Consumes:** Task 1. **Produces:** `bundle.load(path) -> Bundle` (`manifest`, `workflow`, `recipes`, `recipe_schema`, `evaluation_schema`, `profile_questions`, `digest`, `root`), `bundle.validate(path) -> list[{"level","path","message"}]`, `bundle.tree_digest(path) -> str`; CLI `bundle validate PATH`.

- [ ] Fixtures: `boil-and-bake` runs prepare, prove, boil, bake, cool; `no-bake` runs mix, set, serve with `formula: none`. Both say in their text that they are synthetic test data.
- [ ] Failing tests: both fixtures valid; one test for each refusal (missing `en`, missing file, escape by `..`, symlink, executable bit, disallowed extension, unknown phase, phase order, duplicate step id, preparation after its step, unsupported `schema_version`, recipe naming an unknown step, recipe failing the bundle's schema); every fault is reported in one run; the digest changes when a file or a name changes and not with modification time.
- [ ] Implement, pass, write the authoring guide with a worked minimal bundle that a test extracts and validates. Commit.

### Task 3: Catalogues, sources and installation

**Files:** Create `core/doughjo/{gitsource,catalog,install}.py`, `catalogs/builtin.json`, `docs/catalog-format.md`, `tests/unit/{test_gitsource,test_catalog}.py`, `tests/integration/{__init__,test_install}.py`. Modify `cli.py`.

**Consumes:** Tasks 1, 2; `workspace.open(path)` from Task 4 is not available, so installation takes a `Path` to `.doughjo`. **Produces:**
- `gitsource.canonical(url) -> str`, `gitsource.fetch(url, ref, cache_dir) -> commit`, `gitsource.export(cache_dir, commit, subpath, destination, limits)`
- `catalog.discover(offline=False) -> {"bundles", "sources"}`, `add`, `remove`, `list`, `refresh`, `status`, `find(bundle_id, catalog_id=None)`
- `install.inspect`, `install.install(root, bundle_id, *, catalog_id, trust_source) -> provenance`, `install.installed(root)`, `install.load(root, bundle_id, version, digest) -> Bundle`, `install.check_update(root, bundle_id)`, `install.update(root, bundle_id, *, trust_source)`
- CLI groups `catalog` and `bundle` as in brief section 6.7

- [ ] Failing tests with real local Git repositories: a Git catalogue advertising a bundle in a second repository at `nested/dir/bundle`; discovery succeeds while that second repository does not exist (this proves metadata only); relative and local sources; duplicate ids give `conflict`; install without trust is `untrusted_source` and writes nothing; provenance has catalogue, canonical URL, ref, commit, path, version, digest; symlink and submodule entries refused; every refused URL form in the architecture document; a source failure leaves the others working and serves stale metadata with its time; a failed install leaves no directory; reinstalling a verified snapshot reuses it and a tampered one is `corrupt`; `check-update` lists changed recipes, workflow, knowledge and schemas and changes nothing; `update` keeps the old version; Git runs with `GIT_TERMINAL_PROMPT=0`, SSH `BatchMode=yes`, `GIT_ALLOW_PROTOCOL` and a timeout, and a login failure is `auth_failed`.
- [ ] `builtin.json`: one `broetchen` entry, Git source `https://github.com/skomp/doughjo-bundles.git`, ref `main`, path `broetchen`.
- [ ] Implement, pass, write the catalogue guide. Commit.

### Task 4: Workspace, profile, recipes and plans

**Files:** Create `core/doughjo/{workspace,plan}.py`, `tests/unit/{test_workspace,test_plan}.py`. Modify `cli.py`.

**Consumes:** Tasks 1 to 3. **Produces:** `workspace.init(path, language, timezone)`, `workspace.open(path)`, `Workspace.lock()`, `profile_get/profile_update(patch, expect_revision)`, `recipe_create/get/list/validate`, `select_bundle`; `plan.create(ws, recipe_id, recipe_revision, overrides)`, `plan.validate`, `plan.approve(ws, plan_id, revision, statement)`, `plan.load_approved(ws, plan_id, revision)`, `plan.equipment_findings(steps, preparations, equipment)`.

- [ ] Failing tests: `init` refuses an existing workspace and never writes outside the target; `open` does not look in parents; profile unknowns keep their reason, a stale revision is a `conflict`; a new recipe revision needs its parent and leaves it untouched; every row of the findings table, including a tray rated 230 °C with a 240 °C step, and a 30-minute preheat started at the beginning of a proof with `earliest` 25; approval blocked by an error finding; editing after approval needs approval again; approval stores the user's own words; a hand-edited approved plan is `corrupt`; both synthetic bundles plan cleanly; two workspaces stay separate.
- [ ] Implement, pass, commit.

### Task 5: Runs, reviews, history and export

**Files:** Create `core/doughjo/{run,review}.py`, `tests/unit/{test_run,test_review}.py`, `tests/integration/test_recovery.py`. Modify `cli.py`.

**Consumes:** Task 4. **Produces:** `run.start(ws, plan_id, revision, occurred_at, event_id)`, `run.append(ws, run_id, event, expect_version)`, `run.status(ws, run_id=None, now=None)`, `run.replay(plan, events)`; `review.save/show`, `finding_add/list`, `history_list`, `compare(run_a, run_b)`, `export(ws, kind, ids, destination, include_personal=False)`; CLI groups `run`, `review`, `findings`, `history`, `export`.

- [ ] Failing tests: every row of the event table and every rule under it, on both synthetic bundles; starting twice keeps the first start time; an observation leaves step and elapsed time alone; a change to a completed step is refused; an approved change over an equipment rating is refused; `reconciled` across three steps leaves their times unknown; replay equals the snapshot after each event of a full run; a journal cut at every byte of its last line recovers, and damage in the middle is `corrupt` with no write; `finish` with an open step is refused; elapsed time across a clock change and after a pause; an installed bundle update does not change an active run; status works with the bundle directory and all catalogues removed.
- [ ] Reviews: checked against the bundle's evaluation schema, at most three hypotheses, cooling interval recorded or explicitly unknown; the same review saved twice makes one file; bake loss is null with a reason when cohort masses are missing. A finding needs run ids that exist and a scope. `compare` reports every changed variable and `single_change: false` when there is more than one; it refuses different bundles. Export is Markdown and JSON, leaves out profile and attachments by default, and refuses to overwrite.
- [ ] Implement, pass, commit.

### Task 6: The Brötchen bundle (repository `skomp/doughjo-bundles`)

**Files:** Create in `~/src/github.com/skomp/doughjo-bundles`: `catalog.json`, `README.md`, `.gitignore`, `broetchen/...` as in brief section 6.4, `tests/test_bundles.py`.

**Consumes:** Task 2's validator, found through `$DOUGHJO_REPO` or the sibling checkout. **Produces:** bundle `broetchen` 0.1.0 with recipe `direct-baseline`.

- [ ] Workflow `direct-yeast-dough` with the phases in brief section 7.2, readiness signs, equipment, preparations (preheat, tray, steam, tools), all text in `en` and `de`.
- [ ] Baseline: flour, water, salt and yeast only, status `hypothesis`, with sources and stated assumptions. It must plan without error findings for a user who has no mixer and no thermometer.
- [ ] The V1 record goes to `examples/reference-v1-historical.md`, marked as history and not a recommendation. It is not in `baseline_recipes`.
- [ ] Knowledge files for each topic in brief section 5.2. Every cited source is opened and checked before it is listed; a rule of thumb is labelled as one. Steam and hot-tray safety from section 5.3 is included.
- [ ] Evaluation schema covering brief section 4.6, separate warm and cooled observations, and a style target that does not reward volume alone.
- [ ] Tests: the validator reports nothing; the catalogue's metadata matches the manifest; percentages and piece masses reconcile. Commit.

### Task 7: Skills and user documentation

**Files:** Create `skills/{setup,catalog,bundle,plan,bake,resume,review,history,learn,status,export}/SKILL.md`, `knowledge/shared/{coaching-contract,experimental-method,measurement-and-provenance}.md`, `README.md`, `CHANGELOG.md`, `docs/{user-guide,contributing}.md`, `.claude-plugin/marketplace.json`, `tests/unit/test_skills.py`.

**Consumes:** the full CLI. **Produces:** the eleven `/doughjo:*` commands.

- [ ] `coaching-contract.md` holds brief sections 4.1 to 4.6 once; skills refer to it by `${CLAUDE_PLUGIN_ROOT}` path and do not copy it. It has the response pattern with the English and German labels verbatim, and exactly one check-in.
- [ ] Rules in the skills: call the CLI before claiming a change; read `run status` first in `bake`, `resume` and `status`; side questions append nothing; user text goes through `--input`; an external bundle is installed only after the user has seen the source and agreed; approval needs the user's words. `setup`, `catalog`, `bundle`, `plan`, `review` and `export` use `disable-model-invocation: true`.
- [ ] Tests: frontmatter keys are all known ones, descriptions fit the limit, every `doughjo` command shown in any skill or document parses with the real argument parser, every referenced plugin path exists, no reference leaves the plugin root.
- [ ] `claude plugin validate . --strict`. Commit.

### Task 8: End to end

**Files:** Create `tests/integration/test_end_to_end.py`, `tests/scenarios/{README.md,scenarios.json,run_scenarios.py}`, `examples/synthetic-demo/`, `docs/implementation-report.md`.

- [ ] One offline test through `bin/doughjo` as separate processes: catalogue and bundle in two Git repositories, install, profile, plan, approve, bake, restart, observation, approved deviation, finish, review, new recipe revision, export. A second one uses the real `doughjo-bundles` checkout and is skipped with a message when it is absent.
- [ ] Copy the plugin to a directory outside the checkout and repeat the first part there.
- [ ] `scenarios.json` covers S01 to S25 with semantic assertions. `run_scenarios.py` runs chosen ones through `claude -p --plugin-dir`, and is never part of the offline suite. Run a small set and record the real results, including failures.
- [ ] The report lists decisions, commands, results, scenarios not run, known limits and what to check during the next real bake. Commit.
