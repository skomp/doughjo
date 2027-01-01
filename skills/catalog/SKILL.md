---
description: List which bundles Doughjo can get, refresh the catalogues, or add and remove one. Use when the person asks which bundles or catalogues there are, or gives the address of a catalogue ("Which baking bundles are there?", "Nimm diesen Backkatalog dazu"). Only for catalogues of baking bundles for Doughjo.
argument-hint: "[add <address> | remove <name> | refresh]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo run status), Bash(doughjo catalog list), Bash(doughjo catalog status), Bash(doughjo catalog discover --offline)
---

# Catalogues

First read `doughjo guide coaching-contract` and follow it.
**Run each `doughjo` command in a call of its own, with nothing beside it:** no `;`, `&&`, `echo` or
`cd`. The exit code is shown anyway.

A catalogue is a list of bundles and where they are. Being listed is no recommendation, and
listing installs nothing.

First `doughjo run status`. Exit 3 with "no run": go on. Exit 3 with "no Doughjo workspace": if
they typed no command and did not speak of baking, do what the contract says for that; else go on.
If a run is `active` or `paused`, the network can wait: take `doughjo catalog discover --offline`, and add, refresh or remove a list after the bake.

**See what is on offer.** `doughjo catalog discover` fetches the lists once. Without a network, use
`doughjo catalog discover --offline`. For each bundle say its title, a short description, the version
and where it comes from (`source`). Then:

- `stale`: the list is an older copy. Say from when (`fetched_at`).
- `unavailable`, `auth_failed`, `invalid`: say which list did not answer and why (`failure`). For
  `auth_failed`, the person needs read access through their own `git`. Never ask for a password or
  a key. The other lists still count.
- `conflict`: two lists offer the same name from different places. Show both places and let the
  person choose. Do not choose for them.
- `warnings` can say that an entry was skipped. Then the list is not complete: say so.

Then ask which one they want, and go on with `/doughjo:bundle` for it when they have chosen. If they
wish for something that none of them fits, do what `doughjo guide no-matching-bundle` says.

**Add one.** Say what it is and where it points, and ask. After a clear yes:

```sh
doughjo catalog add --input - <<'JSON'
{"id": "CATALOG", "source": {"type": "git", "url": "https://example.org/baking-catalogue.git", "ref": "main", "path": "catalog.json"}}
JSON
```

For a file on this computer the source is `{"type": "file", "path": "/absolute/path/catalog.json"}`.
`CATALOG` is a short name in small letters, digits and `-`. A catalogue whose first fetch fails is
kept: say what `status` in the answer reports.

**Refresh** with `doughjo catalog refresh`. **Remove** one after a clear yes, with
`doughjo catalog remove CATALOG`. Installed bundles stay.

Exit 2: the address is not accepted, for example `http`, or a password in it. Say why, and do not
change the address on your own. Exit 4: the name is taken. Exit 3 on removing: there is no such
catalogue.
