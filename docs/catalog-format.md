# Publishing a Doughjo catalogue, `catalog_version` 1

A catalogue is a JSON file that says which bundles you offer and where they are. It holds
metadata only: Doughjo lists it without fetching or opening a single bundle. Anyone can publish
one, in any Git repository, next to their bundles or apart from them.

Listing is not trust. Before a bundle is installed, its user is shown where it comes from and
agrees to exactly that.

## The file

<!-- file: catalog.json -->
```json
{
  "catalog_version": 1,
  "bundles": [
    {
      "id": "flatbread",
      "title": {"en": "Flatbread", "de": "Fladenbrot"},
      "description": {"en": "Soft rounds from a pan."},
      "version": "0.1.0",
      "subjects": ["flatbread", "no-oven"],
      "source": {"type": "relative", "path": "flatbread"}
    },
    {
      "id": "crispbread",
      "title": {"en": "Crispbread"},
      "version": "1.2.0",
      "source": {"type": "git", "url": "https://example.org/breads.git",
                 "ref": "v1.2.0", "path": "bundles/crispbread"}
    }
  ]
}
```

| Key of an entry | Type | Required | What it is |
|---|---|---|---|
| `id` | id (`a-z`, `0-9`, `-`) | yes | must equal `id` in the bundle's `bundle.json`, or it cannot be installed |
| `title` | language map with `en` | yes | what people see; use the bundle's `name` |
| `version` | semantic version | yes | the version you advertise; a different one in the bundle is a warning |
| `source` | object | yes | where the bundle is, see below |
| `description` | text or language map | no | what helps someone choose |
| `subjects` | list of texts | no | topics |

`title`, `description` and `subjects` may not hold control characters or characters that change
the direction of text or cannot be seen; a `description` may have line breaks. No-break spaces,
joiners and soft hyphens are fine.

An entry with a fault is skipped with a warning and the others are still listed. A key that is
not in this table is ignored with a warning. Two entries with one `id` in one file, a file that
is not a JSON object with `catalog_version` 1 and a list `bundles`, or a file over 1 MiB make the
whole catalogue `invalid`. At most 50 warnings are shown.

## Where a bundle is

| `source` | Keys | Meaning |
|---|---|---|
| `relative` | `path` | a directory below the directory of the catalogue file. In a Git catalogue it is read at the same commit as the catalogue |
| `git` | `url`, optional `ref` (default `HEAD`), optional `path` (default: the repository root) | a directory of another repository |
| `local` | `path`, absolute | a directory on this machine; only in a catalogue of type `file`, for your own development |

A `relative` path has no `..` and does not begin with `/`. A path inside a repository may not
contain `@` or control characters. No URL, ref or path of an entry may contain `'`, `"`,
`` ` ``, `$` or `\`: the source string is passed to a command, and these would act in a shell.

- **URL:** `https://host/path`, `ssh://[user@]host[:port]/path` or `user@host:path`. Refused:
  `http`, `git`, `ext::` and other helpers, any password, a user name in an `https` URL, a query
  or fragment, spaces, control and non-ASCII characters, and a host or user that starts with `-`.
  `file://` works only when `DOUGHJO_ALLOW_FILE_GIT=1` is set, for developing bundles.
- **Ref:** a branch, a tag or a full commit hash. It may not contain whitespace, `..`, `:`, `^`,
  `~`, `?`, `*`, `[`, `\` or `@`, nor start with `-`, `+` or `/`, nor end with `/`.

Repositories with SHA-256 object names are not supported. SSH runs without agent or port
forwarding. If the local cache of a repository turns out damaged, it is thrown away and fetched
again.

A private repository works like a public one: Doughjo runs `git` with your SSH keys and
credential helpers. It never asks for a password; a repository that needs one you have not
stored reports `auth_failed`.

A bundle in a repository is read straight from Git, never checked out. Every entry below its
directory must be a plain file: a symlink, a submodule, an executable file, or two names that
differ only in case refuse the whole bundle, as do a path of more than 255 characters and a name
of more than 255 bytes. The rules of the
[bundle format](bundle-format.md) apply to what is read.

## The source string

`bundle inspect` prints one string for the source of an entry, computed from the entry alone:

```text
git:<url>@<ref>:<path>        git:https://example.org/breads.git@v1.2.0:bundles/crispbread
local:<absolute path>         local:/home/me/bundles/flatbread
```

The path of a repository's root is `.`. `bundle install` needs `--trust-source` with exactly this
string. It names a ref, not a commit: agreeing to a branch agrees to whatever its owner puts
there at the time of the install or update. The installed files never change on their own.

## Using catalogues

`$XDG_CONFIG_HOME/doughjo/catalogs.json` (by default `~/.config/doughjo/catalogs.json`) lists
them in the order of display. Without it there is one, `builtin`, which ships with the plugin.

```sh
doughjo catalog add --input -    # {"id": "mine", "source": {"type": "git", "url": "..."}}
doughjo catalog discover         # fetch and list; --offline lists what was fetched
doughjo catalog list | status | refresh [ID] | remove ID
```

| Catalogue `source` | Keys |
|---|---|
| `bundled` | none |
| `file` | `path` of the catalogue file, stored absolute |
| `git` | `url`, optional `ref` (default `HEAD`), optional `path` of the file (default `catalog.json`) |

`add` puts your catalogue before `builtin` and keeps the entry when the first fetch fails.
Each source reports one status: `fresh`, `stale` (an older copy, with its time and why it was
not replaced), `unavailable`, `invalid` or `auth_failed`. One failing source does not stop the
others. A catalogue that has become invalid is not replaced by the older copy. A list is never
a tie-breaker: when two entries have one `id`, both show `conflict`, and `--catalog` says which
one is meant.

## Installing and updating

These commands work in a workspace, which `doughjo workspace init` creates. The workspace
directory `.doughjo` may not be a symlink; the directory it is in may be one.

```sh
doughjo bundle inspect ID [--catalog C]     # the entry and its source string; fetches nothing
doughjo bundle resolve ID [--catalog C]     # fetch and check; installs nothing
doughjo bundle install ID --trust-source S [--catalog C]
doughjo bundle list                         # what is installed
doughjo bundle select ID [--version V] [--digest PREFIX]   # use it, and copy its recipes
doughjo bundle check-update ID              # which files the recorded source has changed
doughjo bundle update ID --trust-source S   # install the new version beside the old one
```

`select` takes the snapshot installed last of those that match; a digest prefix must match only
one. It copies the baseline recipes into `.doughjo/recipes/<bundle id>/`. A recipe revision that
is stored there already is kept. If the snapshot ships it with another content (the bundle version
and digest aside), `select` answers `conflict` and changes nothing. `update` does not change the
selection.

`install` and `update` fetch and check first, and keep other changes of the workspace waiting only
while they put the snapshot in its place.

A snapshot is copied to `.doughjo/bundles/<id>/<version>-<digest>/`, checked, made read-only and
used from there without the network. Its `provenance.json` records the source, and for Git the
commit. `check-update` and `update` compare the selected snapshot, or without one the newest,
with what that record's source holds, not with whatever a catalogue says now.

Each Git command is limited to 60 seconds, and a bundle to 2000 files and directories and
20 MiB. The size of the download itself is bounded by the time limit only.
