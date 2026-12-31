---
description: List what Doughjo can coach, refresh the catalogues, or add and remove a catalogue.
argument-hint: "[add <address> | remove <name> | refresh]"
disable-model-invocation: true
allowed-tools: Bash(doughjo catalog list), Bash(doughjo catalog status), Bash(doughjo catalog discover --offline)
---

# Catalogues

First read `${CLAUDE_PLUGIN_ROOT}/knowledge/shared/coaching-contract.md` and follow it.

A catalogue is a list of bundles and where they are. Being listed is no recommendation, and
listing installs nothing.

**See what is on offer.** `doughjo catalog discover` fetches the lists once. Without a network, use
`doughjo catalog discover --offline`. For each bundle say its title, a short description, the version
and where it comes from (`source`). Then:

- `stale`: the list is an older copy. Say from when (`fetched_at`).
- `unavailable`, `auth_failed`, `invalid`: say which list did not answer and why (`failure`). For
  `auth_failed`, the person needs read access through their own `git`. Never ask for a password or
  a key. The other lists still count.
- `conflict`: two lists offer the same name from different places. Show both places and let the
  person choose. Do not choose for them.

Then ask which one they want, and point to `/doughjo:bundle`, with the name in it.

**Add one.** Say what it is and where it points, and ask first. Then:

```sh
doughjo catalog add --input - <<'JSON'
{"id": "CATALOG", "source": {"type": "git", "url": "https://example.org/baking-catalogue.git", "ref": "main", "path": "catalog.json"}}
JSON
```

For a file on this computer the source is `{"type": "file", "path": "/absolute/path/catalog.json"}`.
`CATALOG` is a short name in small letters, digits and `-`. A catalogue whose first fetch fails is
kept: say what `status` in the answer reports.

**Refresh** with `doughjo catalog refresh`. **Remove** with `doughjo catalog remove CATALOG` after a
yes. Installed bundles stay.

Exit 2: the address is not accepted, for example `http`, or a password in it. Say why, and do not
change the address on your own. Exit 4: the name is taken. Exit 3 on removing: there is no such
catalogue.

Never refresh during a bake. It needs no catalogue.
