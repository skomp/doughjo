# Writing a Doughjo bundle

A bundle is a directory that teaches Doughjo one product. It holds JSON files and Markdown text,
no code. You can write one in any Git repository, as the whole repository or a folder in it.

There are two versions of `bundle.json`. In version 1 a bundle has one workflow. In version 2 it has
a list of them, and can hold published references and pictures. An ingredient can be left out of the total.
Write version 1 if you need none of these: both are read, and Doughjo 0.1.0 reads only version 1.
See [Several workflows](#several-workflows).

Check it with:

```sh
doughjo bundle validate PATH
```

`PATH` is the directory that holds `bundle.json`. The answer is one JSON object. Exit status `0`
means there is no error: `data` has `id`, `version`, `digest` and `findings`, where only warnings
can remain. Exit status `2` means there are errors, listed in `error.details`. Exit status `3`
means `PATH` is not a directory (a `PATH` that cannot be looked at gives `2`). One run reports
every fault it can reach; fix them and run again. At most 200 findings are listed, errors kept
first, and then one more says how many were left out.

**A valid bundle is not a proven one.** Validation checks structure and references. It does not
show that a recipe works, that times and temperatures are right or safe, or that the prose is
harmless. Test what you publish, and say in the text what is untested.

## Rules for all files

- Allowed files: `.json`, `.md`, `.txt`, `.svg`, `.png`, `.jpg`, and in version 2 `.webp`, with
  lowercase extensions.
  Anything else is an error, for example `.DS_Store`. At the top of the bundle only, `LICENSE`,
  `LICENSE.md`, `LICENSE.txt`, `NOTICE`, `.gitignore` and `.gitattributes` are also allowed, with
  no warning. A `.git` directory or file at the top is ignored.
- No symlinks, no executable files, no other special files.
- The names of files and directories have only the letters `a-z` and `A-Z`, digits, `.`, `_` and
  `-`, and do not begin with `-`. No spaces, no umlauts: a name is shown to people and to the coach
  as it is, and must not be able to look like a sentence.
- All text is UTF-8. Neither a text or key in a JSON file nor a Markdown or text file the
  manifest names may hold control characters or characters that change the direction of text or
  cannot be seen. Line breaks and tabs are fine inside texts and files (a file may also use `\r\n`
  and start with a byte order mark), and so are no-break spaces, joiners and soft hyphens.
- At most 2000 files and directories together, 20 MiB in all, and 4 MiB per JSON file.
- JSON is strict UTF-8: no comments, no `NaN` or `Infinity`, no key twice in one object.
  A number too large for a 64-bit float (such as `1e999`, or `1` with 400 zeros) is refused.
- A path in `bundle.json` is relative to the bundle, uses `/`, may not contain `..`, and has at
  most 255 characters.
- A file that `bundle.json` does not name gives a warning, so that you notice a forgotten one.
  `README.md` at the top and everything under `examples/` and `tests/` are exempt.
- A picture counts as named when a recipe, a step or a preparation names it (see
  [Pictures](#pictures)), or when a Markdown file of the bundle links to it by
  relative path: `![alt](../images/crumb.png)`, a `[label]: path` definition, or `<img src="path">`.
- In `bundle.json`, a workflow, a recipe, a reference and the questions file, an unknown key is an
  error.

## Words used below

| Type | Meaning |
|---|---|
| id | 1 to 64 of `a-z`, `0-9`, `-`, not starting with `-` |
| name | like an id, and `_` is allowed (not first) |
| text | a string that is not empty or blank |
| language map | an object from language code (`de`, `pt-BR`) to text, with `en`: `{"en": "Mix", "de": "Mischen"}` |
| text or map | a language map, or a plain string for text in one language |
| number | a JSON number; `true` is not one |
| whole number | a number without a decimal point |

Ids identify things of one kind; a name is what you refer to something by, such as a measurement
or a piece of equipment.

## `bundle.json`

| Key | Type | Required | What it affects |
|---|---|---|---|
| `id` | id | yes | identifies the bundle; recipes, plans and runs refer to it |
| `version` | semantic version (`1.2.3`, at most 64 characters) | yes | identifies a release; raise it when anything changes |
| `schema_version` | the number `1` or `2` | yes | the version of `bundle.json`; every other file stays at `1` |
| `name` | language map | yes | what people see |
| `recipe_schema` | path to `.json` | yes | checks the `formula` object of every recipe |
| `workflow` | path to `.json` | in version 1 only | the steps of a run |
| `workflows` | list of paths to `.json`, at least one, none twice | in version 2 only | the workflows; each recipe names its own |
| `baseline_recipes` | list of paths to `.json`, at least one, none twice | yes | the recipes people start from |
| `knowledge` | list of paths to `.md` or `.txt`, may be empty | yes | what the coach reads to explain things |
| `evaluation_schema` | path to `.json` | yes | checks the `evaluation` object of a review |
| `coach_instructions` | path to `.md` or `.txt` | yes | how the coach guides this product |
| `profile_questions` | path to `.json` | no | what to ask a person about themselves and their kitchen |
| `references` | list of paths to `.json`, none twice | no, and in version 2 only | formulas that others published; see [References](#references) |

Instructions and knowledge are teaching material. They cannot relax the rules on approval, saved
records, safety or evidence.

## Workflow

All keys of the top level are required except `equipment`, `settings` and `emergency`.
`operations`, `measurements` and `preparations` may be empty (`{}`, `[]`).

| Key | Type | What it affects |
|---|---|---|
| `schema_version` | `1` | format version |
| `id` | id | identifies the workflow |
| `title` | language map | what people see |
| `formula` | `"bakers_percent"` or `"none"` | with `bakers_percent`, ingredient roles `flour` and `water` give flour and water mass, and every recipe needs flour |
| `operations` | object: name → `{"title": language map}` | the kinds of action a step can be |
| `measurements` | object: name → definition | what can be measured and recorded |
| `phases` | list of `{"id": id, "title": language map}`, at least one | groups the steps; the list order is the order of work |
| `steps` | list of steps, at least one | done in list order |
| `preparations` | list of preparations | things to start early enough for a later step |
| `equipment` | object: name → `{"title": language map, "heated"?: true or false}` (optional) | what people see instead of the name, and whether the thing gets as hot as the step (default `true`) |
| `settings` | object: name → `{"title": language map, "values"?: object, "unit"?: text}` (optional) | what people see instead of the names and values of settings; see below |
| `emergency` | list of language maps, at least one (optional) | what to do when something goes wrong; see below |

A **measurement definition** has `title` (language map, required), `unit` (text, required; for
example `C`, `g`, `mm`, `points`), and optionally `minimum` and `maximum` (numbers) for
plausible values.

**Emergency.** Say in `emergency` what to do when something goes wrong: fire or smoke, nobody there
to help, the product ready before the source of heat is. It stands in a box at the top of the sheet
that people print, and in `run status --full`. One short instruction per entry, the most urgent
first, and complete without the rest of the bundle. Name no temperature or time of the recipe, since
a plan may change them. Without it the sheet has one line: if you cannot go on, switch off every
source of heat.

### Steps

| Key | Type | Required | What it affects |
|---|---|---|---|
| `id` | id, unique among steps and preparations | yes | recipes and run records refer to it |
| `phase` | id of a phase | yes | grouping; a step may not be in an earlier phase than a step before it |
| `operation` | name defined in `operations` | yes | the kind of action |
| `title` | language map | yes | what people see |
| `instruction` | language map | yes | what to do |
| `passive` | `true` or `false` (default `false`) | no | the person waits and has nothing to do |
| `optional` | `true` or `false` (default `false`) | no | may be skipped without a reason |
| `duration_minutes` | duration | no | the schedule; leave it out if you cannot say |
| `readiness` | list of language maps | no | signs that show the step is done; better than a clock |
| `check_in` | language map | no | the question to ask at this step |
| `equipment` | list of names | no | what is needed; checked against what the person has |
| `settings` | object | no | settings of the equipment |
| `optional_equipment` | list of names | no | things used when present; see below |
| `measurements` | list of names defined in `measurements` | no | what to record at this step |
| `pictures` | list of pictures | no, and in version 2 only | shown with this step; see [Pictures](#pictures) |

A **duration** is `{"min": 30, "max": 60, "earliest": 25}`: `min` and `max` are required and give
the usual range, `earliest` (default: `min`) is the shortest plausible time. All are numbers of at
least 0, with `earliest` <= `min` <= `max`.

**Settings** map names to a number, a text, `true` or `false`. Use `temperature_c` (a number, in
°C) for a temperature: it is compared with the rating of each piece of equipment the step or
preparation lists, and a temperature above a rating blocks the plan. Any other name that starts
with `temperature`, such as `temperature_f`, is an error, since nothing would check it.

**Titles for settings.** People see `oven_mode: top_bottom_heat` just like that, in every
language, unless the workflow's `settings` has words for it:

```json
"settings": {
  "temperature_c": {"title": {"en": "Temperature", "de": "Temperatur"}, "unit": "C"},
  "oven_mode": {"title": {"en": "Heat", "de": "Heizart"}, "values": {
    "top_bottom_heat": {"en": "top and bottom heat", "de": "Ober-/Unterhitze"}}},
  "layers": {"title": {"en": "Layers", "de": "Lagen"}}
}
```

`values` gives a title to each text the setting can have, and `unit` is shown behind a number; write
`C` for °C, the only unit `temperature_c` can have. The map is optional as a whole. If it is there,
every setting that a step or preparation uses must be in it, `temperature_c` too, and every text it
is set to must be in `values`; anything missing is an error. Settings and values that no step uses
are allowed, since an override may use them. An override may also use others, in one of your recipes
too: nothing checks that, and what has no title is shown as it is. The original names and values
stay in every record and answer, next to the titles.

Use one name per piece of equipment throughout the bundle. Declare it in the workflow's
`equipment` to give it a title, and set `"heated": false` for what does not get as hot as the step
it is listed in, such as gloves held in the hand: it then has no temperature check, and nobody is
asked how much heat it stands. A declared name that no step or preparation lists is a warning.

`optional_equipment` names things that are used when the person has them, such as a liner with a
heat limit. Its rating is checked when the person's profile has it; its absence is no finding. A
name may not be in both `equipment` and `optional_equipment` of one step or preparation.

### Preparations

| Key | Type | Required | What it affects |
|---|---|---|---|
| `id` | id, unique among steps and preparations | yes | run records refer to it |
| `title` | language map | yes | what people see |
| `duration_minutes` | number greater than 0 | yes | how long it takes |
| `start_at` | `{"step": id of a step, "offset_minutes": number of at least 0}`, both required | yes | start it this long after that step begins |
| `before_step` | id of a step | yes | it must be finished when this step begins |
| `instruction` | language map | no | what to do |
| `equipment` | list of names | no | as for steps |
| `optional_equipment` | list of names | no | as for steps |
| `settings` | object | no | as for steps |
| `pictures` | list of pictures | no, and in version 2 only | as for steps |

`start_at` may not be after the beginning of `before_step`: name an earlier step, or the same step
with offset `0`. Planning also checks that the preparation can finish when the steps in between end
at their `earliest` times, so choose a start early enough for that.

If a preparation is dangerous, such as heating fat, somebody has to stay with it. It may run during a
`passive` step, which says that there is nothing to do, only if the `instruction` of that step says to
stay with it from then on. Nothing checks this.

## Recipes

One file per recipe. All keys are required; use `null`, `[]` or `{}` where the type allows it.
Two recipes may not share both `id` and `revision`. An `id` may not start with `my-`: such ids are
for the recipes people make themselves, so that a release of yours never collides with their work.
Only those have the key `derived_from`. The key `formula_titles` is optional. `workflow`,
`based_on` and `pictures` exist only in a bundle of version 2.

A workspace keeps every recipe revision it has copied and never overwrites one. It knows your
recipe by bundle id, recipe id and `revision`, and compares it without the bundle `version`. So a
new release with an unchanged recipe needs nothing from you. When you change what a recipe says,
give it a new `revision` (with the old one as `parent_revision`): otherwise people who have the
older one cannot select your release.

| Key | Type | What it affects |
|---|---|---|
| `schema_version` | `1` | format version |
| `id` | id, not starting with `my-` | identifies the recipe |
| `revision` | whole number of at least 1 | each change to a recipe is a new revision; start with `1` |
| `parent_revision` | earlier revision number, or `null` | where this revision came from |
| `bundle` | `{"id": ..., "version": ...}` | must equal those of `bundle.json`; no `digest`, which is added when the recipe is copied into a workspace |
| `title`, `goal` | text or map | what people see; what the recipe aims at |
| `status` | `"hypothesis"`, `"tested"` or `"historical"` | how much to trust it; use `hypothesis` unless you have results |
| `hypothesis` | text or map, or `null` | what this recipe is expected to show |
| `changes` | list of texts or maps | what differs from the parent revision, and why |
| `ingredients` | list, at least one | see below |
| `pieces` | `{"count": whole number of at least 1, "target_mass_g": number greater than 0}` or `null` | shaping; planning compares it with the total ingredient mass |
| `formula` | object | your product's own numbers, checked by `recipe_schema` |
| `formula_titles` | object: key of `formula` → `{"title": text or map, "unit"?: text}` (optional) | shows these values to people; see below |
| `step_overrides` | object: step or preparation id → `{"instruction"?, "duration_minutes"?, "settings"?}` | changes these parts of that step or preparation for this recipe (see Planning); `instruction` is a text or map; `duration_minutes` is a duration for a step and a number greater than 0 for a preparation |
| `sources` | list of texts | where the recipe and its claims come from |
| `workflow` | id of a workflow of the bundle | the workflow this recipe follows, and its `step_overrides` are checked against; required in version 2, unknown in version 1 |
| `based_on` | id of a reference of the bundle (optional) | the published formula this recipe was made from; unknown in version 1 |
| `pictures` | list of pictures (optional) | shown at the top of the recipe page; unknown in version 1; see [Pictures](#pictures) |

Each **ingredient** has all of `id` (id, unique in the recipe), `name` (text or map), `role`
(name), `mass_g` (number of at least 0, in grams) and `optional` (`true` or `false`).

In a bundle of version 2 it can also have `in_pieces` (`true` or `false`, default `true`). Set it to
`false` for what does not become part of the pieces as they are weighed: fat for frying, flour for the
board, a filling put in after baking. It is listed as an extra, and counts neither in the total nor in the
percentages nor in the comparison with `pieces`. The command `calc scale` leaves its mass as it is, lists it
in `not_scaled` and says in `note` that somebody has to decide how much is needed: fat follows from the
pan, not from the pieces. With `bakers_percent` at least one flour has to count.

`formula` in a recipe is not the same as `formula` in the workflow: the workflow says how
ingredient masses are read, the recipe's object holds further values that you define.

**Titles for the formula.** People see a value of `formula` only if `formula_titles` names it. Use
it for what the recipe assumes and a person should know, such as the temperature of the room:

```json
"formula": {"room_temperature_c": {"min": 20, "max": 25}, "thickness_mm": 2},
"formula_titles": {
  "room_temperature_c": {"title": {"en": "Assumed kitchen temperature",
                                   "de": "Angenommene Küchentemperatur"}, "unit": "C"}
}
```

This is shown as "Assumed kitchen temperature: 20 to 25 °C". The printed sheet leaves these values
and the `goal` out when the plan changes any step, since they may no longer hold, and never has the
`hypothesis`. Each key must be one of `formula`, and
its value a number, a text, `true` or `false`, or an object of just the numbers `min` and `max`. A
text is shown as it is, in every language. Adding or changing titles changes what the recipe says,
so it needs a new `revision` once people have the recipe.

## Several workflows

In version 2 each recipe names its workflow. There is no default, even if the list has only one.
The ids of the workflows are unique in the bundle. A workflow that no baseline recipe uses is a
warning. All recipes share one `recipe_schema` and one `evaluation_schema`.

**Override or new workflow?** Use `step_overrides` while the steps and their order stay the same:
another temperature, time or setting, or other words for a step. Write a new workflow when a step is
added, left out or moved, or when one needs other equipment, signs or measurements. An override
cannot change those. More water or a hotter oven is an override. A preferment is a new workflow.

**A name means one thing in the whole bundle**, since a person's profile knows a piece of equipment
only by its name. So these are errors:

- A piece of equipment has another `title` or `heated` in another workflow. Leaving `heated` out is
  the same as `true`. A language that one title lacks is a difference too.
- A piece of equipment is declared in one workflow, and used but not declared in another.
- A measurement or a setting has another `unit` in another workflow. A setting with a `unit` in one
  workflow and none in another passes.

**Keep the `id` of a workflow** when you correct it, so that the correction reaches the recipes people
have. Give another process another `id`, in version 1 too: then people are told.

Steps, phases and operations belong to their workflow. Two workflows can both have a step `rest`,
with different times.

**From version 1 to 2:**

1. In `bundle.json`, set `schema_version` to `2`, put the path from `workflow` into a list
   `workflows`, and raise `version`.
2. Keep the `id` of the workflow you had. A recipe that people already have names no workflow, and
   finds its own by that id.
3. Add `workflow` to every recipe. This changes what the recipe says, so give it a new `revision`,
   with the old one as `parent_revision`. Set the new version in its `bundle`.

Doughjo 0.1.0 refuses a bundle of version 2 as an unsupported version. People need a newer Doughjo
first, so say so where you publish the bundle.

## References

A reference records what a book, a school or a website published, as it stands there. It has no
steps, so nobody can plan with it. A recipe made from it names it in `based_on`, and says in
`changes` and `sources` what it adds or does differently. To people it is called a recipe of its own
that is based on the published one, not the original. It is still a `hypothesis`: that a formula was
published does not show that your recipe works.

| Key | Type | Required | What it holds |
|---|---|---|---|
| `schema_version` | `1` | yes | format version |
| `id` | id, unique among references | yes | `based_on` refers to it |
| `title` | text or map | yes | what people see |
| `publisher` | text | yes | who published it |
| `source` | text | yes | the name of the book, page or sheet |
| `url` | address that starts with `https://`, with only `a-z`, `A-Z`, `0-9`, `.` and `-` in the host | no | where it can be read |
| `read_on` | day, `YYYY-MM-DD` | yes | when you read it |
| `ingredients` | list, at least one | yes | each has `name` (text or map) and `as_published` (text), and can have `amount` (number of at least 0) together with `unit` (text) |
| `parameters` | list, may be empty | yes | other published values, each with `name` (text or map) and `as_published` (text) |
| `not_stated` | list of texts or maps, may be empty | yes | what the source leaves open |
| `notes` | list of texts or maps | no | anything else worth knowing |

Write only what you read in the source. Do not fill a gap: name it in `not_stated`, and put your own
value into the recipe. The second example below has a reference.

What a source publishes may be under a licence:

- Note the licence of the source in `notes`, as the source states it.
- Take over facts, such as amounts, times and temperatures, and short original terms only.
- Write the instructions yourself.
- Take over texts or pictures only if their licence allows it.

## Pictures

In version 2 a recipe, a step and a preparation can have `pictures`, a list of at most 3. They are shown on the
page that people get when they ask to see a recipe. Without pictures the page is complete too.

```json
"pictures": [{
  "file": "images/baked.jpg",
  "alt": {"en": "Six round flatbreads on a cloth, with dark spots"},
  "caption": {"en": "From our third test, rolled 2 mm thin"},
  "credit": "Photo: Example Bakery (made up)",
  "licence": "CC BY 4.0",
  "source": "https://example.org/flatbread"
}]
```

| Key | Type | Required | What it holds |
|---|---|---|---|
| `file` | path to `.jpg`, `.png`, `.webp` or `.svg` | yes | the picture, in the bundle |
| `alt` | text or map | yes | what is to be seen, for people who cannot see it |
| `credit` | text or map | yes | who made it |
| `licence` | text or map | yes | under which licence you may pass it on |
| `caption` | text or map | no | what it shows, below the picture |
| `source` | address that starts with `https://`, as `url` in a reference | no | where it comes from |

- A picture has at most 2 MiB and 50 million pixels, its content fits its name, and it is not cut off. All
  pictures count towards the 20 MiB of the bundle. A page holds 20 MiB of pictures. The same file in
  several steps counts each time.
- An `.svg` is a plain drawing: no script, event attribute, `foreignObject`, HTML, DOCTYPE or entity, no element
  inside a `style`, and no reference to anything outside the file. An embedded `data:` image is refused too. Use `.png` or `.jpg` for that.
- **Use only what you may pass on:** your own pictures, or those with a licence that allows it. A picture
  found on the web without one is not free. Nothing checks what you write in `credit` and `licence`.
- **A picture of a result is a claim.** Show what came out of this recipe, or say in `caption` what it is instead.
  Never use a generated picture, or one of another recipe, as proof of a result. A drawing that explains how to
  fold is fine.
- **Remove the place and other hidden data from a photo before you publish it.** Doughjo embeds the pictures of a
  bundle as they are, with all that is in the file.
- A picture is not part of what a recipe says. You can add or change one without a new `revision`; raise only the
  `version` of the bundle. Recipes that people make themselves cannot have `pictures`. The page shows those of
  the recipe theirs was made from, and says so.

## Planning

A plan is one recipe revision resolved against its workflow and what a person has. It follows the
release of your bundle that the person has selected, so a corrected workflow reaches the recipes
they already have. In version 2 it is the workflow the recipe names. If the selected release has no
such workflow, no plan is made; another workflow is never taken instead.

What a plan does with your files:

**Overrides** are applied to the workflow, the recipe's first and then any the person asks for
when the plan is made. `settings` are merged key by key: `{"temperature_c": 200}` changes the
temperature and keeps the other settings, and no override removes one. `instruction` and
`duration_minutes` replace the original as a whole, so a duration without `earliest` has its `min`
as the earliest time. The override of a preparation may also set `start_at`, with the form and
rules it has in the workflow. An override changes only the step or preparation it names. If a
recipe changes the temperature or heat mode of a step, override the preparation that sets it up
too. A plan warns when an override makes a preparation shorter than the workflow says, or adds a
setting that the step does not have.

**Equipment.** A person's profile says, for each name, whether the thing is there and the highest
temperature it can stand. For the names in `equipment` of a step or preparation: recorded as not
there is an error; not known whether it is there is a warning. For those and the names in
`optional_equipment`: a rating below the `settings.temperature_c` of a step or preparation that
lists the name is an error. A rating that is not known is a warning, only for things listed where
there is a temperature. There is one finding of a kind per thing, not one per step. Things declared
`"heated": false` have no temperature check, so declare it only for what really stays cooler: if a
person has recorded a rating below the temperature all the same, the plan warns.

No piece of equipment is special: whatever produces the heat has a rating too, its highest setting.

**Optional equipment** that the profile does not have, or records as not there, gives no finding.
When the profile has it, its rating is checked like any other.

**Times.** Steps start one after another in list order. A plan states when each step and
preparation starts at the earliest (every step ends at its `earliest`, optional steps are left
out) and in the usual range (`min` to `max`). A step without a duration makes all later times
lower bounds. A preparation that cannot finish before `before_step` begins at the earliest is an
error. It is only a warning if a step in between that is not optional has no duration.

**Preparation temperatures.** A warning says so when a preparation has another `temperature_c`
than the first step, from `before_step` on, that has a temperature and shares a heated name in
`equipment` with it.

## Profile questions

```json
{"schema_version": 1, "questions": [
  {"id": "heat-source", "question": {"en": "What do you cook on?"}, "kind": "choice",
   "options": [{"id": "gas", "title": {"en": "Gas"}}], "why": {"en": "Gas reacts faster."}}
]}
```

Both top keys are required. A question has `id` (id, unique), `question` (language map) and `kind`
(`"text"`, `"number"` or `"choice"`), all required. `options` is required for `choice` and not
allowed otherwise: a list, not empty, of `{"id": id, "title": language map}` with unique ids.
`why` (language map, optional) tells the person why you ask.

## Schemas

`recipe_schema` and `evaluation_schema` are written in a small part of JSON Schema:

`type` (also a list of types), `properties`, `required`, `additionalProperties` (`true`, `false`
or a schema), `items`, `enum`, `const`, `minimum`, `maximum`, `exclusiveMinimum`, `minLength`,
`minItems`, `pattern`, and `$ref` to `#/$defs/<name>`. `$defs` is allowed at the top of the file.
`title`, `description` and `$schema` are allowed and do nothing. Any other keyword is an error.

`integer` means a whole number (`1.0` is not one).

A `pattern` is a Python regular expression of at most 200 characters, searched anywhere in the
text; anchor it with `^` and `$`. Every `$` outside a character class means the end of the text,
not the position before a final newline. Keep patterns simple: some short expressions, such as
`(a+)+$`, take practically forever on the wrong text. Doughjo does not guard against that; it is
an accepted risk of a bundle its user chose to trust.

Checking one value is limited to 100000 steps, which only a schema that loops over itself or
compares very long lists comes near.

`recipe_schema` describes only the recipe's `formula` object, and `evaluation_schema` only the
`evaluation` object of a review, not the whole file.

## A minimal bundle

Seven files, `schema_version` 1. Copy them, then change them. A test of Doughjo checks that they
validate.

<!-- file: bundle.json -->
```json
{
  "id": "flatbread",
  "version": "0.1.0",
  "schema_version": 1,
  "name": {"en": "Flatbread", "de": "Fladenbrot"},
  "recipe_schema": "schemas/recipe.json",
  "workflow": "workflows/pan.json",
  "baseline_recipes": ["recipes/baseline.json"],
  "knowledge": ["knowledge/heat.md"],
  "evaluation_schema": "schemas/evaluation.json",
  "coach_instructions": "instructions.md"
}
```

<!-- file: workflows/pan.json -->
```json
{
  "schema_version": 1,
  "id": "pan",
  "title": {"en": "Flatbread in a pan"},
  "formula": "bakers_percent",
  "operations": {
    "mix": {"title": {"en": "Mix"}},
    "rest": {"title": {"en": "Rest"}},
    "cook": {"title": {"en": "Cook"}}
  },
  "measurements": {
    "cook_seconds": {"title": {"en": "Cooking time per side"}, "unit": "s", "minimum": 0}
  },
  "phases": [
    {"id": "dough", "title": {"en": "Dough"}},
    {"id": "cooking", "title": {"en": "Cooking"}}
  ],
  "steps": [
    {"id": "mix", "phase": "dough", "operation": "mix", "title": {"en": "Mix"},
     "instruction": {"en": "Mix everything until no dry flour is left."},
     "duration_minutes": {"min": 5, "max": 10}, "equipment": ["bowl"]},
    {"id": "rest", "phase": "dough", "operation": "rest", "title": {"en": "Rest"},
     "instruction": {"en": "Cover the dough and leave it."}, "passive": true,
     "duration_minutes": {"min": 20, "max": 40, "earliest": 15},
     "readiness": [{"en": "It stretches without tearing at once."}],
     "check_in": {"en": "Does it stretch easily?"}},
    {"id": "cook", "phase": "cooking", "operation": "cook", "title": {"en": "Cook"},
     "instruction": {"en": "Roll thin and cook on both sides in the hot pan."},
     "equipment": ["pan"], "settings": {"temperature_c": 220},
     "measurements": ["cook_seconds"]}
  ],
  "preparations": [
    {"id": "heat-pan", "title": {"en": "Heat the pan"}, "duration_minutes": 5,
     "start_at": {"step": "rest", "offset_minutes": 0}, "before_step": "cook",
     "equipment": ["pan"], "settings": {"temperature_c": 220}}
  ]
}
```

<!-- file: schemas/recipe.json -->
```json
{
  "title": "Values of a flatbread recipe",
  "type": "object",
  "required": ["thickness_mm"],
  "additionalProperties": false,
  "properties": {"thickness_mm": {"type": "number", "exclusiveMinimum": 0, "maximum": 10}}
}
```

<!-- file: schemas/evaluation.json -->
```json
{
  "title": "What to judge after cooking",
  "type": "object",
  "properties": {
    "softness": {"type": "integer", "minimum": 1, "maximum": 5},
    "notes": {"type": "string"}
  }
}
```

<!-- file: recipes/baseline.json -->
```json
{
  "schema_version": 1,
  "id": "baseline",
  "revision": 1,
  "parent_revision": null,
  "bundle": {"id": "flatbread", "version": "0.1.0"},
  "title": {"en": "Plain flatbread"},
  "goal": {"en": "Soft, foldable rounds."},
  "status": "hypothesis",
  "hypothesis": {"en": "A short rest is enough to roll it thin."},
  "changes": [],
  "ingredients": [
    {"id": "flour", "name": {"en": "Wheat flour"}, "role": "flour", "mass_g": 300, "optional": false},
    {"id": "water", "name": {"en": "Water"}, "role": "water", "mass_g": 180, "optional": false},
    {"id": "salt", "name": {"en": "Salt"}, "role": "salt", "mass_g": 6, "optional": false}
  ],
  "pieces": {"count": 6, "target_mass_g": 80},
  "formula": {"thickness_mm": 2},
  "step_overrides": {},
  "sources": ["Untested example from the Doughjo authoring guide."]
}
```

<!-- file: instructions.md -->
```markdown
Ask one question at a time. Warn that the pan and the steam are hot.
```

<!-- file: knowledge/heat.md -->
```markdown
A pan that is too cool dries the bread before it browns. This is a rule of thumb.
```

## A second workflow

The bundle above, moved to version 2, with a dough that rests in the fridge overnight. That adds a
step, so it is a new workflow. A test of Doughjo checks this one too.

Change these keys of `bundle.json`, and remove `workflow`:

<!-- second bundle, keys of: bundle.json -->
```json
{
  "version": "0.2.0",
  "schema_version": 2,
  "workflows": ["workflows/pan.json", "workflows/overnight.json"],
  "baseline_recipes": ["recipes/baseline.json", "recipes/overnight.json"],
  "references": ["references/school.json"]
}
```

Change these keys of the recipe there is:

<!-- second bundle, keys of: recipes/baseline.json -->
```json
{
  "revision": 2,
  "parent_revision": 1,
  "bundle": {"id": "flatbread", "version": "0.2.0"},
  "workflow": "pan",
  "changes": [{"en": "Names its workflow. Nothing else is different."}]
}
```

Add three files:

<!-- second bundle, file: workflows/overnight.json -->
```json
{
  "schema_version": 1,
  "id": "overnight",
  "title": {"en": "Flatbread with a night in the fridge"},
  "formula": "bakers_percent",
  "operations": {
    "mix": {"title": {"en": "Mix"}},
    "rest": {"title": {"en": "Rest"}},
    "cook": {"title": {"en": "Cook"}}
  },
  "measurements": {
    "cook_seconds": {"title": {"en": "Cooking time per side"}, "unit": "s", "minimum": 0}
  },
  "phases": [
    {"id": "dough", "title": {"en": "Dough"}},
    {"id": "cooking", "title": {"en": "Cooking"}}
  ],
  "steps": [
    {"id": "mix", "phase": "dough", "operation": "mix", "title": {"en": "Mix"},
     "instruction": {"en": "Mix everything until no dry flour is left."},
     "duration_minutes": {"min": 5, "max": 10}, "equipment": ["bowl"]},
    {"id": "chill", "phase": "dough", "operation": "rest", "title": {"en": "Chill"},
     "instruction": {"en": "Cover the dough and put it into the fridge overnight."},
     "passive": true, "duration_minutes": {"min": 600, "max": 900},
     "equipment": ["bowl", "fridge"]},
    {"id": "rest", "phase": "dough", "operation": "rest", "title": {"en": "Warm up"},
     "instruction": {"en": "Leave the covered dough in the kitchen."}, "passive": true,
     "duration_minutes": {"min": 45, "max": 60}},
    {"id": "cook", "phase": "cooking", "operation": "cook", "title": {"en": "Cook"},
     "instruction": {"en": "Roll thin and cook on both sides in the hot pan."},
     "equipment": ["pan"], "settings": {"temperature_c": 220},
     "measurements": ["cook_seconds"]}
  ],
  "preparations": [
    {"id": "heat-pan", "title": {"en": "Heat the pan"}, "duration_minutes": 5,
     "start_at": {"step": "rest", "offset_minutes": 40}, "before_step": "cook",
     "equipment": ["pan"], "settings": {"temperature_c": 220}}
  ]
}
```

<!-- second bundle, file: recipes/overnight.json -->
```json
{
  "schema_version": 1,
  "id": "overnight",
  "revision": 1,
  "parent_revision": null,
  "bundle": {"id": "flatbread", "version": "0.2.0"},
  "workflow": "overnight",
  "based_on": "school",
  "title": {"en": "Overnight flatbread"},
  "goal": {"en": "More flavour, still foldable."},
  "status": "hypothesis",
  "hypothesis": {"en": "A night in the fridge adds flavour."},
  "changes": [{"en": "Half the published amounts. The heat of the pan is our own assumption."}],
  "ingredients": [
    {"id": "flour", "name": {"en": "Wheat flour"}, "role": "flour", "mass_g": 250, "optional": false},
    {"id": "water", "name": {"en": "Water"}, "role": "water", "mass_g": 150, "optional": false},
    {"id": "salt", "name": {"en": "Salt"}, "role": "salt", "mass_g": 5, "optional": false}
  ],
  "pieces": {"count": 5, "target_mass_g": 80},
  "formula": {"thickness_mm": 2},
  "step_overrides": {},
  "sources": ["Untested example from the Doughjo authoring guide."]
}
```

<!-- second bundle, file: references/school.json -->
```json
{
  "schema_version": 1,
  "id": "school",
  "title": {"en": "Flatbread, rested overnight"},
  "publisher": "Example School (made up)",
  "source": "Worksheet 1",
  "url": "https://example.org/worksheet-1",
  "read_on": "2027-01-02",
  "ingredients": [
    {"name": {"en": "Wheat flour"}, "as_published": "500 g", "amount": 500, "unit": "g"},
    {"name": {"en": "Water"}, "as_published": "300 ml", "amount": 300, "unit": "ml"},
    {"name": {"en": "Salt"}, "as_published": "2 tsp"}
  ],
  "parameters": [{"name": {"en": "Rest"}, "as_published": "overnight, in the fridge"}],
  "not_stated": [{"en": "How hot the pan is, and how long each side cooks"}]
}
```
