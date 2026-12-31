# User guide

For installing and the first steps, see the [README](../README.md). Doughjo works in the folder in
which you start Claude Code. Use one folder for your baking, and always start there.

You can write as you speak. Once a bake is going on, you do not need commands: "done", "it's in the
oven" or "I'm stopping for today" is enough. Say so when you do not know something, or when you made
a mistake.

## Commands

| Command | What it does | Example |
|---|---|---|
| `/doughjo:setup` | sets up the folder and your kitchen profile, a few questions at a time | `/doughjo:setup I have a new tray` |
| `/doughjo:catalog` | lists what can be installed, adds or removes catalogues | `/doughjo:catalog` |
| `/doughjo:bundle` | installs, updates or selects a bundle, after showing its source | `/doughjo:bundle broetchen` |
| `/doughjo:plan` | makes a plan, checks it and asks for your approval | `/doughjo:plan crisper than last time` |
| `/doughjo:bake` | starts an approved plan or goes on with a bake | `/doughjo:bake let's go` |
| `/doughjo:resume` | finds the way back into a bake after a break | `/doughjo:resume` |
| `/doughjo:status` | shows where the bake stands; changes nothing | `/doughjo:status` |
| `/doughjo:review` | judges a finished bake and picks one change for next time | `/doughjo:review` |
| `/doughjo:history` | lists or compares your bakes | `/doughjo:history compare the last two` |
| `/doughjo:learn` | explains something; changes nothing | `/doughjo:learn why does dough need rest?` |
| `/doughjo:export` | writes records, or the kitchen sheet of a plan, to a new folder | `/doughjo:export the last bake` |

`setup`, `catalog`, `bundle`, `plan`, `review` and `export` run only when you type them. The others
may also start when you talk about your bake.

## Good to know during a bake

- **The coach can fall silent.** When your usage limit, your credit or your network runs out, it stops,
  also while the oven is hot. Look at `/usage` before you start, and ask for the kitchen sheet: the
  whole plan in a file to print or to open elsewhere. Changes you agree on during the bake are not on
  it. See [the README](../README.md#your-assistant-can-stop-in-the-middle-of-a-bake).
- **Set a timer yourself.** The coach cannot get in touch with you.
- **Time runs on.** Dough rises during a pause too. Say when something happened, as well as you know:
  "about ten minutes ago" is fine, and so is "no idea".
- **Said too early?** "Sorry, I'm not there yet" takes the last step back.
- **Want to change something?** Say so. The coach checks it and asks for your yes. If you have done it
  already, just tell.
- **°C and grams.** All records are in these units. If you think in °F, say so: the coach converts and
  tells you your own number as well. It does not store which unit you prefer.
- **Something burns or smokes:** act first, write later.

### Fewer questions from Claude Code

**Without the rules below, Claude Code asks you before every single note, from your second message on.**
What `bake` and `resume` allow by themselves holds only for the message that calls them. That was seen
in a test conversation, where nobody could answer: in the next message, even recording "the step is
done" was refused.

For a whole bake without these questions, put this into the file `.claude/settings.json` in your baking
folder before you begin. If the file exists already, add the lines to its `allow` list.
`/doughjo:setup` offers to show it to you as well.

```json
{
  "permissions": {
    "allow": [
      "Bash(doughjo guide *)",
      "Bash(doughjo bundle read *)",
      "Bash(doughjo run status *)",
      "Bash(doughjo plan get *)",
      "Bash(doughjo profile get)",
      "Bash(doughjo run advance *)",
      "Bash(doughjo run at *)",
      "Bash(doughjo run heat *)",
      "Bash(doughjo run prepare *)",
      "Bash(doughjo run note *)",
      "Bash(doughjo run reopen *)",
      "Bash(doughjo run changed *)",
      "Bash(doughjo run skip *)",
      "Bash(doughjo run pause *)",
      "Bash(doughjo run resume *)",
      "Skill(doughjo:bake)",
      "Skill(doughjo:resume)"
    ]
  }
}
```

These rules let the coach read, and write down what you report: a step that is done, a note, a
measurement, heat, a preparation, a correction, a pause. None of them can change the plan, record that
you agreed to something, or end a bake.

Claude Code still asks when you agree to a change of the plan, when a bake starts or ends, when you
agree to a plan or a source, and for an export. Leave those questions in place.

**Tried so far,** in test conversations that were given such rules on the command line, not in this
file:

- In a later message too, these went through: `run advance`, `run at`, `run heat`, `plan get`,
  `profile get` and `bundle read`. So did `bake` and `resume` when the coach called them itself.
- `guide`, `run status`, `run note` and `run changed` were only seen in the message that called the skill.
- Not seen at all: `run prepare`, `run reopen`, `run skip`, `run pause` and `run resume`.

## Your own recipes

Tell `/doughjo:plan` what you want to change. For other times or temperatures in one bake, the
starting recipe stays as it is and only the plan differs. For other ingredients or amounts, or for a
change you want to keep, the coach makes a recipe of your own. Its id starts with `my-`. A changed
recipe is a new revision, and the old one stays.

## Catalogues

A catalogue is a list that says where bundles are. One is built in. You can add others, from a Git
repository or a file on your computer, by telling `/doughjo:catalog` the address. How to write one
is in [catalog-format.md](catalog-format.md).

Being in a catalogue does not make a bundle trustworthy. Before installing, you see the source, for
example `git:https://example.org/breads.git@main:bundles/crispbread`: address, branch or tag, and
folder. If you agree, you trust whoever can write there. The coach follows the recipes and advice of
that bundle. Your installed copy changes only if you update it.

Private repositories work if `git` in your terminal can read them. Doughjo never asks for a password.

## Language

Write in your language. The coach answers in it, and it is stored when you set up the folder. To
change it for good, tell `/doughjo:setup`. The time zone cannot be changed after the folder has been
set up. If you move to another one, your times are still right, but shown in the old zone. Texts of
a bundle come in your language if the bundle has it, otherwise the coach translates from English.

## Backup, moving, taking your data out

- **Backup:** copy your baking folder while no bake is being written. Mind the hidden folder
  `.doughjo`: some programs skip it, and Git ignores it on purpose.
- **Moving:** move or copy the folder, also to another computer with Doughjo. Nothing in it depends on
  its place. Added catalogues are not in it but in `~/.config/doughjo`.
- **Taking data out:** `/doughjo:export` writes Markdown to read and JSON to process. The export of a
  bake leaves out profile, pictures and free notes, unless you ask for them. Reviews and the profile
  are exported whole.
- **Without Doughjo:** all records are JSON files. In `.doughjo/runs/<date>-<number>`, `plan.json`
  is the plan and `events.jsonl` what happened, one line each. Do not change these files by hand.

## Removing Doughjo

```sh
claude plugin uninstall doughjo@doughjo-local
claude plugin marketplace remove doughjo-local
```

Your notes stay. Delete `.doughjo` in your baking folder only if you do not want them any more. What
else there is: `~/.config/doughjo` (your catalogues) and `~/.cache/doughjo` (fetched copies). If you
have set `XDG_CONFIG_HOME` or `XDG_CACHE_HOME`, look there.

## If something does not work

The coach tells you what went wrong. If you want to see it yourself, run `doughjo` from the `bin`
folder of the plugin in your baking folder. Its exit status says what kind of fault it was:

| Exit status | What it means | What helps |
|---|---|---|
| 2 | the input was not accepted | the message names the reason |
| 3 | no notes in this folder, or no such bake, plan or bundle | did you start Claude Code in your baking folder? If it is new: `/doughjo:setup` |
| 4 | another bake is not over, a name is taken, or something was changed in another window | finish or give up the other bake; use one window only |
| 5 | not approved, or not possible now | `/doughjo:plan`, or tell the coach which step you are at |
| 6 | a repository could not be fetched | is there a network? Can `git ls-remote` read the address in your terminal? What is installed works without a network |
| 7 | a file is damaged, from a newer version, or Python is too old | `python3 --version` must say 3.11 or newer. Otherwise put back the named file from your backup |
| 8 | you have not agreed to the source yet | `/doughjo:bundle` shows it and asks |
| 1 | a fault in Doughjo | please report it, without personal data |

- **The commands do not appear:** `claude plugin list` must show Doughjo as enabled. Then start Claude
  Code again.
- **The times are wrong:** compare the clock of your computer. Tell the coach what time it is and when
  the step began.
- **A bake cannot be read any more:** restore the baking folder from a backup, or tell the coach to
  give this bake up. Its files stay.
