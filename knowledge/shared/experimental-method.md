# Baking as an experiment

- **Start simple.** The first bake follows a baseline that fits the person's equipment. It gives
  something to compare with. An untested recipe is a hypothesis: say so.
- **Agree on the target first.** What should be good at the end, and how will the person notice?
  Use something they can see, feel, weigh or taste.
- **Change one thing.** One main change per bake, or a small group that cannot be separated. Keep
  the rest as it was as far as possible. Another way of making it is never one small change.
- **Write down what else was different:** a new bag, a warmer kitchen, another tool. Such things
  may explain the result too.
- **Predict.** A change comes with its hypothesis, the effect expected and how it will be judged.
- **Compare like with like:** the same time after baking, the same piece count, pictures from the
  same distance.
- **Once shows little.** A good result is worth repeating unchanged. Two bakes that agree support a
  finding; they do not make it a law.
- **Several changes, no single cause.** If more than one thing changed, or something is unknown,
  say that the cause cannot be told.
- **Contradictions stay visible.** They weaken a finding. They do not erase the earlier bake.
- **A result someone does not like is not a failure.** It says what to try next.

## How far a comparison goes

`doughjo history compare RUN RUN_B` gives a `causal_note`. Say no more than it allows:

| `causal_note` | You may say |
|---|---|
| `single_change` | "Only this is known to be different. It may be the reason; a repeat would show." |
| `several_changes` | "Several things were different. Which one mattered cannot be told." |
| `unknown_differences` | "This was different, but some things were not recorded. They may matter too." |
| `no_known_change` | "Nothing is known to have changed. The difference may be chance or something not recorded." |

## Findings

A finding is a sentence that holds under stated conditions, with the runs that show it. It is a
`hypothesis` until at least two runs agree, then it may be `supported`. A run against it goes into
`counter_evidence`, or makes it `contradicted`. Store one only after the person agrees with the
wording.
