# Doughjo architecture

Product specification: [`brief.md`](brief.md), written under the working name "Baking Lab".
This document records the decisions made on top of it and the contracts the code implements.
Where the two differ, the differences are listed in **Divergences from the brief**.

## Decisions

| Decision | Reason |
|---|---|
| The project is named `doughjo`; commands are `/doughjo:*`, the CLI is `doughjo`, the workspace directory is `.doughjo/` | Maintainer, 2026-12-30 |
| Runner in `skomp/doughjo`, product bundles in `skomp/doughjo-bundles` | Maintainer, 2026-12-30: the same split as `belay` and `belay-bundles` |
| Python 3.11+, standard library only, tests with `unittest` | Runs wherever Claude Code and Python are present; nothing to install |
| JSON files and a JSONL journal, not SQLite | Records stay readable and recoverable without the tool |
| POSIX only in the first release (`fcntl` locks) | One locking implementation; Windows is a known gap |
| Fetched repositories are read with `git ls-tree` and `git cat-file`, never checked out | No hooks, filters, submodules or symlinks can take effect |
| Every skill starts from everyday language as well as by its command; only its description decides | Maintainer, 2026-12-31. No text is loaded at the start of a session, so that programming sessions stay free of it |
| `start` is the way in for a wish; what to do when no bundle fits is in the guide `no-matching-bundle` only | One place for the rule, used by `start`, `setup`, `catalog` and the guide for installing |
| Developing a bundle belongs to a separate plugin, `doughjo-authoring`. The runner hands over the wish and the language to its skill `doughjo-authoring:create`, if that is there | People who only bake carry nothing extra. That one plugin's skill can call another's was seen in Claude Code 2.1.358 and is not documented |
| From manifest version 2 on, a bundle lists its workflows and every recipe names one; there is no default | A guess could plan a bake with the wrong process. Version 1 stays as it was, so no bundle has to change |
| A published formula is a file of its own (`references`) that cannot be planned; a recipe names it in `based_on` | What a source states, what it leaves open and what the bundle added stay apart. As knowledge text only, nothing could check the link |
| Changing the workflow of a recipe is a warning, not an error | It is allowed, but it is another process and no single change that explains a result |
| The page of a recipe has a command (`page`) and a skill (`show`) of its own, and is kept in `.doughjo/pages` | `export` writes records to a new folder after a yes. A page is asked for to be looked at, and is a copy that the next one replaces |
| `show` lists no rule for `page` in `allowed-tools`, so Claude Code asks each time | A rule such as `Bash(doughjo page *)` would cover `--share`, `--with-bakes` and `--to` too, and with them personal data could be written to any place unasked |
| Metadata is taken out of every photo on a page to pass on, or the photo is left out | A photo can hold the place of somebody's home |
| MIT licence | The maintainer wanted a permissive one; the belay repositories use it too |

## Layers

1. **Host adapter**: `.claude-plugin/`, `skills/`, `bin/doughjo`. Dialogue only.
   The skills are `start`, `setup`, `catalog`, `bundle`, `plan`, `bake`, `resume`, `status`, `review`,
   `history`, `learn`, `show` and `export`.
2. **Core**: `core/doughjo/`. Calculations, legality, revisions, persistence, catalogues.
   No product vocabulary: an operation or measurement name is an identifier from a bundle.
3. **Bundle**: declarative files in another repository, copied into the workspace on install.

Instruction order: shared contract, bundle guidance, approved plan, authorised deviations.
Bundle prose is teaching data. It cannot relax approval, persistence, safety or evidence rules.

## Core modules

| Module | Responsibility |
|---|---|
| `errors.py` | `DoughjoError(code, message, details=None)`; `code` selects the exit status |
| `jsonio.py` | strict load, canonical dump, atomic write, digests |
| `schema.py` | validator for the JSON Schema subset listed below |
| `paths.py` | identifier and contained-path checks |
| `timeutil.py` | aware timestamps, elapsed time with precision |
| `calc.py` | baking calculations |
| `bundle.py` | load and validate a bundle directory, including its workflows, references and pictures |
| `picture.py` | what kind of picture a file is, whether it is whole, and a photo without metadata |
| `gitsource.py` | URL policy, fetch, read a subtree at a commit |
| `catalog.py` | catalogue configuration, cache, discovery |
| `install.py` | resolve, materialise, select, update preview |
| `workspace.py` | workspace, lock, profile, recipes, and which workflow a recipe follows |
| `plan.py` | create, validate, approve |
| `journal.py` | append, sync, read and recover the event journal |
| `events.py` | what an event may say; clock times and stated times |
| `state.py` | replay of the journal into a state |
| `deviation.py` | the planner's checks for a change during a run; rating warnings |
| `run.py` | storage of runs, recording, attachments, giving up a damaged run |
| `status.py` | the answer of `run status` |
| `review.py` | review form, reviews, findings |
| `history.py` | list and compare runs |
| `export.py` | Markdown and JSON exports |
| `page.py` | a recipe with its steps and pictures as one HTML page |
| `cli.py` | argument parsing and JSON output |

## CLI conventions

- `doughjo [--workspace DIR] <group> <command> [args]`. Output is one JSON object on stdout:
  `{"ok": true, "data": ...}` or `{"ok": false, "error": {"code", "message", "details"}}`.
  `--help`, `guide` and `bundle read` are the exceptions and print plain text.
- Workspace: `--workspace`, else `$DOUGHJO_WORKSPACE`, else the current directory. Parent and
  home directories are never searched.
- Structured input: `--input FILE` or `--input -`. The short forms take the person's words as one
  argument in single quotes, in which a shell expands nothing; `'` is written as `’`.
- Exit status: `0` success; `2` `usage` or `invalid`; `3` `not_found`; `4` `conflict`;
  `5` `illegal_transition` or `not_approved`; `6` `source_error`; `7` `corrupt` or
  `unsupported_version`; `8` `untrusted_source`; `1` an unexpected fault.
  An installed bundle whose files still have their digest but cannot be read is `unsupported_version`:
  another version of Doughjo installed it.
- A failed command leaves state unchanged. A mutation returns the new revision or state version.

## Schema subset

`type` (including a list), `properties`, `required`, `additionalProperties` (boolean or schema),
`items`, `enum`, `const`, `minimum`, `maximum`, `exclusiveMinimum`, `minLength`, `minItems`,
`pattern`, and `$ref` to `#/$defs/<name>`. `$defs` is allowed at the root. `title`, `description`
and `$schema` are annotations with no effect. Any other keyword is an error, not ignored.
In `pattern`, a final `$` matches only the end of the text, not a position before a newline.
`true` is not an integer. NaN and Infinity are refused on load and on dump.

## Bundle format, `schema_version` 1 and 2

`bundle.json`: `id`, `version` (semver), `schema_version`, `name` (language map), `recipe_schema`,
`workflow`, `baseline_recipes`, `knowledge`, `evaluation_schema`, `coach_instructions`, and
optional `profile_questions` (a path). Each path is relative, stays inside the bundle and exists.
Allowed file types: `.json`, `.md`, `.txt`, `.svg`, `.png`, `.jpg`, and `.webp` in version 2. No symlinks or executables.
The top level may also hold `LICENSE`, `NOTICE`, `.gitignore` and `.gitattributes`; a real `.git`
is skipped. A `.git` that is a symlink is an error.

Version 2 has a list `workflows` in place of `workflow`, and optionally `references`. Only the manifest
has a version 2; the other files stay at 1. Each of its recipes has `workflow` and may have `based_on`.
A recipe, a step and a preparation may have `pictures`.
A name of equipment, a measurement or a setting means the same in all workflows, since the profile knows
things by name. Doughjo 0.1.0 refuses version 2. All keys are in [bundle-format.md](bundle-format.md).

Workflow file:

```json
{
  "schema_version": 1, "id": "boil-and-bake", "title": {"en": "..."},
  "formula": "bakers_percent",
  "operations": {"boil": {"title": {"en": "Boil"}}},
  "measurements": {"water_temperature": {"title": {"en": "..."}, "unit": "C", "minimum": 0, "maximum": 110}},
  "phases": [{"id": "boiling", "title": {"en": "Boiling"}}],
  "steps": [{
    "id": "boil", "phase": "boiling", "operation": "boil", "title": {"en": "..."},
    "instruction": {"en": "..."}, "passive": false, "optional": false,
    "duration_minutes": {"min": 1, "max": 2, "earliest": 1},
    "readiness": [{"en": "..."}], "check_in": {"en": "..."},
    "equipment": ["pot"], "settings": {"temperature_c": 100}, "measurements": ["water_temperature"]
  }],
  "preparations": [{
    "id": "heat-water", "title": {"en": "..."}, "duration_minutes": 15,
    "start_at": {"step": "prove", "offset_minutes": 0}, "before_step": "boil",
    "equipment": ["pot"], "settings": {"temperature_c": 100}
  }]
}
```

- `equipment` is an optional map from name to `title` and `heated` (default true). An item with
  `heated: false`, such as gloves, has no temperature check. Findings use the title.
- `formula` is `bakers_percent` or `none`. `duration_minutes` may be absent; `earliest` is the
  shortest plausible time and defaults to `min`.
- Steps run in list order. Their phases must appear in phase order. Every language map has `en`.
- A preparation starts at or before the step it serves. `offset_minutes` counts from the beginning
  of `start_at.step` and is at least 0.
- An `id` uses letters, digits and `-`. Names of operations, measurements, equipment, settings and
  roles may also use `_`.
- A bundled recipe has no `bundle.digest`, since the digest covers the recipe. It is added when the
  recipe enters a workspace.
- A step or preparation may have `optional_equipment`: things that are used when present, such as a
  liner with a heat limit. Its rating is checked when the profile has it; its absence is no finding.
- A preparation may have an `instruction`.
- Validation bounds its own work: 255 characters per path, 100000 schema steps, 200 characters per
  pattern, 2000 files and directories, 20 MiB, 200 findings. Slow backtracking inside a permitted pattern is an accepted risk of a trusted bundle.
- The digest is SHA-256 over sorted `relative-path NUL sha256(content) LF` records.

## Catalogues, `catalog_version` 1

Configuration: `$XDG_CONFIG_HOME/doughjo/catalogs.json`. Cache: `$XDG_CACHE_HOME/doughjo/`.
Absent configuration means one catalogue, `builtin`, which is `catalogs/builtin.json` in the
plugin. Its Brötchen entry is a Git source pointing at `skomp/doughjo-bundles`.

Catalogue source types: `bundled`, `file` (`path`), `git` (`url`, `ref`, `path`).
Bundle source types: `relative` (`path` from the catalogue's directory), `git` (`url`, `ref`,
`path`), and `local` (absolute `path`; allowed only in `file` catalogues).

- Git URLs: `https://`, `ssh://` and `user@host:path`. Refused: `http`, `git`, `ext::`, any
  password, any user part in `https`, a leading `-`, whitespace and control characters.
  `file://` is accepted only with `DOUGHJO_ALLOW_FILE_GIT=1`, for tests and bundle development.
- Discovery reads catalogue files only. It never fetches or opens a candidate bundle.
- One failing source is reported and the others still answer. Status per source: `fresh`,
  `stale` (cached copy, with its time and the failure), `unavailable`, `invalid`, `auth_failed`.
- Two entries with one `id` are both listed with `conflict: true`. Installing one needs `--catalog`.
- Listing is not trust. Install needs `--trust-source` equal to the canonical source that
  `bundle inspect` prints. Without it the error states the source, ref and path.
- Limits: 60 s per Git command, 20 MiB and 2000 files per bundle, 1 MiB per catalogue.

## Workspace

```text
.doughjo/
  .gitignore                     "*": personal records are not committed by default
  workspace.json                 id, schema_version, language, timezone, selected_bundle
  lock
  profile.json                   revision, data
  profile-history/<revision>.json  every earlier and current revision
  bundles/<id>/<version>-<digest12>/provenance.json
  bundles/<id>/<version>-<digest12>/content/...
  recipes/<bundle-id>/<recipe-id>/<revision>.json
  plans/<plan-id>/<revision>.json
  plans/<plan-id>/<revision>.approval.json
  runs/<run-id>/plan.json        the approved plan, self-contained
  runs/<run-id>/events.jsonl     the record
  runs/<run-id>/snapshot.json    derived, rebuildable
  runs/<run-id>/review-<n>.json
  findings.jsonl
  attachments/
  pages/<recipe-id>.html         a copy to look at, replaced each time; no record
```

- Written once, never edited: recipe revisions, plan revisions, approvals, `plan.json`, reviews,
  bundle content. Writing a different body to an existing name is a `conflict`.
- An unknown value is `{"value": null, "unknown_reason": "not_measured|unavailable|not_asked|not_known"}`.
- The active run is found by reading the runs, so no pointer can disagree with the journal.

## Recipe and plan

Recipe: `schema_version`, `id`, `revision`, `parent_revision`, `bundle` (`id`, `version`,
`digest`), `title`, `goal`, `status` (`hypothesis`, `tested`, `historical`), `hypothesis`,
`changes`, `ingredients` (`id`, `name`, `role`, `mass_g`, `optional`), `pieces` (`count`,
`target_mass_g`) or null, `formula` (checked by the bundle's recipe schema), `step_overrides`
(step or preparation id to `instruction`, `duration_minutes`, `settings`), `sources`. A
preparation's `duration_minutes` is one number, as in the workflow, and its override may also set
`start_at`. Optional `derived_from` (`id`, `revision`) names the recipe a personal one came from.
For a bundle of version 2 also `workflow`, optional `based_on`, and optional `in_pieces` of an
ingredient: with `false` it is listed, but counts in no total, percentage or comparison with the pieces.

**Which workflow a recipe gets.** In a selected release of version 2, the one it names. If it names
none, because 0.1.0 stored it, the only workflow of the release it was made for, looked up by id. In a
release of version 1, a recipe without the key gets the only workflow, with a warning if its id is
another. If the selected release does not have the one that is meant, `plan create` fails; no other is
taken. A plan stores its resolved steps and its `reference`, so that an update changes neither.

Storing a recipe with another workflow than its origin's succeeds with the finding `workflow_changed`.
A plan has the warning of that name if the recipe names no workflow and the selected release has one with
another id than the release it was made for. The same id with other steps gives none: a corrected workflow
is meant to reach the recipes. If the recipe's own release is not installed, nothing is said, since its
workflow is not known.

`recipe list` marks each shipped revision with `in_selected_bundle`, compared by id and revision, since an
unchanged recipe keeps the version it came with first. The key is missing if the release cannot be read.

A personal recipe id starts with `my-`, and a bundle may not ship such an id, so a bundle release
never collides with a person's own work. A shipped recipe is known by bundle id, recipe id and
revision; it is compared without bundle version and digest, and planned with the selected
snapshot, which the plan records.
An override's `settings` are merged key by key over the workflow's; its `instruction` and
`duration_minutes` replace the original. The profile stores `data.equipment` as a map from
equipment name to `{"available": true|false|unknown, "max_temperature_c": number|unknown, "note"}`,
where unknown is the explicit form given under Workspace. A name that is absent is `not_asked`.
Under `bakers_percent`, roles `flour` and `water` count towards flour and water mass, and flour is
required. `title`, `goal`, `hypothesis`, `changes`, ingredient `name` and override `instruction`
are a language map or a plain string.

`plan create` resolves recipe, profile and workflow into ordered steps and preparations, with
`computed` totals and `findings`. An `error` finding blocks approval; a `warning` does not.

| Code | Level | Meaning |
|---|---|---|
| `pieces_exceed_total` | error | the pieces weigh more than all ingredients together |
| `pieces_below_total` | warning | more than 5 % of the ingredients is left over by the pieces |
| `preparation_too_late` | error | a preparation takes longer than there is before the step that needs it; with a proposal |
| `preparation_timing_unknown` | warning | that cannot be told, because a step in between has no duration |
| `preparation_temperature_differs` | warning | a preparation heats to another temperature than the first step that uses the thing |
| `equipment_unavailable` | error | a needed thing is not there, says the profile |
| `equipment_unknown` | warning | nobody knows whether a needed thing is there (nor, if it says so, what it can stand) |
| `rating_unknown` | warning | a thing that is there is used hot, and its limit is not known |
| `rating_below_unheated` | warning | the recorded limit is below the plan's temperature, but the bundle says that the thing does not get that hot |
| `temperature_exceeds_rating` | error | a thing is used above its limit |
| `setting_added` | warning | an override gives a step or preparation a setting that the workflow does not have |
| `preparation_shortened` | warning | an override gives a preparation less time than the workflow |
| `workflow_changed` | warning | the recipe was made for a release whose workflow has another id |
| `reference_missing` | warning | the selected release has no reference with the id in the recipe's `based_on` |
| `recipe_from_other_version` | warning | the person's own recipe was made for another version of the bundle than the plan follows |

A finding has `level`, `code`, an English `message`, `where` and `values`, so that the coach can
say it in another language without reading numbers out of the sentence.

Approval names a plan id and revision and stores the digest of that plan. Any edit is a new,
unapproved revision.

## Runs

An event has `id`, `seq`, `type`, `recorded_at`, `occurred_at` (or null), `time_precision`
(`exact`, `approximate`, `unknown`), `step_id` and `data`. State version is the last `seq`.

| Event | Effect |
|---|---|
| `run_started` | the first step is current |
| `step_completed` | must name the current step; `data.basis` is `user_confirmed` or `user_reported` |
| `step_skipped` | optional step, or any step with a reason |
| `reconciled` | user reports being further on; steps passed over are completed, with unknown times unless given in `times`. Its own time is when the named step began |
| `step_reopened` | a step was recorded as over by mistake: it is current again with its earlier start. Needs a reason; refused once a later step is completed |
| `beginning_corrected` | the current step began at another time, or nobody knows when. Nothing else changes. Refused for the first step |
| `preparation_started`, `preparation_done` | recorded; no step change |
| `observation` | recorded; never advances or resets anything. Also allowed after the end, marked `after_run`, as is a reported heat |
| `deviation_proposed`, `deviation_approved`, `deviation_rejected` | only approval changes later steps |
| `deviation_reported` | the user already did it; recorded without claiming prior approval |
| `paused`, `resumed` | the conversation; physical time keeps running |
| `finished`, `abandoned` | terminal; only through `run finish` and `run abandon`, not `run event` |

- `run start` checks the plan against the current profile again; a new error stops it.
- One unfinished run per workspace. Repeating `run start` for it returns the existing state.
- A repeated event id with the same content succeeds without effect; other content is a `conflict`.
- `--expect-version` differing from the state version is a `conflict`.
- An approved deviation carries `changes` (`step_id`, `field`, `to`) for steps that are not
  complete. It is checked against equipment ratings again. `plan.json` never changes.
- No approval sets a temperature above a known rating, even if it lowers an existing excess. Such a
  temperature can only be reported, and then warns while the equipment is in use. A known rating
  counts even if the item is marked unavailable. A needed item that is unavailable is a warning in
  `run status`.
- `deviation_reported` may carry `heat`: `equipment` with `temperature_c`, or with `off: true`. It says
  what the thing is set to now, counts for every step and preparation that is not over and uses the
  thing at a temperature, and its rating warnings appear at once. Status lists it in `heat_now`.
- A heat report without `late` is the newest word about its thing, whatever the clock says. A `late`
  one counts only if it is higher than what stands; otherwise it is only in the journal
  (`late_heat_not_applied`). A step shows the hottest standing heat among its things, unless a
  temperature approved since took over. `step_reopened` leaves the heat as it is.
- `changes` of `deviation_reported` refuses a temperature for equipment that is heated: `heat` is the
  only way to report it.
- After `off`, `heat_is_off` names the steps and preparations that still need the thing. A late heat
  does not undo it, and counts for the ratings only. `heat_reported_in_part` warns when only another
  thing of a step was reported lower than planned.
- Whether a heated preparation is ready is known only from a start or end that is said to be now, or
  from one not told late if nothing was said about its thing before in this run: no report, and no
  approved temperature. Otherwise `ready_reason_code` says why.
- Until the first step that uses the heat is over, `readiness_unknown` or `preparation_not_ready`
  warns. The first ends only when the preparation is recorded as started or done anew; a heat report
  alone does not end it.
- An approval is refused if even the stated start of a preparation leaves too little time.
- `proposal_exceeds_rating` is about a proposal: nothing is set yet, and it cannot be approved.
  `temperature_exceeds_rating` in a run is about a report or the plan now above a rating.
- After `step_reopened`, reported changes for steps that lie ahead again are not applied; they stay
  in the journal.
- A run that ends while a thing is recorded as heated warns with `heat_left_on`, and so does its status
  until the thing is reported as off. The end is not refused. Only a reported heat counts: a planned one
  that nobody reported gives no warning, so the coach asks before the end.
- Storing a thing without its limit warns with `rating_kept` if an old one stays, and a limit above
  300 °C with `rating_implausible`, because it may be meant in °F.
- `finish` needs every step completed or skipped.
- `run advance` needs `--basis`; a confirmation is never assumed.
- An incomplete last journal line is moved to `events.torn-<n>` on the next write and reported.
  Damage anywhere else is `corrupt`, and nothing is written.
- Elapsed time runs from the previous step's completion time. If that is unknown, elapsed time is
  null with a reason, and `at_most` gives a bound if one can be proven from step ends and the run
  start. It is never estimated from `recorded_at`.
- A time in the future by more than 2 minutes is refused. So is one before the last known time,
  unless the record is marked `late`; a late record never changes the current step's elapsed time.
  `reconciled` and `beginning_corrected` may name a time before the last known one, but not one
  before the run start or a known step end.
- `exact` means read from this computer's clock. If the clock is set back during a run, times read
  from it before that are treated as unknown from the next record on, until the user states a time.
  A slow clock that is set forward cannot be recognised.
- `run abandon` on a run whose journal is damaged writes `abandoned.json` beside it and leaves the
  journal untouched. The run then counts as abandoned, even if the journal is repaired.

`run status` returns `run_id`, `status`, `state_version`, `phase`, `step_number`, `step_total`,
`previous_step`, `current_step` (with approved changes applied), `next_step`, `heat_now`,
`can_finish`, `preparations_due_now`, `preparations_outstanding`, `elapsed`, `open_deviations`, `recent_observations`, `warnings`. Due and
ready times carry their own precision (`due_precision`, `ready_precision`).

`review form` returns the bundle's evaluation fields, ready to ask one at a time. It is in English
where the bundle has no other language, and the coach translates. A field carries the limits that
`review save` enforces (`values`, `const`, `pattern`, `items`). `other_names` lists where the bundle
allows further names. More than 500 fields are refused, nested ones included.

`run at`, `run heat`, `run prepare`, `run note`, `run reopen`, `run changed` and `run skip` are short forms of `run event` without
JSON. They only record: none can propose or approve a change, or end a run. A permission rule for
note-taking can name them. The `statement` of a reported heat and the `reason` of `reconciled` and
`beginning_corrected` may be an explicit unknown. `plan approve --statement` and `profile equipment` are
short forms too, and not part of such a rule.

`guide NAME` prints a file of `knowledge/shared/`, and `bundle read` a file of an installed bundle after
checking its digest, marked as data. Both print text, not JSON.

`run at --correct` changes when the current step began. It is an event of its own,
`beginning_corrected`: everything else that is recorded, such as a reported duration or a preparation
that is due, stays as it was.

A workflow may name its settings and their values (`settings`) and what to do when something goes
wrong (`emergency`), a recipe what its formula assumes (`formula_titles`). File names in a bundle are
limited to ASCII letters, digits, `.`, `_`, `-` and `/`, so that a name cannot pose as a sentence of
Doughjo.

`export plan` writes a sheet from which a bake can be finished without the assistant. It shows the
approved plan, not changes agreed to during a run.

`plan list` gives every plan revision, newest first. `bundle show ID`, `--plan` or `--run` gives the
folder of the installed revision after checking its digest.

`export run` includes only fields on an allow-list and names the rest in `left_out`: profile data,
attachments and free notes stay out unless `--include-personal` is given. A personal recipe keeps
its own words. `export review` exports the whole review.

`page RECIPE` works out the steps as `plan create` does, without storing a plan, and writes one HTML file. It
says that it is a recipe and no approved plan, and what its `status` means. Rules:

- No script, nothing from the network, a content security policy that forbids both, and every text escaped.
- Without `--to` the file is `.doughjo/pages/RECIPE.html`. With `--to` it must be new. `--share` needs `--to`.
- `--share` leaves out bakes, photos, ratings, free notes and profile. `--with-bakes` adds bakes with ratings
  and photos, never free notes or the profile. `left_out` names what is missing. The words of a person's own
  recipe stay, and `own_words` warns. So do their target and ratings with `--with-bakes` (`own_words_of_bakes`).
- Metadata is taken out of the photos on a person's own page too. Where it cannot be, the photo is shown there
  with the warning `photo_with_metadata`, and left out of a page to pass on (`photo_not_cleaned`).
- `--open` asks for a browser. If there is none, `opened` is false and the command still succeeds.
- At most 6 photos, and 20 MiB of pictures and photos together. What does not fit is counted on the page.
- Pictures are read from the installed release. A stored recipe and a plan have none, so a release may add or
  change a picture without a new `revision` of the recipe.

## Divergences from the brief

- The Brötchen bundle is not in the plugin. The built-in catalogue points to its repository, so
  the first install needs network access and read access to that repository.
- `plans/` is a separate directory, so an unapproved plan exists without a run.
- Review data is kept as numbered files so that a revised review keeps the earlier one.
- The workspace is not looked up in parent directories.
