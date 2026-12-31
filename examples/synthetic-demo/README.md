**Nobody baked this.** It is a synthetic example: made-up answers about a made-up product, written by
a script.

It shows which records Doughjo keeps and what its answers look like. The product is `boil-and-bake`,
the bundle of the tests. It is not a recipe.

| Path | What it is |
|---|---|
| `make.py` | the script; it does everything with the program `bin/doughjo` |
| `workspace/` | what is in `.doughjo` afterwards, without the lock and the `.gitignore` |
| `workspace/runs/<run>/plan.json` | the approved plan. It still says 220 °C |
| `workspace/runs/<run>/events.jsonl` | what happened, one line each |
| `status/1-while-it-proves.json` | `run status` while waiting, with two preparations under way |
| `status/2-in-the-oven-at-another-heat.json` | `run status` after an approved change to 210 °C. When the baking began is unknown, so the elapsed time is too |
| `status/3-over.json` | `run status` at the end |
| `review.json` | `review show`. Nothing was weighed before baking, so the bake loss is unknown |
| `export/` | `export run`: the free notes and the profile stay out |

Make it again, or compare a new run with these files:

```sh
python3 examples/synthetic-demo/make.py
python3 examples/synthetic-demo/make.py --check
```

The script works in `/tmp/doughjo-synthetic-demo`, which must not exist, and removes it at the end.
Ids and times differ from run to run, and `--check` disregards them. The tests do not run it: after a
change of what the program prints, make the files again.
