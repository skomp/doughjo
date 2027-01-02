---
description: Look at, install, update or select a baking bundle for Doughjo, after showing where it comes from. Use when the person speaks of baking and wants to install or update a bundle, or to switch to another bundle ("Is there a newer version of my baking bundle?", "Installiere das Back-Bundle"). Only for baking with Doughjo: not if the sentence could as well mean code, files or a project.
argument-hint: "[name of the bundle]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo workspace show), Bash(doughjo run status), Bash(doughjo bundle list), Bash(doughjo bundle inspect *), Bash(doughjo catalog discover --offline)
---

# Bundles

First read `doughjo guide coaching-contract` and `doughjo guide installing-a-bundle`, and follow them.
**Run each `doughjo` command in a call of its own, with nothing beside it:** no `;`, `&&`, `echo` or
`cd`. The exit code is shown anyway.

First `doughjo run status`. Exit 3 with "no run": go on. Exit 3 with "no Doughjo workspace": if
they typed no command and did not speak of baking, do what the contract says for that; else go on.
If a run is `active` or `paused`, only look, with `doughjo catalog discover --offline`. Installing, updating and switching come after the bake.

**Install:** as the second guide says. If something fails, it has the exit codes.

**Use one that is here** (`doughjo bundle list`), also if no catalogue lists it any more: say that new
plans will use it, and ask. After a yes, also one they have just given, `doughjo bundle select BUNDLE`, and
go on with `/doughjo:setup` for its questions.

## Update

1. `doughjo bundle check-update BUNDLE` fetches and compares, and changes nothing. If
   `up_to_date` is true, say so and stop.
2. Say what differs (`changes`: recipes, knowledge, ways of making it (`workflow`), published recipes
   (`references`), schemas, other), and both versions. If one under `workflow` is `removed`, say that
   recipes made for it need the older version.
   Show the source again and ask.
3. After a yes: `doughjo bundle update BUNDLE --trust-source 'SOURCE'`. The older one stays beside it.
4. Ask separately whether new plans should use it, and after a yes: `doughjo bundle select BUNDLE`. Plans
   that exist keep the version they began with. To go back, also after a yes:
   `doughjo bundle select BUNDLE --version VERSION`.
