---
description: Look at, install, update or select a baking bundle for Doughjo, after showing where it comes from. Use when the person wants to install, update or change a bundle ("Is there a newer version of my baking bundle?", "Installiere das Back-Bundle"). Only for baking bundles of Doughjo, never for software bundles or packages.
argument-hint: "[name of the bundle]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo workspace show), Bash(doughjo run status), Bash(doughjo bundle list), Bash(doughjo bundle inspect *), Bash(doughjo catalog discover --offline)
---

# Bundles

First read `doughjo guide coaching-contract` and `doughjo guide installing-a-bundle`, each in a call of
its own, and follow them.

**Install:** as the second guide says. If something fails, it has the exit codes.

**Use one that is here** (`doughjo bundle list`), also if no catalogue lists it any more: say that new
plans will use it, and ask, unless they have just agreed to that. Then `doughjo bundle select BUNDLE`, and
go on with `/doughjo:setup` for its questions.

## Update

1. `doughjo bundle check-update BUNDLE` fetches and compares, and changes nothing. If
   `up_to_date` is true, say so and stop.
2. Say what differs (`changes`: recipes, knowledge, workflow, schemas, other), and both versions.
   Show the source again and ask.
3. After a yes: `doughjo bundle update BUNDLE --trust-source 'SOURCE'`. The older one stays beside it.
4. Ask separately whether new plans should use it, then `doughjo bundle select BUNDLE`. Plans that
   exist and a bake that is going on keep the version they began with. To go back:
   `doughjo bundle select BUNDLE --version VERSION`.
