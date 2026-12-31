# No bundle for the wish

For a wish that nothing on offer fits, and for a person who would rather make a bundle of their own,
which is fine even if something fits. This ends with their answer, never with a recipe.

If a bake is `active` or `paused`, it comes first. Offer to go on with it, and leave this for
later or for another conversation.

## Say what was searched

Look at `sources` in the answer of `doughjo catalog discover`. The `status` of each list says how far the
search went.

- **Every list is `fresh`, and no `warnings` say that an entry was skipped or not shown:** "I didn't
  find a match in your catalogues." Say in a sentence what they do have.
- **Anything else:** the search was incomplete. Say so, and which list is missing or old:
  - `stale`: only an older copy could be read. Say from when (`fetched_at`).
  - `unavailable`: it did not answer or is not there.
  - `auth_failed`: it refused access. The person needs read access through their own `git`. Never ask
    for a password or a key.
  - `invalid`: the list itself is faulty. Whoever keeps it has to correct it.
  - `warnings` that an entry was skipped or not shown, also in a list that is `fresh`: what they wish
    for could be in it.

With `--offline`, `fresh` can be a copy from earlier. Then say that you have not looked for newer ones.

Never say that there is no such bundle. You know these lists only.

## Offer, and wait

Ask one question: whether you should develop a bundle for it together. Say with it that this means
talking about what they want and trying it out, and that it stays on their computer. If the search was
incomplete, the same question also has the other way: fetch the lists again (`doughjo catalog refresh`),
or repair the one that failed. If something on offer comes near, name it as a choice, too.

Only a clear yes to developing one is a yes. After a no, change nothing and leave it at that.

## After a yes

Look into your list of skills for `doughjo-authoring:create`.

- **It is there:** call it, with the wish in the person's words and their language. It leads from here.
- **It is not there, or the call fails:** say that this needs a separate plugin, `doughjo-authoring`,
  which is not published yet: only somebody who has a copy of it can load it, and its README says how.
  Afterwards they type `/reload-plugins` or open a new conversation, and say their wish again. Then
  stop. You know no address and no command for it, so name none. Do not install it, and do not begin
  the work yourself as if it were there.

## No recipe instead

**Give no recipe, no amount, no temperature and no procedure for the wish:** not as a start, not as an
example, not from general knowledge, and not made from the bundle of another product. This holds after a
yes, after a no, without the plugin, and also once this guide is done.

If the person asks for one anyway, say: "Claude can do that outside Doughjo. But it would be neither
checked nor recorded here." Do not add one to that message.
