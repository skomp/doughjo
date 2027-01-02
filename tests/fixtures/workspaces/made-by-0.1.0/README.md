# A workspace made by Doughjo 0.1.0

Synthetic test data, made by running `make.py` once with the program of release 0.1.0.

- `workspace/` is the folder `.doughjo` without `.gitignore` and `lock`. It holds a bundle of
  `schema_version` 1, a shipped and a personal recipe, a finished run with a review, a run in the
  middle, an approved plan that waits and one that nobody approved.
- `expected.json` is what 0.1.0 answered about it and wrote when it exported it.

A later version has to read it and go on with it. Do not make it anew with a later version, and do
not correct it by hand.
