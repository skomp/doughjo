# Fewer questions from Claude Code

What a skill allows holds only for the message that calls it. Without rules of their own, the person
gets a question from Claude Code before every single note, with sticky hands. Only they can change
that: show them this, and **do not write the file yourself**, also if they ask.

It goes into `.claude/settings.json` in the baking folder. If that file exists already, the lines go into
its `allow` list. Then Claude Code is best started again in that folder.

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

Say with it:

- **What it allows:** reading Doughjo's records and texts, and writing down what they report during a
  bake.
- **What still asks:** starting and ending a bake, agreeing to a plan, to a change of it or to a source,
  exports, and the page of a recipe. That is meant to be so.
- It holds in this folder only, and taking the lines out ends it.
