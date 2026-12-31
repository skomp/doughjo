---
description: Find out what Doughjo can coach and begin with a product. Use when the person wishes to bake something or to learn to make it, or asks what Doughjo can do ("I want to learn to bake …", "Ich möchte … backen lernen", "What can I bake with you?"). Only for baking with Doughjo, not for software and not for a report from a bake that is going on.
argument-hint: "[what you want to bake]"
allowed-tools: Bash(doughjo guide *), Bash(doughjo run status), Bash(doughjo workspace show), Bash(doughjo catalog list), Bash(doughjo catalog status), Bash(doughjo catalog discover --offline), Bash(doughjo bundle list)
---

# Start

First read `doughjo guide coaching-contract` and follow it.

This only looks. It needs no workspace and makes none: with exit 3 in point 1 or 2, go on with the
next point.

1. `doughjo run status`. The bake that is there comes first:
   - **Warning `heat_left_on`:** say what is still on by the record, and ask whether it is off. If it
     is, go on with `/doughjo:resume`, which records it.
   - **`active` or `paused`:** say so, and offer to go on with it (`/doughjo:resume`). Stop here. Its
     plan, its bundle and its times stay as they are, and no catalogue is fetched. The new wish can wait,
     or be looked at in another conversation.
   - **Exit 7:** the contract says what to do.
2. `doughjo workspace show`. If the `selected_bundle` is the one for this wish, say so. Offer to plan
   the bake, and go on with `/doughjo:plan` when they agree.
3. `doughjo catalog discover` fetches the lists once. If it may not run, take
   `doughjo catalog discover --offline`, which reads the copies that are here. Compare the wish with
   `title`, `description` and `subjects` of each bundle, by meaning and across languages: the wish may be
   in German and the entry in English. Open no bundle for this.
4. **Something fits:** show it, with a short description and where it comes from (`source`), and let the
   person choose, even if there is only one. If its list is `stale`, say from when it is. When they have
   chosen, go on with `/doughjo:setup`. If you are not sure that it is what they mean, show it and ask.
5. **Nothing fits, or they would rather make their own:** do what `doughjo guide no-matching-bundle`
   says.

**No wish yet,** such as "what can you do?": say in two or three sentences that you plan a bake with
them, go through it one step at a time, and look at the result, so that they can change one thing next
time. Then say what is on offer. `doughjo catalog discover --offline` is enough for that. Ask what they
would like to bake.
