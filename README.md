# Doughjo

Doughjo is a plugin for [Claude Code](https://code.claude.com) that coaches you through baking
experiments. You plan a bake together, follow it one step at a time, and look at the result
afterwards. Then you change one thing and bake again. Your notes stay on your computer.

The first product is German bread rolls (Brötchen) from a direct yeast dough. It comes as a
*bundle*, a set of recipes, steps and background knowledge that lives in a repository of its own.

**State:** early, version 0.2.0. The starting recipe is a hypothesis. It has
not been baked yet.

## What it does

- asks about your kitchen, one question at a time, and accepts "I don't know"
- makes a complete plan with amounts, times, temperatures and equipment, and tells you what does not
  fit, such as a tray that must not get as hot as the recipe wants
- starts only after you have agreed to the plan
- tells you the one thing to do now, what comes next, and asks one question
- keeps a record of what really happened, so that you can close the laptop and go on later
- shows a recipe as one page with its steps and pictures, to read, print or pass on
- helps you judge the result by your own target and pick one change for the next bake

## What it is not

- not a recipe generator. It coaches what an installed bundle covers, at present Brötchen only.
  For something else it says so and offers to develop a bundle together with you, see
  [below](#something-else-than-brötchen)
- not a timer or a sensor. It cannot see your kitchen or remind you: set a timer yourself
- not a food safety authority. It passes on what a bundle says and cannot check your kitchen

## Your assistant can stop in the middle of a bake

**Expect this to happen.** The coach needs Claude. When your usage limit, your credit or your network
runs out, it stops answering at once, and that can be while the oven is hot. A bake takes hours, and
everything else you do with Claude in that time counts against the same limits. Doughjo cannot see
how much you have left, and it cannot prevent this.

**It is up to you to make sure that the assistant can work, and to finish safely without it.**

- Before you start, look at `/usage` in Claude Code. If a limit is close, bake after it resets, or
  arrange for more usage first.
- Do not run other large tasks with Claude during the bake.
- Before you start, take the kitchen sheet: the coach offers it after you have approved the plan and
  before the bake starts. It has the amounts, temperatures, times and what to look for. Print it, or
  keep it where you can read it without the computer. Changes you agree on later are not on it, so
  note those down yourself.
- Set your own timers. If the coach falls silent, go on from your notes. If you cannot, switch the
  oven off.

What was recorded stays on your computer. Once Claude answers again, say that you are back
(`/doughjo:resume`), and it picks up the bake. What happened in between is missing until you tell it.

## Who it is for

People who want to understand why their rolls turn out as they do: beginners with a bowl, a scale and
an oven, and people who like to measure and compare. A mixer and a thermometer are not needed. You
should be at ease with typing to Claude Code in a terminal.

## What it looks like

This dialogue is an **illustration**, written by hand. It is not the record of a real bake.

> **You:** done, it's in the bowl
>
> **Coach:**
> **Phase:** First rise — Step 5/18
>
> **Do now:**
> Press the dough flat in the bowl and mark its height on the outside with tape. Cover it and leave
> it at room temperature. It usually takes 45 to 90 minutes. It is ready when it stands about one and
> a half times as high as your mark and feels soft and airy.
>
> **Next:**
> Start this now: lay out scale, knife and a little flour, and prepare the cold tray.
> Not yet: dividing the dough.
>
> **Check-in:**
> Set a timer for 30 minutes. How high does the dough stand then, compared with the mark?
>
> **You:** why not just wait until it has doubled?
>
> **Coach:** For these rolls, about half as much again is enough, because they rise a second time on
> the tray. That is guidance from the bundle, not a law. So: how high does it stand when the timer
> rings?

Doughjo answers in your language. English and German are what it is made for. In German the parts
are called Phase, Jetzt tun, Als Nächstes and Rückmeldung.

## Requirements

- Linux or macOS. Windows is not supported.
- [Claude Code](https://code.claude.com). Tested with version 2.1.358; others have not been tried.
- Python 3.11 or newer, as `python3`. No packages are needed.
- `git`, to fetch bundles

## Install

```sh
claude plugin marketplace add skomp/doughjo
claude plugin install doughjo@doughjo
```

To update it later, run these two and start Claude Code again. Your records in `.doughjo` stay:

```sh
claude plugin marketplace update doughjo
claude plugin update doughjo@doughjo
```

To try it for one session without installing it, use a checkout:

```sh
git clone https://github.com/skomp/doughjo.git
claude --plugin-dir ./doughjo
```

Both ways have been tried on Linux. The conversations with the coach that were tested used the second.

## First steps

1. Make a folder for your baking notes and start Claude Code in it:

   ```sh
   mkdir ~/baking
   cd ~/baking
   claude
   ```

2. Say what you want, in your own words: "I want to learn to bake Brötchen". Doughjo shows what it has
   for that. When you have chosen, it sets up the folder and asks a few questions. Before it installs
   the bundle, it shows where it comes from and asks whether you trust that source.
3. "Let's plan the first bake." Read the plan, ask, change it, then say yes.
4. Look at `/usage`, and take the kitchen sheet in case
   [the assistant stops](#your-assistant-can-stop-in-the-middle-of-a-bake).
   Then say "Let's start baking". From then on, just say what you have done.
5. When the last step is done, the coach ends the bake. Once the rolls have cooled, say how they turned
   out.

If you come back later: "I'm back, where were we with the bake?"

You normally do not have to type a command. Claude decides by the sense of what you write, and it can
miss a sentence. The command always works: `/doughjo:start`, `/doughjo:setup`, `/doughjo:plan`,
`/doughjo:bake`, `/doughjo:review` and `/doughjo:resume`. All of them are in the
[user guide](docs/user-guide.md).

Claude Code asks before it runs a command that writes something. The user guide shows how to allow
the note-taking, so that you do not need to do that with dough on your hands. The coach offers
it too when it sets up the folder.

### Something else than Brötchen

If no bundle in your catalogues fits your wish, Doughjo says so and offers to develop one together with
you. That needs a separate plugin, [doughjo-authoring](https://github.com/skomp/doughjo-authoring):

```sh
claude plugin install doughjo-authoring@doughjo
```

Without it, Doughjo stops there. It does not make up a recipe instead.

## Where your data is

| What | Where |
|---|---|
| profile, recipes, recipe pages, plans, bakes, reviews, photos | `.doughjo` in your baking folder |
| list of catalogues | `~/.config/doughjo` |
| fetched catalogues and bundles | `~/.cache/doughjo` |

Everything is JSON or text that you can read without Doughjo. `.doughjo` tells Git to ignore it.

## Privacy

- Doughjo has no account, no server and no telemetry. It uses the network only to fetch catalogues
  and bundles with your own `git`.
- **The conversation is not local.** Claude Code sends what you write, pictures you show and the
  records the coach reads to the model provider you have configured. Leave out what should not go
  there.
- An export goes into a folder you name. For a bake it leaves out your profile, pictures and free
  notes, unless you ask for them. A recipe page to pass on leaves out your bakes and photos in the
  same way. The page that you look at yourself has them.

## What is not proven, and present limits

- The starting recipe has been put together from sources and estimates. Nobody has baked it with
  Doughjo yet. Its times are rough, above all in a cool or a warm kitchen.
- How well the coach keeps to its rules depends on the model. The record, the arithmetic and the
  checks are ordinary tested code; the conversation is not.
- Whether Claude recognises a sentence as one for Doughjo depends on the model, too. This is meant for
  English and German. Other languages have not been tried.
- The built-in catalogue takes the Brötchen bundle from the `main` branch of
  [doughjo-bundles](https://github.com/skomp/doughjo-bundles), so the first installation needs the
  network. A bundle from another place can be added as a [catalogue](docs/user-guide.md#catalogues).
- One bake at a time per folder.
- Gas ovens are not covered by the Brötchen bundle.

## More

- [User guide](docs/user-guide.md)
- [Contributing](docs/contributing.md)
- [Architecture](docs/architecture.md)
- [Writing a bundle](docs/bundle-format.md) and [a catalogue](docs/catalog-format.md)
- [Changelog](CHANGELOG.md)

## Licence

[MIT](LICENSE).
